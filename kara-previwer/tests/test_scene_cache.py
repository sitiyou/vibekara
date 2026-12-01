import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from kara_previwer import compiler


class SceneCacheTest(unittest.TestCase):
    def test_compiler_reuses_prepared_scene_across_windows_and_invalidates_inputs(self):
        recipe = Mock(id="external", semantic=True, formats=("hook",))
        recipe.resolve.side_effect = lambda values: values
        with tempfile.TemporaryDirectory() as tmp:
            out_path = str(Path(tmp) / "out.hook")
            prepared = recipe.build.return_value.prepare.return_value
            prepared.export_hook.return_value = b"//!HOOK MAIN\n"
            job = {
                "script": "template",
                "template": "external",
                "krc": "lyrics",
                "midi": "notes",
                "values": {"size": 100},
                "fps": 30,
                "output": out_path,
                "start": 8,
                "duration": 8,
                "shared_scene": True,
            }
            with (
                patch.object(compiler, "load_recipe", return_value=recipe),
                patch.object(compiler, "load_song", return_value="whole song"),
                patch.object(compiler, "_scene_key", None),
                patch.object(compiler, "_scene", None),
                patch.object(compiler, "_prepared", None),
            ):
                self.assertEqual(compiler.run(dict(job, cached_only=True)), {"miss": True})
                self.assertEqual(compiler.run(dict(job, prepare_scene=True)), {})
                prepared.export_hook.assert_not_called()
                compiler.run(job)
                compiler.run(dict(job, start=24, cached_only=True))
                recipe.build.assert_called_once_with("whole song", {"size": 100})
                recipe.build.return_value.prepare.assert_called_once_with()
                self.assertEqual(prepared.export_hook.call_count, 2)
                self.assertEqual(Path(out_path).read_bytes(), b"//!HOOK MAIN\n")
                for changed in [
                    {"script": "v2"},
                    {"krc": "v2"},
                    {"midi": "v2"},
                    {"offset_ms": 0},
                    {"colors": {"0": "red"}},
                    {"values": {"size": 110}},
                ]:
                    self.assertEqual(
                        compiler.run(dict(job, **changed, cached_only=True)), {"miss": True}
                    )

    def test_portable_output_writes_scene_json_and_deduplicates_fonts(self):
        from kara_templater import FontSource

        recipe = Mock(id="external", semantic=True, formats=("hook",))
        recipe.resolve.side_effect = lambda values: values
        recipe.build.return_value.export_portable.return_value = (
            {"width": 1280, "height": 720, "draws": []},
            [FontSource(b"fake-ttf-bytes", 0), FontSource(b"fake-ttf-bytes", 1)],
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scene_out = root / "scene.json"
            font_dir = root / "assets"
            job = {
                "script": "template",
                "template": "external",
                "project": "song.nto",
                "values": {},
                "portable_output": str(scene_out),
                "font_dir": str(font_dir),
            }
            with (
                patch.object(compiler, "load_recipe", return_value=recipe),
                patch.object(compiler, "load_project_song", return_value="song"),
            ):
                result = compiler.run(job)
            self.assertEqual(len(result["fonts"]), 2)
            self.assertEqual(result["fonts"][0]["url"], result["fonts"][1]["url"])
            self.assertEqual(result["fonts"][0]["index"], 0)
            self.assertEqual(result["fonts"][1]["index"], 1)
            self.assertEqual(json.loads(scene_out.read_text())["width"], 1280)
            font_files = list(font_dir.glob("*.font"))
            self.assertEqual(len(font_files), 1)
            self.assertEqual(font_files[0].read_bytes(), b"fake-ttf-bytes")
