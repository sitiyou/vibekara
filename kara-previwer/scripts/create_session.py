"""Create a new review session and return its browser URL."""

import os
import sqlite3
from pathlib import Path

from _common import print_json, review_parser
from kara_previwer.notify import AGY_CONVERSATION, bind, bind_agy
from kara_previwer.store import Session


def main() -> None:
    parser = review_parser(__doc__, port=True)
    parser.add_argument("title")
    parser.add_argument("--no-notify", action="store_true")
    args = parser.parse_args()
    session = Session.create(args.root, args.title)
    result = {
        "session": session.root.name,
        "url": f"http://127.0.0.1:{args.port}/s/{session.root.name}/",
    }
    if not args.no_notify:
        conversation = os.environ.get(AGY_CONVERSATION)
        try:
            if conversation:
                result["agy_conversation"] = bind_agy(session, conversation, Path.cwd())
            elif os.environ.get("CODEX_THREAD_ID"):
                result["codex_thread"] = bind(session)
        except (OSError, ValueError, sqlite3.Error) as error:
            result["notification_warning"] = str(error)
    print_json(result)


if __name__ == "__main__":
    main()
