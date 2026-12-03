"""Publish immutable assets. All paths here are supplied by the local Agent CLI."""

import atexit
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from threading import Lock, Thread

from .font_sizes import MIN_BODY_SIZE, is_body_size, size_names
from .hook import unpack

SONG_INPUT_FILES = ("lyrics.krc", "vocal.mid", "song.json")
LEGACY_SONG_FIELDS = ("krc", "midi", "wavetone", "offset_ms", "track_style", "colors")
# Editable windows are regenerated when the Hook exporter changes its packing.
_HOOK_CACHE_VERSION = 8


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def store_song_input(source: Path, assets: Path) -> str:
    """Copy the Namioto handoff as one immutable, content-addressed directory."""
    with tempfile.TemporaryDirectory(dir=assets) as tmp:
        staged = Path(tmp) / "song"
        staged.mkdir()
        for name in SONG_INPUT_FILES:
            shutil.copyfile(source / name, staged / name)
        key = hashlib.sha256(
            "".join(digest(staged / name) for name in SONG_INPUT_FILES).encode()
        ).hexdigest()
        target = assets / key
        try:
            staged.rename(target)
        except OSError:
            if not target.is_dir():
                raise
    return f"assets/{key}"


def check_media(path, role, clip):
    supported = {
        "background": {".jpg", ".jpeg", ".png", ".webp"},
        "audio": {".m4a", ".ogg", ".mp3", ".wav", ".webm", ".mp4"},
        "fallback": {".webm", ".mp4"},
    }
    if path.suffix.lower() not in supported[role]:
        raise ValueError(f"unsupported {role} file type")
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height:format=duration",
            "-of",
            "json",
            str(path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if probe.returncode:
        raise ValueError(f"unreadable {role}: {probe.stderr.strip()}")
    metadata = json.loads(probe.stdout)
    stream_type = "audio" if role == "audio" else "video"
    stream = next(
        (s for s in metadata["streams"] if s["codec_type"] == stream_type), None
    )
    if not stream:
        raise ValueError(f"{role} has no {stream_type} stream")
    if (
        role != "audio"
        and stream["width"] * clip["height"] != stream["height"] * clip["width"]
    ):
        raise ValueError(f"{role} and preview must have the same aspect ratio")
    if role != "background":
        duration = float(metadata["format"].get("duration", 0))
        if (
            not math.isfinite(duration)
            or abs(duration - clip["duration"]) > 1 / clip["fps"]
        ):
            raise ValueError(f"{role} must be trimmed to the declared clip duration")


def editing_clip(proposal, values):
    """Keep the published whole-song hook seekable and compile edits near the playhead."""
    clip = proposal["clip"]
    width = clip.get("edit_segment_frames")
    if width and cache_values(proposal, values) != cache_values(proposal, proposal["values"]):
        return {**clip, "segment_frames": width}
    return clip


def segment_clip(clip, frame):
    """Map a media frame number to its preview window, including a partial final window."""
    count = math.ceil(clip["duration"] * clip["fps"])
    if type(frame) is not int or not 0 <= frame < count:
        raise ValueError("frame outside timeline")
    width = clip.get("segment_frames")
    if width is None:
        return clip
    if type(width) is not int or width < 1:
        raise ValueError("segment_frames must be a positive integer")
    first = frame // width * width
    offset = first / clip["fps"]
    duration = min(width, count - first) / clip["fps"]
    if clip.get("continuous") and first + width >= count:
        duration = clip["duration"] - offset
    return {
        **clip,
        "start": clip["start"] + offset,
        "duration": duration,
        "media_offset": offset,
    }


def prepare(session, manifest, inherited=None):
    proposal = json.loads(manifest.read_text())
    if "favorite" in proposal:
        from .preferences import Preferences

        prefs = Preferences()
        directory, meta = prefs.lookup(proposal.pop("favorite"))
        compiler = proposal["compiler"]
        compiler["script"] = str(directory / "template.py")
        compiler["resources"] = {
            name: str(directory / name) for name in meta.get("resources", [])
        }
        compiler["dependencies"] = meta.get("dependencies", [])
        proposal.update(
            template=meta["template"],
            fonts=meta.get("fonts", {}),
            faces=meta.get("faces", {}),
            percent_of=meta.get("percent_of", {}),
            values={**meta["values"], **proposal.get("values", {})},
        )
    if not proposal.get("template") or proposal["template"] == "default":
        raise ValueError("review requires an external template")
    if {
        "config", "material_fields", "material_fields_allowed", "compiler_stamp", "portable", "component_fields", "size_fields",
    } & proposal.keys():
        raise ValueError("preview bindings and config are generated from the selected template")
    if "compiler" not in proposal and proposal.get("parameters"):
        raise ValueError("editable parameters require a compiler")
    fields = proposal.setdefault("parameters", [])
    proposal.setdefault("values", {f["name"]: f["default"] for f in fields})
    names = [f["name"] for f in fields]
    if len(set(names)) != len(names):
        raise ValueError("duplicate parameter")
    clip = proposal["clip"]
    fps = clip["fps"]
    if type(fps) != int or not 1 <= fps <= 240:
        raise ValueError("invalid frame rate")
    if (
        not all(math.isfinite(clip[k]) for k in ("start", "duration"))
        or clip["start"] < 0
        or clip["duration"] <= 0
    ):
        raise ValueError("invalid clip interval")
    if not all(
        type(clip.get(k)) == int and 0 < clip[k] <= 8192 for k in ("width", "height")
    ) or not clip.get("id"):
        raise ValueError("clip needs a name and valid preview dimensions")
    if type(clip.get("continuous", False)) is not bool:
        raise ValueError("clip.continuous must be a boolean")
    entry = clip.get("entry_frame", 0)
    if "compiler" in proposal and "segment_frames" not in clip and clip["duration"] > 8:
        clip["edit_segment_frames"] = fps * 2
    if "segment_frames" in clip and ("compiler" not in proposal or "fallback" in clip):
        raise ValueError("segmented review requires compiler-generated previews")
    directory = session.root / "assets"
    directory.mkdir(exist_ok=True)

    def store_file(value, *, hook=False):
        path = (manifest.parent / value).resolve(strict=True)
        key = digest(path)
        target = directory / (key if hook else key + path.suffix.lower())
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=directory) as tmp:
                staging = Path(tmp) / "asset"
                if hook:
                    staging.mkdir()
                    unpack(path, staging)
                else:
                    shutil.copyfile(path, staging)
                try:
                    os.rename(staging, target)
                except OSError:
                    if not target.exists():
                        raise
        return "assets/" + target.name

    for key in ("audio", "background", "fallback"):
        if key == "fallback" and key not in clip:
            continue
        clip[key] = store_file(clip[key])
        check_media(session.root / clip[key], key, clip)
        if key == "audio" and clip.get("motion"):
            check_media(session.root / clip[key], "fallback", clip)
    if "compiler" in proposal:
        config = proposal.pop("compiler")
        config["template"] = proposal["template"]
        config["python"] = str((manifest.parent / config["python"]).absolute())
        config["script"] = store_file(config["script"])
        if "project" in config:
            if any(name in config for name in ("song_input", "krc", "midi", "wavetone", "track_style", "colors")):
                raise ValueError("compiler.project supplies the saved lyrics and notes")
            config["project"] = store_file(config["project"])
        elif "song_input" in config:
            if any(name in config for name in LEGACY_SONG_FIELDS):
                raise ValueError("compiler.song_input supplies the KRC, MIDI and timing settings")
            config["song_input"] = store_song_input(manifest.parent / config["song_input"], directory)
        else:
            for name in ("krc", "midi"):
                config[name] = store_file(config[name])
        resources = config.pop("resources", {})
        if resources:
            stored = {}
            for name, value in resources.items():
                path = Path(name)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or path == Path(".")
                    or path.parts[0] in {"template.py", "template.json"}
                ):
                    raise ValueError("invalid recipe resource path")
                stored[name] = store_file(value)
            key = hashlib.sha256(
                json.dumps([config["script"], stored], sort_keys=True).encode()
            ).hexdigest()
            target = directory / key
            if not target.exists():
                with tempfile.TemporaryDirectory(dir=directory) as tmp:
                    tree = Path(tmp) / "recipe"
                    tree.mkdir()
                    shutil.copyfile(
                        session.root / config["script"], tree / "template.py"
                    )
                    for name, value in stored.items():
                        destination = tree / name
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(session.root / value, destination)
                    try:
                        tree.rename(target)
                    except OSError:
                        if not target.is_dir():
                            raise
            config.update(script=f"assets/{key}/template.py", resources=list(stored))
        local = resolve_config(session.root, config)
        schema = compile_job(local, describe=True)
        local["component_defaults"] = schema.get("component_defaults", {})
        choices = {k: v for k, v in (inherited or {}).items() if k in schema["values"]}
        choices.update(proposal.get("values", {}))
        if choices:
            schema.update(compile_job(local, describe=True, values=choices))
        config["component_defaults"] = local["component_defaults"] = schema.pop("component_defaults", {})
        proposal["component_fields"] = list(config["component_defaults"])
        groups = proposal.setdefault("groups", {})
        grouped = {key for keys in groups.values() for key in keys}
        for title, keys in schema.pop("component_groups", {}).items():
            groups.setdefault(title, []).extend(key for key in keys if key not in grouped)
        configs = session.root / "configs"
        configs.mkdir(exist_ok=True)
        content = json.dumps(config, sort_keys=True)
        key = hashlib.sha256(content.encode()).hexdigest()
        with tempfile.NamedTemporaryFile(dir=configs, mode="w", delete=False) as f:
            f.write(content)
        os.replace(f.name, configs / key)
        proposal["config"] = key
        supports_continuous = schema.pop("continuous_resources", True)
        if clip.get("continuous") and not supports_continuous:
            raise ValueError("continuous preview requires a kara-templater build with continuous Hook support")
        clip["continuous"] = supports_continuous
        window = segment_clip(clip, entry)
        proposal.update(schema)
        update_size_fields(session, proposal)
        if proposal.pop("material_fields_allowed", False):
            proposal.update(compile_job(
                local, material_fields=True, values=proposal["values"], shared_scene="preview",
            ))
        proposal["portable"] = portable_bundle(session, proposal, proposal["values"])
        proposal["hook"] = compiled(
            session, {**proposal, "clip": window}, proposal["values"]
        )
    else:
        window = segment_clip(clip, entry)
        proposal["hook"] = store_file(proposal["hook"], hook=True)
    for preset in proposal.get("presets", []):
        validate_selection(session, proposal, {**proposal.get("values", {}), **preset["values"]})
    directory = session.root / proposal["hook"]
    metadata = json.loads((directory / "textures.json").read_text())
    if "time" in metadata:
        timeline = metadata["time"]
        # Standalone Hooks store interval bounds in the GPU float32 texture.
        def shader_time(seconds):
            return struct.unpack("=f", struct.pack("=f", seconds))[0]

        if (timeline.get("version") != 1 or shader_time(timeline["start"]) != shader_time(window["start"])
                or shader_time(timeline["end"]) < shader_time(window["start"] + window["duration"])):
            raise ValueError("continuous hook clock differs from the clip interval")
        clip["continuous"] = True
        return proposal
    if clip.get("continuous"):
        raise ValueError("continuous preview requires a continuous-time Hook")
    if abs(clip["start"] * fps - round(clip["start"] * fps)) > 1e-7:
        raise ValueError("clip start must be frame aligned")
    rate, first, count = metadata["clock"]
    if (rate, first) != (fps, round(window["start"] * fps)):
        raise ValueError("hook clock differs from the clip start or frame rate")
    if count < math.ceil(window["duration"] * fps - 1e-8):
        raise ValueError("hook ends before the clip")
    return proposal


