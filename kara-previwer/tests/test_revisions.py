import base64
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.request
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from kara_previwer.bundle import prepare
from kara_previwer.proposals import check_fonts, decorate, revise, save_package
from kara_previwer.server import ReviewServer
from kara_previwer.store import Session


class RevisionTest(unittest.TestCase):
    def test_delta_uses_submitted_direction_and_values(self):
        with tempfile.TemporaryDirectory() as directory:
            session = Session.create(Path(directory), "song")
            clip = {"id": "verse", "fallback": "old.webm"}
            option = {
                "parameters": [
                    {"name": "ink", "kind": "color"},
                    {"name": "rate", "kind": "float", "low": 0, "high": 2},
                ],
                "clip": clip,
                "template": "stars",
                "hook": "original",
                "config": "stars",
                "values": {"ink": "FF0000", "rate": 1},
            }
            session.publish(0, {**option, "template": "quiet", "directions": [option]})
            token = str(uuid.uuid4())
            session.submit(
                {
                    "action": "feedback",
                    "version": 1,
                    "base": 1,
                    "token": token,
                    "direction": 1,
                    "values": {"ink": "FFEEDD", "rate": 1},
                }
            )
            edit = {"values": {"rate": 0.5}, "focus": ["rate"]}
            with patch("kara_previwer.proposals.compiled", return_value="updated"):
                result = revise(session, 1, token, edit)
                self.assertEqual(result, revise(session, 1, token, edit))
            self.assertEqual(result["template"], "stars")
            self.assertEqual(result["values"], {"rate": 0.5, "ink": "FFEEDD"})
            self.assertNotIn("fallback", result["clip"])
            self.assertEqual(session.state()["version"], 2)

    def test_publish_accepts_aliases_and_generics_and_reports_unrequested_fallback(self):
        names = {"Full Bold": ("Family", "B", "alias"), "system-ui": ("System", "Book", "generic"),
                 "typo": ("System", "Book", "fallback")}

        def lookup(name):
            family, style, match = names[name]
            return {"family": family, "style": style, "match": match}

        p = {"parameters": [{"name": "font", "kind": "text"}],
             "values": {"font": "Full Bold"}, "fonts": {"font": list(names)}}
        with patch("kara_templater.resolve_font", side_effect=lookup):
            decorate(p)
            self.assertEqual(p["values"]["font"], "Full Bold")
            self.assertEqual(p["fonts"]["font"], ["Full Bold", "system-ui"])
            names["system-ui"] = ("Other system face", "Book", "generic")
            check_fonts(p, {"font": "system-ui"})
            with self.assertRaisesRegex(ValueError, "实际回退到 System Book"):
                check_fonts(p, {"font": "typo"})

    def test_font_removed_after_publish(self):
        p = {
            "parameters": [{"name": "font", "kind": "text"}],
            "values": {"font": "A"},
            "fonts": {"font": ["A", "B"]},
        }
        faces = {"A": {"fullname": "A Regular", "match": "family"}, "B": {"fullname": "B Regular", "match": "family"}}
        with patch("kara_previwer.proposals.resolve_font", side_effect=faces.get):
            decorate(p)
            del faces["A"]
            with self.assertRaisesRegex(ValueError, "候选：B"):
                check_fonts(p, p["values"])
            decorate(p, require_selected=False)
            self.assertEqual(p["fonts"]["font"], ["B"])
            check_fonts(p, {"font": "B"})
        with self.assertRaisesRegex(ValueError, "模板源"):
            save_package(None, {}, {})

    def test_push_and_poll_deliver_same_token(self):
        from kara_previwer.notify import bind, forward

        with tempfile.TemporaryDirectory() as directory:
            session = Session.create(Path(directory), "song")
            option = {
                "parameters": [],
                "values": {},
                "template": "quiet",
                "hook": "quiet",
                "clip": {},
            }
            session.publish(0, option)
            with (
                patch.dict("os.environ", {"CODEX_THREAD_ID": str(uuid.uuid4())}),
                patch("shutil.which", return_value="mock-queue"),
            ):
                bind(session)
            token = str(uuid.uuid4())
            session.submit(
                {"token": token, "version": 1, "action": "feedback", "values": {}}
            )
            with patch("kara_previwer.notify.subprocess.run") as queue:
                queue.return_value.returncode = 0
                forward(session)
                forward(session)
                forward(session)
                self.assertEqual(queue.call_count, 1)
                self.assertIn(token, queue.call_args.args[0][5])
            (event,) = session.events(1)
            self.assertEqual(event["token"], token)
            patch_data = {"summary": "细调", "focus": []}
            first = revise(session, 1, token, patch_data)
            self.assertEqual(revise(session, 1, event["token"], patch_data), first)
            self.assertEqual(Session(session.root).state()["version"], 2)


