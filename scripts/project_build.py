"""Build, verify, and clean a vibekara song project."""

import argparse
import hashlib
import json
import math
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from fractions import Fraction
from functools import cached_property
from pathlib import Path

if __package__:
    from .init_project import version_slug
else:
    from init_project import version_slug

ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = Path("build/cache")
EXPORT = ROOT / "skills/vibekara-export/assets"
sys.path.insert(0, str(ROOT / "kara-previwer"))

from kara_previwer import delivery, timing

VERSION_FIELDS = {
    "offset_ms", "fps", "width", "height", "template", "script", "parameters",
    "audio", "offvocal", "bg", "visualizer", "pitch_channel", "vaapi_device",
}
SCENE_OVERRIDES = {"offset_ms", "width", "height", "template", "script", "parameters"}
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
VIDEOS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".mpg", ".mpeg", ".ts", ".m2ts"}
AUDIO = VIDEOS | {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aif", ".aiff", ".wma"}
ENCODERS = {
    "vaapi": ["-c:v", "h264_vaapi", "-qp", "20"],
    "nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"],
    "amf": ["-c:v", "h264_amf", "-quality", "quality", "-b:v", "16M"],
    "qsv": ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "20"],
    "videotoolbox": ["-c:v", "h264_videotoolbox", "-allow_sw", "0", "-b:v", "16M"],
    "libx264": ["-c:v", "libx264", "-preset", "fast", "-crf", "16"],
}
AAC = ["-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart"]
BT709 = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]


def read_object(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise TypeError(f"{path}: expected a JSON object")
    return data


def load_version(path):
    if not path.exists():
        return {}
    config = read_object(path)
    if unknown := config.keys() - VERSION_FIELDS:
        raise ValueError(f"{path}: unknown fields: {', '.join(sorted(unknown))}")
    for name in ("script", "template", "audio", "offvocal", "bg", "vaapi_device"):
        if name in config and (not isinstance(config[name], str) or not config[name].strip()):
            raise ValueError(f"{path}: {name} must be a non-empty string")
    for name in ("offset_ms", "pitch_channel", "width", "height"):
        if name in config and type(config[name]) is not int:
            raise ValueError(f"{path}: {name} must be an integer")
    for name in ("width", "height"):
        if name in config and config[name] <= 0:
            raise ValueError(f"{path}: {name} must be positive")
    if "pitch_channel" in config and not 0 <= config["pitch_channel"] < 16:
        raise ValueError(f"{path}: pitch_channel must be between 0 and 15")
    for name, kind in (("parameters", dict), ("visualizer", bool)):
        if name in config and not isinstance(config[name], kind):
            raise ValueError(f"{path}: {name} must be a JSON {kind.__name__}")
    if "fps" in config:
        delivery.delivery_rate(str(config["fps"]))
    return config


def require_file(path, description):
    if path is None or not path.is_file():
        raise ValueError(f"missing {description}" + (f": {path}" if path is not None else ""))
    return path


@contextmanager
def staged_file(output):
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=output.parent, prefix=f".{output.stem}.", suffix=output.suffix)
    os.close(fd)
    path = Path(name)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


def write_atomically(output, text):
    with staged_file(output) as staged:
        staged.write_text(text, encoding="utf-8", newline="\n")
        os.replace(staged, output)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run_ffmpeg(args, *, cwd=None):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args],
                   cwd=cwd, check=True)


def probe(path):
    output = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        text=True,
    )
    return json.loads(output)


def stream_of(metadata, kind):
    return next((stream for stream in metadata.get("streams", ()) if stream["codec_type"] == kind), None)


def duration_of(metadata, stream):
    for value in (stream.get("duration"), metadata.get("format", {}).get("duration")):
        if value not in (None, "N/A"):
            duration = float(value)
            if math.isfinite(duration) and duration > 0:
                return duration
    raise ValueError("no positive duration")


def vaapi_devices(device):
    if device:
        return [device]
    return [str(path) for path in sorted(Path("/dev/dri").glob("renderD*"))
            if os.access(path, os.R_OK | os.W_OK)]


def vaapi_options(device):
    return ["-init_hw_device", f"vaapi=enc:{device}", "-filter_hw_device", "enc"]


