import base64
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from kara_previwer.bundle import prepare
from kara_previwer.proposals import decorate, revise, save_package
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
                "portable": {"scene": "old.scene.json", "fonts": []},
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
            portable = {"scene": "updated.scene.json", "fonts": [], "size_hints": {"size": 76}}
            with (
                patch("kara_previwer.proposals.compiled", return_value="updated"),
                patch("kara_previwer.proposals.portable_bundle", return_value=portable) as bundle,
            ):
                result = revise(session, 1, token, edit)
                self.assertEqual(bundle.call_args.args[2], {"rate": 0.5, "ink": "FFEEDD"})
                self.assertEqual(result, revise(session, 1, token, edit))
            self.assertEqual(result["template"], "stars")
            self.assertEqual(result["values"], {"rate": 0.5, "ink": "FFEEDD"})
            self.assertEqual(result["portable"], {"size_hints": {"size": 76}})
            self.assertNotIn("fallback", result["clip"])
            self.assertEqual(session.state()["version"], 2)

    def test_font_suggestions_do_not_restrict_template_values(self):
        p = {"parameters": [{"name": name, "kind": "text", "role": "font"} for name in ("font", "ruby_font")],
             "values": {"font": "Unlisted family", "ruby_font": "Unlisted alias"},
             "fonts": {"font": ["Author suggestion"]}}
        with patch("kara_templater.resolve_font", side_effect=AssertionError("unnecessary font lookup")):
            decorate(p)
        self.assertEqual(p["fonts"], {"font": ["Author suggestion"], "ruby_font": []})
        self.assertEqual(p["values"]["font"], "Unlisted family")

    def test_save_requires_source(self):
        with self.assertRaisesRegex(ValueError, "模板源"):
            save_package(None, {}, {})

    def test_save_package_preserves_only_declared_dependencies(self):
        option = {"config": "recipe", "template": "stars", "version": 1, "faces": {"legacy": 1}}
        config = {"script": "/tmp/template.py"}
        with patch("kara_previwer.bundle.local_config", return_value=config):
            _, metadata = save_package(None, option, {})
            self.assertEqual(metadata["dependencies"], [])
            self.assertNotIn("faces", metadata)

            config["dependencies"] = ["kara-templater>=2.4", "example", "example"]
            _, metadata = save_package(None, option, {})
            self.assertEqual(metadata["dependencies"], ["kara-templater>=2.4", "example"])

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
            lyrics=namioto_project.Lyrics(text="京[きょう]の夜[よる] W"),
            notes=(
                namioto_project.Note(0.5, 0.4, 60, 0),
                namioto_project.Note(1.0, 0.4, 62, 0),
                namioto_project.Note(1.5, 0.4, 64, 0),
                namioto_project.Note(2.0, 0.4, 65, 0),
                namioto_project.Note(2.5, 0.4, 67, 0),
                namioto_project.Note(3.0, 0.4, 69, 0),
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
from kara_previwer.templates import body_size, font_family
from namioto.params import Field

def build(song, values):
    scene = Scene(width=720, height=720)
    scene.add(
        Track(
            source=song.lyric_sources,
            id="lead",
            font=values["font"],
            size=float(values["size"]),
            ruby_size=24.0,
            spacing=float(values["letter_gap"]),
            highlight=WipeHighlight(color=Color.hex("#" + values["accent"])),
        )
    )
    return scene

def register(registry):
    registry.add(
        id="v2-wasm",
        title="v2 Wasm Preview",
        parameters=(
            body_size("size", 56, "字号"),
            font_family("font", "DejaVu Sans"),
            Field("accent", "color", "38BDF8", "强调色"),
            Field("letter_gap", "float", 0.0, "字距", low=0, high=40),
        ),
        build=build,
        size_bindings={"size": {"lead": 1}},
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
    assert "sample" not in proposal
    custom = manifest.with_name("custom-sample.json")
    custom.write_text(
        json.dumps({**json.loads(manifest.read_text()), "sample": "指定の見本"}),
        encoding="utf-8",
    )
    assert prepare(session, custom)["sample"] == "指定の見本"
    assert set(proposal["portable"]) == {"size_hints"}
    assert session.asset_path(proposal["hook"]).is_dir()
    assert sorted(path.suffix for path in (session.root / "assets").iterdir()) == [".nto", ".py"]
    session.publish(0, proposal)

    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        ReviewServer(sessions_root, 0, executor) as server,
    ):
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cache_root = Path(server.scratch.name)
        live = Session(session.root, cache_root=cache_root)
        assert not live.asset_path(proposal["hook"]).exists()
        try:
            base = f"http://127.0.0.1:{server.server_port}/s/{session.root.name}/"

            def post(route, **values):
                request = urllib.request.Request(
                    base + route,
                    data=json.dumps({"version": 1, "values": {**proposal["values"], **values}}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(request) as response:
                    return json.load(response)

            from kara_previwer.bundle import local_config
            from kara_previwer.compiler import load_recipe, load_review_document

            config = local_config(session, proposal)
            recipe = load_recipe(config["script"], config["template"])
            document = load_review_document(config["project"], config.get("offset_ms", -100))
            scene = recipe.build(document, recipe.resolve(proposal["values"]))
            [track] = scene.layout().tracks
            assert proposal["portable"]["size_hints"] == {"size": track.body_size_hint}
            assert post("render")["hook"] == proposal["hook"]
            assert (live.asset_path(proposal["hook"]) / "KARADATA.bin").is_file()
            assert post("scene", size=32)["scene"]
            spaced = post("scene", size=125, letter_gap=20)
            with urllib.request.urlopen(base + spaced["scene"]) as response:
                layout = json.load(response)["draws"][0]["track"]["layout"]
            assert (layout["spacing"], layout["size"]) == (20, 125)
            font = post("scene", font="DejaVu Sans Mono")
            assert font["size_hints"]["size"] != track.body_size_hint
            assert post("render", font="DejaVu Sans Mono")["size_hints"] == font["size_hints"]
            assert post("scene")["size_hints"] == proposal["portable"]["size_hints"]
            with pytest.raises(urllib.error.HTTPError) as caught:
                post("scene", **{"track.1.spacing": 20})
            assert caught.value.code == 400
            for invalid in [0, -1, 50.5]:
                with pytest.raises(urllib.error.HTTPError) as caught:
                    post("scene", size=invalid)
                assert caught.value.code == 400
                assert "size" in json.load(caught.value)["error"]

            # The proposal pins the actual Wasm assets supplied by its compiler.
            with urllib.request.urlopen(base + proposal["wasm"]["module"]) as resp:
                assert resp.headers["Content-Type"] == "application/wasm"
                wasm_bytes = resp.read()
                assert wasm_bytes[:4] == b"\x00asm"
            with urllib.request.urlopen(base + proposal["wasm"]["wrapper"]) as resp:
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
                        "values": {**proposal["values"], "size": 32, "accent": "F472B6"},
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                scene_reply = json.loads(resp.read().decode("utf-8"))
            assert scene_reply["scene"].startswith("cache/")
            assert scene_reply["scene"].endswith(".scene.json")
            assert scene_reply["fonts"]
            assert scene_reply["hook"].startswith("cache/")

            # Verify Node.js can fetch from HTTP server, run wrapper.mjs + kara_core.wasm,
            # and unpack with studio/src/wasm-compiler.js's unpackResources().
            frontend_helper = (
                Path(__file__).resolve().parents[2] / "studio" / "src" / "wasm-compiler.js"
            )
            check_mjs = tmp_path / "e2e_wasm.mjs"
            check_mjs.write_text(
                f"""
import {{ writeFileSync }} from "node:fs";
import {{ unpackResources }} from {json.dumps(frontend_helper.as_uri())};
const base = {json.dumps(base)};
const wrapperText = await (await fetch(base + {json.dumps(proposal["wasm"]["wrapper"])})).text();
const mod = await import("data:text/javascript;base64," + Buffer.from(wrapperText).toString("base64"));
const wasmBytes = await (await fetch(base + {json.dumps(proposal["wasm"]["module"])})).arrayBuffer();
const core = await mod.loadCore(wasmBytes);
const sceneInfo = {json.dumps(scene_reply)};
const sceneJson = await (await fetch(base + sceneInfo.scene)).json();
const faces = [];
for (const f of sceneInfo.fonts) {{
  const bytes = new Uint8Array(await (await fetch(base + f.url)).arrayBuffer());
  faces.push(new core.FontFace(bytes, f.index));
}}
writeFileSync({json.dumps(str(tmp_path / "wasm.hook"))}, core.exportDraws({{...sceneJson, sourceFps: 60}}, faces));
const prepared = new core.PreparedScene(sceneJson, faces);
faces.forEach((f) => f.close());
const packed = prepared.compile({{ start: 0.0, end: 4.0, sourceFps: 60.0 }}, true);
const {{ meta, frag, mask, data }} = unpackResources(packed);
if (!meta.KARAMASK || !meta.KARADATA || !meta.time) {{
  throw new Error("Missing expected unpacked metadata: " + JSON.stringify(meta));
}}
if (!Number.isFinite(sceneInfo.size_hints.size)) {{
  throw new Error("The edited scene did not return the bound body-size hint");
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

            from kara_previwer.delivery import accepted_build, rebuild, snapshot

            accepted_values = {**proposal["values"], "size": 32, "accent": "F472B6"}
            submission = {"action": "accept", "token": str(uuid.uuid4()), "version": 1,
                          "hook": scene_reply["hook"], "values": accepted_values}
            req = urllib.request.Request(base + "submit", data=json.dumps(submission).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req) as resp:
                assert resp.status == 200
            design, item = accepted_build(session)
            approved = tmp_path / "approved"
            snapshot(session, design, item, 60, approved)
            output = tmp_path / "whole.hook"
            rebuild(approved, output)
            reviewed_hook = output.read_bytes()
            assert reviewed_hook == (tmp_path / "wasm.hook").read_bytes()
            manifest = approved / "accepted.json"
            saved = json.loads(manifest.read_text())
            assert saved["config"]["compiler_stamp"] == proposal["compiler_stamp"]
            saved["config"]["compiler_stamp"] = "different-build"
            manifest.write_text(json.dumps(saved))
            with pytest.raises(ValueError, match="original compiler"):
                rebuild(approved, output)
            assert output.read_bytes() == reviewed_hook
            del saved["config"]["compiler_stamp"]
            manifest.write_text(json.dumps(saved))
            rebuild(approved, output)
            assert output.read_bytes() == reviewed_hook
            rebuild(approved, output, sys.executable)
            assert output.read_bytes() == reviewed_hook

        finally:
            server.shutdown()
            thread.join(timeout=5)
    assert not cache_root.exists()
