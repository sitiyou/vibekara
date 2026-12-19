import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call, patch

import httpx

from scripts import bili_edit_parts as edit


def upload_cooldown(code="captcha_required", **detail):
    return edit.BiliError(
        code,
        "B 站拒绝了上传：您上传视频过快，请您稍作休息后再继续",
        detail={"bili_code": 601, "http_status": 406, **detail},
    )


def archive(parts, description="original"):
    return {
        "archive": {
            "aid": 1,
            "mid": 123,
            "title": "Song",
            "state": 0,
            "desc": description,
            "creation_statement": {"id": 1},
            "cover": "cover.jpg",
        },
        "videos": [
            {"cid": cid, "filename": f"file-{cid}", "title": title, "desc": ""}
            for cid, title in parts
        ],
    }


class UploadCooldownTests(unittest.IsolatedAsyncioTestCase):
    async def test_waits_only_for_time_remaining_since_saved_receipt(self):
        receipt = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.json"
        receipt.touch()
        os.utime(receipt, (1_000, 1_000))
        sleep = self.enterContext(
            patch.object(edit.asyncio, "sleep", new_callable=AsyncMock)
        )
        now = self.enterContext(patch.object(edit.time, "time", return_value=1_010))
        await edit.wait_upload_cooldown(receipt)
        sleep.assert_awaited_once_with(50)
        now.return_value = 1_060
        await edit.wait_upload_cooldown(receipt)
        self.assertEqual(sleep.await_count, 1)

    async def test_backoff_is_bounded_and_resets_on_success(self):
        sleep = self.enterContext(
            patch.object(edit.asyncio, "sleep", new_callable=AsyncMock)
        )
        op = AsyncMock(side_effect=TimeoutError("timeout"))
        with self.assertRaises(TimeoutError):
            await edit.with_backoff(op)
        self.assertEqual(op.await_count, 4)
        self.assertEqual(sleep.await_args_list, [call(60), call(120), call(240)])
        op.side_effect = [TimeoutError(), "ok"]
        self.assertEqual(await edit.with_backoff(op), "ok")
        sleep.assert_awaited_with(60)

    async def test_server_minimum_wins_and_risk_is_terminal(self):
        sleep = self.enterContext(
            patch.object(edit.asyncio, "sleep", new_callable=AsyncMock)
        )
        limit = edit.BiliError("rate_limited", "slow down", detail={"retry_after": 180})
        op = AsyncMock(side_effect=[limit, "ok"])
        self.assertEqual(await edit.with_backoff(op), "ok")
        sleep.assert_awaited_once_with(180)
        for code in ("risk_control", "captcha_required", "auth_expired", "api_error"):
            op = AsyncMock(side_effect=edit.BiliError(code, "stop"))
            with self.assertRaises(edit.BiliError):
                await edit.with_backoff(op)
            op.assert_awaited_once()
        self.assertEqual(sleep.await_count, 1)

    async def test_http_status_and_retry_after(self):
        sleep = self.enterContext(
            patch.object(edit.asyncio, "sleep", new_callable=AsyncMock)
        )
        request = httpx.Request("GET", "https://example.invalid/")
        for status in (429, 503, 412, 403):
            response = httpx.Response(
                status, request=request, headers={"Retry-After": "95"}
            )
            op = AsyncMock(
                side_effect=[
                    httpx.HTTPStatusError(
                        "failure", request=request, response=response
                    ),
                    "ok",
                ]
            )
            if status in (429, 503):
                self.assertEqual(await edit.with_backoff(op), "ok")
            else:
                with self.assertRaises(httpx.HTTPStatusError):
                    await edit.with_backoff(op)
                op.assert_awaited_once()
        self.assertEqual(sleep.await_args_list, [call(95), call(95)])


class EditPartsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.manifest = root / "parts.json"
        self.state = root / "uploads.json"
        self.manifest.write_text(
            json.dumps(
                {
                    "bvid": "BV123456789A",
                    "expected_cids": [11, 12, 13],
                    "replace": [
                        {"cid": 11, "file": "on.mp4"},
                        {"cid": 12, "file": "off.mp4"},
                    ],
                    "insert_after": [
                        {"after_cid": 12, "title": "pitch", "file": "pitch.mp4"}
                    ],
                    "description_file": "desc.txt",
                }
            )
        )
        for file in ("on.mp4", "off.mp4", "pitch.mp4"):
            (root / file).write_bytes(file.encode())
        (root / "desc.txt").write_text("updated\n")
        self.before = archive([(11, "on"), (12, "off"), (13, "remix")])
        self.after = archive(
            [(21, "on"), (22, "off"), (23, "pitch"), (13, "remix")], "updated"
        )
        self.enterContext(
            patch.object(
                edit.config,
                "require_credential",
                return_value=SimpleNamespace(bili_jct="test"),
            )
        )
        self.enterContext(patch.object(edit.config, "state_home", return_value=root))
        self.enterContext(patch.object(edit.guard, "check"))
        self.enterContext(patch.object(edit.guard, "record"))
        self.read = self.enterContext(
            patch.object(edit, "_archive_view", new_callable=AsyncMock)
        )
        self.preflight = self.enterContext(
            patch.object(edit, "_preflight", new_callable=AsyncMock)
        )
        self.cooldown = self.enterContext(
            patch.object(edit, "wait_upload_cooldown", new_callable=AsyncMock)
        )
        self.upload = self.enterContext(
            patch.object(edit, "_upload_file", new_callable=AsyncMock)
        )
        self.upload.side_effect = [
            {"cid": cid, "filename": f"file-{cid}"} for cid in (21, 22, 23)
        ]
        self.write = Mock()
        self.post = self.enterContext(patch.object(edit, "Api"))
        parameters = self.post.return_value.update_params.return_value
        parameters.update_data.side_effect = lambda **data: self.request(data)

    def request(self, data):
        self.write(**data)
        return SimpleNamespace(
            update_headers=lambda **_: SimpleNamespace(result=AsyncMock()())
        )

    async def test_preview_shows_final_order_without_writes(self):
        self.read.return_value = self.before
        result = await edit.edit_parts(self.manifest, False, self.state, None)
        self.assertEqual(
            [(p["action"], p["title"]) for p in result["parts"]],
            [
                ("replace", "on"),
                ("replace", "off"),
                ("insert", "pitch"),
                ("keep", "remix"),
            ],
        )
        self.assertEqual(result["description"], {"from": "original", "to": "updated"})
        self.upload.assert_not_awaited()
        self.cooldown.assert_not_awaited()
        self.post.assert_not_called()
        self.assertFalse(self.state.exists())

    async def test_submits_once_and_rechecks_a_retried_invocation(self):
        self.read.side_effect = [
            self.before,
            self.before,
            self.after,
            self.after,
            self.after,
        ]
        result = await edit.edit_parts(self.manifest, True, self.state, None)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(self.upload.await_count, 3)
        self.assertEqual(self.cooldown.await_count, 2)
        self.cooldown.assert_awaited_with(self.state)
        self.write.assert_called_once()
        payload = self.write.call_args.kwargs
        self.assertEqual(payload["videos"], self.after["videos"])
        self.assertEqual(payload["creation_statement"], {"id": 1})
        self.assertEqual(payload["cover"], "cover.jpg")
        self.assertEqual(payload["desc"], "updated")
        repeated = await edit.edit_parts(self.manifest, True, self.state, None)
        self.assertEqual(result, repeated)
        self.write.assert_called_once()
        self.assertEqual(self.upload.await_count, 3)
        self.assertEqual(self.cooldown.await_count, 2)

    async def test_concurrent_edit_blocks_submit_and_preserves_completed_uploads(self):
        changed = copy.deepcopy(self.before)
        changed["archive"]["title"] = "Other title"
        self.read.side_effect = [self.before, changed, changed, changed, self.after]
        with self.assertRaises(edit.BiliError):
            await edit.edit_parts(self.manifest, True, self.state, None)
        self.post.assert_not_called()
        self.assertEqual(self.upload.await_count, 3)
        await edit.edit_parts(self.manifest, True, self.state, None)
        self.assertEqual(self.write.call_args.kwargs["title"], "Other title")
        self.assertEqual(self.upload.await_count, 3)

    async def test_second_invocation_for_same_archive_cannot_start(self):
        lock = self.manifest.parent / "edit-parts-BV123456789A.lock"
        with (
            edit.FileLock(lock),
            self.assertRaisesRegex(edit.BiliError, "已有分 P 改稿在执行"),
        ):
            await edit.edit_parts(self.manifest, True, self.state, None)
        self.read.assert_not_awaited()
        self.upload.assert_not_awaited()

    async def test_next_manifest_waits_for_account_receipt(self):
        self.read.side_effect = [self.before, self.before, self.after] * 2
        await edit.edit_parts(self.manifest, True, self.state, None)
        self.cooldown.reset_mock()
        self.upload.side_effect = [
            {"cid": cid, "filename": f"file-{cid}"} for cid in (21, 22, 23)
        ]
        await edit.edit_parts(
            self.manifest, True, self.state.with_name("next.json"), None
        )
        self.assertEqual(self.cooldown.await_count, 3)
        self.assertEqual(
            self.cooldown.await_args_list[0],
            call(self.state.parent / "vibekara-upload-123"),
        )

    async def test_transient_upload_does_not_repeat_completed_files(self):
        self.read.side_effect = [
            self.before,
            self.before,
            self.before,
            self.before,
            self.after,
        ]
        self.upload.side_effect = [
            {"cid": 21, "filename": "a"},
            TimeoutError(),
            {"cid": 22, "filename": "b"},
            {"cid": 23, "filename": "c"},
        ]
        sleep = self.enterContext(
            patch.object(edit.asyncio, "sleep", new_callable=AsyncMock)
        )
        await edit.edit_parts(self.manifest, True, self.state, None)
        self.assertEqual(
            [c.args[1].name for c in self.upload.await_args_list],
            ["on.mp4", "off.mp4", "off.mp4", "pitch.mp4"],
        )
        self.assertEqual(sleep.await_args_list, [call(60), call(2), call(4)])
        self.write.assert_called_once()

    async def test_upload_cooldown_retries_only_current_preflight_silently(self):
        self.read.side_effect = [self.before, self.before, self.after]
        self.preflight.side_effect = [
            None,
            None,
            upload_cooldown(),
            upload_cooldown("risk_control"),
            upload_cooldown(retry_after=300),
            None,
        ]
        with (
            patch.object(edit.asyncio, "sleep", new_callable=AsyncMock) as sleep,
            patch.object(edit.sys, "stderr") as stderr,
        ):
            result = await edit.edit_parts(self.manifest, True, self.state, None)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(sleep.await_args_list, [call(60), call(120), call(300)])
        stderr.write.assert_not_called()
        self.assertEqual(
            [c.args[1].name for c in self.preflight.await_args_list],
            ["on.mp4", "off.mp4"] + ["pitch.mp4"] * 4,
        )
        self.assertEqual(
            [c.args[1].name for c in self.upload.await_args_list],
            ["on.mp4", "off.mp4", "pitch.mp4"],
        )
        self.write.assert_called_once()

    async def test_exhausted_cooldown_preserves_receipts_and_reports_rate_limit(self):
        self.read.return_value = self.before
        self.preflight.side_effect = [None] + [upload_cooldown() for _ in range(4)]
        with (
            patch.object(edit.asyncio, "sleep", new_callable=AsyncMock) as sleep,
            self.assertRaises(edit.BiliError) as raised,
        ):
            await edit.edit_parts(self.manifest, True, self.state, None)
        self.assertEqual(raised.exception.code, "rate_limited")
        self.assertEqual(sleep.await_args_list, [call(60), call(120), call(240)])
        state = json.loads(self.state.read_text())
        self.assertEqual(list(state["uploads"]), ["1"])
        self.assertFalse(state["submit_attempted"])
        self.write.assert_not_called()

    async def test_verification_and_unrelated_refusals_still_stop_immediately(self):
        self.read.return_value = self.before
        with patch.object(edit.asyncio, "sleep", new_callable=AsyncMock) as sleep:
            for error in (
                edit.BiliError(
                    "captcha_required",
                    "B 站拒绝了上传：您上传视频过快，请先完成验证",
                    detail={"bili_code": 601, "http_status": 406},
                ),
                upload_cooldown(http_status=412),
                upload_cooldown(bili_code=602),
            ):
                self.preflight.side_effect = error
                with self.assertRaises(edit.BiliError) as raised:
                    await edit.edit_parts(self.manifest, True, self.state, None)
                self.assertIs(raised.exception, error)
        sleep.assert_not_awaited()
        self.upload.assert_not_awaited()
        self.write.assert_not_called()

    async def test_missing_edit_response_only_rechecks_on_resume(self):
        self.read.side_effect = [self.before, self.before, self.after, self.after]
        self.write.side_effect = TimeoutError("no receipt")
        with self.assertRaises(TimeoutError):
            await edit.edit_parts(self.manifest, True, self.state, None)
        self.assertTrue(json.loads(self.state.read_text())["submit_attempted"])
        result = await edit.edit_parts(self.manifest, True, self.state, None)
        self.assertEqual(result["status"], "verified")
        self.write.assert_called_once()
        self.assertEqual(self.upload.await_count, 3)
