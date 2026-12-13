"""Record a confirmed review selection from the current Codex thread."""

import os
import uuid

from _common import print_json, review_parser

from kara_previwer.proposals import selected
from kara_previwer.store import Session


def main():
    parser = review_parser(__doc__, session=True)
    parser.add_argument("--base", type=int, required=True)
    parser.add_argument("--version", type=int, required=True)
    parser.add_argument("--direction", type=int, required=True)
    parser.add_argument("--feedback", help="use the values in this feedback submission")
    args = parser.parse_args()
    thread = os.environ.get("CODEX_THREAD_ID")
    if not thread:
        parser.error("run this command from the confirming Codex thread")
    session = Session(args.root / args.session)
    state = session.state()
    if state["accepted"]:
        parser.error(f"already accepted: {state['accepted']}")
    if args.base != state["version"] or not 1 <= args.version <= args.base:
        parser.error("review version changed or unknown selection")
    try:
        choice = selected(state["revisions"][args.version - 1], args.direction)
        if args.feedback:
            item = next(
                (
                    e
                    for e in session.events(0)
                    if e["kind"] == "feedback" and e["token"] == args.feedback
                ),
                None,
            )
            if not item or (item["version"], item.get("direction", 0)) != (
                args.version,
                args.direction,
            ):
                parser.error(
                    "feedback does not match the selected revision and direction"
                )
            selection = {k: item[k] for k in ("values", "hook", "clip", "frame")}
        else:
            selection = {
                "values": choice["values"],
                "hook": choice["hook"],
                "clip": choice["clip"]["id"],
                "frame": choice["clip"].get("entry_frame", 0),
            }
        payload = dict(
            action="accept",
            token=str(uuid.uuid4()),
            base=args.base,
            version=args.version,
            direction=args.direction,
            **selection,
        )
        event = session.submit(payload, accepting_thread=thread)
    except (KeyError, ValueError) as error:
        parser.error(str(error))
    print_json({"event": event, **payload})


if __name__ == "__main__":
    main()
