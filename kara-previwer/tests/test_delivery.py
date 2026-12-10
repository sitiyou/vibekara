import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from kara_previwer.bundle import resolve_config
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
                "offset_ms": -125,
            }))
            session.publish(0, {"config": "build", "compiler_stamp": "reviewed-build", "faces": {"legacy": 1}})
            token = str(uuid.uuid4())
            session.submit({"action": "accept", "token": token, "version": 1, "values": {}})
            approved = root / "approved"
            proposal, item = accepted_build(session)
            snapshot(session, proposal, item, 30, approved)

            def compile_fixture(config, *, values, fps, output):
                self.assertEqual(Path(config["project"]), approved / "song.nto")
                self.assertEqual(Path(config["project"]).read_text(), '{"fixture":"saved project"}')
                self.assertEqual((config["offset_ms"], fps), (-125, 30))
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
                patch("kara_previwer.compiler.load_review_document"),
            ):
                recipe = load_recipe.return_value
                recipe.resolve.side_effect = dict
                scene = recipe.build.return_value
                scene.export.side_effect = lambda output: Path(output).write_text("timed")
                rebuild(approved, root / "result.hook")
                self.assertEqual(recipe.build.call_args.args[1], {"size": 42})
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

            title = TextDraw("Title", 0, 1, Vec2(20, 20), font="sans-serif", bold=True)
            subtitle = TextDraw("Caption", 1, 2, Vec2(20, 20), font="monospace")

            portable, faces = Scene().add(title, subtitle).export_portable()
            session.cache.mkdir(parents=True)
            (session.cache / "scene.json").write_text(json.dumps(portable))
            bundle = {"scene": "cache/scene.json", "fonts": [
                {"url": _store_font_bytes(session.cache, f.data), "index": f.index} for f in faces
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

                export_with_reviewed_fonts(Scene().add(subtitle, title), reviewed_fonts, output, fps)

            with patch("kara_previwer.delivery.compile_job", side_effect=compile_fixture):
                rebuild(saved, root / "saved.hook")
                expected = {**portable, "draws": portable["draws"][::-1], "sourceFps": 30}
                self.assertEqual((root / "saved.hook").read_bytes(), compile_hook(expected, fonts=faces))
                next((saved / "fonts").glob("*.font")).write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "font data changed"):
                    rebuild(saved, root / "saved.hook")

    def test_a_recipe_reads_chapters_midi_channels_and_color_channels_from_one_document(self):
        try:
            from kara_previwer.compiler import load_recipe, load_review_document
            from kara_previwer.timing import load_nto
            from kara_templater import Document
            from namioto import project
        except ImportError:
            self.skipTest("requires the Namioto and kara-templater rendering environment")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved = root / "song.nto"
            project.save(project.Project(
                audio="missing.wav",
                lyrics=project.Lyrics(text="@c3{京[きょう]}\n---\n@1{あ}\n@0{い}@1{う}"),
                notes=(
                    project.Note(1.0001, 0.6, 60, 0), project.Note(2, 0.5, 62, 0),
                    project.Note(3, 1, 64, 1), project.Note(4.5, 0.3, 65, 0),
                    project.Note(4.6, 0.4, 67, 1),
                ),
            ), saved)
            script = root / "template.py"
            script.write_text(
                "from kara_templater import Document, Scene, SourceFilter, Track\n"
                "from kara_previwer.templates import Registry\n"
                "def build(song: Document, values):\n"
                "    return Scene().add(Track(song, select=SourceFilter(midi_channels=(1,))))\n"
                "def register(registry: Registry):\n"
                "    registry.add(id='saved', title='Saved', build=build)\n",
                encoding="utf-8",
            )
            recipe = load_recipe(str(script), "saved")
            song = load_nto(saved, offset_ms=-100)
            reviewed = load_review_document(str(saved), -100)
            self.assertIsInstance(song, Document)
            self.assertEqual(reviewed.to_portable(), song.to_portable())
            self.assertEqual([(line.chapter, line.midi_channel) for line in song.lyric_sources],
                             [("0", 0), ("1", 1), ("1", None)])
            self.assertEqual([line.actor for line in song.lyric_sources], ["", "", ""])
            first, second = song.lyric_sources[0].units[0].segments
            self.assertAlmostEqual(first.start, 0.9001)
            self.assertAlmostEqual(second.start, 1.9)
            self.assertIsNotNone(first.reading)
            self.assertEqual([(segment.midi_channel, segment.color_channel) for segment in (first, second)], [(0, 3), (0, 3)])
            mixed = [segment for unit in song.lyric_sources[2].units for segment in unit.segments]
            self.assertEqual([segment.midi_channel for segment in mixed], [0, 1])
            self.assertLess(mixed[1].start, mixed[0].end)
            [track] = recipe.build(reviewed, {}).layout().tracks
            self.assertEqual([line.id for line in track.lines], ["line-2"])

    def test_inconsistent_sound_mapping_identifies_the_lyric_line(self):
        from kara_previwer.timing import document_from_timing
        from namioto.karaoke.sounds import natural_sounds
        from namioto.karaoke.timed_lyrics import TimedLyrics

        timing = TimedLyrics(tuple(natural_sounds("あい")), (((1, 2),),), bpm=120)
        with self.assertRaisesRegex(ValueError, "line-1: expected 2 sound timings, found 1"):
            document_from_timing(timing)

    def test_zero_length_sweeps_leave_other_notes_on_their_side_of_a_rest(self):
        from kara_previwer.timing import document_from_timing
        from namioto.karaoke.sounds import natural_sounds
        from namioto.karaoke.timed_lyrics import TimedLyrics

        timing = TimedLyrics(
            tuple(natural_sounds("あいうえ")), (((1, 1), (2, 2.25), (3, 3.005), (3.005, 3.005)),),
            bpm=120,
        )
        [line] = document_from_timing(timing, offset_ms=0).lyric_sources
        first, following, short, last = (unit.segments[0] for unit in line.units)
        self.assertAlmostEqual(first.end, 1.01)
        self.assertEqual((following.start, following.end), (2, 2.25))
        self.assertAlmostEqual(short.start, 3)
        self.assertAlmostEqual(last.end, 3.015)
        self.assertAlmostEqual(line.end, last.end)

    def test_saved_ruby_notes_can_touch_within_namioto_tolerance(self):
        try:
            from kara_previwer.timing import load_nto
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
                    song = load_nto(saved, offset_ms=0)
                    first, second = song.lyric_sources[0].units[0].segments
                    self.assertEqual(first.end, second.start)
                    self.assertAlmostEqual(second.start, second_start)
                    self.assertAlmostEqual(second.end, second_start + 0.1613)

    def test_untimed_trailing_reading_stays_at_the_end_of_its_phrase(self):
        from kara_previwer.timing import load_nto
        from namioto import project

        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "song.nto"
            project.save(project.Project(
                lyrics=project.Lyrics(text="帽子[ぼう,し.0]"),
                notes=(project.Note(1, .5, 60), project.Note(1.5, .5, 62)),
            ), saved)
            song = load_nto(saved, offset_ms=-50)
        line, = song.lyric_sources
        first, last = line.units
        reading, = last.segments
        self.assertEqual(reading.reading, "し")
        self.assertAlmostEqual(first.segments[-1].end, reading.start)
        self.assertAlmostEqual(reading.start, 1.87)
        self.assertAlmostEqual(reading.end, 1.95)

    def test_silent_trailing_ruby_does_not_borrow_time_from_a_sung_note(self):
        from namioto import project

        from kara_previwer.timing import load_nto

        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "song.nto"
            project.save(project.Project(
                lyrics=project.Lyrics(text="あ泣[な.0き.0]）"),
                notes=(project.Note(1, .5, 60),),
            ), saved)
            song = load_nto(saved, offset_ms=0)
        line, = song.lyric_sources
        sung, aside, closing = line.units
        note, = sung.segments
        self.assertEqual((note.start, note.end), (1, 1.5))
        self.assertEqual([segment.reading for segment in aside.segments], ["な", "き"])
        for segment in (*aside.segments, *closing.segments):
            self.assertEqual((segment.start, segment.end), (1.5, 1.5))

    def test_snapshot_keeps_timing_and_can_retry_a_failed_hook_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session = Session.create(root / "state", "review")
            assets = session.root / "assets"
            assets.mkdir()
            project_marker = b"immutable project input"
            (assets / "song.nto").write_bytes(project_marker)
            (assets / "template.py").write_text("# recipe")
            configs = session.root / "configs"
            configs.mkdir()
            (configs / "build").write_text(json.dumps({
                "script": "assets/template.py", "python": "recipe-python", "project": "assets/song.nto",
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
            self.assertNotIn("faces", json.loads((approved / "accepted.json").read_text()))
            self.assertFalse(hook.exists())
            self.assertEqual((approved / "song.nto").read_bytes(), project_marker)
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
                self.assertEqual(Path(config["project"]), approved / "song.nto")
                self.assertEqual((values, fps), ({}, 30))
                Path(output).write_text("rebuilt")
                return {"values": values}

            with patch("kara_previwer.delivery.compile_job", side_effect=compile_fixture):
                rebuild(approved, hook, "new-environment")
            self.assertEqual(hook.read_text(), "rebuilt")

    def test_review_rejects_non_project_timing_inputs(self):
        base = {"script": "template.py", "python": "producer-python"}
        with self.assertRaisesRegex(ValueError, "unknown compiler fields: krc, midi"):
            resolve_config(Path("."), {**base, "krc": "lyrics.krc", "midi": "notes.mid"})
        with self.assertRaisesRegex(ValueError, r"compiler\.project requires a saved Namioto \.nto"):
            resolve_config(Path("."), {**base, "project": "notes.mid"})
