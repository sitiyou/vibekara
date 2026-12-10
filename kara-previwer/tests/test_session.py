"""The CLI and HTTP handler share these transaction and asset boundaries."""

import base64
import json
import subprocess
import sys
import tempfile
import unittest
import uuid
import wave
from array import array
from pathlib import Path

from kara_previwer.bundle import prepare
from kara_previwer.hook import repack, unpack
from kara_previwer.store import Conflict, Session


class ReviewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.session = Session.create(self.root, "Song")

    def test_legacy_cache_cleanup_preserves_fixed_hooks_media_and_feedback(self):
        assets = self.session.root / "assets"
        assets.mkdir()
        fixed = assets / ("a" * 64)
        generated = assets / ("b" * 64)
        for hook in (fixed, generated):
            hook.mkdir()
            for part in ("KARADATA.bin", "KARAMASK.bin", "textures.json", "scene.frag", "scene.vk.frag"):
                (hook / part).write_bytes(b"x")
        media = assets / ("c" * 64 + ".webm")
        native = assets / ("d" * 64 + ".webm")
        font = assets / ("e" * 64 + ".font")
        capture = assets / ("f" * 64 + ".png")
        for file in (media, native, font, capture):
            file.write_bytes(b"x")
        self.session.publish(0, {
            "hook": f"assets/{fixed.name}", "clip": {"audio": f"assets/{media.name}"},
            "directions": [{"config": "compiled", "hook": f"assets/{generated.name}"}],
        })
        script = Path(__file__).resolve().parents[1] / "scripts/clean_cache.py"
        command = [sys.executable, str(script), "--root", str(self.root)]
        preview = json.loads(subprocess.check_output(command, text=True))
        self.assertEqual(preview, {"applied": False, "items": 3, "bytes": 7})
        self.assertTrue(all(path.exists() for path in (generated, native, font)))
        result = json.loads(subprocess.check_output([*command, "--apply"], text=True))
        self.assertEqual(result, {**preview, "applied": True})
        self.assertTrue(all(not path.exists() for path in (generated, native, font)))
        self.assertTrue(all(path.exists() for path in (fixed, media, capture, self.session.db)))

    def test_retry_reconnect_and_return_to_earlier_design(self):
        first = {"values": {"size": 100}}
        self.session.publish(0, first)
        item = {
            "token": str(uuid.uuid4()),
            "action": "feedback",
            "version": 1,
            "values": {"size": 95},
        }
        receipt = self.session.submit(item)
        self.assertEqual(self.session.submit(item), receipt)
        with self.assertRaises(Conflict):
            self.session.submit(dict(item, values={}))
        resumed = Session(self.session.root)
        self.assertEqual(resumed.pending(), [item])
        self.assertEqual(resumed.claim(item["token"]), resumed.claim(item["token"]))
        self.assertTrue(resumed.state()["working"])
        revision = resumed.publish(1, {"values": item["values"]}, item["token"])
        self.assertEqual(
            resumed.publish(1, {"values": item["values"]}, item["token"]), revision
        )
        self.assertEqual(resumed.pending(), [])
        with self.assertRaises(Conflict):
            resumed.publish(1, first)
        adopted = dict(item, action="accept", token=str(uuid.uuid4()), base=2)
        resumed.submit(adopted)
        self.assertEqual(resumed.state()["saved"], adopted)
        with self.assertRaises(Conflict):
            resumed.publish(2, first)

    def test_continuous_hook_preserves_fractional_window_and_ffmpeg_clock(self):
        parts = self.root / "parts"
        parts.mkdir()
        (parts / "KARAMASK.bin").write_bytes(b"\xff")
        (parts / "KARADATA.bin").write_bytes(array("f", (1, 0.125, 2.375, 1)).tobytes())
        timeline = {"version": 1, "start": 0.125, "end": 2.375}
        (parts / "textures.json").write_text(json.dumps({
            "KARAMASK": [1, 1], "KARADATA": [1, 1], "time": timeline,
        }))
        shader = "vec4 hook(){float time=PTS >= 0. ? PTS : -1.;return karaSceneAt(bg,uv,time);}"
        (parts / "scene.frag").write_text(shader)
        source = self.root / "scene.hook"
        repack(parts, source)
        dest = self.root / "unpacked"
        dest.mkdir()
        unpack(source, dest)
        self.assertEqual(json.loads((dest / "textures.json").read_text())["time"], timeline)
        self.assertEqual((dest / "scene.frag").read_text(), shader)
        repack(parts, source, source_fps=120)
        self.assertIn("float(frame-1)/1.200000000000e+02", source.read_text())

    def test_standalone_bundle_clock_and_lossless_native_roundtrip(self):
        parts = self.root / "scene"
        parts.mkdir()
        (parts / "KARAMASK.bin").write_bytes(bytes([255]))
        (parts / "KARADATA.bin").write_bytes(array("f", (30, 900, 270, 1)).tobytes())
        (parts / "textures.json").write_text(
            json.dumps({"KARAMASK": [1, 1], "KARADATA": [1, 1], "clock": [30, 900, 270]})
        )
        (parts / "scene.frag").write_text(
            "vec4 hook(){int index=int(floor(PTS * item(0) + 0.001)) - refAt(1);"
            "if(index>=refAt(2))return vec4(0);return HOOKED_tex(HOOKED_pos);}"
        )
        repack(parts, self.root / "scene.hook")
        clip = {
            "id": "v",
            "start": 30,
            "duration": 9,
            "fps": 30,
            "width": 1,
            "height": 1,
            "audio": "clip.wav",
            "background": "cover.png",
        }
        with wave.open(str(self.root / "clip.wav"), "wb") as sound:
            sound.setparams((1, 1, 8000, 0, "NONE", ""))
            sound.writeframes(bytes(9 * 8000))
        (self.root / "cover.png").write_bytes(
            base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
            )
        )
        manifest = self.root / "proposal.json"
        spec = {"template": "verse", "hook": "scene.hook", "clip": clip}
        manifest.write_text(json.dumps(spec))
        p = prepare(self.session, manifest)
        for name in ("audio", "background"):
            self.assertTrue(p["clip"][name].startswith("media/"))
            self.assertEqual(self.session.media_path(p["clip"][name]), self.root / clip[name])
        result = self.session.root / p["hook"]
        self.assertEqual(list((self.session.root / "assets").iterdir()), [result])
        for path in parts.iterdir():
            self.assertEqual(path.read_bytes(), (result / path.name).read_bytes())
        spec["clip"]["start"] = 0
        manifest.write_text(json.dumps(spec))
        with self.assertRaisesRegex(ValueError, "clock"):
            prepare(self.session, manifest)
        spec["template"] = "default"
        manifest.write_text(json.dumps(spec))
        with self.assertRaisesRegex(ValueError, "external"):
            prepare(self.session, manifest)
