"""Trusted local adapter. Run with the interpreter containing the producer's packages."""

import hashlib
import json
import os
import sys
import tempfile
import traceback
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import asdict, replace
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=8)
def load_recipe(script, name):
    from kara_previwer.templates import load_templates

    return load_templates([script]).get(name)


@lru_cache(maxsize=4)
def load_song(krc, midi, offset_ms, colors, wavetone, track_style=()):
    from namioto.karaoke.song_input import build_song

    from kara_previwer.timing import template_song

    timing = build_song(Path(krc).read_text(), Path(midi).read_bytes(), wavetone=wavetone)
    return template_song(timing, offset_ms=offset_ms, colors=dict(colors), track_style=dict(track_style))


@lru_cache(maxsize=4)
def load_timing_directory(directory):
    from kara_previwer.timing import load_timing_directory as read_timing_directory

    return read_timing_directory(directory)


@lru_cache(maxsize=4)
def load_project_song(path, offset_ms, harmony_tracks):
    from kara_previwer.timing import load_project_song as read_project_song

    return read_project_song(path, offset_ms=offset_ms, harmony_tracks=harmony_tracks)


DEFAULT_OFFSET_MS = -100


def timing_key(job):
    if "project" in job:
        return (job["project"], job.get("offset_ms", DEFAULT_OFFSET_MS), job.get("harmony_tracks", ""))
    if "song_input" in job:
        return (job["song_input"],)
    return (
        job["krc"],
        job["midi"],
        job.get("offset_ms", DEFAULT_OFFSET_MS),
        tuple(sorted((int(k), v) for k, v in job.get("colors", {}).items())),
        job.get("wavetone", False),
        tuple(sorted((int(k), v) for k, v in job.get("track_style", {}).items())),
    )


# One immutable whole-song scene per scene worker. Keep the editing worker free for
# first paints, descriptions, and new designs while this scene is being built.
_scene_key = None
_scene = None
_prepared = None


def build_scene(recipe, song, values, edits=None):
    scene = recipe.build(song, values)
    if edits:
        from kara_previwer.components import ReviewedScene

        return ReviewedScene(scene, edits, values)
    return scene


def compiler_stamp(package_file):
    root = Path(package_file).parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.suffix in {".py", ".so", ".pyd", ".dll", ".dylib", ".wasm", ".mjs"}:
            digest.update(path.relative_to(root).as_posix().encode())
            with path.open("rb") as stream:
                digest.update(hashlib.file_digest(stream, "sha256").digest())
    return digest.hexdigest()


def shared_scene(job, recipe, song, values, timing, edits):
    global _scene_key, _scene, _prepared
    key = (
        job["script"],
        job["template"],
        job.get("compiler_stamp"),
        timing,
        tuple(sorted(values.items())),
        tuple(sorted(edits.items())),
    )
    if key != _scene_key:
        if job.get("cached_only"):
            return None, None
        if _prepared is not None:
            _prepared.close()
        built = build_scene(recipe, song, values, edits)
        prep = built.prepare()
        _scene_key, _scene, _prepared = key, built, prep
    return _scene, _prepared


def material_fields(scene, fields, values):
    from kara_templater import Color

    from kara_previwer.font_sizes import is_body_size

    inputs = scene.material_inputs()
    names = []
    for field in fields:
        if is_body_size(field.name, field.kind):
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
    return f"assets/{key}.font"


def font_layers(draws):
    """Yield the text-bearing layers in portable scene order, including nested groups."""
    for draw in draws:
        for kind in ("track", "text"):
            if kind in draw:
                yield kind, draw[kind]
        if "group" in draw:
            yield from font_layers(draw["group"]["draws"])


def export_with_reviewed_fonts(scene, reviewed, output, fps):
    from kara_templater import FontSource, compile_hook

    payload = scene.to_portable()
    for (kind, layer), saved in zip(font_layers(payload["draws"]), reviewed["layers"], strict=True):
        if kind != saved["kind"]:
            raise ValueError("Reviewed font layers differ from the template")
        layer.update(saved["stacks"])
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