_workers = {}
_worker_locks = {None: Lock(), "preview": Lock(), "lookahead": Lock(), "native": Lock(), "metadata": Lock()}
_ready_scenes = {}


@atexit.register
def stop_workers():
    for process in _workers.values():
        process.terminate()


def compile_job(config, *, worker=None, **options):
    interpreter = config["python"]
    shared_scene = options.get("shared_scene")
    lane = worker or shared_scene
    key = (interpreter, lane)
    lock = _worker_locks[lane]
    scene_key = (
        json.dumps([config, options["values"]], sort_keys=True)
        if shared_scene else None
    )
    cached_only = options.get("cached_only", False)
    prepare_scene = options.get("prepare_scene", False)
    if cached_only and _ready_scenes.get(key) != scene_key:
        return {"miss": True}
    if not lock.acquire(blocking=not (cached_only or prepare_scene)):
        return {"miss": True}
    try:
        while True:
            process = _workers.get(key)
            if process is None or process.poll() is not None:
                _ready_scenes.pop(key, None)
                if options.get("cached_only"):
                    return {"miss": True}
                process = subprocess.Popen(
                    [interpreter, "-u", str(Path(__file__).with_name("compiler.py"))],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                )
                _workers[key] = process
            if prepare_scene and _ready_scenes.get(key) == scene_key:
                return {}
            stdin, stdout = process.stdin, process.stdout
            assert stdin is not None and stdout is not None
            stdin.write(json.dumps({**config, **options}) + "\n")
            stdin.flush()
            line = stdout.readline()
            if not line:
                raise ValueError("template compiler stopped")
            message = json.loads(line)
            if not message.get("restart"):
                break
            process.wait()
        if "error" in message:
            raise ValueError(message["error"][-2000:])
        if shared_scene and not message["result"].get("miss"):
            _ready_scenes[key] = scene_key
        return message["result"]
    finally:
        lock.release()


