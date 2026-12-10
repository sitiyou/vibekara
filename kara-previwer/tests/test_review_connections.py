"""HTTP responses used by idle review tabs must release their connections."""

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from threading import Thread
from unittest.mock import Mock

import pytest

from kara_previwer.server import MEDIA_RANGE_BYTES, ReviewServer
from kara_previwer.store import Session


@pytest.fixture
def review(tmp_path):
    session = Session.create(tmp_path, "Song")
    with ThreadPoolExecutor() as executor, ReviewServer(tmp_path, 0, executor) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()

        def get(path, headers=None):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=3)) as conn:
                route = path if path.startswith("/") else f"/s/{session.root.name}/{path}"
                conn.request("GET", route, headers=headers or {})
                response = conn.getresponse()
                return response.status, response.headers, response.read()

        try:
            yield session, get
        finally:
            server.shutdown()
            thread.join()


def test_health_reports_fingerprint_from_startup(review, monkeypatch):
    session, get = review
    status, _, body = get("/health")
    health = json.loads(body)
    assert status == 200
    assert health["root"] == str(session.root.parent)
    assert len(health["backend"]) == 64
    newer_backend = Mock(return_value="different")
    monkeypatch.setattr("kara_previwer.server.backend_fingerprint", newer_backend)
    assert json.loads(get("/health")[2]) == health
    newer_backend.assert_not_called()


def test_idle_poll_and_legacy_event_stream_resume(review):
    session, get = review
    assert json.loads(get("state")[2])["cursor"] == 0
    assert json.loads(get("state?after=0")[2]) is None
    session.publish(0, {"parameters": []})
    changed = json.loads(get("state?after=0")[2])
    assert (changed["version"], changed["cursor"]) == (1, 1)
    assert json.loads(get("state?after=1")[2]) is None

    # An older tab already running EventSource must reach EOF even when idle.
    status, headers, first = get("events?after=0")
    assert status == 200 and headers["Content-Type"] == "text/event-stream"
    assert int(headers["Content-Length"]) == len(first)
    assert b"id: 1\n" in first and b"retry:" in first
    last_id = {"Last-Event-ID": "1"}
    assert b"data:" not in get("events?after=0", last_id)[2]
    session.publish(1, {"parameters": []})
    resumed = get("events?after=0", last_id)[2]
    assert b"id: 2\n" in resumed and b"id: 1\n" not in resumed


def test_font_families_reuse_successes_and_retry_failed_refreshes(review, monkeypatch):
    _, get = review
    clock = Mock(return_value=10)

    def face(name, localized, supported, *, aliases="", full_name="", postscript=""):
        return "\t".join((name, aliases, full_name, postscript, localized, supported)) + "\n"

    cjk = "ja|ko|zh-cn|zh-hk|zh-tw"
    listing = "".join((
        face("Zen", "en", "en"),
        face("Alpha", "en", "en"),
        face("Zen", "en", "en"),
        face("A1 Mincho", "en,ja", "en|ja", aliases="A1 Mincho,A1 明朝",
             full_name="A1 Mincho Bold", postscript="A1Mincho-Bold"),
        face("Noto Serif CJK JP", "en", cjk),
        face("Noto Serif CJK SC", "en", cjk),
        face("Noto Serif CJK TC", "en", cjk),
        face("Noto Serif CJK HK", "en", cjk),
        face("Noto Serif CJK KR", "en", cjk),
        face("Chinese Pixel", "en,zh-cn", "ja|zh-cn"),
        face("Taiwan Hei", "en,zh-tw", "zh-cn|zh-tw"),
        face("Shared CJK", "en", "ja|zh-cn"),
    ))
    scan = Mock(side_effect=[
        subprocess.CompletedProcess([], 0, stdout=listing),
        subprocess.TimeoutExpired("fc-list", 5),
        subprocess.CompletedProcess([], 0, stdout=face("New Font", "en", "en")),
    ])
    monkeypatch.setattr("kara_previwer.server.monotonic", clock)
    monkeypatch.setattr("kara_previwer.server.subprocess.run", scan)

    groups = {
        "ja": ["A1 Mincho", "Noto Serif CJK JP"],
        "zh": ["Chinese Pixel", "Noto Serif CJK HK", "Noto Serif CJK SC", "Noto Serif CJK TC", "Taiwan Hei"],
        "shared": ["Shared CJK"],
        "other": ["Alpha", "Noto Serif CJK KR", "Zen"],
    }
    catalog = json.loads(get("font-families")[2])
    assert catalog == {
        "groups": groups,
        "locales": {
            "a1 mincho": "ja", "a1 明朝": "ja", "a1 mincho bold": "ja", "a1mincho-bold": "ja",
            "noto serif cjk jp": "ja", "chinese pixel": "zh-CN", "noto serif cjk sc": "zh-CN",
            "noto serif cjk hk": "zh-HK", "noto serif cjk tc": "zh-TW", "taiwan hei": "zh-TW",
            "shared cjk": "zh", "noto serif cjk kr": "ko", "alpha": "en", "zen": "en",
        },
    }
    assert json.loads(get("font-families")[2]) == catalog
    assert scan.call_count == 1
    clock.return_value += 60
    status, _, body = get("font-families")
    assert status == 503 and "fc-list" in json.loads(body)["error"]
    assert json.loads(get("font-families")[2]) == {
        "groups": {"ja": [], "zh": [], "shared": [], "other": ["New Font"]},
        "locales": {"new font": "en"},
    }
    assert scan.call_count == 3


@pytest.mark.parametrize("registered", [False, True])
def test_open_media_range_releases_connection_and_resumes_at_next_byte(review, registered):
    session, get = review
    content = bytes(range(251)) * (MEDIA_RANGE_BYTES // 251 + 10)
    if registered:
        source = session.root.parent / "project clip.MP4"
        source.write_bytes(content)
        media = session.register_media(source)
    else:
        assets = session.root / "assets"
        assets.mkdir()
        media = "assets/" + "a" * 64 + ".mp4"
        (session.root / media).write_bytes(content)
    status, headers, first = get(media, {"Range": "bytes=0-"})
    assert status == 206
    assert len(first) == int(headers["Content-Length"]) == MEDIA_RANGE_BYTES
    assert headers["Content-Range"] == f"bytes 0-{len(first) - 1}/{len(content)}"
    status, headers, rest = get(media, {"Range": f"bytes={len(first)}-"})
    assert status == 206
    assert headers["Content-Range"] == f"bytes {len(first)}-{len(content) - 1}/{len(content)}"
    assert first + rest == content
    assert get(media, {"Range": "bytes=-8"})[2] == content[-8:]
    assert get(media, {"Range": "bytes=2-7"})[2] == content[2:8]
    assert get(media, {"Range": f"bytes={len(content)}-"})[0] == 416
    assert get(media)[2] == content
    if registered:
        assert headers["Content-Type"] == "video/mp4"
        source.rename(source.with_name("moved.mp4"))
        status, _, body = get(media)
        assert status == 404
        assert json.loads(body)["error"] == "file not found"
