"""Connect an existing review session to a local Antigravity CLI conversation."""

import os
import sqlite3
from pathlib import Path

from _common import print_json, review_parser
from kara_previwer.notify import AGY_CONVERSATION, bind_agy
from kara_previwer.store import Session


def main() -> None:
    parser = review_parser(__doc__, session=True)
    parser.add_argument(
        "conversation", nargs="?", default=os.environ.get(AGY_CONVERSATION)
    )
    parser.add_argument("--workdir", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if not args.conversation:
        parser.error(
            "supply the agy conversation ID, or run this from the originating conversation"
        )
    if (
        not args.session
        or args.session != Path(args.session).name
        or args.session == ".."
    ):
        parser.error("supply the review session ID")
    try:
        conversation = bind_agy(
            Session(args.root / args.session), args.conversation, args.workdir
        )
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    print_json({"agy_conversation": conversation})


if __name__ == "__main__":
    main()
