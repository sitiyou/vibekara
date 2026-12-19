"""Open one song directory in Vibekara Studio."""

import argparse
import json
import os
import re
import sys
import tempfile
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(ROOT / "kara-previwer"),
    str(ROOT / "studio"),
    str(ROOT / "kara-previwer/scripts"),
]

from backend.project import Project
from backend.service import ProjectServer


def publish(project, root):
    from import_studio import unpack
    from kara_previwer.proposals import directions
    from kara_previwer.store import Session

    state = project.read()
    if not state["exists"]:
        raise ValueError("请先保存模板")

    def media(kind):
        matches = [path for path in project.media.values() if path.stem == kind]
        if len(matches) != 1:
            raise ValueError(f"正式评审需要唯一的 media/{kind} 素材")
        return matches[0]

    with tempfile.TemporaryDirectory() as tmp:
        package = Path(tmp) / "project.json"
        package.write_text(
            json.dumps({"format": "vibekara-studio/1", "draft": state["draft"]}),
            encoding="utf-8",
        )
        manifest = unpack(package, Path(tmp) / "draft", media("origin"), media("cover"))
        session = Session.create(root, project.root.name)
        session.publish(0, directions(session, manifest, {}))
        return session.root.name


def main():
    from kara_previwer.paths import vibekara_home

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument(
        "--fps",
        type=Fraction,
        default=Fraction(60),
        help="Initial frame rate for a new Studio draft",
    )
    parser.add_argument(
        "--offset-ms", type=int, default=-100, help="Initial NTO display offset"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--suggest",
        type=Path,
        metavar="TEMPLATE",
        help="Return a proposed replacement for a feedback item",
    )
    mode.add_argument(
        "--publish",
        action="store_true",
        help="Run the trusted saved template locally and publish a new formal review",
    )
    mode.add_argument("--session", help="Link an existing formal review ID")
    parser.add_argument(
        "--review-port", type=int, help="Port of an existing review service"
    )
    parser.add_argument("--feedback", help="ID of the feedback this suggestion answers")
    parser.add_argument("--title", default="模板修改建议")
    args = parser.parse_args()
    if not 0 < args.fps <= 240:
        parser.error("--fps must be in (0, 240]")
    project = Project(args.project)
    project.defaults.update(
        offset=str(args.offset_ms),
        fps=str(args.fps.numerator)
        if args.fps.denominator == 1
        else str(float(args.fps)),
    )
    if args.suggest:
        if not args.feedback:
            parser.error("--suggest requires --feedback")
        print(project.suggest(args.feedback, args.suggest, args.title))
        return
    root = Path(
        os.environ.get("KARA_REVIEW_ROOT") or vibekara_home() / "review"
    ).expanduser()
    session = publish(project, root) if args.publish else args.session
    with ExitStack() as stack:
        review = None
        if session:
            if (
                not re.fullmatch("[a-f0-9]{32}", session)
                or not (root / session / "session.sqlite3").is_file()
            ):
                parser.error("unknown review session")
            port = args.review_port
            if port is None:
                from kara_previwer.server import ReviewServer

                pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
                reviewer = stack.enter_context(ReviewServer(root, 0, pool))
                Thread(target=reviewer.serve_forever, daemon=True).start()
                stack.callback(reviewer.shutdown)
                port = reviewer.server_port
            review = f"http://127.0.0.1:{port}/s/{session}/"
            print(f"Review · {review}", file=sys.stderr)
        server = stack.enter_context(ProjectServer(project, args.port, review))
        print(server.url, flush=True)
        if not args.no_open:
            webbrowser.open(server.url)
        server.serve_forever()


if __name__ == "__main__":
    main()
