"""Trusted local adapter. Run with the interpreter containing the producer's packages."""

import hashlib
import json
import os
import sys
import tempfile
import traceback
from contextlib import redirect_stdout
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=8)
def load_recipe(script, name):
    from kara_previwer.templates import load_templates

    return load_templates([script]).get(name)


@lru_cache(maxsize=4)
def load_review_document(path, offset_ms):
    from kara_previwer.timing import load_nto

    return load_nto(path, offset_ms=offset_ms)


def timing_key(job):
    from kara_previwer.timing import DEFAULT_OFFSET_MS

    return job["project"], job.get("offset_ms", DEFAULT_OFFSET_MS)


# One immutable whole-song scene per scene worker. Keep the editing worker free for
# first paints, descriptions, and new designs while this scene is being built.
_scene_key = None
_scene = None
_prepared = None


COMPILER_FILES = {".py", ".so", ".pyd", ".dll", ".dylib", ".wasm", ".mjs"}


@lru_cache(maxsize=256)
def file_digest(path, stamp):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def compiler_stamp(package_file):
    root = Path(package_file).parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.suffix in COMPILER_FILES:
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(file_digest(path, module_stamp(path)))
    return digest.hexdigest()


def shared_scene(job, recipe, song, values, timing):
    global _scene_key, _scene, _prepared
    key = (
        job["script"],
        job["template"],
        job.get("compiler_stamp"),
        timing,
        tuple(sorted(values.items())),
    )
    if key != _scene_key:
        if job.get("cached_only"):
            return None, None
        built = recipe.build(song, values)
        prep = built.prepare()
        if _prepared is not None:
            _prepared.close()
        _scene_key, _scene, _prepared = key, built, prep
    return _scene, _prepared


def material_fields(scene, fields, values):
    from kara_templater import Color

    from kara_previwer.templates import ReviewField

    inputs = scene.material_inputs()
    names = []
    for field in fields:
        if isinstance(field, ReviewField) and (field.rebuild_scene or field.role == "body_size"):
            continue
        default = inputs.get(field.name)
        value = values[field.name]
        color = field.kind == "color" and isinstance(default, Color) and default == Color.hex("#" + value)
        scalar = field.kind in ("int", "float") and type(default) in (int, float) and default == value
        if color or scalar:
            names.append(field.name)
    return sorted(names)


def _store_font_bytes(font_dir: Path, data: bytes) -> str:
    key = hashlib.sha256(data).hexdigest()
    target = font_dir / f"{key}.font"
    if not target.exists():
        font_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=font_dir, delete=False) as tmp:
            tmp.write(data)
        try:
            os.replace(tmp.name, target)
        except OSError:
            if not target.exists():
                raise
    return f"cache/{key}.font"


def font_layers(payload):
    """Identify font requests by their text and font settings, independent of draw order."""
    def identity(request):
        data = json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(data.encode("utf-8")).hexdigest()

    sources = [identity(source) for source in payload.get("lyricSources", ())]

    def walk(draws):
        for draw in draws:
            if "track" in draw:
                layer = draw["track"]
                layout = layer["layout"]
                ruby_style = layout.get("rubyStyle", {})
                source = sources[layer["sourceRef"]] if "sourceRef" in layer else identity(layer["source"])
                request = ("track", source, layer.get("font"), layer.get("rubyFont"),
                           layout.get("bold"), layout.get("italic"), ruby_style.get("bold"), ruby_style.get("italic"))
                yield identity(request), layer
            elif "text" in draw:
                layer = draw["text"]
                yield identity(("text", layer["value"], layer.get("font"), layer.get("bold"), layer.get("italic"))), layer
            elif "group" in draw:
                yield from walk(draw["group"]["draws"])

    yield from walk(payload["draws"])


def export_with_reviewed_fonts(scene, reviewed, output, fps):
    from kara_templater import FontSource, compile_hook

    payload = scene.to_portable()
    layers = tuple(font_layers(payload))
    stacks = reviewed["stacks"]
    if {key for key, _ in layers} != stacks.keys():
        raise ValueError("Font requests differ from the reviewed template")
    for key, layer in layers:
        layer.update(stacks[key])
    fonts = []
    for entry in reviewed["fonts"]:
        path = Path(entry["path"])
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != path.stem:
            raise ValueError(f"Reviewed font data changed: {path.name}")
        fonts.append(FontSource(data, entry["index"]))
    payload["sourceFps"] = fps
    Path(output).write_bytes(compile_hook(payload, fonts=fonts))


def _export_scene(scene, prepared, output, *, fps, start, duration, resources_output):
    end = None if duration is None else start + duration
    if prepared is not None:
        if resources_output:
            prepared.export_resources(output, start=start, end=end, fps=fps)
        else:
            data = prepared.export_hook(start=start, end=end, fps=fps)
            dest = Path(output)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        return
    if resources_output:
        if start == 0 and duration is None:
            scene.fps = fps
            scene.export_resources(output)
        else:
            with scene.prepare() as prep:
                prep.export_resources(output, start=start, end=end, fps=fps)
    else:
        if start == 0 and duration is None:
            scene.fps = fps
            scene.export(output)
        else:
            with scene.prepare() as prep:
                data = prep.export_hook(start=start, end=end, fps=fps)
                dest = Path(output)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)