@lru_cache(maxsize=128)
def _measure_size(config, name, settings):
    return compile_job(json.loads(config), worker="metadata", measure_size=name,
                       values=json.loads(settings))["maximum"]


def size_limits(session, proposal, values):
    names = size_names(proposal.get("parameters", []))
    if not names:
        return {}
    config = json.dumps(local_config(session, proposal), sort_keys=True)
    settings = cache_values(proposal, values)
    return {
        name: _measure_size(config, name, json.dumps(
            {k: v for k, v in settings.items() if k != name}, sort_keys=True,
        ))
        for name in names
    }


def validate_selection(session, proposal, values):
    validate_values(proposal, values)
    limits = size_limits(session, proposal, values)
    for name, maximum in limits.items():
        if maximum is None:
            raise ValueError(f"{name}：当前字体和歌词在 50 px 时已超出排版区域")
        if values[name] > maximum:
            raise ValueError(f"{name}：当前排版最大字号为 {maximum} px")
    return limits


def update_size_fields(session, proposal):
    limits = validate_selection(session, proposal, proposal["values"])
    proposal["parameters"] = [
        {**field, "low": MIN_BODY_SIZE, "high": limits[field["name"]], "step": 1} if field["name"] in limits else field
        for field in proposal["parameters"]
    ]


