"""Build a whole-song Hook from the accepted review proposal."""

import argparse
from pathlib import Path

from _common import print_json, review_parser
from kara_previwer.bundle import local_config
from kara_previwer.delivery import accepted_build, build_hook, delivery_rate, reviewed_fonts, snapshot
from kara_previwer.store import Session


def main() -> None:
    parser = review_parser(__doc__, session=True)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fps", default="60", help="delivery rate, e.g. 60 or 30000/1001")
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--continuous", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    session = Session(args.root / args.session)
    try:
        fps = delivery_rate(args.fps)
        proposal, item = accepted_build(session)
        if args.snapshot:
            snapshot(session, proposal, item, fps, args.snapshot)
        build_hook(
            local_config(session, proposal),
            proposal,
            item["values"],
            fps,
            args.output,
            reviewed=reviewed_fonts(session, proposal, item["values"]),
        )
    except ValueError as error:
        parser.error(str(error))
    print_json(
        {
            "version": item["version"],
            "values": item["values"],
            "output": str(args.output),
        }
    )


if __name__ == "__main__":
    main()
