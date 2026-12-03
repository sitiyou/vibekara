import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from kara_previwer.bundle import store_song_input
from kara_previwer.delivery import accepted_build, delivery_rate, rebuild, snapshot
from kara_previwer.store import Session


class DeliveryTest(unittest.TestCase):
    def test_fractional_delivery_rates_use_the_continuous_clock(self):
        self.assertIs(type(delivery_rate("60")), int)
        self.assertEqual(delivery_rate("29.97"), 29.97)
        self.assertEqual(delivery_rate("30000/1001"), 30000 / 1001)
        for invalid in ("nan", "1/0", "0", "241"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                delivery_rate(invalid)

    def test_pitch_lane_tracks_subframe_note_events_independently_of_video_rate(self):
        import runpy
        import struct

        try:
            from namioto.project import Note
        except ImportError:
            self.skipTest("requires Namioto")
        script = Path(__file__).resolve().parents[2] / "skills/vibekara-export/assets/midi_visualizer.py"
        build = runpy.run_path(str(script))["build_hook"]
        lyrics = "//!HOOK MAIN\n//!BIND KARADATA\nvec4 hook() { return karaSceneAt(bg, uv, time); }"
        notes = [Note(1.002, .001, 60), Note(1.003, .002, 64)]
        at30 = build(lyrics, notes, 30, 0)
        at120 = build(lyrics, notes, 120, 0)
        self.assertEqual(at30.split("//!HOOK MAIN")[0], at120.split("//!HOOK MAIN")[0])
        count = int(at30.split("#define MIDI_EVENT_COUNT ")[1].splitlines()[0])
        raw = bytes.fromhex(at30.splitlines()[4])
        events = list(struct.iter_unpack("<4f", raw[:16 * count]))
        for seconds, sounding in [(1.006, 0), (1.0025, 1), (1.001, 0), (1.004, 1)]:
            event = next(row for row in reversed(events) if row[0] <= seconds)
            self.assertEqual(event[3], sounding)

    def test_rebuild_uses_the_accepted_project_and_export_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session = Session.create(root / "state", "project review")
            assets = session.root / "assets"
            assets.mkdir()
            (assets / "song.nto").write_text('{"fixture":"saved project"}')
            (assets / "template.py").write_text("# recipe")
            configs = session.root / "configs"
            configs.mkdir()
            (configs / "build").write_text(json.dumps({
                "script": "assets/template.py", "python": "recipe-python", "project": "assets/song.nto",
                "offset_ms": -125, "harmony_tracks": "1",
            }))
            session.publish(0, {"config": "build", "compiler_stamp": "reviewed-build"})
            token = str(uuid.uuid4())
            session.submit({"action": "accept", "token": token, "version": 1, "values": {}})
            approved = root / "approved"
            proposal, item = accepted_build(session)
            snapshot(session, proposal, item, 30, approved)

            def compile_fixture(config, *, values, fps, output):
                self.assertEqual(Path(config["project"]), approved / "song.nto")
                self.assertEqual(Path(config["project"]).read_text(), '{"fixture":"saved project"}')
                self.assertEqual((config["offset_ms"], config["harmony_tracks"], fps), (-125, "1", 30))
                Path(output).write_text("rebuilt")
                return {"values": values}

            with patch("kara_previwer.delivery.compile_job", side_effect=compile_fixture):
                rebuild(approved, root / "out.hook")

    def test_continuous_delivery_compiles_the_whole_song_with_the_saved_values(self):
        from kara_previwer.compiler import run

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session = Session.create(root / "state", "continuous review")
            (session.root / "recipe.py").write_text("# fixture")
            (session.root / "song.nto").write_text("{}")
            (session.root / "configs").mkdir()
            (session.root / "configs" / "build").write_text(json.dumps({
                "script": "recipe.py", "template": "test", "python": "recipe-python", "project": "song.nto",
            }))
            import kara_templater
            from kara_previwer.compiler import compiler_stamp

            session.publish(0, {"config": "build", "compiler_stamp": compiler_stamp(kara_templater.__file__), "clip": {"start": 36, "duration": 8, "audio": "review.mp4", "continuous": True}})
            session.submit({"action": "accept", "token": str(uuid.uuid4()), "version": 1, "values": {"size": 42}})
            proposal, item = accepted_build(session)
            approved = root / "approved"
            snapshot(session, proposal, item, 30, approved)

            def compile_fixture(config, **job):
                return run({**config, **job})

            with (
                patch("kara_previwer.delivery.compile_job", side_effect=compile_fixture),
                patch("kara_previwer.compiler.load_recipe") as load_recipe,
                patch("kara_previwer.compiler.load_project_song"),
                patch("kara_previwer.compiler.build_scene") as build_scene,
            ):
                recipe = load_recipe.return_value
                recipe.formats = ("hook",)
                recipe.resolve.side_effect = dict
                scene = build_scene.return_value
                scene.export.side_effect = lambda output: Path(output).write_text("timed")
                rebuild(approved, root / "result.hook")
                self.assertEqual(build_scene.call_args.args[2], {"size": 42})
                self.assertEqual(scene.fps, 30)
                scene.export.assert_called_once()
                self.assertEqual((root / "result.hook").read_text(), "timed")

    def test_snapshot_rebuild_uses_reviewed_font_bytes_and_indices(self):
        import sys

        from kara_previwer.compiler import _store_font_bytes
        from kara_templater import Scene, TextDraw, Vec2, compile_hook

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session = Session.create(root / "state", "fonts")
            assets = session.root / "assets"
            assets.mkdir()
            (assets / "project.nto").touch()
            (assets / "template.py").touch()
            (session.root / "configs").mkdir()
            config = {"script": "assets/template.py", "project": "assets/project.nto", "python": sys.executable}
            (session.root / "configs" / "config").write_text(json.dumps(config))

            def scene(font):
                return Scene().add(TextDraw("Sample", 0, 1, Vec2(20, 20), font=font, bold=True))

            portable, faces = scene("sans-serif").export_portable()
            (assets / "scene.json").write_text(json.dumps(portable))
            bundle = {"scene": "assets/scene.json", "fonts": [
                {"url": _store_font_bytes(assets, f.data), "index": f.index} for f in faces
            ]}
            proposal = {"config": "config", "portable": bundle, "compiler_stamp": "reviewed-build"}
            item = {"token": "test", "version": 1, "values": {}}
            saved = root / "snapshot"
            with patch("kara_previwer.delivery.portable_bundle", return_value=bundle):
                snapshot(session, proposal, item, 30, saved)
            for asset in assets.glob("*.font"):
                asset.unlink()

            def compile_fixture(config, *, reviewed_fonts, fps, output, **kwargs):
                from kara_previwer.compiler import export_with_reviewed_fonts

                export_with_reviewed_fonts(scene("unavailable-at-rebuild"), reviewed_fonts, output, fps)

            with patch("kara_previwer.delivery.compile_job", side_effect=compile_fixture):
                rebuild(saved, root / "saved.hook")
                self.assertEqual((root / "saved.hook").read_bytes(), compile_hook({**portable, "sourceFps": 30}, fonts=faces))
                next((saved / "fonts").glob("*.font")).write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "font data changed"):
                    rebuild(saved, root / "saved.hook")

    def test_previous_recipe_imports_can_read_a_saved_project(self):
        try:
            from kara_previwer.compiler import load_project_song, load_recipe
            from kara_previwer.timing import TemplateSong
            from namioto import project
        except ImportError:
            self.skipTest("requires the Namioto and kara-templater rendering environment")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved = root / "song.nto"
            project.save(project.Project(
                audio="missing.wav",
                lyrics=project.Lyrics(text="京[きょう]\n---\n@1{あ}"),
                notes=(project.Note(1.0001, 0.6, 60, 0), project.Note(2, 0.5, 62, 0), project.Note(3, 1, 64, 1)),
            ), saved)
            script = root / "template.py"
            script.write_text(
                "from namioto.karaoke.song import TemplateSong\n"
                "from namioto.karaoke.templates import Registry\n"
                "def build(song: TemplateSong, values): return song\n"
                "def register(registry: Registry):\n"
                "    registry.add(id='saved', title='Saved', build=build, semantic=True)\n",
                encoding="utf-8",
            )
            recipe = load_recipe(str(script), "saved")
            song = recipe.build(load_project_song(str(saved), -100, "1"), {})
            self.assertIsInstance(song, TemplateSong)
            self.assertEqual(song.tracks, {"line-1": 0, "line-2": 1})
            self.assertEqual([(line.chapter, line.style) for line in song.sources], [("0", "default"), ("1", "top")])
            first, second = song.sources[0].units[0].segments
            self.assertAlmostEqual(first.start, 0.9001)
            self.assertAlmostEqual(second.start, 1.9)
            self.assertIsNotNone(first.reading)

    def test_saved_ruby_notes_can_touch_within_namioto_tolerance(self):
        try:
            from kara_previwer.timing import load_project_song
            from namioto import project
        except ImportError:
            self.skipTest("requires the Namioto and kara-templater rendering environment")
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "song.nto"
            for second_start in (32.9462, 32.9461):
                with self.subTest(second_start=second_start):
                    project.save(project.Project(
                        lyrics=project.Lyrics(text="京[きょう]"),
                        notes=(
                            project.Note(32.6236, 0.3226, 60, 0),
                            project.Note(second_start, 0.1613, 62, 0),
                        ),
                    ), saved)
                    song = load_project_song(saved, offset_ms=0)
                    first, second = song.sources[0].units[0].segments
                    self.assertEqual(first.end, second.start)
                    self.assertAlmostEqual(second.start, second_start)
                    self.assertAlmostEqual(second.end, second_start + 0.1613)

    def test_snapshot_keeps_timing_and_can_retry_a_failed_hook_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session = Session.create(root / "state", "review")
            assets = session.root / "assets"
            assets.mkdir()
            source = root / "timing"
            source.mkdir()
            (source / "lyrics.krc").write_text("あ", encoding="utf-8")
            (source / "vocal.mid").write_bytes(b"MIDI fixture")
            timing = source / "song.json"
            first_settings = '{"wavetone":true,"offset_ms":-100,"track_style":{},"colors":{}}'
            timing.write_text(first_settings)
            stored = store_song_input(source, assets)
            self.assertEqual(store_song_input(source, assets), stored)
            timing.write_text(first_settings.replace("-100", "0"))
            self.assertNotEqual(store_song_input(source, assets), stored)
            (assets / "template.py").write_text("# recipe")
            configs = session.root / "configs"
            configs.mkdir()
            (configs / "build").write_text(json.dumps({
                "script": "assets/template.py", "python": "recipe-python", "song_input": stored,
            }))
            session.publish(0, {"config": "build", "compiler_stamp": "reviewed-build"})
            token = str(uuid.uuid4())
            session.submit({"action": "accept", "token": token, "version": 1, "values": {}})
            proposal, item = accepted_build(session)
            approved = root / "approved"
            hook = root / "lyrics.hook"

            receipt = snapshot(session, proposal, item, 30, approved)
            self.assertEqual(receipt["token"], token)
            self.assertEqual(snapshot(session, proposal, item, 30, approved), receipt)
            self.assertFalse(hook.exists())
            self.assertEqual((approved / "song/song.json").read_text(), first_settings)
            with self.assertRaisesRegex(ValueError, "different build"):
                snapshot(session, proposal, item, 60, approved)

            hook.write_text("existing")
            with (
                patch("kara_previwer.delivery.compile_job", side_effect=ValueError("compile failed")),
                self.assertRaisesRegex(ValueError, "compile failed"),
            ):
                rebuild(approved, hook)
            self.assertEqual(hook.read_text(), "existing")

            def compile_fixture(config, *, values, fps, output):
                self.assertEqual(config["python"], "new-environment")
                self.assertEqual(Path(config["song_input"]), approved / "song")
                self.assertEqual((values, fps), ({}, 30))
                Path(output).write_text("rebuilt")
                return {"values": values}

            with patch("kara_previwer.delivery.compile_job", side_effect=compile_fixture):
                rebuild(approved, hook, "new-environment")
            self.assertEqual(hook.read_text(), "rebuilt")