def complete_review_values(proposal, supplied):
    """Older API clients send only the recipe fields. Use the published component settings."""
    values = {key: proposal["values"][key] for key in proposal.get("component_fields", ())}
    values.update(supplied)
    return values


def validate_values(proposal, values):
    fields = {f["name"]: f for f in proposal.get("parameters", [])}
    if set(values) != set(fields):
        raise ValueError("incomplete or unknown parameters")
    for name, value in values.items():
        field = fields[name]
        match field["kind"]:
            case "color":
                valid = isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{6}", value)
            case "float" | "int":
                types = (int,) if field["kind"] == "int" else (int, float)
                valid = type(value) in types and math.isfinite(value)
                if valid and is_body_size(name, field["kind"]):
                    if value < MIN_BODY_SIZE:
                        raise ValueError(f"{name}：正文字号最小为 {MIN_BODY_SIZE} px")
                elif valid:
                    valid = field["low"] <= value <= field["high"]
            case "bool":
                valid = type(value) is bool
            case "choice":
                valid = value in field["choices"]
            case "text":
                valid = isinstance(value, str)
            case _:
                valid = False
        if not valid:
            raise ValueError(f"invalid value for {name}")


def local_config(session, proposal):
    config = json.loads((session.root / "configs" / proposal["config"]).read_text())
    return resolve_config(session.root, config)


def resolve_config(root, config):
    if "project" in config:
        paths = ("script", "project")
    elif "song_input" in config:
        paths = ("script", "song_input")
    else:
        paths = ("script", "krc", "midi")
    return {**config, **{name: str(root / config[name]) for name in paths}}


def lyrics_path(config) -> Path:
    if "song_input" in config:
        return Path(config["song_input"]) / "lyrics.krc"
    return Path(config["krc"])


def _prepare_preview_scene(config, job):
    try:
        compile_job(config, shared_scene="preview", prepare_scene=True, **job)
    except (OSError, ValueError):
        # Individual window requests still compile and report template errors.
        pass


def _export_window(config, clip, values, output, *, prefetch):
    job = {
        "values": values,
        "fps": clip["fps"],
        "start": clip["start"],
        "duration": clip["duration"],
        "output": str(output),
        "resources_output": True,
    }
    if "segment_frames" in clip:
        result = compile_job(config, **job, shared_scene="preview", cached_only=True)
        if result.get("miss"):
            if prefetch:
                Thread(target=_prepare_preview_scene, args=(config, job), daemon=True).start()
            compile_job(config, **job, worker="lookahead" if prefetch else None)
    else:
        compile_job(config, **job)


def cache_values(proposal, values):
    materials = proposal.get("material_fields", ())
    if not materials:
        return values
    sizes = size_names(proposal.get("parameters", []))
    return {**values, **{name: proposal["values"][name] for name in materials if name not in sizes}}


def resource_path(proposal, values):
    clip = proposal["clip"]
    options = {"values": cache_values(proposal, values), "fps": clip["fps"]}
    if clip.get("continuous"):
        options["continuous"] = True
    if "compiler_stamp" in proposal:
        options["compiler_stamp"] = proposal["compiler_stamp"]
    digest_hex = hashlib.sha256(json.dumps(
        [_HOOK_CACHE_VERSION, proposal["config"], options, clip["start"], clip["duration"]],
        sort_keys=True,
    ).encode()).hexdigest()
    return "assets/" + digest_hex


