"""Save the accepted template, project and settings for a rebuild."""

import argparse
from pathlib import Path

from _common import print_json, review_parser
from kara_previwer.delivery import accepted_build, delivery_rate, snapshot
from kara_previwer.store import Session


def main() -> None:
    parser = review_parser(__doc__, session=True)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--fps", default="60", help="delivery rate, e.g. 60 or 30000/1001")
    parser.add_argument("--continuous", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    session = Session(args.root / args.session)
    try:
        fps = delivery_rate(args.fps)
        proposal, item = accepted_build(session)
        result = snapshot(session, proposal, item, fps, args.directory)
    except ValueError as error:
        parser.error(str(error))
    print_json({**result, "snapshot": str(args.directory)})


if __name__ == "__main__":
    main()
