# /// script
# requires-python = ">=3.10"
# dependencies = ["bili-agent==1.4.0"]
# ///
"""Move an existing Bilibili video to a final position within its collection section."""

from functools import partial

import typer
from bili_cli import config, guard
from bili_cli.commands.season import _api
from bili_cli.errors import BiliError
from bili_cli.runtime import run


async def read_section(cred, season_id, section_id):
    data = await _api("season/section", "GET", cred).update_params(id=section_id).result
    section = data["section"]
    if (section["seasonId"], section["id"]) != (season_id, section_id):
        raise BiliError("invalid_argument", "返回的小节与指定的合集、小节 ID 不符。")
    episodes = sorted(data["episodes"], key=lambda entry: entry["order"])
    if section["epCount"] != len(episodes):
        raise BiliError("api_error", "小节稿件列表不完整。")
    ids = [entry["id"] for entry in episodes]
    orders = {entry["order"] for entry in episodes}
    if len(set(ids)) != len(ids) or len(orders) != len(ids):
        raise BiliError("api_error", "小节返回了重复的条目 ID 或排序值。")
    header = {key: section[key] for key in ("id", "type", "seasonId", "title")}
    return header, [(entry["id"], entry["bvid"]) for entry in episodes]


async def move_episode(season_id, section_id, bvid, position, dry_run):
    cred = config.require_credential()
    header, before = await read_section(cred, season_id, section_id)
    matches = [index for index, (_, video) in enumerate(before) if video == bvid]
    if len(matches) != 1:
        raise BiliError("invalid_argument", f"目标 BV 号在该小节中匹配到 {len(matches)} 条稿件，应为 1 条。")
    if not 1 <= position <= len(before):
        raise BiliError("invalid_argument", f"目标位置应在 1 到 {len(before)} 之间。")

    index = matches[0]
    result = {
        "season_id": season_id, "section_id": section_id, "bvid": bvid,
        "from_position": index + 1, "to_position": position, "count": len(before),
    }
    if dry_run or index + 1 == position:
        return {**result, "status": "preview" if dry_run else "already_in_position"}

    desired = before.copy()
    entry = desired.pop(index)
    desired.insert(position - 1, entry)
    sorts = [{"id": episode_id, "sort": rank} for rank, (episode_id, _) in enumerate(desired, 1)]

    guard.check("season")
    if await read_section(cred, season_id, section_id) != (header, before):
        raise BiliError("api_error", "小节内容在准备排序期间发生变化，请重新核对。")
    await _api("season/section/edit", "POST", cred, json_body=True).update_data(section=header, sorts=sorts).result
    guard.record("season", result, "ok")
    if await read_section(cred, season_id, section_id) != (header, desired):
        raise BiliError("api_error", "排序请求已提交，但回读的小节与预期不一致，请核对当前顺序。")
    return {**result, "status": "moved"}


def main(
    season_id: int = typer.Argument(..., min=1, help="合集 ID。"),
    section_id: int = typer.Argument(..., min=1, help="小节 ID。"),
    bvid: str = typer.Argument(..., help="已经加入该小节的视频 BV 号。"),
    position: int = typer.Argument(..., min=1, help="移动后的最终位置，从 1 开始。"),
    dry_run: bool = typer.Option(False, "--dry-run", help="显示当前位置和目标位置。"),
):
    """将一个稿件移到小节内的指定位置，保留其余稿件的相对顺序。"""
    run(partial(move_episode, season_id, section_id, bvid, position, dry_run))


if __name__ == "__main__":
    typer.run(main)
