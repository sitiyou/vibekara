import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from scripts import init_project, project_build
from kara_previwer import templates


class ProjectLayoutTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "曲名 with spaces"
        self.stdout = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.stderr = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def write(self, name, text="fixture"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def version(self, slug, **config):
        self.write(f"versions/{slug}/version.json", json.dumps(config))
        return self.root / "versions" / slug

    def snapshot(self, scope=Path(), *, song="timing", fps=60, offset=-125, choice=42):
        directory = scope / "approved"
        self.write(directory / "recipe/template.py", "# adopted")
        self.write(directory / "recipe/wipe.wgsl")
        self.write(directory / "song.nto", song)
        self.write(directory / "accepted.json", json.dumps({
            "fps": fps, "values": {"size": choice, "color": "54CCFF"},
            "config": {"script": "recipe/template.py", "template": "adopted", "python": sys.executable,
                       "project": "song.nto", "offset_ms": offset, "resources": ["wipe.wgsl"]},
        }))
        return self.root / directory

    def output(self):
        text = self.stdout.getvalue()
        self.stdout.seek(0)
        self.stdout.truncate()
        return json.loads(text)

    def init(self, *args):
        self.assertEqual(init_project.main([str(self.root), *args]), 0)
        return self.output()

    def cli(self, *args):
        return project_build.main(["--project", str(self.root), *args])

    def mock_scene(self, recipe_name="adopted"):
        scene = Mock()
        scene.export.side_effect = lambda path: path.write_bytes(b"new Hook")
        recipe = Mock()
        recipe.build.return_value = scene
        recipe.resolve.side_effect = dict
        registry = templates.Registry()
        registry.templates[recipe_name] = recipe
        load_templates = self.enterContext(
            patch.object(templates, "load_templates", return_value=registry)
        )
        load_nto = self.enterContext(patch.object(project_build.timing, "load_nto"))
        return scene, recipe, load_templates, load_nto

    def mock_ffmpeg(self):
        def render(args, *, cwd=None):
            Path(args[-1]).write_bytes(b"rendered")

        return self.enterContext(patch.object(project_build, "run_ffmpeg", side_effect=render))

    def test_initialization_idempotence_and_justfile(self):
        first = self.init("--fps", "30000/1001", "--offset-ms", "-135")
        expected = {"media", "justfile", "production.md"}
        self.assertEqual(first, {"project": str(self.root), "created": first["created"], "skipped": []})
        self.assertEqual(set(first["created"]), expected)
        self.assertEqual({path.name for path in self.root.iterdir()}, expected)
        production = (self.root / "production.md").read_text(encoding="utf-8")
        self.assertTrue(production.startswith(f"# {self.root.name}\n"))
        for section in ("制作范围", "素材", "打轴", "评审", "交付"):
            self.assertIn(f"## {section}\n", production)
        just = (self.root / "justfile").read_text(encoding="utf-8")
        for fragment in (
            'set windows-shell := ["powershell.exe", "-NoLogo", "-Command"]',
            'env_var_or_default("VIBEKARA_HOME", home_directory() / ".vibekara")',
            'env_var_or_default("VIBEKARA_REPO", vibekara / "checkout")',
            'env_var_or_default("VIBEKARA_PYTHON", vibekara / ".venv"',
            '"Scripts/python.exe"', '"bin/python"', 'builder := repo / "scripts/project_build.py"',
            'fps := "30000/1001"', 'offset := "-135"', 'encoder := "auto"', 'version := ""',
            'force := ""', "default:\n    @just --list", 'pitch channel=""', 'sample t="12.0"',
        ):
            self.assertIn(fragment, just)
        for recipe in ("hook", "vocal", "offvocal", "visualizer", "review-video", "verify",
                       "checksums", "all", "all-versions", "clean", "clean-preview", "clean-all"):
            with self.subTest(recipe=recipe):
                self.assertIn(f'\n{recipe}:\n    {{{{invoke}}}}"{{{{python}}}}" "{{{{builder}}}}"', just)
        self.assertEqual(just.count('--version "{{version}}" --force-flag "{{force}}"'), 11)
        self.assertIn('clean-preview:\n    {{invoke}}"{{python}}" "{{builder}}" clean --dry-run', just)
        self.assertIn('studio:\n    {{invoke}}"{{python}}" "{{repo}}/scripts/studio.py" . --fps "{{fps}}" --offset-ms "{{offset}}"', just)
        self.assertNotIn(self.root.name, just)
        self.write("production.md", "notes already made")
        self.write("justfile", "local recipes")
        second = self.init()
        self.assertEqual(second["created"], [])
        self.assertEqual(set(second["skipped"]), expected)
        self.assertEqual((self.root / "justfile").read_text(), "local recipes")
        self.assertEqual(self.init("--force-justfile")["created"], ["justfile"])
        self.assertIn('offset := "-100"', (self.root / "justfile").read_text())
        self.assertEqual((self.root / "production.md").read_text(), "notes already made")

    def test_version_initialization_and_slug_validation(self):
        for slug in ("", "..", "a/b", "A", "-a", "root", "main", "versions", "default", "x" * 65, "a\n"):
            with self.subTest(slug=slug), self.assertRaisesRegex(ValueError, "invalid version slug"):
                init_project.initialize(self.root, slug, "60", -100)
        self.assertFalse(self.root.exists())
        result = self.init("--version", "720p30-test_2")
        self.assertEqual(result["version"], "720p30-test_2")
        self.assertIn("versions/720p30-test_2/media", result["created"])
        self.assertTrue((self.root / "versions/720p30-test_2/media").is_dir())
        config = self.root / "versions/720p30-test_2/version.json"
        self.assertEqual(json.loads(config.read_text()), {})
        config.write_text('{"fps":30}')
        self.assertEqual(self.init("--version", "720p30-test_2")["created"], [])
        self.assertEqual(json.loads(config.read_text()), {"fps": 30})
        with self.assertRaisesRegex(ValueError, "invalid version slug"):
            project_build.Project(self.root, "../escape")
        with self.assertRaisesRegex(ValueError, "version directory does not exist"):
            project_build.Project(self.root, "missing")

    def test_development_paths_and_missing_just_hint(self):
        with patch.object(init_project.shutil, "which", return_value=None):
            self.init("--dev", "--version", "demo", "--fps", "30", "--offset-ms", "25")
        just = (self.root / "justfile").read_text(encoding="utf-8")
        self.assertIn(f'env_var_or_default("VIBEKARA_REPO", "{project_build.ROOT.as_posix()}")', just)
        self.assertIn(
            f'env_var_or_default("VIBEKARA_PYTHON", "{Path(sys.executable).absolute().as_posix()}")', just
        )
        hint = self.stderr.getvalue()
        self.assertIn("just is not installed", hint)
        self.assertIn("project_build.py", hint)
        self.assertIn(str(self.root), hint)
        self.assertIn("--offset-ms", hint)
        self.assertIn("--version", hint)

    def test_inputs_inherit_and_paths_follow_lookup_order(self):
        local = self.version("mix")
        original = self.write("media/origin.flac")
        cover = self.write("media/cover.png")
        offvocal = self.write("media/offvocal.wav")
        script = self.write("template.py")
        song = self.write("song.nto")
        project = project_build.Project(self.root, "mix")
        self.assertEqual(project.song, song)
        self.assertEqual(project.scene_script(), script)
        self.assertEqual(project.audio("audio"), original)
        self.assertEqual(project.audio("offvocal"), offvocal)
        self.assertEqual(project.background(), cover)
        local_cover = self.write("versions/mix/media/cover.webp")
        self.assertEqual(project.background(), local_cover)
        clean = self.write("media/clean.mp4")
        self.assertEqual(project.background(), clean)
        local_clean = self.write("versions/mix/media/clean.mov")
        local_audio = self.write("versions/mix/media/origin.wav")
        local_script = self.write("versions/mix/template.py")
        self.write("versions/mix/media/clean.tmp")
        self.assertEqual(project.background(), local_clean)
        self.assertEqual(project.audio("audio"), local_audio)
        self.assertEqual(project.scene_script(), local_script)
        self.version("mix", script="../../template.py", bg="media/cover.webp",
                     audio="alternate.flac", offvocal="../../media/offvocal.wav", pitch_channel=3)
        alternate = self.write("versions/mix/alternate.flac")
        project = project_build.Project(self.root, "mix")
        self.assertEqual(project.scene_script().resolve(), script)
        self.assertEqual(project.background(), local_cover)
        self.assertEqual(project.audio("audio"), alternate)
        self.assertEqual(project.audio("offvocal").resolve(), offvocal)
        self.assertEqual(project.channel, 3)
        self.assertEqual(project.cache, self.root / "build/cache/versions/mix")
        self.assertEqual(project.dist, self.root / "dist/versions/mix")
        self.assertEqual(project.local, local)
        alternate.unlink()
        with self.assertRaisesRegex(ValueError, "missing audio"):
            project.audio("audio")
        self.version("mix", fsp=30)
        with self.assertRaisesRegex(ValueError, r"version.json: unknown fields: fsp"):
            project_build.Project(self.root, "mix")

    def test_snapshot_reuse_and_independent_approved(self):
        self.write("song.nto", "timing")
        root_snapshot = self.snapshot()
        self.write("template.py", "# unreviewed")
        self.version("coda")
        self.write("versions/coda/song.nto", "different")
        local_snapshot = self.snapshot(Path("versions/coda"), song="different", fps=30000 / 1001)
        self.version("other")
        (self.root / "versions/other/approved").mkdir()
        self.assertEqual(project_build.Project(self.root, "other").approved, root_snapshot / "accepted.json")
        with patch.object(project_build.delivery, "rebuild", side_effect=lambda path, out: out.write_bytes(b"approved")) as rebuild:
            root = project_build.Project(self.root)
            coda = project_build.Project(self.root, "coda")
            self.assertEqual(root.hook().read_bytes(), b"approved")
            self.assertEqual(coda.hook().read_bytes(), b"approved")
            root.hook()
            self.assertEqual([args.args[0] for args in rebuild.call_args_list], [root_snapshot, local_snapshot])
            self.write("approved/recipe/wipe.wgsl", "changed resource")
            root.hook()
            self.assertEqual(rebuild.call_count, 3)
            self.assertEqual(coda.fps, "30000/1001")

    def test_adapted_song_and_spec_version_build_from_accepted_values(self):
        root_song = self.write("song.nto", "timing")
        approved = self.snapshot()
        self.version("mix", offset_ms=0, parameters={"color": "FF55CC"})
        local_song = self.write("versions/mix/song.nto", "adapted timing")
        self.version("axis-only")
        axis_only = self.write("versions/axis-only/song.nto", "adapted timing only")
        self.version("720p30", width=1280, height=720, fps=30)
        self.version("24fps", fps=24)
        scene, recipe, load_templates, load_nto = self.mock_scene()
        with patch.object(project_build.delivery, "rebuild") as rebuild:
            self.assertEqual(project_build.Project(self.root, "mix", offset_ms=-100).hook().read_bytes(), b"new Hook")
            recipe.resolve.assert_called_with({"size": 42, "color": "FF55CC"})
            load_nto.assert_called_with(local_song, offset_ms=0, width=1920, height=1080)
            self.version("mix", offset_ms=0, parameters={"color": "FF55CC", "size": 54})
            project_build.Project(self.root, "mix").hook()
            recipe.resolve.assert_called_with({"size": 54, "color": "FF55CC"})
            project_build.Project(self.root, "axis-only").hook()
            load_nto.assert_called_with(axis_only, offset_ms=-125, width=1920, height=1080)
            self.assertEqual(project_build.Project(self.root, "720p30", fps="60").hook().read_bytes(), b"new Hook")
            recipe.resolve.assert_called_with({"size": 42, "color": "54CCFF"})
            load_nto.assert_called_with(root_song, offset_ms=-125, width=1280, height=720)
            self.assertEqual(scene.fps, 30)
            self.assertEqual(project_build.Project(self.root, "24fps").hook().read_bytes(), b"new Hook")
            self.assertEqual(scene.fps, 24)
            self.write("song.nto", "edited after review")
            project_build.Project(self.root).hook()
            load_nto.assert_called_with(root_song, offset_ms=-125, width=1920, height=1080)
            rebuild.assert_not_called()
        load_templates.assert_called_with([approved / "recipe/template.py"])

    def test_direct_build_and_stamp_rebuild_on_changes_and_force(self):
        song = self.write("song.nto", "timing")
        scene, _, load_templates, load_nto = self.mock_scene(recipe_name="basic")
        output = self.root / "build/cache/lyrics.hook"
        stamp = self.root / "build/cache/.stamps/main.hook.json"
        for flags in ([], ["--version", "", "--force-flag", "off"]):
            self.assertEqual(self.cli("hook", *flags), 0)
        self.assertEqual(scene.export.call_count, 1)
        self.assertIn("up to date", self.stderr.getvalue())
        load_templates.assert_called_with([project_build.EXPORT / "template.py"])
        load_nto.assert_called_with(song, offset_ms=-100, width=1920, height=1080)
        receipt = json.loads(stamp.read_text())
        self.assertIn(["song.nto", song.stat().st_size, song.stat().st_mtime_ns], receipt["inputs"])
        self.assertEqual(receipt["output"], ["build/cache/lyrics.hook", output.stat().st_size, output.stat().st_mtime_ns])
        self.write("song.nto", "a different input")
        self.assertEqual(self.cli("hook"), 0)
        self.assertEqual(scene.export.call_count, 2)
        self.assertEqual(self.cli("hook", "--fps", "30000/1001"), 0)
        self.assertEqual(scene.export.call_count, 3)
        self.assertEqual(scene.fps, 30000 / 1001)
        self.assertEqual(self.cli("--force", "hook", "--fps", "30000/1001"), 0)
        self.assertEqual(scene.export.call_count, 4)
        self.assertEqual(self.cli("hook", "--fps", "30000/1001", "--force-flag", "YeS"), 0)
        self.assertEqual(scene.export.call_count, 5)
        output.write_bytes(b"modified output")
        self.assertEqual(self.cli("hook", "--fps", "30000/1001"), 0)
        self.assertEqual(scene.export.call_count, 6)
        output.unlink()
        self.assertEqual(self.cli("hook", "--fps", "30000/1001"), 0)
        self.assertEqual(scene.export.call_count, 7)

    def test_failed_build_cleans_temp_and_preserves_existing_outputs(self):
        self.write("song.nto")
        scene, _, _, _ = self.mock_scene(recipe_name="basic")
        project = project_build.Project(self.root, force=True)
        stamp = self.root / "build/cache/.stamps/main.hook.json"
        output = self.root / "build/cache/lyrics.hook"

        def fail(staged):
            self.assertEqual(staged.parent, output.parent)
            self.assertNotEqual(staged, output)
            staged.write_bytes(b"partial")
            raise RuntimeError("compiler failure")

        scene.export.side_effect = fail
        with self.assertRaisesRegex(RuntimeError, "compiler failure"):
            project.hook()
        self.assertFalse(output.exists())
        self.assertFalse(stamp.exists())
        self.assertEqual(list(output.parent.iterdir()), [])
        scene.export.side_effect = lambda path: path.write_bytes(b"complete")
        project.hook()
        old_stamp = stamp.read_bytes()
        scene.export.side_effect = fail
        with self.assertRaisesRegex(RuntimeError, "compiler failure"):
            project.hook()
        self.assertEqual(output.read_bytes(), b"complete")
        self.assertEqual(stamp.read_bytes(), old_stamp)
        self.assertEqual(set(output.parent.iterdir()), {output, stamp.parent})

    def test_render_video_and_still_encoder_commands(self):
        audio = self.write("media/origin.flac")
        cover = self.write("media/cover.jpg")
        hook = self.write("build/cache/lyrics.hook")
        ffmpeg = self.mock_ffmpeg()
        with patch.object(project_build.Project, "hook", return_value=hook) as build_hook:
            for encoder, codec, options, pixel_format in (
                ("libx264", "libx264", ["-crf", "16"], "yuv420p"),
                ("nvenc", "h264_nvenc", ["-cq", "19"], "nv12"),
                ("vaapi", "h264_vaapi", ["-qp", "20"], "nv12"),
                ("videotoolbox", "h264_videotoolbox", ["-allow_sw", "0"], "nv12"),
            ):
                with self.subTest(encoder=encoder):
                    background = cover if encoder == "libx264" else self.write("media/clean.mp4")
                    project = project_build.Project(self.root, fps="30000/1001",
                                                    encoder=encoder, vaapi_device="/dev/dri/renderD129")
                    self.assertEqual(project.render("vocal"), self.root / "dist/on-vocal.mp4")
                    args = ffmpeg.call_args.args[0]
                    filters = args[args.index("-vf") + 1]
                    self.assertIn("fps=30000/1001", filters)
                    self.assertIn("libplacebo=custom_shader_path=lyrics.hook:colorspace=bt709:", filters)
                    self.assertIn(f"color_primaries=bt709:color_trc=bt709:range=tv:format={pixel_format}", filters)
                    self.assertEqual(args[args.index("-c:v") + 1], codec)
                    self.assertEqual(args[args.index(options[0]):][:2], options)
                    self.assertEqual([args[i + 1] for i, arg in enumerate(args) if arg == "-i"],
                                     [str(background), str(audio)])
                    self.assertEqual("-loop" in args, encoder == "libx264")
                    self.assertEqual(ffmpeg.call_args.kwargs["cwd"], hook.parent)
                    if encoder == "vaapi":
                        self.assertIn("vaapi=enc:/dev/dri/renderD129", args)
                        self.assertTrue(filters.endswith(",format=nv12,hwupload"))
                    else:
                        self.assertIn("vulkan=vk", args)
                    self.assertFalse(Path(args[-1]).exists())
                    project.render("vocal")
            self.assertEqual(ffmpeg.call_count, 4)
            self.assertEqual(build_hook.call_count, 8)

    def test_auto_encoder_checks_device_and_falls_back(self):
        with (
            patch.object(project_build.sys, "platform", "darwin"),
            patch.object(project_build.subprocess, "check_output", return_value=" V..... h264_videotoolbox desc\n") as listed,
            patch.object(project_build.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as test_device,
        ):
            self.assertEqual(project_build.select_encoder("auto", None), ("videotoolbox", None))
            self.assertIn("-encoders", listed.call_args.args[0])
            self.assertIn("h264_videotoolbox", test_device.call_args.args[0])
            test_device.return_value.returncode = 1
            self.assertEqual(project_build.select_encoder("auto", None), ("libx264", None))

    def test_pitch_uses_hook_and_passes_timing_and_channel(self):
        self.write("song.nto")
        hook = self.write("build/cache/lyrics.hook")

        def run(args, *, check):
            self.assertTrue(check)
            Path(args[args.index("--out") + 1]).write_text("combined")

        with (
            patch.object(project_build.Project, "hook", return_value=hook) as build_hook,
            patch.object(project_build.subprocess, "run", side_effect=run) as midi,
        ):
            for _ in range(2):
                self.assertEqual(self.cli("pitch", "--channel", "channel=5", "--fps", "24", "--offset-ms", "12"), 0)
            build_hook.assert_has_calls([call(), call()])
            midi.assert_called_once()
            command = midi.call_args.args[0]
            self.assertEqual(Path(command[1]).name, "midi_visualizer.py")
            self.assertEqual(command[2:4], [str(self.root / "song.nto"), str(hook)])
            self.assertEqual(command[-6:], ["--fps", "24", "--offset-ms", "12", "--channel", "5"])
            self.assertFalse(Path(command[command.index("--out") + 1]).exists())
            self.assertEqual((self.root / "build/cache/lyrics-with-pitch.hook").read_text(), "combined")
            self.assertEqual(self.cli("pitch", "--channel", "6"), 0)
            self.assertEqual(midi.call_count, 2)
            self.assertEqual(self.cli("pitch", "--channel", "--version", "--force-flag"), 0)
            self.assertEqual(midi.call_args.args[0][-2:], ["--channel", "0"])

    def test_remux_uses_existing_video_and_writes_atomically(self):
        offvocal = self.write("media/offvocal.wav")
        project = project_build.Project(self.root)
        ffmpeg = self.mock_ffmpeg()
        with self.assertRaisesRegex(ValueError, "build vocal first"):
            project.remux()
        ffmpeg.assert_not_called()
        vocal = self.write("dist/on-vocal.mp4")
        output = project.remux()
        self.assertEqual(output, vocal.with_name("off-vocal.mp4"))
        self.assertEqual(output.read_bytes(), b"rendered")
        self.assertEqual(vocal.read_text(), "fixture")
        args = ffmpeg.call_args.args[0]
        self.assertEqual(args[:4], ["-i", str(vocal), "-i", str(offvocal)])
        self.assertEqual(args[args.index("-c:v"):-1],
                         ["-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart"])
        project.remux()
        ffmpeg.assert_called_once()
        offvocal.unlink()
        with self.assertRaisesRegex(ValueError, "media/offvocal"):
            project.remux()

    def test_sample_and_review_video(self):
        self.write("song.nto")
        cover = self.write("media/cover.png")
        audio = self.write("media/origin.wav")
        scene, _, _, _ = self.mock_scene(recipe_name="basic")
        prepared = Mock()
        scene.prepare.return_value = contextlib.nullcontext(prepared)
        prepared.export_hook.return_value = b"frame hook"
        ffmpeg = self.mock_ffmpeg()
        project = project_build.Project(self.root, fps="30")
        with self.assertRaisesRegex(ValueError, "media/clean"):
            project.review_video()
        self.assertEqual(self.cli("sample", "--fps", "30", "--time", "t=12.1"), 0)
        prepared.export_hook.assert_called_once_with(start=12.1, end=12.1 + 1 / 30, fps=30)
        args = ffmpeg.call_args.args[0]
        self.assertIn(str(cover), args)
        self.assertIn("-loop", args)
        self.assertNotIn("-ss", args)
        self.assertIn("format=rgb24", args[args.index("-vf") + 1])
        self.assertEqual(args[args.index("-frames:v") + 1], "1")
        sample = project.sample(12.1)
        self.assertEqual(sample, self.root / "build/cache/samples/sample-12.1.png")
        self.assertEqual(list(sample.parent.iterdir()), [sample])
        ffmpeg.assert_called_once()
        video = self.write("media/clean.mp4")
        project.sample(12.1)
        args = ffmpeg.call_args.args[0]
        self.assertEqual(args[args.index("-ss"):][:4], ["-ss", "12.1", "-i", str(video)])
        self.assertNotIn("-loop", args)
        self.assertEqual(project.review_video(), self.root / "build/cache/review/review-seek.mp4")
        args = ffmpeg.call_args.args[0]
        self.assertIn(str(video), args)
        self.assertIn(str(audio), args)
        self.assertIn("scale=1280:720:", args[args.index("-vf") + 1])
        self.assertEqual(args[args.index("-g") + 1], "7")
        self.assertEqual(args[args.index("-bf") + 1], "0")
        self.assertEqual(args[args.index("-crf") + 1], "22")
        self.assertEqual(args[args.index("-b:a") + 1], "192k")
        project.review_video()
        self.assertEqual(ffmpeg.call_count, 3)

    def test_review_video_preserves_portrait_aspect_ratio(self):
        self.version("portrait", width=1080, height=1920)
        self.write("media/clean.mp4")
        self.write("media/origin.wav")
        ffmpeg = self.mock_ffmpeg()
        project_build.Project(self.root, "portrait").review_video()
        args = ffmpeg.call_args.args[0]
        self.assertIn("scale=396:704:", args[args.index("-vf") + 1])

    def test_verify_reports_video_and_audio_errors_for_selected_version(self):
        self.version("720p30", width=1280, height=720, fps=30)
        original = self.write("media/origin.wav")
        vocal = self.write("dist/versions/720p30/on-vocal.mp4")
        self.write("dist/on-vocal.mp4")
        expected = {"codec_type": "video", "width": 1280, "height": 720,
                    "avg_frame_rate": "30/1", "duration": "12.05"}
        audio = {"codec_type": "audio", "duration": "12.0"}
        data = {original: {"streams": [audio]}, vocal: {"streams": [expected, audio]}}
        with patch.object(project_build, "probe", side_effect=data.__getitem__) as probe:
            self.assertEqual(self.cli("verify", "--version", "720p30"), 0)
            result = self.output()
            self.assertEqual(result["files"], [{"file": "dist/versions/720p30/on-vocal.mp4", "errors": []}])
            self.assertEqual(result["reference_duration"], 12.0)
            self.assertEqual(probe.call_args_list, [call(original), call(vocal)])
            data[vocal] = {"streams": [{**expected, "height": 1080, "avg_frame_rate": "29/1", "duration": "11.8"}]}
            self.assertEqual(self.cli("verify", "--version", "720p30"), 1)
            result = self.output()
            self.assertFalse(result["ok"])
            self.assertEqual(len(result["files"][0]["errors"]), 4)
            self.assertTrue(any("differs from reference" in issue for issue in result["files"][0]["errors"]))
            self.assertIn("missing audio stream", result["files"][0]["errors"])

    def test_checksums_and_clean_preserve_authoritative_inputs(self):
        self.init()
        self.version("alt")
        keep = [self.write(name) for name in ("media/clean.mp4", "approved/recipe.py", "publish/parts.json",
                                              "scripts/custom.py", "song.nto", "template.py",
                                              "versions/alt/media/origin.wav", "records/song.pre-audit.nto",
                                              "build/analysis/legacy-report.md", "work/legacy-background.mp4")]
        keep.extend([self.root / "justfile", self.root / "production.md"])
        cached = self.write("build/cache/versions/alt/lyrics.hook")
        files = ["on-vocal.mp4", "versions/alt/off-vocal.mp4", "versions/alt/on-vocal.mp4"]
        for file in reversed(files):
            self.write("dist/" + file, file)
        self.write("dist/SHA256SUMS", "stale")
        self.assertEqual(self.cli("checksums", "--version", "alt"), 0)
        sums = self.root / "dist/SHA256SUMS"
        self.assertEqual(sums.read_text(), "".join(
            f"{hashlib.sha256(name.encode()).hexdigest()}  {name}\n" for name in files
        ))
        (self.root / "dist" / files[1]).unlink()
        self.assertEqual(self.cli("checksums"), 0)
        self.assertNotIn(files[1], sums.read_text())
        self.stdout.truncate(0)
        self.stdout.seek(0)
        self.assertEqual(self.cli("clean", "--dry-run"), 0)
        self.assertEqual(self.stdout.getvalue(), f"Would remove: {self.root / 'build/cache'}\n")
        self.assertTrue(cached.is_file())
        self.assertEqual(self.cli("clean"), 0)
        self.assertFalse((self.root / "build/cache").exists())
        self.assertEqual(self.cli("clean"), 0)
        self.assertIn("Nothing to clean.", self.stdout.getvalue())
        self.assertTrue(sums.is_file())
        self.assertEqual(self.cli("clean", "--all"), 0)
        self.assertFalse((self.root / "dist").exists())
        self.assertTrue(all(path.is_file() for path in keep))

    def test_clean_does_not_follow_linked_build_or_cache_root(self):
        keep = self.write("media/cache/origin.wav")
        build = self.root / "build"
        try:
            build.symlink_to(keep.parent.parent, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"cannot create symlinks: {error}")
        with self.assertRaises(SystemExit) as error:
            self.cli("clean")
        self.assertEqual(error.exception.code, 1)
        self.assertTrue(keep.is_file())
        build.unlink()
        build.mkdir()
        (build / "cache").symlink_to(keep.parent, target_is_directory=True)
        with self.assertRaises(SystemExit) as error:
            self.cli("clean")
        self.assertEqual(error.exception.code, 1)
        self.assertTrue(keep.is_file())

    def test_all_versions_builds_main_then_sorted_versions_and_checksums_once(self):
        self.version("z")
        self.version("a", visualizer=True)
        self.write("media/offvocal.wav")
        events = Mock()
        with (
            patch.object(project_build.Project, "hook", lambda project: events(project.version, "hook")),
            patch.object(project_build.Project, "render", lambda project, kind, hook: events(project.version, kind)),
            patch.object(project_build.Project, "remux", lambda project: events(project.version, "remux")),
            patch.object(project_build.Project, "pitch", lambda project, hook: events(project.version, "pitch")),
            patch.object(project_build.Project, "verify", lambda project: events(project.version, "verify") or True),
            patch.object(project_build.Project, "checksums", lambda project: events(project.version, "checksums")),
        ):
            events.return_value = None
            self.assertEqual(self.cli("all-versions"), 0)
            self.assertEqual(events.call_args_list, [
                call("", "hook"), call("", "vocal"), call("", "remux"), call("", "verify"),
                call("a", "hook"), call("a", "vocal"), call("a", "remux"), call("a", "pitch"),
                call("a", "visualizer"), call("a", "verify"),
                call("z", "hook"), call("z", "vocal"), call("z", "remux"), call("z", "verify"),
                call("", "checksums"),
            ])
            events.reset_mock()
            (self.root / "media/offvocal.wav").unlink()
            self.assertEqual(self.cli("all", "--version", "z", "--visualizer"), 0)
            self.assertEqual(events.call_args_list, [
                call("z", "hook"), call("z", "vocal"), call("z", "pitch"),
                call("z", "visualizer"), call("z", "verify"), call("z", "checksums"),
            ])


if __name__ == "__main__":
    unittest.main()
