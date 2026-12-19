"""Loopback project transport for the same build as static Studio."""

import json
import re
import secrets
from http.server import ThreadingHTTPServer
from typing import cast
from urllib.parse import unquote, urlsplit

from kara_previwer.server import Handler

from .project import ROOT

DIST = ROOT / "studio/dist"


class ProjectServer(ThreadingHTTPServer):
    def __init__(self, project, port, review=None):
        if not (DIST / "index.html").exists():
            raise ValueError("请先构建 Studio · npm --prefix studio run build:web")
        self.project = project
        self.review = review
        self.prefix = "/p/" + secrets.token_hex(16) + "/"
        super().__init__(("127.0.0.1", port), ProjectHandler)
        self.url = f"http://127.0.0.1:{self.server_port}{self.prefix}"


class ProjectHandler(Handler):
    def end_headers(self):
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def dispatch(self):
        server = cast(ProjectServer, self.server)
        project = server.project
        host = f"127.0.0.1:{server.server_port}"
        if self.headers.get("Host") != host:
            return self.respond({"error": "invalid Host"}, 403)
        path = urlsplit(self.path).path
        if not path.startswith(server.prefix):
            raise FileNotFoundError
        route = unquote(path[len(server.prefix) :])
        if self.command == "POST":
            if (
                self.headers.get("Origin") != "http://" + host
                or self.headers.get_content_type() != "application/json"
            ):
                return self.respond({"error": "invalid Origin or content type"}, 403)
            if route not in ("save", "feedback", "dismiss"):
                raise FileNotFoundError
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 32 * 1024 * 1024:
                raise ValueError("工程大小超出范围")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("expected object")
            if route == "feedback":
                return self.respond(project.feedback(data))
            if route == "dismiss":
                return self.respond(project.dismiss(data["id"]))
            return self.respond(project.save(data))
        if not route:
            page = (
                (DIST / "index.html")
                .read_text()
                .replace("<head>", '<head><meta name="studio-project" content="local">')
                .encode()
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(page)
            return
        if route in ("project", "version"):
            with project.lock:
                if route == "version":
                    return self.respond(project.activity())
                return self.respond(dict(**project.snapshot(), review=server.review))
        if match := re.fullmatch(r"feedback/(\d+)", route):
            return self.respond(project.record("feedback", match[1])["frames"])
        if match := re.fullmatch(r"suggestion/(\d+)", route):
            return self.respond(project.record("suggestions", match[1])["draft"])
        if match := re.fullmatch(r"history/(\d+)", route):
            return self.send_asset(project.file(f".studio/history/{match[1]}.json"))
        for folder, items in (("media", project.media), ("fonts", project.fonts)):
            name = route.removeprefix(folder + "/")
            if name in items and route == folder + "/" + name:
                return self.send_asset(project.file(folder + "/" + name))
        if re.fullmatch(r"(?:ui/)?[\w-]+(?:\.[\w-]+)*", route):
            return self.send_asset(DIST / route)
        raise FileNotFoundError
