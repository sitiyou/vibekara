"""Loopback-only review API, replayable events, media and assets."""

import base64
import binascii
import hashlib
import json
import math
import mimetypes
import os
import re
import struct
import subprocess
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from typing import cast
from urllib.parse import parse_qs, urlsplit

from .bundle import (
    compile_job,
    compiled,
    editing_clip,
    local_config,
    native_preview,
    portable_bundle,
    resource_path,
    segment_clip,
    validate_values,
)
from .preferences import Preferences
from .proposals import decorate, reuse, save_package, selected
from .store import MEDIA_ROUTE, Conflict, Session
from .version import backend_fingerprint

# Paused media elements can stop draining an open-ended range for minutes.
MEDIA_RANGE_BYTES = 512 * 1024
MEDIA_EXTENSIONS = {".mp4", ".webm", ".ogg", ".wav", ".m4a", ".mp3"}
WASM_CONTENT_TYPES = {".wasm": "application/wasm", ".mjs": "text/javascript; charset=utf-8"}
FONT_CACHE_SECONDS = 60
FONT_FAMILY_FORMAT = "%{family[0]}\t%{family}\t%{fullname}\t%{postscriptname}\t%{familylang}\t%{lang}\n"
FONT_REGIONS = {
    "JP": "ja", "CN": "zh-CN", "SC": "zh-CN", "TC": "zh-TW", "HK": "zh-HK", "TW": "zh-TW",
    "KR": "ko",
}
CHINESE_LOCALES = ("zh-CN", "zh-SG", "zh-Hans", "zh-TW", "zh-HK", "zh-MO", "zh-Hant")


def group_font_families(listing):
    """Group each installed family once, preferring the font's regional design."""
    cjk = {"ja", "zh", "ko"}
    families = defaultdict(lambda: (set(), set(), set()))
    for row in listing.splitlines():
        name, aliases, full_names, postscript, localized, supported = row.split("\t")
        if name:
            spellings, names, coverage = families[name]
            for font_names in (aliases, full_names, postscript):
                spellings.update(alias for alias in font_names.split(",") if alias)
            names.update(localized.lower().split(","))
            coverage.update(supported.lower().split("|"))

    groups = {key: [] for key in ("ja", "zh", "shared", "other")}
    locales = {}
    for name in sorted(families, key=str.casefold):
        spellings, localized, supported = families[name]
        # Locale-specific families can share the full character set of a collection.
        suffix = name.rsplit(" ", 1)[-1]
        region = FONT_REGIONS.get(suffix)
        if name.startswith("Sarasa "):
            region = {"J": "ja", "CL": "zh-TW", "HC": "zh-HK", "K": "ko"}.get(suffix, region)
        named = {lang.partition("-")[0] for lang in localized} & cjk
        covered = {lang.partition("-")[0] for lang in supported} & cjk
        region_language = region.partition("-")[0] if region else None
        if region_language in covered:
            languages = {region_language}
            locale = region
        elif len(named) == 1:
            languages = named
            locale = None
        else:
            languages = covered
            locale = None

        if {"ja", "zh"} <= languages:
            group, locale = "shared", "zh"
        elif "ja" in languages:
            group, locale = "ja", "ja"
        elif "zh" in languages:
            group = "zh"
            if locale is None:
                locale = next(
                    (tag for evidence in (localized, supported) for tag in CHINESE_LOCALES
                     if tag.lower() in evidence),
                    "zh-CN",
                )
        else:
            group = "other"
            locale = "ko" if "ko" in languages else "en"
        groups[group].append(name)
        for alias in spellings:
            locales.setdefault(alias.lower(), locale)
        locales[name.lower()] = locale
    return {"groups": groups, "locales": locales}


def validate_capture_time(clip, index, time):
    fps = clip["fps"]
    count = math.ceil(clip["duration"] * fps)
    if type(index) != int or not 0 <= index < count:
        raise ValueError("capture frame outside clip")
    start = clip["start"] + index / fps
    if clip.get("continuous"):
        end = clip["start"] + min((index + 1) / fps, clip["duration"])
        if start <= time < end or (index == count - 1 and time == end):
            return
    elif math.isclose(time, start):
        return
    raise ValueError("capture timestamp differs from its frame number")