def run(job, *, document=None):
    import kara_templater

    expected = job.get("compiler_stamp")
    if expected and expected != compiler_stamp(kara_templater.__file__):
        raise ValueError("Compiler differs from the reviewed build. Use the original compiler or review again.")
    if job.get("timeline"):
        from kara_previwer.timeline import nto_timeline

        path, offset = timing_key(job)
        return nto_timeline(Path(path), offset)
    recipe = load_recipe(job["script"], job["template"])
    choices = job.get("values", {})
    if job.get("describe"):
        values, dropped = recipe.resolve_with_inherited(choices, job.get("inherited", {}))
    else:
        values = recipe.resolve(choices)
    timing = timing_key(job)
    song = document if document is not None else load_review_document(*timing)
    if job.get("describe"):
        parameters = [asdict(field) for field in recipe.parameters]
        scene = recipe.build(song, values)
        return {
            "continuous_resources": True,
            "parameters": parameters,
            "values": values,
            "not_inherited": dropped,
            "material_fields": material_fields(scene, recipe.parameters, values) if recipe.validate is None else [],
            "compiler_stamp": compiler_stamp(kara_templater.__file__),
            "wasm_dir": str(kara_templater.wasm_assets_dir()),
        }
    if job.get("warm"):
        return {}
    if job.get("portable_output"):
        scene = recipe.build(song, values)
        portable, resolved_fonts = scene.export_portable()
        font_dir = Path(job["font_dir"])
        fonts = [
            {"url": _store_font_bytes(font_dir, src.data), "index": src.index}
            for src in resolved_fonts
        ]
        out_path = Path(job["portable_output"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(portable, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        result = {"values": values, "fonts": fonts}
        if recipe.size_bindings is not None:
            from kara_previwer.font_sizes import size_hints

            result["size_hints"] = size_hints(scene, recipe, song, values)
        return result
    if job.get("shared_scene"):
        scene, prepared = shared_scene(job, recipe, song, values, timing)
        if prepared is None:
            return {"miss": True}
        if job.get("prepare_scene"):
            return {}
    else:
        scene = recipe.build(song, values)
        prepared = None
    output = job.get("output")
    if not output:
        raise ValueError("评审编译请求缺少输出路径。请检查评审服务和编译器的版本是否一致。")
    if job.get("reviewed_fonts") is not None:
        export_with_reviewed_fonts(scene, job["reviewed_fonts"], output, job["fps"])
        return {"values": values}
    _export_scene(
        scene,
        prepared,
        output,
        fps=job["fps"],
        start=job.get("start", 0),
        duration=job.get("duration"),
        resources_output=bool(job.get("resources_output")),
    )
    return {"values": values}


def module_stamp(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_mtime_ns, info.st_size, info.st_ino


def track_producer_modules(watched):
    for name, module in sys.modules.copy().items():
        if name.partition(".")[0] in {"kara_previwer", "kara_templater", "namioto"}:
            filename = getattr(module, "__file__", None)
            if filename:
                path = Path(filename)
                if path not in watched:
                    watched[path] = module_stamp(path)


def cold_review_document(job):
    """Overlap project parsing with importing the template in a fresh compiler."""
    import pickle
    import subprocess

    from kara_previwer.timing import document_from_timing

    path, offset = timing_key(job)
    process = subprocess.Popen([sys.executable, __file__, "--read-project", path],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with process as reader:
        try:
            load_recipe(job["script"], job["template"])
        except BaseException:
            reader.kill()
            reader.communicate()
            raise
        payload, diagnostic = reader.communicate()
    if reader.returncode:
        raise ValueError(diagnostic.decode(errors="replace").strip())
    return document_from_timing(pickle.loads(payload), offset_ms=offset)


def run_request(job):
    if not job.get("output") or job.get("duration") is not None or job.get("shared_scene"):
        return run(job)
    import gc

    # The whole-song scene retains its immutable node graph until export ends.
    # Batch collections in this dedicated worker while the graph is being built.
    thresholds = gc.get_threshold()
    try:
        if thresholds[0]:
            gc.set_threshold(max(thresholds[0], 50_000), *thresholds[1:])
        if "kara_templater" not in sys.modules:
            return run(job, document=cold_review_document(job))
        return run(job)
    finally:
        gc.set_threshold(*thresholds)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if sys.argv[1:2] == ["--read-project"]:
        import pickle

        from namioto.karaoke.song_input import load_project_input

        pickle.dump(load_project_input(sys.argv[2]), sys.stdout.buffer)
        sys.exit(0)
    watched = {Path(__file__): module_stamp(Path(__file__))}
    for line in sys.stdin:
        if any(module_stamp(path) != stamp for path, stamp in watched.items()):
            print(json.dumps({"restart": True}), flush=True)
            break
        try:
            with redirect_stdout(sys.stderr):
                job = json.loads(line)
                result = {"result": run_request(job)}
        except Exception:  # noqa: BLE001 - report template errors across the subprocess boundary
            result = {"error": traceback.format_exc()}
        package = sys.modules.get("kara_templater")
        if package is not None:
            location = package.__file__
            if location is None:
                raise RuntimeError("kara_templater must be loaded from a package file")
            root = Path(location).parent
            for path in root.iterdir():
                if path.suffix in {".so", ".pyd", ".dll", ".dylib"} and path not in watched:
                    watched[path] = module_stamp(path)
        track_producer_modules(watched)
        print(json.dumps(result), flush=True)