def run(job, *, prepared_song=None):
    recipe = load_recipe(job["script"], job["template"])
    if not recipe.semantic or "hook" not in recipe.formats:
        raise ValueError("review requires a recipe registered with semantic=True and Hook support")
    supplied = job.get("values", {})
    defaults = job.get("component_defaults", {})
    edits = {key: supplied[key] for key in defaults if key in supplied and supplied[key] != defaults[key]}
    recipe_values = {key: value for key, value in supplied.items() if key not in defaults}
    if job.get("describe"):
        from kara_previwer.font_sizes import MIN_BODY_SIZE, is_body_size

        for field in recipe.parameters:
            if is_body_size(field.name, field.kind):
                recipe_values.setdefault(field.name, max(MIN_BODY_SIZE, field.default))
    values = recipe.resolve(recipe_values)
    timing = timing_key(job)
    if prepared_song is not None:
        song = prepared_song
    elif "project" in job:
        song = load_project_song(*timing)
    elif "song_input" in job:
        song = load_timing_directory(job["song_input"])
    else:
        song = load_song(*timing)
    if name := job.get("measure_size"):
        from kara_previwer.components import inspect_components
        from kara_previwer.font_sizes import maximum_body_size

        base = None if name in values else recipe.build(song, values).to_portable()

        def scene_at(size):
            if base is None:
                trial = recipe.resolve({**values, name: size})
                payload = recipe.build(song, trial).to_portable()
                inspect_components(payload, edits, trial)
            else:
                payload = deepcopy(base)
                inspect_components(payload, {**edits, name: size}, values)
            return payload

        return {"maximum": maximum_body_size(name, scene_at)}
    if job.get("describe"):
        import kara_templater

        from kara_previwer.components import inspect_components
        from kara_previwer.templates import parameter_value

        scene = build_scene(recipe, song, values)
        controls = inspect_components(scene.to_portable(), {}, values)
        component_defaults = {f.name: f.default for f in controls.fields}
        component_defaults.update(controls.source_sizes)
        selected = {f.name: parameter_value(f, supplied.get(f.name, f.default)) for f in controls.fields}
        parameters = [asdict(field) for field in (*recipe.parameters, *controls.fields)]
        for field in parameters:
            if is_body_size(field["name"], field["kind"]):
                field.update(low=MIN_BODY_SIZE, default=max(MIN_BODY_SIZE, field["default"]), high=None)
        return {
            "continuous_resources": True,
            "parameters": parameters,
            "values": {**values, **selected},
            "component_defaults": component_defaults,
            "component_groups": controls.groups,
            "visible_when": controls.visible_when,
            "material_fields_allowed": recipe.validate is None and any(
                field.kind in ("color", "int", "float") for field in recipe.parameters
            ),
            "compiler_stamp": compiler_stamp(kara_templater.__file__),
        }
    resolved = {**values, **defaults, **edits}
    if job.get("warm"):
        return {}
    if job.get("portable_output"):
        scene = build_scene(recipe, song, values, edits)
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
        return {"values": resolved, "fonts": fonts}
    if job.get("shared_scene"):
        scene, prepared = shared_scene(job, recipe, song, values, timing, edits)
        if prepared is None:
            return {"miss": True}
        if job.get("prepare_scene"):
            return {}
        if job.get("material_fields"):
            return {"material_fields": material_fields(scene, recipe.parameters, values)}
    else:
        if "duration" in job:
            song = replace(
                song, preview_interval=(job["start"], job["start"] + job["duration"])
            )
        scene = build_scene(recipe, song, values, edits)
        prepared = None
    if job.get("reviewed_fonts") is not None:
        export_with_reviewed_fonts(scene, job["reviewed_fonts"], job["output"], job["fps"])
        return {"values": resolved}
    _export_scene(
        scene,
        prepared,
        job["output"],
        fps=job["fps"],
        start=job.get("start", 0),
        duration=job.get("duration"),
        resources_output=bool(job.get("resources_output")),
    )
    return {"values": resolved}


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


def cold_project_song(job):
    """Overlap project parsing with importing the template in a fresh compiler."""
    import pickle
    import subprocess

    from kara_previwer.timing import project_song

    path, offset, harmony = timing_key(job)
    try:
        process = subprocess.Popen([sys.executable, __file__, "--read-project", path],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError:
        return load_project_song(path, offset, harmony)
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
    return project_song(pickle.loads(payload), offset, harmony)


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
        if "project" in job and "kara_templater" not in sys.modules:
            return run(job, prepared_song=cold_project_song(job))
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
        track_producer_modules(watched)
        print(json.dumps(result), flush=True)