@lru_cache(maxsize=32)
def candidate_card(root, cache_root, version, direction):
    session = Session(root, cache_root=cache_root)
    revisions = session.state()["revisions"]
    if not 1 <= version <= len(revisions):
        raise ValueError("unknown version")
    proposal = selected(revisions[version - 1], direction)
    clip = proposal["clip"]
    window = segment_clip(clip, clip.get("entry_frame", 0))
    entry = clip.get("entry_frame", 0) / clip["fps"]
    offset = max(window.get("media_offset", 0), entry - 0.5)
    end = window.get("media_offset", 0) + window["duration"]
    offset = max(window.get("media_offset", 0), min(offset, end - 2))
    offset = round(offset * clip["fps"]) / clip["fps"]
    short = {
        **window, "start": clip["start"] + offset, "media_offset": offset,
        "duration": min(3, end - offset),
    }
    preview = {**proposal, "clip": short}
    hook = resource_path(preview, proposal["values"]) if "config" in proposal else proposal["hook"]
    video = native_preview(session, preview, hook, proposal["values"], thumbnail=True)
    video_path = session.asset_path(video)
    poster = video_path.with_suffix(".jpg")
    if not poster.is_file():
        sample = max(0, min(entry - offset, short["duration"] - 1 / clip["fps"]))
        with tempfile.TemporaryDirectory(dir=poster.parent) as folder:
            still = Path(folder) / "poster.jpg"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-nostdin", "-ss", str(sample), "-i", str(video_path),
                 "-frames:v", "1", str(still)],
                check=False, capture_output=True,
            )
            if still.is_file():
                still.replace(poster)
    return {"video": video, "poster": f"cache/{poster.name}"} if poster.is_file() else {"video": video}


def preview_window(session, proposal, values, frame, *, whole=False, presented=None):
    clip = editing_clip(proposal, values)
    window = segment_clip(clip, frame)
    if "segment_frames" in clip and "segment_frames" not in proposal["clip"]:
        if whole:
            return clip
        if presented and "config" in proposal:
            path = resource_path(proposal, values)
            if presented == path and session.asset_path(path).is_dir():
                return clip
    return window


def snapshot(session, data, width, height):
    prefix = "data:image/png;base64,"
    if not isinstance(data, str) or not data.startswith(prefix):
        raise ValueError("PNG capture required")
    raw = base64.b64decode(data[len(prefix) :], validate=True)
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid PNG")
    if len(raw) < 24 or struct.unpack(">II", raw[16:24]) != (width, height):
        raise ValueError("PNG dimensions differ from the capture")
    target = session.root / "assets" / (hashlib.sha256(raw).hexdigest() + ".png")
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
            f.write(raw)
        Path(f.name).replace(target)
    return "assets/" + target.name


def wasm_asset_path(name: str) -> Path:
    from kara_templater import wasm_assets_dir

    return wasm_assets_dir() / name


class ReviewServer(ThreadingHTTPServer):
    def __init__(self, root: Path, port: int, executor: ThreadPoolExecutor):
        self.backend = backend_fingerprint()
        self.scratch = tempfile.TemporaryDirectory(prefix="kara-previwer-")
        super().__init__(("127.0.0.1", port), Handler)
        self.root = root.resolve()
        self.executor = executor
        self.warm_lock = Lock()
        self.warmed: set[tuple[Path, str]] = set()
        self.font_lock = Lock()
        self.font_cache_until = 0
        self.font_catalog = {"groups": {}, "locales": {}}

    def server_close(self):
        super().server_close()
        self.scratch.cleanup()

    def warm_compiler(self, session, proposal):
        if proposal is None or "config" not in proposal:
            return
        key = session.root, proposal["config"]
        with self.warm_lock:
            if key in self.warmed:
                return
            self.warmed.add(key)
            self.executor.submit(
                compile_job, local_config(session, proposal),
                worker="metadata" if proposal.get("portable") else None,
                values=proposal.get("values", {}), warm=True,
            )

    def font_families(self):
        with self.font_lock:
            if monotonic() >= self.font_cache_until:
                result = subprocess.run(
                    ["fc-list", f"--format={FONT_FAMILY_FORMAT}"],
                    capture_output=True, text=True, check=True, timeout=5,
                )
                self.font_catalog = group_font_families(result.stdout)
                self.font_cache_until = monotonic() + FONT_CACHE_SECONDS
            return self.font_catalog


