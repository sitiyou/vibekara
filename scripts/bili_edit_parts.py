# /// script
# requires-python = ">=3.10"
# dependencies = ["bili-agent==1.4.0", "filelock>=3.20,<4"]
# ///
"""Replace and insert parts of one existing Bilibili archive in a single edit."""

import argparse
import asyncio
import hashlib
import json
import re
import sys
import tempfile
import time
from functools import partial
from pathlib import Path

from bili_cli import config, guard
from bili_cli.commands.upload import (
    DESC_MAX,
    EDIT_URL,
    _archive_view,
    _preflight,
    _upload_file,
    build_edit,
    edit_blocker,
    require_own_archive,
    vu,
)
from bili_cli.errors import BiliError, from_exception
from bili_cli.runtime import run
from bilibili_api.utils.network import Api
from filelock import AsyncFileLock, FileLock, Timeout

UPLOAD_COOLDOWN_SECONDS = 60
MAX_RETRIES = 3


def invalid(message):
    return BiliError("invalid_argument", message)


def load_manifest(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.keys() - {
        "bvid",
        "expected_cids",
        "replace",
        "insert_after",
        "description_file",
    }:
        raise invalid("分 P 清单的字段不正确。")
    bvid = data.get("bvid")
    if not isinstance(bvid, str) or not re.fullmatch(r"BV[0-9A-Za-z]{10}", bvid):
        raise invalid("请填写稿件的完整 BV 号。")
    cids = data.get("expected_cids")
    if (
        not isinstance(cids, list)
        or not cids
        or any(type(cid) is not int or cid <= 0 for cid in cids)
    ):
        raise invalid("expected_cids 应按当前分 P 顺序列出所有 CID。")
    if len(set(cids)) != len(cids):
        raise invalid("expected_cids 中存在重复 CID。")
    replacements, insertions = data.get("replace", []), data.get("insert_after", [])
    if (
        not isinstance(replacements, list)
        or not isinstance(insertions, list)
        or not (replacements or insertions)
    ):
        raise invalid("请用 replace 或 insert_after 指定要更新的分 P。")
    for entries, fields, key in (
        (replacements, {"cid", "file"}, "cid"),
        (insertions, {"after_cid", "file", "title"}, "after_cid"),
    ):
        for entry in entries:
            if (
                not isinstance(entry, dict)
                or entry.keys() != fields
                or type(entry[key]) is not int
                or entry[key] not in cids
            ):
                raise invalid(f"分 P 操作的字段或 {key} 无效。")
            if not isinstance(entry["file"], str) or not entry["file"].strip():
                raise invalid("file 应为视频路径。")
            entry["file"] = str((path.parent / entry["file"]).resolve())
            if "title" in entry and (
                not isinstance(entry["title"], str) or not entry["title"].strip()
            ):
                raise invalid("新增分 P 需要标题。")
    if len({entry["cid"] for entry in replacements}) != len(replacements):
        raise invalid("同一 CID 只能换源一次。")
    description_file = data.pop("description_file", None)
    if description_file is not None:
        if not isinstance(description_file, str) or not description_file.strip():
            raise invalid("description_file 应为简介文件的路径。")
        description = (
            (path.parent / description_file).read_text(encoding="utf-8").rstrip("\r\n")
        )
        if not description or len(description) > DESC_MAX:
            raise invalid(f"简介须为 1 到 {DESC_MAX} 字。")
        data["description"] = description
    return data


def make_plan(view, manifest):
    current = build_edit(view, {})["videos"]
    if [p["cid"] for p in current] != manifest["expected_cids"] or any(
        not p["filename"] for p in current
    ):
        raise invalid("稿件当前的分 P 与 expected_cids 不一致，请回读后再编辑。")
    replacements = {
        entry["cid"]: entry["file"] for entry in manifest.get("replace", [])
    }
    result = []
    for part in current:
        cid = part["cid"]
        if cid in replacements:
            result.append(
                {
                    "action": "replace",
                    "cid": cid,
                    "title": part["title"],
                    "desc": part["desc"],
                    "file": replacements[cid],
                }
            )
        else:
            result.append({"action": "keep", **part})
        for entry in manifest.get("insert_after", []):
            if entry["after_cid"] == cid:
                result.append({"action": "insert", **entry, "desc": ""})
    return result


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        while chunk := file.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def write_state(path, state):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as stream:
        temp = Path(stream.name)
        json.dump(state, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    temp.replace(path)


async def wait_upload_cooldown(receipt_path):
    """Space uploads from the time the previous receipt was saved."""
    elapsed = max(0, time.time() - receipt_path.stat().st_mtime)
    remaining = UPLOAD_COOLDOWN_SECONDS - elapsed
    if remaining > 0:
        await asyncio.sleep(remaining)


def retry_delay(exc, error, attempt):
    if error.code not in {"network_error", "rate_limited", "api_error"}:
        return None
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None) or error.detail.get("http_status")
    if status == 406:
        if error.code != "rate_limited":
            return None
    elif status is not None and status not in (408, 429, 500, 502, 503, 504):
        return None
    if error.code == "api_error" and not status:
        return None
    minimum = error.detail.get("retry_after", 0)
    if response is not None and "Retry-After" in response.headers:
        value = response.headers["Retry-After"]
        if not value.isdecimal():
            # Do not retry sooner than a server deadline we cannot interpret.
            return None
        minimum = max(minimum, int(value))
    return max(UPLOAD_COOLDOWN_SECONDS * 2**attempt, minimum)


async def with_backoff(operation, *args):
    """Retry transient failures before publication. Never replay the edit POST."""
    for attempt in range(MAX_RETRIES + 1):
        try:
            return await operation(*args)
        except Exception as exc:
            if attempt == MAX_RETRIES:
                raise
            error = from_exception(exc)
            delay = retry_delay(exc, error, attempt)
            if delay is None:
                raise
            if error.code != "rate_limited":
                print(
                    f"{error.code}, {delay}s until retry {attempt + 1}/{MAX_RETRIES}",
                    file=sys.stderr,
                )
            await asyncio.sleep(delay)


async def check_edit_limit():
    guard.check("upload_edit")


async def transfer(cred, file, line):
    try:
        await _preflight(cred, file)
    except BiliError as error:
        # bili-cli also labels this upload cooldown as a verification challenge.
        message = error.message.removeprefix("B 站拒绝了上传：").strip()
        if (
            error.code in {"captcha_required", "risk_control"}
            and error.detail.get("http_status") == 406
            and str(error.detail.get("bili_code")) == "601"
            and re.fullmatch(
                r"您上传视频过快[，,]请您稍作休息后再继续[。！!]?", message
            )
        ):
            raise BiliError("rate_limited", message, detail=error.detail) from error
        raise
    return await _upload_file(cred, file, line)


async def upload_part(cred, account, file, line, state, state_path, key, expected_cids):
    # Serialize files across different manifests, including separate agent processes.
    marker = config.state_home() / f"vibekara-upload-{int(account)}"
    async with AsyncFileLock(marker.with_suffix(".lock")):
        receipts = [state_path] if state["uploads"] else []
        if marker.exists():
            receipts.append(marker)
        if receipts:
            await wait_upload_cooldown(max(receipts, key=lambda p: p.stat().st_mtime))
        resource = await with_backoff(transfer, cred, file, line)
        marker.touch()
        if (
            not resource.get("filename")
            or not resource.get("cid")
            or resource["cid"] in expected_cids
        ):
            raise BiliError("api_error", "上传返回的分 P 标识无效。")
        state["uploads"][key] = {
            "filename": resource["filename"],
            "cid": resource["cid"],
        }
        write_state(state_path, state)


async def edit_parts(path, apply, state_path, line):
    manifest = load_manifest(path)
    if not apply:
        return await execute_parts(manifest, apply, state_path, line)

    lock_dir = config.state_home()
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock = FileLock(lock_dir / f"edit-parts-{manifest['bvid']}.lock", timeout=0)
    try:
        with lock.acquire():
            return await execute_parts(manifest, apply, state_path, line)
    except Timeout as error:
        raise invalid("同一稿件已有分 P 改稿在执行。") from error


async def execute_parts(manifest, apply, state_path, line):
    bvid = manifest["bvid"]
    cred = config.require_credential()
    view = (
        await with_backoff(_archive_view, cred, bvid)
        if apply
        else await _archive_view(cred, bvid)
    )
    require_own_archive(view, bvid)
    if reason := edit_blocker(view):
        raise invalid(reason)
    archive = view["archive"]
    description = manifest.get("description")
    if description is not None and any(
        part.get("type") != 1 for part in archive.get("desc_v2") or []
    ):
        raise invalid("原简介含结构化内容，不能通过纯文本文件替换。")
    changes = {"desc": description} if description is not None else {}
    if apply:
        files = {
            entry["file"]
            for key in ("replace", "insert_after")
            for entry in manifest.get(key, [])
        }
        hashes = {file: digest_file(file) for file in sorted(files)}
        signature = hashlib.sha256(
            json.dumps([manifest, hashes], ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        state = (
            json.loads(state_path.read_text(encoding="utf-8"))
            if state_path.exists()
            else {
                "signature": signature,
                "uploads": {},
                "submit_attempted": False,
            }
        )
        if state["signature"] != signature:
            raise invalid("清单或视频文件已变，不能复用此上传状态。")
        if state["submit_attempted"]:
            return await verify(cred, bvid, state["expected"], changes, state_path)

    plan = make_plan(view, manifest)
    before = build_edit(view, {})
    summary = {
        "bvid": bvid,
        "title": archive["title"],
        "parts": [
            {
                "position": i,
                **{
                    key: value
                    for key, value in p.items()
                    if key not in ("desc", "filename")
                },
            }
            for i, p in enumerate(plan, 1)
        ],
    }
    if description is not None and archive.get("desc") != description:
        summary["description"] = {"from": archive.get("desc"), "to": description}
    if not apply:
        return {"status": "preview", **summary}

    await with_backoff(check_edit_limit)
    desired = []
    for position, part in enumerate(plan, 1):
        if part["action"] == "keep":
            desired.append(
                {key: part[key] for key in ("cid", "filename", "title", "desc")}
            )
            continue
        key = str(position)
        file = Path(part["file"])
        if key not in state["uploads"]:
            await upload_part(
                cred,
                archive["mid"],
                file,
                line,
                state,
                state_path,
                key,
                manifest["expected_cids"],
            )
        if digest_file(file) != hashes[part["file"]]:
            raise invalid(f"视频在上传期间发生变化：{file}")
        desired.append(
            {**state["uploads"][key], "title": part["title"], "desc": part["desc"]}
        )

    if len({p["cid"] for p in desired}) != len(desired):
        raise BiliError("api_error", "上传返回了重复的分 P 标识。")
    await with_backoff(check_edit_limit)
    latest = await with_backoff(_archive_view, cred, bvid)
    if build_edit(latest, {}) != before or edit_blocker(latest):
        raise invalid("上传期间稿件发生了变化，分 P 编辑未提交。")
    guard.check("upload_edit")
    payload = build_edit(latest, {**changes, "videos": desired})
    state["expected"] = [[int(p["cid"]), p["title"]] for p in desired]
    state["submit_attempted"] = True
    write_state(state_path, state)
    await (
        Api(
            url=EDIT_URL,
            method="POST",
            verify=True,
            credential=cred,
            no_csrf=True,
            json_body=True,
        )
        .update_params(csrf=cred.bili_jct, t=int(time.time()))
        .update_data(**payload, csrf=cred.bili_jct)
        .update_headers(referer="https://member.bilibili.com")
        .result
    )
    guard.record("upload_edit", summary, "ok")
    return await verify(cred, bvid, state["expected"], changes, state_path)


async def verify(cred, bvid, expected, changes, state_path):
    for attempt in range(6):
        current = await with_backoff(_archive_view, cred, bvid)
        actual = [[int(p["cid"]), p["title"]] for p in current.get("videos", [])]
        archive = current.get("archive") or {}
        if expected == actual and (
            "desc" not in changes or archive.get("desc") == changes["desc"]
        ):
            return {
                "status": "verified",
                "bvid": bvid,
                "review": archive.get("state_desc"),
                "parts": [{"cid": cid, "title": title} for cid, title in actual],
            }
        if attempt < 5:
            await asyncio.sleep(2 ** (attempt + 1))
    raise BiliError(
        "api_error",
        "创作中心暂未回读到预期的分 P 顺序或简介。",
        hint=f"核对稿件后可用本命令继续回读。此状态不会再次提交：{state_path}",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument(
        "--apply", action="store_true", help="实际上传并提交；省略时仅预览"
    )
    parser.add_argument("--state", type=Path, help="已上传文件和提交结果的状态文件")
    parser.add_argument(
        "--line", choices=[line.value for line in vu.Lines], help="上传线路"
    )
    args = parser.parse_args()
    path = args.manifest.resolve()
    state_path = args.state or path.with_suffix(".uploads.json")
    if path == state_path.resolve():
        parser.error("--state 不能与清单同名")
    line = vu.Lines(args.line) if args.line else None
    run(
        partial(edit_parts, path, args.apply, state_path, line),
        deadline=None if args.apply else 180,
    )


if __name__ == "__main__":
    main()
