"""Render a saved Namioto project with a kara-templater recipe."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "kara-previwer"))

from kara_previwer.delivery import delivery_rate
from kara_previwer.templates import load_templates
from kara_previwer.timing import DEFAULT_OFFSET_MS, load_nto


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="saved Namioto .nto project")
    parser.add_argument("output", type=Path, help="destination .hook file")
    parser.add_argument("--script", type=Path, help="trusted template script")
    parser.add_argument("--template", help="recipe ID for --script")
    parser.add_argument("--set", dest="parameters", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--fps", default="60", help="delivery rate, e.g. 60 or 30000/1001")
    parser.add_argument("--offset-ms", type=int, default=DEFAULT_OFFSET_MS)
    args = parser.parse_args()
    try:
        fps = delivery_rate(args.fps)
    except ValueError as error:
        parser.error(str(error))
    if bool(args.script) != bool(args.template):
        parser.error("--script and --template must be supplied together")
    parameters = {}
    for item in args.parameters:
        key, separator, value = item.partition("=")
        if not key or not separator:
            parser.error("--set expects KEY=VALUE")
        parameters[key] = value

    script = args.script or Path(__file__).resolve().with_name("template.py")
    if args.output.resolve() in (args.project.resolve(), script.resolve()):
        parser.error("the output must be separate from the project and template")
    try:
        recipe = load_templates([script]).get(args.template or "basic")
        document = load_nto(args.project, offset_ms=args.offset_ms)
        scene = recipe.build(document, recipe.resolve(parameters))
        scene.fps = fps
        scene.export(args.output)
    except (OSError, TypeError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
