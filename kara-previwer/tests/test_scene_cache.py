import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.request import urlopen

from kara_previwer import bundle, compiler, server
from kara_previwer.store import Session


class SceneCacheTest(unittest.TestCase):
    def test_review_page_warms_the_scene_compiler_before_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sessions = [Session.create(root, f"Review {i}") for i in range(2)]
            for item in sessions:
                item.publish(0, {
                    "config": "same-relative-config", "portable": {"scene": "assets/default.scene.json"},
                    "parameters": [{"name": "size", "kind": "int"}], "values": {"size": 76},
                })
            executor = Mock()
            with server.ReviewServer(root, 0, executor) as listener, patch.object(
                server, "local_config", side_effect=lambda session, _: {"project": str(session.root)},
            ):
                thread = Thread(target=listener.serve_forever)
                thread.start()
                try:
                    for count, item in enumerate(sessions, start=1):
                        url = f"http://127.0.0.1:{listener.server_port}/s/{item.root.name}/"
                        with urlopen(url, timeout=5) as response:
                            self.assertEqual(response.status, 200)
                        self.assertEqual(executor.submit.call_count, count)
                        with urlopen(url + "state", timeout=5) as response:
                            self.assertEqual(response.status, 200)
                        self.assertEqual(executor.submit.call_count, count)
                finally:
                    listener.shutdown()
                    thread.join()
            self.assertEqual(executor.submit.call_count, 2)
            for item, invocation in zip(sessions, executor.submit.call_args_list, strict=True):
                self.assertEqual(invocation.args, (server.compile_job, {"project": str(item.root)}))
                self.assertEqual(invocation.kwargs, {"worker": "metadata", "values": {"size": 76}, "warm": True})

    def test_concurrent_portable_requests_compile_the_scene_once(self):
        compiling = Event()
        release = Event()
        requested = Event()
        is_file = Path.is_file

        def compile_scene(config, *, portable_output, **options):
            compiling.set()
            self.assertTrue(release.wait(5))
            Path(portable_output).write_text("{}")
            return {"fonts": []}

        def check_file(path):
            exists = is_file(path)
            if not exists and compiling.is_set() and path.name.endswith(".portable.json"):
                requested.set()
            return exists

        with tempfile.TemporaryDirectory() as tmp:
            session = SimpleNamespace(cache=Path(tmp))
            proposal = {
                "config": "recipe",
                "parameters": [{"name": "spacing", "kind": "float"}],
            }
            with (
                patch.object(bundle, "local_config", return_value={}),
                patch.object(bundle, "compile_job", side_effect=compile_scene) as compile_job,
                patch.object(Path, "is_file", check_file),
                ThreadPoolExecutor(max_workers=2) as requests,
            ):
                first = requests.submit(bundle.portable_bundle, session, proposal, {"spacing": 2.0})
                self.assertTrue(compiling.wait(5))
                second = requests.submit(bundle.portable_bundle, session, proposal, {"spacing": 2})
                self.assertTrue(requested.wait(5))
                release.set()
                self.assertEqual(first.result(5), second.result(5))
                compile_job.assert_called_once()

    def test_hook_identity_uses_the_parameter_type(self):
        proposal = {
            "clip": {"start": 0, "duration": 4, "fps": 60},
            "config": "recipe",
            "parameters": [{"name": "spacing", "kind": "float"}],
        }
        first = bundle.resource_path(proposal, {"spacing": 2.0})
        self.assertEqual(first, bundle.resource_path(proposal, {"spacing": 2}))
        self.assertNotEqual(first, bundle.resource_path(proposal, {"spacing": 2.5}))

    def test_compiler_reuses_prepared_scene_across_windows_and_invalidates_inputs(self):
        recipe = Mock(id="external")
        recipe.resolve.side_effect = lambda values: values
        with tempfile.TemporaryDirectory() as tmp:
            out_path = str(Path(tmp) / "out.hook")
            prepared = recipe.build.return_value.prepare.return_value
            prepared.export_hook.return_value = b"//!HOOK MAIN\n"
            job = {
                "script": "template",
                "template": "external",
                "project": "song.nto",
                "values": {"size": 100},
                "fps": 30,
                "output": out_path,
                "start": 8,
                "duration": 8,
                "shared_scene": True,
            }
            with (
                patch.object(compiler, "load_recipe", return_value=recipe),
                patch.object(compiler, "load_review_document", return_value="whole song"),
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
                    {"project": "new-song.nto"},
                    {"offset_ms": 0},
                    {"values": {"size": 110}},
                ]:
                    self.assertEqual(
                        compiler.run(dict(job, **changed, cached_only=True)), {"miss": True}
                    )

                recipe.build.return_value.prepare.side_effect = ValueError("invalid font")
                with self.assertRaisesRegex(ValueError, "invalid font"):
                    compiler.run(dict(job, values={"size": 110}, prepare_scene=True))
                prepared.close.assert_not_called()
                compiler.run(dict(job, cached_only=True))
                self.assertEqual(prepared.export_hook.call_count, 3)

    def test_portable_output_writes_scene_json_and_deduplicates_fonts(self):
        from kara_templater import FontSource

        recipe = Mock(id="external")
        recipe.size_bindings = None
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
                patch.object(compiler, "load_review_document", return_value="song"),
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