class Handler(BaseHTTPRequestHandler):
    def respond(self, value, status=200):
        data = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self):
        server = cast(ReviewServer, self.server)
        host = self.headers.get("Host", "")
        if host not in (
            f"127.0.0.1:{server.server_port}",
            f"localhost:{server.server_port}",
        ):
            return self.respond({"error": "local host required"}, 403)
        url = urlsplit(self.path)
        if self.command == "GET" and url.path == "/health":
            return self.respond({"backend": server.backend, "root": str(server.root)})
        match = re.fullmatch(r"/s/([a-f0-9]{32})/(.*)", url.path)
        if not match:
            return self.respond({"error": "unknown session URL"}, 404)
        cache_root = Path(server.scratch.name)
        session = Session(server.root / match[1], cache_root=cache_root)
        if not session.db.exists():
            raise FileNotFoundError
        route = match[2]
        if self.command == "POST":
            if (
                self.headers.get("Origin", "http://" + host) != "http://" + host
                or self.headers.get_content_type() != "application/json"
            ):
                return self.respond({"error": "same-origin JSON required"}, 403)
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 64 * 1024**2:
                return self.respond({"error": "invalid request size"}, 413)
            data = json.loads(self.rfile.read(size))
            if route == "preferences":
                return self.respond(Preferences().save(data["text"], data["digest"]))
            if route == "collection" and data["action"] in {"remove", "rename"}:
                return self.respond(Preferences().manage(**data))
            state = session.state()
            version = data["version"]
            if type(version) != int or not 1 <= version <= len(state["revisions"]):
                raise ValueError("unknown version")
            proposal = selected(
                state["revisions"][version - 1], data.get("direction", 0)
            )
            if route == "reuse":
                package = Preferences().lookup(data["key"])
                return self.respond(reuse(session, proposal, package, data["base"]))
            values = data["values"]
            if not isinstance(values, dict):
                raise ValueError("invalid parameter snapshot")
            validate_values(proposal, values)
            # Agent only receives values actually rendered by this revision.
            clip = editing_clip(proposal, values)
            window = preview_window(
                session, proposal, values, data.get("frame", clip.get("entry_frame", 0)),
                whole=route in {"render", "scene"} and data.get("whole") is True,
                presented=data.get("hook"),
            )
            segment = {**proposal, "clip": window}
            if route == "scene":
                if "config" not in proposal:
                    raise ValueError("fixed candidate")
                bundle = portable_bundle(session, proposal, values)
                hook = resource_path(segment, values)
                return self.respond({**bundle, "hook": hook})
            if "config" in proposal:
                if route in {"submit", "collection", "native"}:
                    hook = resource_path(segment, values)
                else:
                    hook = compiled(
                        session,
                        segment,
                        values,
                        prefetch=route == "render" and data.get("prefetch") is True,
                    )
            elif values == proposal.get("values", {}):
                hook = proposal["hook"]
            else:
                raise ValueError("fixed candidate")
            if route == "collection":
                if data["hook"] != hook:
                    raise Conflict("preview is still compiling")
                return self.respond(
                    Preferences().manage(
                        data["action"],
                        data["digest"],
                        data.get("key", ""),
                        data["name"],
                        data.get("description", ""),
                        save_package(session, proposal, values),
                    )
                )
            if route == "native":
                return self.respond({"video": native_preview(session, segment, hook, values)})
            if route == "render":
                reply = {"hook": hook}
                if "size_hints" in proposal.get("portable", {}):
                    reply["size_hints"] = portable_bundle(session, proposal, values)["size_hints"]
                return self.respond(reply)
            if route == "submit":
                valid_hooks = {hook}
                if "config" in proposal:
                    valid_hooks.add(resource_path(proposal, values))
                if data["hook"] not in valid_hooks:
                    raise Conflict("selected parameters have not been presented")
                if {"kind", "id"} & data.keys():
                    raise ValueError("reserved event fields")
                for frame in data.get("frames", []):
                    revision = frame["version"]
                    if type(revision) != int or not 1 <= revision <= len(
                        state["revisions"]
                    ):
                        raise ValueError("unknown capture revision")
                    design = selected(
                        state["revisions"][revision - 1], frame.get("direction", 0)
                    )
                    clip = editing_clip(design, frame["values"])
                    validate_values(design, frame["values"])
                    if (frame["fps"], frame["start"], frame["clip"]) != (
                        clip["fps"],
                        clip["start"],
                        clip["id"],
                    ):
                        raise ValueError("capture clock differs from its clip")
                    validate_capture_time(clip, frame["frame"], frame["time"])
                    if "segment_frames" in clip:
                        capture_window = preview_window(
                            session, design, frame["values"], frame["frame"], presented=frame["hook"]
                        )
                        expected_keys = {
                            resource_path({**design, "clip": capture_window}, frame["values"]),
                            resource_path(design, frame["values"]),
                        }
                        if frame["hook"] not in expected_keys:
                            raise Conflict("capture differs from rendered segment")
                    for mark in frame["marks"]:
                        if mark["type"] not in ("box", "point"):
                            raise ValueError("unknown annotation marker")
                        coordinates = (
                            ("x", "y", "endX", "endY")
                            if mark["type"] == "box"
                            else ("x", "y")
                        )
                        if any(not 0 <= mark[axis] <= 1 for axis in coordinates):
                            raise ValueError("marker outside frame")
                    for field in ("image", "annotated"):
                        frame[field] = snapshot(
                            session, frame[field], frame["width"], frame["height"]
                        )
                return self.respond({"event": session.submit(data)})
            raise FileNotFoundError
        if route == "timeline":
            query = parse_qs(url.query)
            version = int(query["version"][0])
            revisions = session.state()["revisions"]
            if not 1 <= version <= len(revisions):
                raise ValueError("unknown revision")
            proposal = selected(revisions[version - 1], int(query["direction"][0]))
            if "config" not in proposal:
                raise ValueError("fixed candidate has no NTO project")
            return self.respond(compile_job(
                local_config(session, proposal), worker="metadata", timeline=True
            ))
        if route == "candidate-card":
            query = parse_qs(url.query)
            version = int(query.get("version", ["0"])[0])
            direction = int(query.get("direction", ["0"])[0])
            return self.respond(candidate_card(session.root, cache_root, version, direction))
        if route == "font-families":
            try:
                return self.respond(server.font_families())
            except (OSError, subprocess.SubprocessError) as error:
                return self.respond({"error": str(error)}, 503)
        if route == "state":
            after = parse_qs(url.query).get("after")
            state = session.state(after=int(after[0]) if after else None)
            if state is None:
                return self.respond(None)
            if state["revisions"]:
                server.warm_compiler(session, state["revisions"][-1])
            for revision in state["revisions"]:
                for option in [revision, *revision.get("directions", [])]:
                    decorate(option)
            return self.respond(state)
        if route == "preferences":
            return self.respond(Preferences().read())
        if route == "history":
            return self.respond(
                [
                    event
                    for event in session.events(0)
                    if event["kind"] in ("feedback", "accept")
                ]
            )
        if route == "events":
            after = int(
                self.headers.get("Last-Event-ID")
                or parse_qs(url.query).get("after", ["0"])[0]
            )
            # Already-open clients reconnect with Last-Event-ID. Finish each
            # batch so an idle tab releases its HTTP/1 connection as well.
            batch = ["retry: 1500\n\n"]
            for event in session.events(after):
                batch.append(f"id: {event['id']}\ndata: {json.dumps(event)}\n\n")
            data = "".join(batch).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        immutable = False
        content_type = None
        if route in {"wasm/kara_core.wasm", "wasm/wrapper.mjs"}:
            name = route.removeprefix("wasm/")
            path = wasm_asset_path(name)
            stamp = parse_qs(url.query).get("v", [""])[0]
            if stamp:
                import kara_templater

                from .compiler import compiler_stamp

                if stamp != compiler_stamp(kara_templater.__file__):
                    raise ValueError("此评审需要原编译器，请切回原环境或重新发布")
            immutable = bool(stamp)
            content_type = WASM_CONTENT_TYPES[path.suffix]
        elif wasm := re.fullmatch(r"wasm/([a-f0-9]{64})/(kara_core\.wasm|wrapper\.mjs)", route):
            config = local_config(session, {"config": wasm[1]})
            path = Path(config["wasm_dir"]) / wasm[2]
            immutable = True
            content_type = WASM_CONTENT_TYPES[path.suffix]
        elif MEDIA_ROUTE.fullmatch(route):
            path = session.media_path(route)
        elif re.fullmatch(
            r"(?:assets|cache)/[a-f0-9]{64}(?:\.(?:png|jpeg|jpg|webp|ogg|wav|m4a|mp3|mp4|webm|font|wasm|mjs|scene\.json)|/(?:scene\.frag|textures\.json|KARA(?:MASK|DATA)\.bin))",
            route,
        ):
            path = session.asset_path(route)
            immutable = route.endswith((".font", ".scene.json", ".wasm", ".mjs"))
            if route.endswith(".scene.json"):
                content_type = "application/json; charset=utf-8"
            elif route.endswith(".font"):
                content_type = "application/octet-stream"
            else:
                content_type = WASM_CONTENT_TYPES.get(path.suffix)
        elif not route or re.fullmatch(r"ui/[\w.-]+", route):
            path = Path(__file__).with_name("web") / (route or "index.html")
            if not route:
                server.warm_compiler(session, session.latest_proposal())
        else:
            raise FileNotFoundError
        self.send_asset(path, content_type, immutable)

    def send_asset(self, path, content_type=None, immutable=False):
        with path.open("rb") as f:
            length = os.fstat(f.fileno()).st_size
            header = self.headers.get("Range")
            start, end = 0, length - 1
            if header:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
                if not match or not any(match.groups()):
                    return self.respond({"error": "invalid byte range"}, 416)
                if match[1]:
                    start = int(match[1])
                    if match[2]:
                        end = min(end, int(match[2]))
                    elif path.suffix.lower() in MEDIA_EXTENSIONS:
                        end = min(end, start + MEDIA_RANGE_BYTES - 1)
                else:
                    start = max(0, length - int(match[2]))
                if start > end:
                    return self.respond({"error": "unsatisfiable byte range"}, 416)
            self.send_response(206 if header else 200)
            self.send_header(
                "Content-Type",
                content_type or mimetypes.guess_type(path)[0] or "application/octet-stream",
            )
            if immutable:
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("Accept-Ranges", "bytes")
            if header:
                self.send_header("Content-Range", f"bytes {start}-{end}/{length}")
            remaining = end - start + 1
            self.send_header("Content-Length", str(remaining))
            self.end_headers()
            f.seek(start)
            while remaining:
                chunk = f.read(min(remaining, 256 * 1024))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def handle_request(self):
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except FileNotFoundError:
            self.respond({"error": "file not found"}, 404)
        except Conflict as error:
            self.respond({"error": str(error)}, 409)
        except (ValueError, TypeError, KeyError, binascii.Error) as error:
            self.respond({"error": str(error)}, 400)

        except OSError as error:
            self.respond({"error": str(error)}, 500)
        except subprocess.CalledProcessError as error:
            self.respond({"error": str(error.stderr)[-1000:]}, 422)

    do_GET = do_POST = handle_request


def serve(root, port):
    from .notify import upgrade_bindings, watch

    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        ReviewServer(root, port, executor) as server,
    ):
        upgrade_bindings(root)
        stop = Event()
        notifications = [
            Thread(target=watch, args=(root, stop, backend), daemon=True)
            for backend in ("codex", "agy")
        ]
        for thread in notifications:
            thread.start()
        try:
            server.serve_forever()
        finally:
            stop.set()
            for thread in notifications:
                thread.join(timeout=21)
