"""Revisions, media references, feedback and acceptance for one review session."""

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

MEDIA_ROUTE = re.compile(r"media/[a-f0-9]{64}\.[a-z0-9]+")
_cache_root = None
_cache_lock = Lock()


def process_cache_root():
    global _cache_root
    with _cache_lock:
        if _cache_root is None:
            _cache_root = tempfile.TemporaryDirectory(prefix="kara-previwer-")
        return Path(_cache_root.name)


class Conflict(ValueError):
    pass


class Session:
    def __init__(self, root, *, cache_root=None):
        self.root = Path(root).resolve()
        self.db = self.root / "session.sqlite3"
        self._cache_root = cache_root

    @property
    def cache(self):
        root = self._cache_root if self._cache_root is not None else process_cache_root()
        return root / hashlib.sha256(os.fsencode(self.root)).hexdigest()

    def asset_path(self, route):
        if route.startswith("cache/"):
            return self.cache / route.removeprefix("cache/")
        return self.root / route

    @classmethod
    def create(cls, parent, title):
        session = cls(Path(parent) / uuid.uuid4().hex)
        session.root.mkdir(parents=True)
        with session.transaction(create=True) as db:
            db.executescript("""
                CREATE TABLE session(title TEXT, version INTEGER, accepted TEXT);
                CREATE TABLE revisions(version INTEGER PRIMARY KEY, proposal TEXT, feedback TEXT UNIQUE);
                CREATE TABLE events(id INTEGER PRIMARY KEY, kind TEXT, payload TEXT);
                CREATE TABLE submissions(token TEXT PRIMARY KEY, payload TEXT, result INTEGER);
            """)
            db.execute("INSERT INTO session VALUES(?,0,NULL)", (title,))
        return session

    def register_media(self, source):
        key = hashlib.sha256(os.fsencode(source)).hexdigest()
        route = f"media/{key}{source.suffix.lower()}"
        record = self.root / f"{route}.json"
        record.parent.mkdir(exist_ok=True)
        if not record.is_file():
            with tempfile.TemporaryDirectory(dir=record.parent) as tmp:
                staging = Path(tmp) / "source.json"
                staging.write_text(json.dumps(str(source)), encoding="utf-8")
                staging.replace(record)
        return route

    def media_path(self, route):
        if not route.startswith("media/"):
            return self.root / route
        if not MEDIA_ROUTE.fullmatch(route):
            raise FileNotFoundError(route)
        record = self.root / f"{route}.json"
        return Path(json.loads(record.read_text(encoding="utf-8")))

    @contextmanager
    def transaction(self, create=False, *, write=True):
        if not create and not self.db.is_file():
            raise FileNotFoundError(self.db)
        db = sqlite3.connect(self.db, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()

    @staticmethod
    def emit(db, kind, payload):
        return db.execute(
            "INSERT INTO events(kind,payload) VALUES(?,?)",
            (kind, json.dumps(payload, ensure_ascii=False)),
        ).lastrowid

    def latest_proposal(self):
        with self.transaction(write=False) as db:
            row = db.execute("SELECT proposal FROM revisions ORDER BY version DESC LIMIT 1").fetchone()
            return json.loads(row[0]) if row else None

    def state(self, after=None):
        with self.transaction(write=False) as db:
            cursor = db.execute("SELECT coalesce(max(id),0) FROM events").fetchone()[0]
            if cursor == after:
                return None
            row = db.execute("SELECT * FROM session").fetchone()
            revisions = [
                json.loads(r[0])
                for r in db.execute("SELECT proposal FROM revisions ORDER BY version")
            ]
            submission = db.execute(
                "SELECT payload FROM submissions WHERE coalesce(json_extract(payload,'$.base'),json_extract(payload,'$.version'))=? ORDER BY result DESC LIMIT 1",
                (row["version"],),
            ).fetchone()
            saved = json.loads(submission[0]) if submission else None
            working = (
                saved
                and db.execute(
                    "SELECT 1 FROM events WHERE kind='working' AND json_extract(payload,'$.token')=?",
                    (saved["token"],),
                ).fetchone()
            )
            return {
                "saved": saved,
                "working": bool(working),
                "title": row["title"],
                "version": row["version"],
                "accepted": row["accepted"],
                "revisions": revisions,
                "cursor": cursor,
            }

    def events(self, after):
        with self.transaction(write=False) as db:
            return [
                dict(id=r["id"], kind=r["kind"], **json.loads(r["payload"]))
                for r in db.execute(
                    "SELECT * FROM events WHERE id>? ORDER BY id", (after,)
                )
            ]

    def pending(self):
        with self.transaction() as db:
            return [
                json.loads(r[0])
                for r in db.execute("""
                SELECT payload FROM submissions WHERE token NOT IN
                (SELECT feedback FROM revisions WHERE feedback IS NOT NULL) ORDER BY result
            """)
            ]

    def claim(self, token):
        with self.transaction() as db:
            row = db.execute(
                "SELECT payload FROM submissions WHERE token=?", (token,)
            ).fetchone()
            if not row or json.loads(row[0])["action"] != "feedback":
                raise ValueError("unknown feedback")
            for event in db.execute(
                "SELECT id,payload FROM events WHERE kind='working'"
            ):
                if json.loads(event["payload"])["token"] == token:
                    return event["id"]
            return self.emit(db, "working", {"token": token})

    def publish(self, base, proposal, feedback=None):
        with self.transaction() as db:
            if feedback:
                prior = db.execute(
                    "SELECT proposal FROM revisions WHERE feedback=?", (feedback,)
                ).fetchone()
                if prior:
                    existing = json.loads(prior[0])
                    if existing != dict(proposal, version=base + 1):
                        raise Conflict("feedback already has a different revision")
                    return existing
                item = db.execute(
                    "SELECT payload FROM submissions WHERE token=?", (feedback,)
                ).fetchone()
                if not item or json.loads(item[0])["action"] != "feedback":
                    raise Conflict("unknown feedback")
                submitted = json.loads(item[0])
                if submitted.get("base", submitted["version"]) != base:
                    raise Conflict("feedback belongs to another base version")
            current, accepted = db.execute(
                "SELECT version,accepted FROM session"
            ).fetchone()
            if base != current or accepted:
                raise Conflict("session changed; read current state")
            proposal = dict(proposal, version=base + 1)
            db.execute(
                "INSERT INTO revisions VALUES(?,?,?)",
                (base + 1, json.dumps(proposal, ensure_ascii=False), feedback),
            )
            db.execute("UPDATE session SET version=?", (base + 1,))
            self.emit(db, "published", {"version": base + 1, "feedback": feedback})
            return proposal

    def submit(self, payload, *, accepting_thread=None):
        if "accepting_thread" in payload:
            raise ValueError("reserved event field")
        if accepting_thread is not None:
            if payload["action"] != "accept":
                raise ValueError("only acceptance can originate from chat")
            accepting_thread = str(uuid.UUID(accepting_thread))
        submitted_version = payload.get("version")
        if type(submitted_version) is not int:
            raise ValueError("invalid submission version")
        token = str(uuid.UUID(payload["token"]))
        payload = dict(payload, token=token)
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        action = payload["action"]
        if action not in ("feedback", "accept"):
            raise ValueError("unknown action")
        with self.transaction() as db:
            prior = db.execute(
                "SELECT payload,result FROM submissions WHERE token=?", (token,)
            ).fetchone()
            if prior:
                if prior[0] != encoded:
                    raise Conflict("submission ID already used")
                return prior[1]
            version, accepted = db.execute(
                "SELECT version,accepted FROM session"
            ).fetchone()
            if (
                accepted
                or version != payload.get("base", submitted_version)
                or not 1 <= submitted_version <= version
            ):
                raise Conflict("review version changed")
            # Keep provenance on the event, outside the browser's submission data.
            details = payload.copy()
            if accepting_thread is not None:
                details["accepting_thread"] = accepting_thread
            event = self.emit(db, action, details)
            db.execute("INSERT INTO submissions VALUES(?,?,?)", (token, encoded, event))
            if action == "accept":
                db.execute("UPDATE session SET accepted=?", (token,))
            return event
