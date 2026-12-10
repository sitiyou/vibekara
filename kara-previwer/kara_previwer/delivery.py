"""Portable, accepted whole-song build inputs."""

import json
import shutil
import tempfile
from fractions import Fraction
from pathlib import Path

from .bundle import compile_job, local_config, portable_bundle, resolve_config
from .compiler import font_layers
from .proposals import selected


def delivery_rate(value: str) -> int | float:
    """Resolve a constant output rate for a frame-counter-only host."""
    try:
        rate = Fraction(value)
    except (ValueError, ZeroDivisionError) as error:
        raise ValueError("--fps must be a number or a ratio such as 30000/1001") from error
    if not 1 <= rate <= 240:
        raise ValueError("--fps must be between 1 and 240")
    if rate.denominator == 1:
        return rate.numerator
    return float(rate)


def accepted_build(session):
    state = session.state()
    item = next((event for event in session.pending() if event["token"] == state["accepted"]), None)
    if item is None:
        raise ValueError("review has no accepted revision")
    proposal = selected(state["revisions"][item["version"] - 1], item.get("direction", 0))
    if "config" not in proposal:
        raise ValueError("this precompiled review has no whole-song compiler")
    return proposal, item


def reviewed_fonts(session, proposal, values):
    if not proposal.get("portable"):
        return None
    bundle = portable_bundle(session, proposal, values)
    scene = json.loads(session.asset_path(bundle["scene"]).read_text(encoding="utf-8"))
    stacks = {}
    for key, layer in font_layers(scene):
        indices = {name: layer[name] for name in ("fonts", "rubyFonts") if name in layer}
        if stacks.setdefault(key, indices) != indices:
            raise ValueError("One font request was rendered with conflicting font stacks")
    return {"stacks": stacks, "fonts": [
        {"path": str(session.asset_path(face["url"])), "index": face["index"]}
        for face in bundle["fonts"]
    ]}


def snapshot(session, proposal, item, fps, destination):
    config = local_config(session, proposal)
    config.pop("wasm_dir", None)
    manifest = {
        "session": session.root.name,
        "token": item["token"],
        "version": item["version"],
        "direction": item.get("direction", 0),
        "values": item["values"],
        "fps": fps,
        "fonts": proposal.get("fonts", {}),
        "config": config.copy(),
    }
    if proposal.get("clip", {}).get("continuous"):
        manifest["continuous"] = True
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
        root = Path(staging) / "snapshot"
        root.mkdir()
        reviewed = reviewed_fonts(session, proposal, item["values"])
        if reviewed is not None:
            for face in reviewed["fonts"]:
                path = Path(face["path"])
                relative = Path("fonts") / path.name
                (root / relative).parent.mkdir(exist_ok=True)
                shutil.copyfile(path, root / relative)
                face["path"] = str(relative)
            manifest["reviewed_fonts"] = reviewed
        for key, name in (("script", "recipe/template.py"), ("project", "song.nto")):
            (root / name).parent.mkdir(exist_ok=True)
            shutil.copyfile(config[key], root / name)
            manifest["config"][key] = name
        for name in config.get("resources", []):
            dest = root / "recipe" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(config["script"]).parent / name, dest)
        (root / "accepted.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if not destination.exists():
            try:
                root.rename(destination)
            except OSError:
                if not destination.exists():
                    raise
        if root.exists():
            for file in root.rglob("*"):
                if file.is_file():
                    existing = destination / file.relative_to(root)
                    if not existing.is_file() or existing.read_bytes() != file.read_bytes():
                        raise ValueError("snapshot destination contains a different build")
    return {key: manifest[key] for key in ("session", "token", "version", "direction", "fps")}


def build_hook(config, source, values, fps: float, output: Path, *, reviewed=None):
    """Publish the complete Hook and preserve the previous file on build failure."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp).resolve() / output.name
        options = {"reviewed_fonts": reviewed} if reviewed is not None else {}
        if source.get("continuous") or source.get("clip", {}).get("continuous"):
            options["continuous"] = True
        result = compile_job(config, values=values, fps=fps, output=str(staged), **options)
        staged.replace(output)
    return result


def rebuild(root: Path, output: Path, python: str | None = None):
    manifest = json.loads((root / "accepted.json").read_text(encoding="utf-8"))
    config = resolve_config(root.resolve(), manifest["config"])
    if python:
        config["python"] = python
    reviewed = manifest.get("reviewed_fonts")
    if reviewed is not None:
        for face in reviewed["fonts"]:
            face["path"] = str(root / face["path"])
    return build_hook(config, manifest, manifest["values"], manifest["fps"], output, reviewed=reviewed)