def vulkan_options():
    return ["-init_hw_device", "vulkan=vk", "-filter_hw_device", "vk"]


def select_encoder(requested, device):
    if requested == "vaapi":
        devices = vaapi_devices(device)
        if not devices:
            raise ValueError("no VAAPI render device found; set vaapi_device or use another encoder")
        return requested, devices[0]
    if requested != "auto":
        return requested, None

    output = subprocess.check_output(["ffmpeg", "-hide_banner", "-encoders"], text=True, timeout=15)
    available = {fields[1] for line in output.splitlines()
                 if line.startswith(" V") and len(fields := line.split()) > 1}
    candidates = []
    if sys.platform == "darwin":
        candidates.append(("videotoolbox", None))
    elif sys.platform.startswith("linux") or sys.platform == "win32":
        if __package__:
            from .setup import gpu_vendors
        else:
            from setup import gpu_vendors
        try:
            vendors = gpu_vendors()
        except (OSError, subprocess.SubprocessError):
            vendors = set()
        if "10de" in vendors or any(Path("/dev").glob("nvidia[0-9]*")):
            candidates.append(("nvenc", None))
        if sys.platform.startswith("linux"):
            candidates.extend(("vaapi", path) for path in vaapi_devices(device))
        elif "1002" in vendors:
            candidates.append(("amf", None))
        if "8086" in vendors:
            candidates.append(("qsv", None))
    for encoder, path in candidates:
        if ENCODERS[encoder][1] not in available:
            continue
        device_args = vaapi_options(path) if path else vulkan_options()
        filters = "libplacebo=format=nv12"
        if path:
            filters += ",format=nv12,hwupload"
        try:
            result = subprocess.run(
                ["ffmpeg", "-v", "error", "-nostdin", *device_args,
                 "-f", "lavfi", "-i", "color=size=128x128", "-vf", filters,
                 "-frames:v", "1", *ENCODERS[encoder], "-f", "null", "-"],
                check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
            )
        except subprocess.TimeoutExpired:
            continue
        if result.returncode == 0:
            return encoder, path
    return "libx264", None