def portable_bundle(session, proposal, values):
    """Export a browser-compilable portable_scene JSON + content-addressed font files."""
    config = local_config(session, proposal)
    if "compiler_stamp" in proposal:
        config["compiler_stamp"] = proposal["compiler_stamp"]
    cached_vals = cache_values(proposal, values)
    key = hashlib.sha256(
        json.dumps(
            [_HOOK_CACHE_VERSION, "portable", proposal["config"], cached_vals, proposal.get("compiler_stamp")],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    assets = session.root / "assets"
    assets.mkdir(exist_ok=True)
    scene_file = assets / f"{key}.scene.json"
    manifest_file = assets / f"{key}.portable.json"
    if manifest_file.is_file() and scene_file.is_file():
        return json.loads(manifest_file.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(dir=assets) as tmp:
        staged_scene = Path(tmp) / "scene.json"
        result = compile_job(
            config,
            worker="metadata",
            values=cached_vals,
            portable_output=str(staged_scene),
            font_dir=str(assets),
        )
        try:
            os.replace(staged_scene, scene_file)
        except OSError:
            if not scene_file.is_file():
                raise
        bundle = {"scene": f"assets/{scene_file.name}", "fonts": result["fonts"]}
        staged_manifest = Path(tmp) / "portable.json"
        staged_manifest.write_text(json.dumps(bundle), encoding="utf-8")
        try:
            os.replace(staged_manifest, manifest_file)
        except OSError:
            if not manifest_file.is_file():
                raise
    return bundle


def compiled(session, proposal, values, *, prefetch=False):
    """Resolve relative immutable source paths only in the trusted service."""
    config = local_config(session, proposal)
    if "compiler_stamp" in proposal:
        config["compiler_stamp"] = proposal["compiler_stamp"]
    clip = proposal["clip"]
    target = session.root / resource_path(proposal, values)
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            staging = Path(tmp) / "parts"
            _export_window(
                config, clip, cache_values(proposal, values), staging,
                prefetch=prefetch,
            )
            try:
                os.rename(staging, target)
            except OSError:
                if not target.exists():
                    raise
    return "assets/" + target.name


def native_preview(session, proposal, hook, values, *, thumbnail=False):
    import subprocess

    from .hook import repack

    clip = proposal["clip"]
    if not thumbnail and clip.get("fallback") and values == proposal.get("values", {}):
        return clip["fallback"]
    key = hashlib.sha256(
        json.dumps(["candidate-card" if thumbnail else "song-clock", hook, values, clip], sort_keys=True).encode()
    ).hexdigest()
    target = session.root / "assets" / (key + ".webm")
    if not target.exists():
        hook_dir = session.root / hook
        if not hook_dir.is_dir() and "config" in proposal:
            hook = compiled(session, proposal, values)
            hook_dir = session.root / hook
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            directory = Path(tmp)
            source = directory / "scene.hook"
            repack(hook_dir, source, {
                name: values[name] for name in proposal.get("material_fields", ())
            }, source_fps=clip["fps"])
            fps = clip["fps"]
            if clip.get("motion"):
                inputs = [
                    "-ss",
                    str(clip.get("media_offset", 0)),
                    "-i",
                    str(session.root / clip["audio"]),
                ]
                frames = f"fps={fps},format=gbrp"
            else:
                inputs = [
                    "-framerate",
                    str(fps),
                    "-i",
                    str(session.root / clip["background"]),
                ]
                frames = "format=gbrp,loop=-1:1:0"
            scale = ",scale=384:-2" if thumbnail else ""
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-init_hw_device",
                    "vulkan=vk:0",
                    "-filter_hw_device",
                    "vk",
                    *inputs,
                    "-an",
                    "-vf",
                    f"{frames},setpts=N+{round(clip['start'] * fps)},libplacebo=w={clip['width']}:h={clip['height']}:custom_shader_path=scene.hook:format=yuv420p,setpts=PTS-STARTPTS{scale}",
                    "-frames:v",
                    str(math.ceil(clip["fps"] * clip["duration"] - 1e-8)),
                    "-c:v",
                    "libvpx-vp9",
                    "-deadline",
                    "realtime",
                    "-cpu-used",
                    "6",
                    "-crf",
                    "18",
                    "-b:v",
                    "0",
                    "preview.webm",
                ],
                cwd=directory,
                check=True,
                capture_output=True,
            )
            os.replace(directory / "preview.webm", target)
    return "assets/" + target.name
