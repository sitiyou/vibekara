"""Forward committed review submissions to the agent session that opened the review."""

import json
import logging
import os
import shutil
import sqlite3
import subprocess
import time
import uuid
from contextlib import closing
from pathlib import Path
from threading import Event

from .store import Session

LOG = logging.getLogger(__name__)
# Keep the existing file so Codex review bindings survive a service upgrade.
BINDING = "codex-notifications.sqlite3"
AGY_CONVERSATION = "ANTIGRAVITY_CONVERSATION_ID"
LEGACY_COLUMNS = ("singleton", "thread", "home", "binary", "cursor")


def _binding_columns(db):
    return tuple(row[1] for row in db.execute("PRAGMA table_info(binding)"))


def _upgrade_binding(db):
    if _binding_columns(db) == LEGACY_COLUMNS:
        db.execute(
            "ALTER TABLE binding ADD COLUMN backend TEXT NOT NULL DEFAULT 'codex'"
        )
        db.execute("ALTER TABLE binding ADD COLUMN workdir TEXT")


def upgrade_bindings(root):
    """Upgrade saved Codex bindings before the dispatchers start."""
    for marker in root.glob(f"*/{BINDING}"):
        try:
            with closing(sqlite3.connect(marker)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                _upgrade_binding(db)
        except sqlite3.Error as error:
            LOG.warning(
                "Could not upgrade review binding %s: %s", marker.parent.name, error
            )


def bind(session):
    return _bind(
        session,
        "codex",
        os.environ["CODEX_THREAD_ID"],
        home=os.environ.get("CODEX_HOME", str(Path.home() / ".codex")),
    )


def bind_agy(session, conversation, workdir):
    workdir = Path(workdir).expanduser().resolve()
    if not workdir.is_dir():
        raise ValueError(f"unknown agy working directory: {workdir}")
    return _bind(session, "agy", conversation, workdir=str(workdir))


def _bind(session, backend, thread, *, home=None, workdir=None):
    thread = str(uuid.UUID(thread))
    binary = shutil.which(backend)
    if not binary:
        raise ValueError(f"{backend} executable missing")
    if not session.db.is_file():
        raise ValueError("unknown review session")
    with closing(sqlite3.connect(session.root / BINDING)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            """CREATE TABLE IF NOT EXISTS binding (
                singleton INTEGER PRIMARY KEY, thread TEXT, home TEXT, binary TEXT,
                cursor INTEGER, backend TEXT NOT NULL, workdir TEXT
            )"""
        )
        _upgrade_binding(db)
        prior = db.execute(
            "SELECT backend, thread, home, workdir FROM binding"
        ).fetchone()
        if prior and prior != (backend, thread, home, workdir):
            raise ValueError("review already belongs to another agent session")
        db.execute(
            "INSERT OR IGNORE INTO binding VALUES (1,?,?,?,0,?,?)",
            (thread, home, binary, backend, workdir),
        )
    return thread


def _resume_agy(binary, thread, workdir, session, event, stop):
    prompt = (
        "kara-previwer 收到网页评审提交。按本对话约定处理本次反馈或采用，"
        "先核对评审当前状态，并按 token 核对是否已处理。采用时保存该次提交的快照，"
        "并核对约定的交付物。交付物已核实时仅确认收件。\n"
        + json.dumps(
            {"session_dir": str(session.root), "event": event}, ensure_ascii=False
        )
    )
    message = (
        json.dumps(
            {
                "event": "user",
                "message": {"content": prompt},
            },
            ensure_ascii=False,
        )
        + "\n"
    )
    env = os.environ.copy()
    for key in (AGY_CONVERSATION, "ANTIGRAVITY_PROJECT_ID", "CODEX_THREAD_ID"):
        env.pop(key, None)
    with subprocess.Popen(
        [
            binary,
            "--conversation",
            thread,
            "--print-timeout",
            "15m",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
        ],
        cwd=workdir,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
    ) as agy:
        deadline = time.monotonic() + 910
        while not stop.is_set() and time.monotonic() < deadline:
            try:
                output, diagnostics = agy.communicate(message, timeout=1)
                break
            except subprocess.TimeoutExpired:
                message = None
        else:
            agy.kill()
            agy.communicate()
            raise RuntimeError("agy delivery interrupted or timed out")
    if agy.returncode:
        raise RuntimeError(
            diagnostics.strip()[-1000:] or f"agy exited {agy.returncode}"
        )
    try:
        result = {}
        for line in output.splitlines():
            record = json.loads(line)
            if record["event"] == "result":
                result = record["result"]
    except (ValueError, TypeError, KeyError) as error:
        raise RuntimeError("agy returned an invalid event stream") from error
    if (
        not isinstance(result, dict)
        or result.get("status") != "SUCCESS"
        or result.get("conversation_id") != thread
    ):
        raise RuntimeError("agy did not complete a turn in the bound conversation")
    if diagnostics.strip():
        LOG.warning("agy review event %s: %s", event["id"], diagnostics.strip()[-1000:])
    LOG.warning("Review event %s delivered to agy conversation %s", event["id"], thread)


def _queue_codex(binary, thread, home, session, event):
    notice = (
        f"kara-previwer 评审事件 {event['id']}，token {event['token']}：会话 {session.root.name} "
        f"第 {event['version']} 版，操作 {event['kind']}。"
        f"请从评审目录 {session.root.parent} 读取本次提交的参数和意见，"
        "按本对话约定处理。"
    )
    if event["kind"] == "accept":
        notice += "用本次采用的快照重建并核对约定的交付物。"
    notice += "同编号对应的交付物已核实完成时仅确认收件。"
    result = subprocess.run(
        [binary, "queue", "--thread", thread, "--message", notice, "--resume"],
        env={**os.environ, "CODEX_HOME": home},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "codex queue failed")
    LOG.warning(
        "Review event %s queued for %s. %s",
        event["id"],
        thread,
        result.stderr.strip(),
    )


def forward(session, backend="codex", stop=None):
    binding_uri = (session.root / BINDING).as_uri() + "?mode=rw"
    with closing(sqlite3.connect(binding_uri, timeout=1, uri=True)) as db, db:
        columns = _binding_columns(db)
        if not columns:
            # The other process can have created the file but not committed the table.
            return
        if columns == LEGACY_COLUMNS:
            with db:
                db.execute("BEGIN IMMEDIATE")
                _upgrade_binding(db)
        binding = db.execute(
            "SELECT thread,home,binary,workdir FROM binding WHERE backend=?",
            (backend,),
        ).fetchone()
        if binding is None:
            return
        thread, home, binary, workdir = binding
        db.execute("BEGIN IMMEDIATE")
        (cursor,) = db.execute("SELECT cursor FROM binding").fetchone()
        for event in session.events(cursor):
            from_recipient = (
                backend == "codex"
                and event["kind"] == "accept"
                and event.get("accepting_thread") == thread
            )
            if event["kind"] in ("feedback", "accept") and not from_recipient:
                if backend == "agy":
                    _resume_agy(
                        binary, thread, workdir, session, event, stop or Event()
                    )
                else:
                    _queue_codex(binary, thread, home, session, event)
            db.execute("UPDATE binding SET cursor=?", (event["id"],))
            db.commit()
            # Only one dispatcher may claim the next ID.
            return


def watch(root, stop: Event, backend):
    backoff = {}
    while not stop.is_set():
        for marker in root.glob(f"*/{BINDING}"):
            if time.monotonic() < backoff.get(marker, 0):
                continue
            try:
                forward(Session(marker.parent), backend, stop)
            except (
                OSError,
                RuntimeError,
                sqlite3.Error,
                subprocess.TimeoutExpired,
            ) as error:
                LOG.warning(
                    "%s review delivery delayed for %s: %s",
                    backend,
                    marker.parent.name,
                    error,
                )
                backoff[marker] = time.monotonic() + 30
        stop.wait(1)
