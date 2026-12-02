import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from scripts import bili_move_episode as move


def detail(order):
    return {
        "section": {"id": 20, "seasonId": 10, "type": 0, "title": "正片", "epCount": len(order)},
        "episodes": [
            {"id": episode_id, "bvid": f"BV{episode_id}", "order": rank}
            for rank, episode_id in enumerate(order, 1)
        ],
    }


class MoveEpisodeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = self.enter_mock(move, "_api")
        self.enter_mock(move.config, "require_credential").return_value = "test"
        self.enter_mock(move.guard, "check")
        self.enter_mock(move.guard, "record")
        self.writer = Mock()

    def enter_mock(self, obj, name):
        target = patch.object(obj, name)
        self.addCleanup(target.stop)
        return target.start()

    def responses(self, *reads):
        read = AsyncMock(side_effect=reads)
        write = AsyncMock(return_value={})
        self.writer.side_effect = lambda **kw: SimpleNamespace(result=write())

        def request(path, method, cred, *, json_body=False):
            if method == "GET":
                self.assertEqual(path, "season/section")
                return SimpleNamespace(update_params=lambda id: SimpleNamespace(result=read()))
            self.assertEqual((method, path, json_body), ("POST", "season/section/edit", True))
            return SimpleNamespace(update_data=self.writer)

        self.api.side_effect = request

    async def test_final_positions_in_both_directions(self):
        before = detail([1, 2, 3, 4])
        for target, position, order in (
            (3, 1, [3, 1, 2, 4]), (4, 2, [1, 4, 2, 3]),
            (1, 3, [2, 3, 1, 4]), (2, 4, [1, 3, 4, 2]),
        ):
            with self.subTest(target=target, position=position):
                self.writer.reset_mock()
                self.responses(before, before, detail(order))
                result = await move.move_episode(10, 20, f"BV{target}", position, False)
                self.writer.assert_called_once_with(
                    section={"id": 20, "type": 0, "seasonId": 10, "title": "正片"},
                    sorts=[{"id": value, "sort": i} for i, value in enumerate(order, 1)],
                )
                self.assertEqual(result["status"], "moved")

    async def test_preview_noop_and_invalid_position(self):
        self.responses(*[detail([1, 2, 3])] * 3)
        preview = await move.move_episode(10, 20, "BV2", 1, True)
        self.assertEqual((preview["from_position"], preview["to_position"]), (2, 1))
        noop = await move.move_episode(10, 20, "BV2", 2, False)
        self.assertEqual(noop["status"], "already_in_position")
        with self.assertRaises(move.BiliError):
            await move.move_episode(10, 20, "BV2", 4, False)
        self.writer.assert_not_called()

    async def test_incomplete_or_changed_section(self):
        before = detail([1, 2, 3])
        incomplete = detail([2, 3])
        incomplete["section"]["epCount"] = 3
        self.responses(incomplete, before, detail([1, 3, 2]))
        for _ in range(2):
            with self.assertRaises(move.BiliError):
                await move.move_episode(10, 20, "BV2", 1, False)
        self.writer.assert_not_called()

    async def test_readback_checks_other_items_too(self):
        before = detail([1, 2, 3])
        self.responses(before, before, detail([2, 3, 1]))
        with self.assertRaises(move.BiliError):
            await move.move_episode(10, 20, "BV2", 1, False)
        self.writer.assert_called_once()