def test_end_to_end_v2_wasm_http_preview_compilation(tmp_path):
    """Verify full ReviewServer -> /wasm/* + POST /scene -> Node kara_core.wasm -> unpackResources."""
    import pytest

    pytest.importorskip("kara_templater")
    namioto_project = pytest.importorskip("namioto.project")

    # 1. Create a real Namioto .nto project and v2.0 template script.
    saved_nto = tmp_path / "song.nto"
    namioto_project.save(
        namioto_project.Project(
            audio="clip.wav",
            lyrics=namioto_project.Lyrics(text="京[きょう]の夜[よる]"),
            notes=(
                namioto_project.Note(0.5, 0.4, 60, 0),
                namioto_project.Note(1.0, 0.4, 62, 0),
                namioto_project.Note(1.5, 0.4, 64, 0),
                namioto_project.Note(2.0, 0.4, 65, 0),
                namioto_project.Note(2.5, 0.4, 67, 0),
            ),
        ),
        saved_nto,
    )
    with wave.open(str(tmp_path / "clip.wav"), "wb") as sound:
        sound.setparams((1, 1, 8000, 0, "NONE", ""))
        sound.writeframes(bytes(4 * 8000))
    (tmp_path / "cover.png").write_bytes(
        base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
    )
    template_script = tmp_path / "recipe.py"
    template_script.write_text(
        """
from kara_templater import Color, Scene, Track, WipeHighlight
from namioto.params import Field

def build(song, values):
    scene = Scene(width=720, height=720)
    scene.add(
        Track(
            source=song.sources,
            font="sans-serif",
            size=float(values["size"]),
            ruby_size=24.0,
            highlight=WipeHighlight(color=Color.hex("#" + values["accent"])),
        )
    )
    return scene

def register(registry):
    registry.add(
        id="v2-wasm",
        title="v2 Wasm Preview",
        formats=("hook",),
        semantic=True,
        parameters=(
            Field("size", "int", 56, "字号", low=24, high=120),
            Field("accent", "color", "38BDF8", "强调色"),
        ),
        build=build,
    )
""",
        encoding="utf-8",
    )

    # 2. Publish session via prepare() + start local ReviewServer on ephemeral port.
    sessions_root = tmp_path / "sessions"
    session = Session.create(sessions_root, "Wasm E2E")
    manifest = tmp_path / "proposal.json"
    manifest.write_text(
        json.dumps(
            {
                "template": "v2-wasm",
                "clip": {
                    "id": "verse",
                    "start": 0.0,
                    "duration": 4.0,
                    "fps": 60,
                    "width": 720,
                    "height": 720,
                    "audio": "clip.wav",
                    "background": "cover.png",
                },
                "compiler": {
                    "python": sys.executable,
                    "script": "recipe.py",
                    "project": "song.nto",
                },
            }
        ),
        encoding="utf-8",
    )
    proposal = prepare(session, manifest)
    assert "portable" in proposal
    assert proposal["portable"]["fonts"]
    session.publish(0, proposal)

    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        ReviewServer(sessions_root, 0, executor) as server,
    ):
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}/s/{session.root.name}/"

            # Verify /wasm/wrapper.mjs and /wasm/kara_core.wasm are served with proper MIME types.
            with urllib.request.urlopen(base + "wasm/kara_core.wasm") as resp:
                assert resp.headers["Content-Type"] == "application/wasm"
                wasm_bytes = resp.read()
                assert wasm_bytes[:4] == b"\x00asm"
            with urllib.request.urlopen(base + "wasm/wrapper.mjs") as resp:
                assert "javascript" in resp.headers["Content-Type"]
                wrapper_src = resp.read().decode("utf-8")
                assert "loadCore" in wrapper_src

            # Verify POST /scene with edited parameter returns portable scene + deduplicated fonts.
            req = urllib.request.Request(
                base + "scene",
                data=json.dumps(
                    {
                        "version": 1,
                        "direction": 0,
                        "values": {"size": 68, "accent": "F472B6"},
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                scene_reply = json.loads(resp.read().decode("utf-8"))
            assert scene_reply["scene"].startswith("assets/")
            assert scene_reply["scene"].endswith(".scene.json")
            assert scene_reply["fonts"]
            assert scene_reply["hook"].startswith("assets/")

            # Verify Node.js can fetch from HTTP server, run wrapper.mjs + kara_core.wasm,
            # and unpack with frontend/wasm-compiler.js's unpackResources().
            frontend_helper = (
                Path(__file__).resolve().parents[1] / "frontend" / "wasm-compiler.js"
            )
            check_mjs = tmp_path / "e2e_wasm.mjs"
            check_mjs.write_text(
                f"""
import {{ unpackResources }} from {json.dumps(frontend_helper.as_uri())};
const base = {json.dumps(base)};
const wrapperText = await (await fetch(base + "wasm/wrapper.mjs")).text();
const mod = await import("data:text/javascript;base64," + Buffer.from(wrapperText).toString("base64"));
const wasmBytes = await (await fetch(base + "wasm/kara_core.wasm")).arrayBuffer();
const core = await mod.loadCore(wasmBytes);
const sceneInfo = {json.dumps(scene_reply)};
const sceneJson = await (await fetch(base + sceneInfo.scene)).json();
const faces = [];
for (const f of sceneInfo.fonts) {{
  const bytes = new Uint8Array(await (await fetch(base + f.url)).arrayBuffer());
  faces.push(new core.FontFace(bytes, f.index));
}}
const prepared = new core.PreparedScene(sceneJson, faces);
faces.forEach((f) => f.close());
const packed = prepared.compile({{ start: 0.0, end: 4.0, sourceFps: 60.0 }}, true);
const {{ meta, frag, mask, data }} = unpackResources(packed);
if (!meta.KARAMASK || !meta.KARADATA || !meta.time) {{
  throw new Error("Missing expected unpacked metadata: " + JSON.stringify(meta));
}}
if (!frag.includes("karaSceneAt") || mask.byteLength < 1 || data.length < 4) {{
  throw new Error("Invalid unpacked GPU resources");
}}
prepared.close();
""",
                encoding="utf-8",
            )
            proc = subprocess.run(
                ["node", str(check_mjs)],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, proc.stderr
        finally:
            server.shutdown()
            thread.join(timeout=5)