class Project:
    def __init__(self, root, version="", *, fps=None, offset_ms=None, channel=None,
                 encoder="auto", vaapi_device=None, force=False):
        self.root = root.expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError(f"project directory does not exist: {self.root}")
        self.version = version
        scope = Path("versions") / version_slug(version) if version else Path()
        self.local = self.root / scope
        if not self.local.is_dir():
            raise ValueError(f"version directory does not exist: {self.local}")
        self.scopes = (self.local, self.root) if version else (self.root,)
        self.cache = self.root / CACHE_DIR / scope
        self.dist = self.root / "dist" / scope
        self.version_file = self.local / "version.json" if version else None
        self.config = load_version(self.version_file) if self.version_file else {}
        self.approved = self.nearest("approved/accepted.json")
        self.accepted = read_object(self.approved) if self.approved else {}
        self.accepted_config = self.accepted.get("config", {})
        self.accepted_script = self.approved.parent / self.accepted_config["script"] if self.approved else None
        self.song = self.nearest("song.nto")
        rate = self.config.get("fps", fps if fps is not None else self.accepted.get("fps", 60))
        self.rate = delivery.delivery_rate(str(rate))
        # Snapshots store fractional rates as floats; recover a usable FFmpeg ratio.
        self.fps = str(Fraction(str(rate)).limit_denominator(1_000_000))
        self.width, self.height = self.config.get("width", 1920), self.config.get("height", 1080)
        self.accepted_offset = self.accepted_config.get("offset_ms", timing.DEFAULT_OFFSET_MS)
        self.offset_ms = self.config.get("offset_ms", self.accepted_offset if offset_ms is None else offset_ms)
        self.channel = self.config.get("pitch_channel", 0) if channel is None else channel
        self.requested_encoder = encoder
        self.vaapi_device = vaapi_device or self.config.get("vaapi_device")
        self.force = force

    def nearest(self, name):
        return next((scope / name for scope in self.scopes if (scope / name).is_file()), None)

    def media(self, name, suffixes):
        for scope in self.scopes:
            for path in sorted((scope / "media").glob(f"{name}.*")):
                if path.is_file() and path.suffix.lower() in suffixes:
                    return path
        return None

    def override_path(self, field):
        return self.local / Path(self.config[field]).expanduser()

    def audio(self, field):
        if field in self.config:
            return require_file(self.override_path(field), field)
        return self.media("origin" if field == "audio" else field, AUDIO)

    def background(self):
        if "bg" in self.config:
            return require_file(self.override_path("bg"), "bg")
        return self.media("clean", VIDEOS | IMAGES) or self.media("cover", IMAGES)

    @cached_property
    def encoder(self):
        return select_encoder(self.requested_encoder, self.vaapi_device)

    def scene_script(self):
        if "script" in self.config:
            return require_file(self.override_path("script"), "template script")
        if self.approved:
            local_script = self.local / "template.py"
            if self.version and self.approved.parent.parent != self.local and local_script.is_file():
                return local_script
            return self.accepted_script
        return self.nearest("template.py") or EXPORT / "template.py"

    def scene_inputs(self):
        song = require_file(self.song, "song.nto")
        script = require_file(self.scene_script(), "template script")
        inputs = [song, script]
        if self.approved:
            inputs.append(self.approved)
            if script == self.accepted_script:
                inputs.extend(script.parent / name for name in self.accepted_config.get("resources", ()))
        inputs.extend(path for path in (script.parent / "template").rglob("*") if path.is_file())
        return inputs

    def scene_parameters(self):
        return {
            "fps": self.fps, "offset_ms": self.offset_ms, "width": self.width, "height": self.height,
            "template": self.config.get("template", self.accepted_config.get("template")),
            "values": {**self.accepted.get("values", {}), **self.config.get("parameters", {})},
        }

    def build_scene(self):
        from kara_previwer import templates

        script = self.scene_script()
        registry = templates.load_templates([script])
        name = self.config.get("template") or self.accepted_config.get("template")
        if "template" not in self.config and script != self.accepted_script and name not in registry.templates:
            name = next(iter(registry.templates)) if len(registry.templates) == 1 else "basic"
        recipe = registry.get(name)
        values = self.scene_parameters()["values"]
        document = timing.load_nto(self.song, offset_ms=self.offset_ms, width=self.width, height=self.height)
        scene = recipe.build(document, recipe.resolve(values))
        scene.fps = self.rate
        return scene

    def file_stamp(self, path, *, destination=None):
        info = path.stat()
        path = destination if destination is not None else path
        try:
            name = Path(os.path.relpath(path, self.root)).as_posix()
        except ValueError:  # Windows inputs can be on a different drive.
            name = path.as_posix()
        return [name, info.st_size, info.st_mtime_ns]

    def produce(self, target, output, inputs, parameters, build, *, shared=False):
        inputs = [*inputs, Path(__file__).resolve()]
        if not shared and self.version_file and self.version_file.is_file():
            inputs.append(self.version_file)
        key = "dist" if shared else self.version or "main"
        stamp = self.root / CACHE_DIR / ".stamps" / f"{key}.{target}.json"

        def input_stamps():
            return [self.file_stamp(path) for path in sorted(set(inputs))]

        request = {"inputs": input_stamps(), "parameters": parameters}
        if not self.force and output.is_file() and stamp.is_file():
            try:
                cached = read_object(stamp)
            except (TypeError, ValueError):
                cached = None
            if cached == {**request, "output": self.file_stamp(output)}:
                print(f"up to date: {output}", file=sys.stderr)
                return output
        with staged_file(output) as staged:
            build(staged)
            if not staged.stat().st_size and target != "checksums":
                raise ValueError(f"build produced an empty file: {output}")
            if request["inputs"] != input_stamps():
                raise ValueError(f"inputs changed while building {output}; run the command again")
            result = {**request, "output": self.file_stamp(staged, destination=output)}
            os.replace(staged, output)
        write_atomically(stamp, json.dumps(result) + "\n")
        return output

    def hook(self):
        inputs = self.scene_inputs()
        rebuild = False
        if (
            self.approved and not SCENE_OVERRIDES.intersection(self.config)
            and self.scene_script() == self.accepted_script
            and self.offset_ms == self.accepted_offset
            and self.rate == delivery.delivery_rate(str(self.accepted["fps"]))
            and not (self.version and self.song.parent == self.local and self.approved.parent.parent != self.local)
        ):
            snapshot_song = require_file(self.approved.parent / self.accepted_config["project"], "snapshot song.nto")
            rebuild = self.song.samefile(snapshot_song) or self.song.read_bytes() == snapshot_song.read_bytes()
            if rebuild:
                inputs.append(snapshot_song)
                inputs.extend(self.approved.parent / face["path"]
                              for face in self.accepted.get("reviewed_fonts", {}).get("fonts", ()))

        def build(output):
            if rebuild:
                delivery.rebuild(self.approved.parent, output)
            else:
                self.build_scene().export(output)

        return self.produce("hook", self.cache / "lyrics.hook", inputs,
                            {**self.scene_parameters(), "snapshot": rebuild}, build)

    def pitch(self, lyrics=None):
        lyrics = lyrics if lyrics is not None else self.hook()
        program = EXPORT / "midi_visualizer.py"

        def build(output):
            subprocess.run(
                [sys.executable, str(program), str(self.song), str(lyrics), "--out", str(output),
                 "--fps", self.fps, "--offset-ms", str(self.offset_ms), "--channel", str(self.channel)],
                check=True,
            )

        return self.produce("pitch", self.cache / "lyrics-with-pitch.hook", [program, self.song, lyrics],
                            {"fps": self.fps, "offset_ms": self.offset_ms, "channel": self.channel}, build)

    def canvas_filter(self, width, height):
        return (f"fps={self.fps},scale={width}:{height}:force_original_aspect_ratio=decrease:"
                f"force_divisible_by=2,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1")

    def video_input(self, background, *, time=None):
        if background is None:
            source = f"color=c=0x202020:s={self.width}x{self.height}:r={self.fps}"
            return ["-f", "lavfi", "-i", source]
        image = background.suffix.lower() in IMAGES
        if image:
            args = ["-f", "image2", "-loop", "1", "-framerate", self.fps]
        else:
            args = ["-ss", str(time)] if time is not None else []
        return [*args, "-i", str(background)]

    def shader_filter(self, hook, pixel_format):
        # FFmpeg runs from the Hook's directory so only its safe filename is in filter syntax.
        return (f"{self.canvas_filter(self.width, self.height)},libplacebo=custom_shader_path={hook.name}:"
                f"colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv:format={pixel_format}")

    def render(self, kind, hook=None):
        audio = require_file(self.audio("audio"), "media/origin.*")
        background = self.background()
        hook = hook if hook is not None else (self.hook() if kind == "vocal" else self.pitch())
        encoder, device = self.encoder
        filename = "on-vocal.mp4" if kind == "vocal" else "on-vocal-visualizer.mp4"
        inputs = [audio, hook] + ([background] if background is not None else [])

        def build(output):
            device_args = vaapi_options(device) if device else vulkan_options()
            filters = self.shader_filter(hook, "yuv420p" if encoder == "libx264" else "nv12")
            if device:
                filters += ",format=nv12,hwupload"
            run_ffmpeg(
                [*device_args, *self.video_input(background), "-i", str(audio), "-map", "0:v:0",
                 "-map", "1:a:0", "-vf", filters, *ENCODERS[encoder], *BT709, *AAC,
                 "-shortest", str(output)], cwd=hook.parent,
            )

        return self.produce(kind, self.dist / filename, inputs,
                            {"fps": self.fps, "width": self.width, "height": self.height,
                             "encoder": encoder, "device": device}, build)

    def remux(self):
        vocal = require_file(self.dist / "on-vocal.mp4", "on-vocal.mp4; build vocal first")
        audio = require_file(self.audio("offvocal"), "media/offvocal.*")

        def build(output):
            run_ffmpeg(["-i", str(vocal), "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                        "-c:v", "copy", *AAC, str(output)])

        return self.produce("remux", self.dist / "off-vocal.mp4", [vocal, audio], {}, build)

    def sample(self, time):
        background = self.background()
        inputs = self.scene_inputs() + ([background] if background is not None else [])
        label = str(time)
        destination = self.cache / "samples" / f"sample-{label}.png"

        def build(output):
            with staged_file(destination.with_suffix(".hook")) as hook:
                with self.build_scene().prepare() as prepared:
                    hook.write_bytes(prepared.export_hook(start=time, end=time + 1 / self.rate, fps=self.rate))
                run_ffmpeg(
                    [*vulkan_options(), *self.video_input(background, time=time), "-map", "0:v:0",
                     "-vf", self.shader_filter(hook, "rgb24"), "-frames:v", "1",
                     "-update", "1", str(output)], cwd=hook.parent,
                )

        return self.produce(f"sample-{label}", destination, inputs,
                            {**self.scene_parameters(), "time": time}, build)

    def review_video(self):
        clean = require_file(self.media("clean", VIDEOS | IMAGES), "media/clean.*")
        audio = require_file(self.audio("audio"), "media/origin.*")
        # Review requires an exact aspect ratio match. H.264 4:2:0 needs even dimensions.
        divisor = math.gcd(self.width, self.height)
        ratio_width, ratio_height = self.width // divisor, self.height // divisor
        scale = min(divisor, 1280 // ratio_width, 720 // ratio_height)
        scale = max(2, scale - scale % 2)
        width, height = ratio_width * scale, ratio_height * scale
        gop = max(1, int(self.rate / 4))

        def build(output):
            run_ffmpeg([*self.video_input(clean), "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                        "-vf", self.canvas_filter(width, height),
                        "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                        "-g", str(gop), "-bf", "0", "-c:a", "aac", "-b:a", "192k",
                        "-movflags", "+faststart", "-shortest", str(output)])

        return self.produce("review-video", self.cache / "review/review-seek.mp4", [clean, audio],
                            {"fps": self.fps, "width": width, "height": height, "gop": gop}, build)

    def verify(self):
        files = sorted(path for path in self.dist.glob("*.mp4") if path.is_file())
        entries = []
        errors = []
        reference = None
        try:
            metadata = probe(require_file(self.audio("audio"), "media/origin.*"))
            audio = stream_of(metadata, "audio")
            if audio is None:
                raise ValueError("reference has no audio stream")
            reference = duration_of(metadata, audio)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            errors.append(str(error))
        if not files:
            errors.append(f"no MP4 deliveries in {self.dist}")
        tolerance = max(0.1, 2 / self.rate)
        for path in files:
            issues = []
            try:
                metadata = probe(path)
                video = stream_of(metadata, "video")
                audio = stream_of(metadata, "audio")
                if video is None:
                    issues.append("missing video stream")
                else:
                    if (video.get("width"), video.get("height")) != (self.width, self.height):
                        issues.append(f"expected video resolution {self.width}x{self.height}")
                    rate = video.get("avg_frame_rate") or video.get("r_frame_rate")
                    if rate == "0/0":
                        rate = video.get("r_frame_rate")
                    try:
                        matches = Fraction(rate) == Fraction(self.fps)
                    except (TypeError, ValueError, ZeroDivisionError):
                        matches = False
                    if not matches:
                        issues.append(f"expected video frame rate {self.fps}; got {rate}")
                if audio is None:
                    issues.append("missing audio stream")
                for name, stream in (("video", video), ("audio", audio)):
                    if stream is not None and reference is not None:
                        duration = duration_of(metadata, stream)
                        if abs(duration - reference) > tolerance + 1e-9:
                            issues.append(f"{name} duration {duration:g}s differs from reference {reference:g}s")
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                issues.append(str(error))
            entries.append({"file": path.relative_to(self.root).as_posix(), "errors": issues})
        ok = not errors and not any(entry["errors"] for entry in entries)
        print(json.dumps({"ok": ok, "version": self.version, "reference_duration": reference,
                          "files": entries, "errors": errors}, ensure_ascii=False))
        return ok

    def checksums(self):
        dist = self.root / "dist"
        files = sorted((path for path in dist.rglob("*.mp4") if path.is_file()),
                       key=lambda path: path.relative_to(dist).as_posix())

        def build(output):
            output.write_text("".join(f"{digest(path)}  {path.relative_to(dist).as_posix()}\n"
                                      for path in files), encoding="utf-8", newline="\n")

        return self.produce("checksums", dist / "SHA256SUMS", files, {}, build, shared=True)

    def all(self, visualizer):
        lyrics = self.hook()
        self.render("vocal", lyrics)
        if self.audio("offvocal") is not None:
            self.remux()
        if visualizer or self.config.get("visualizer", False):
            self.render("visualizer", self.pitch(lyrics))
        return self.verify()


def clean(root, all_outputs, *, dry_run=False):
    if not root.is_dir():
        raise ValueError(f"project directory does not exist: {root}")
    targets = []
    for relative in (CACHE_DIR, Path("dist")) if all_outputs else (CACHE_DIR,):
        path = root
        for part in relative.parts:
            path /= part
            try:
                info = path.lstat()
            except FileNotFoundError:
                break
            if not stat.S_ISDIR(info.st_mode) or path.is_junction():
                raise ValueError(f"cleanup path must be a local directory: {path}")
        else:
            targets.append(path)
    for path in targets:
        if dry_run:
            print(f"Would remove: {path}")
        else:
            shutil.rmtree(path)
            print(f"Removed: {path}")
    if not targets:
        print("Nothing to clean.")


def force_flag(value):
    value = value.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"", "0", "false", "no", "off"}:
        return False
    raise argparse.ArgumentTypeError("--force-flag expects 1/true/yes/on or 0/false/no/off")


def pitch_channel(value):
    value = value.removeprefix("channel=")
    if not value:
        return None
    channel = int(value)
    if not 0 <= channel < 16:
        raise argparse.ArgumentTypeError("--channel must be between 0 and 15")
    return channel


def sample_time(value):
    time = float(value.removeprefix("t="))
    if not math.isfinite(time) or time < 0:
        raise argparse.ArgumentTypeError("--time must be finite and non-negative")
    return time


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument("--project", type=Path)
    # Windows PowerShell can omit an empty native-command argument.
    common.add_argument("--version", nargs="?", const="")
    common.add_argument("--force", action="store_true")
    common.add_argument("--force-flag", nargs="?", const="", type=force_flag)
    common.add_argument("--fps")
    common.add_argument("--offset-ms", type=int)
    common.add_argument("--encoder", choices=("auto", *ENCODERS))
    common.add_argument("--vaapi-device")
    parser = argparse.ArgumentParser(description=__doc__, parents=[common])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("hook", "pitch", "render", "remux", "sample", "review-video", "verify",
                 "checksums", "all", "all-versions", "clean"):
        command = commands.add_parser(name, parents=[common])
        if name in {"all", "all-versions"}:
            command.add_argument("--visualizer", action="store_true")
        elif name == "render":
            command.add_argument("--kind", choices=("vocal", "visualizer"), required=True)
        elif name == "pitch":
            command.add_argument("--channel", nargs="?", const="", type=pitch_channel)
        elif name == "sample":
            command.add_argument("--time", "--t", type=sample_time, default=12.0)
        elif name == "clean":
            command.add_argument("--all", action="store_true")
            command.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    root = getattr(args, "project", Path(".")).expanduser().resolve()
    version = getattr(args, "version", "")
    force = getattr(args, "force", False) or getattr(args, "force_flag", False)
    try:
        if version:
            version_slug(version)
            if not (root / "versions" / version).is_dir():
                raise ValueError(f"version directory does not exist: {root / 'versions' / version}")
        if args.command == "clean":
            clean(root, args.all, dry_run=args.dry_run)
            return 0
        options = {name: getattr(args, name) for name in ("fps", "offset_ms", "encoder", "vaapi_device", "channel")
                   if hasattr(args, name)}
        if args.command == "all-versions":
            slugs = [""]
            versions = root / "versions"
            if versions.is_dir():
                slugs.extend(path.name for path in sorted(versions.iterdir()) if path.is_dir())
            builds = [Project(root, slug, force=force, **options) for slug in slugs]
            for build in builds:
                if not build.all(args.visualizer):
                    return 1
            builds[0].checksums()
            return 0
        build = Project(root, version, force=force, **options)
        if args.command == "verify":
            return 0 if build.verify() else 1
        if args.command == "all":
            if not build.all(args.visualizer):
                return 1
            build.checksums()
        elif args.command == "render":
            build.render(args.kind)
        elif args.command == "sample":
            build.sample(args.time)
        else:
            getattr(build, args.command.replace("-", "_"))()
    except (OSError, TypeError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
