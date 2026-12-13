import json
import sqlite3
import subprocess
import sys
import uuid
from contextlib import closing
from pathlib import Path
from threading import Event
from unittest.mock import MagicMock

import pytest

from kara_previwer import notify
from kara_previwer.store import Session


@pytest.mark.parametrize("action", ["feedback", "accept"])
def test_agy_replays_committed_event_only_after_resuming_bound_conversation(
    action, tmp_path, monkeypatch
):
    session = Session.create(tmp_path, "song")
    session.publish(0, {})
    conversation = str(uuid.uuid4())
    monkeypatch.setattr(notify.shutil, "which", lambda name: name)
    notify.bind_agy(session, conversation, tmp_path)
    token = str(uuid.uuid4())
    event_id = session.submit(
        {
            "token": token,
            "version": 1,
            "action": action,
            "values": {"label": "細調"},
        }
    )

    proc = MagicMock()
    proc.__enter__.return_value = proc
    proc.returncode = 0
    output = {
        "event": "result",
        "result": {"status": "SUCCESS", "conversation_id": str(uuid.uuid4())},
    }
    proc.communicate.return_value = (json.dumps(output), "")
    popen = MagicMock(return_value=proc)
    monkeypatch.setattr(notify.subprocess, "Popen", popen)

    notify.forward(session)  # Codex dispatcher ignores this binding.
    notify.forward(session, "agy", Event())  # Advance over the publication.
    with pytest.raises(RuntimeError, match="bound conversation"):
        notify.forward(session, "agy", Event())
    output["result"]["conversation_id"] = conversation
    proc.communicate.return_value = (json.dumps(output), "")
    notify.forward(session, "agy", Event())
    notify.forward(session, "agy", Event())
    assert popen.call_count == 2
    assert popen.call_args.args[0][1:3] == ["--conversation", conversation]
    assert popen.call_args.kwargs["cwd"] == str(tmp_path)
    message = json.loads(proc.communicate.call_args.args[0])
    submission = json.loads(message["message"]["content"].split("\n", 1)[1])
    assert submission["session_dir"] == str(session.root)
    assert submission["event"] == {
        "kind": action,
        "id": event_id,
        "action": action,
        "token": token,
        "version": 1,
        "values": {"label": "細調"},
    }


@pytest.mark.parametrize("upgrade_first", [True, False])
def test_existing_codex_binding_keeps_its_destination_and_cursor(
    tmp_path, monkeypatch, upgrade_first
):
    session = Session.create(tmp_path, "song")
    session.publish(0, {})
    thread = str(uuid.uuid4())
    with closing(sqlite3.connect(session.root / notify.BINDING)) as db, db:
        db.execute("CREATE TABLE binding (singleton, thread, home, binary, cursor)")
        db.execute("INSERT INTO binding VALUES (1,?,?,?,1)", (thread, "/home", "codex"))
    if upgrade_first:
        notify.upgrade_bindings(tmp_path)
        notify.upgrade_bindings(tmp_path)
    else:
        notify.forward(session)
    monkeypatch.setattr(notify.shutil, "which", lambda name: name)
    with pytest.raises(ValueError, match="another agent session"):
        notify.bind_agy(session, str(uuid.uuid4()), tmp_path)
    token = str(uuid.uuid4())
    session.submit({"token": token, "version": 1, "action": "feedback"})
    queue = MagicMock()
    monkeypatch.setattr(notify, "_queue_codex", queue)
    notify.forward(session)
    queue.assert_called_once()
    assert queue.call_args.args[1] == thread
    assert queue.call_args.args[-1]["token"] == token


def test_forward_ignores_a_binding_that_has_not_committed_its_table(tmp_path):
    session = Session.create(tmp_path, "song")
    with closing(sqlite3.connect(session.root / notify.BINDING)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE binding (thread TEXT)")
        notify.forward(session)


@pytest.mark.parametrize("origin", ["browser", "same", "other"])
def test_acceptance_only_skips_its_own_codex_thread(tmp_path, monkeypatch, origin):
    session = Session.create(tmp_path, "song")
    session.publish(0, {})
    thread = str(uuid.uuid4())
    monkeypatch.setenv("CODEX_THREAD_ID", thread)
    monkeypatch.setattr(notify.shutil, "which", lambda name: name)
    notify.bind(session)
    queue = MagicMock()
    monkeypatch.setattr(notify, "_queue_codex", queue)
    session.submit({"token": str(uuid.uuid4()), "version": 1, "action": "feedback"})
    payload = {"token": str(uuid.uuid4()), "version": 1, "action": "accept"}
    with pytest.raises(ValueError, match="reserved"):
        session.submit(dict(payload, accepting_thread=thread))
    sender = {"same": thread, "other": str(uuid.uuid4()), "browser": None}[origin]
    event_id = session.submit(payload, accepting_thread=sender)
    assert session.submit(payload, accepting_thread=sender) == event_id
    for _ in range(5):
        notify.forward(Session(session.root))
    assert session.state()["saved"] == payload
    assert session.events(event_id - 1)[0]["kind"] == "accept"
    expected = ["feedback"] if origin == "same" else ["feedback", "accept"]
    assert [call.args[-1]["kind"] for call in queue.call_args_list] == expected
    with closing(sqlite3.connect(session.root / notify.BINDING)) as db:
        assert db.execute("SELECT cursor FROM binding").fetchone()[0] == event_id


@pytest.mark.parametrize("adjusted", [False, True])
def test_chat_cli_accepts_exact_selection_once(tmp_path, monkeypatch, adjusted):
    session = Session.create(tmp_path, "song")
    thread = str(uuid.uuid4())
    monkeypatch.setenv("CODEX_THREAD_ID", thread)
    option = {
        "hook": "a",
        "values": {"size": 42},
        "clip": {"id": "full", "entry_frame": 19},
    }
    session.publish(0, {"directions": [option]})
    session.publish(1, {})
    script = Path(__file__).resolve().parents[1] / "scripts/accept_from_chat.py"
    cmd = [
        sys.executable,
        str(script),
        session.root.name,
        "--root",
        str(tmp_path),
        "--version",
        "1",
        "--direction",
        "1",
        "--base",
        "2",
    ]
    if adjusted:
        token = str(uuid.uuid4())
        session.submit(
            {
                "action": "feedback",
                "token": token,
                "base": 2,
                "version": 1,
                "direction": 1,
                "values": {"size": 57},
                "hook": "b",
                "clip": "full",
                "frame": 73,
            }
        )
        cmd.extend(["--feedback", token])
    result = json.loads(subprocess.check_output(cmd, text=True))
    assert result["values"] == {"size": 57 if adjusted else 42}
    assert result["hook"] == ("b" if adjusted else "a")
    assert result["frame"] == (73 if adjusted else 19)
    assert session.state()["accepted"] == result["token"]
    assert session.events(0)[-1]["accepting_thread"] == thread
    retry = subprocess.run(cmd, check=False, capture_output=True, text=True)
    assert retry.returncode and "already accepted" in retry.stderr
    assert session.state()["cursor"] == result["event"]
