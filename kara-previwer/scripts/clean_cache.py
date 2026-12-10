"""Remove generated previews stored by earlier review releases."""

import re
import shutil

from _common import print_json, review_parser
from kara_previwer.store import Session


SESSION_ID = re.compile(r"[a-f0-9]{32}")
HASH = re.compile(r"[a-f0-9]{64}")
GENERATED_FILE = re.compile(r"[a-f0-9]{64}\.(?:font|scene\.json|portable\.json|webm)")
HOOK_FILES = {"KARADATA.bin", "KARAMASK.bin", "scene.frag", "textures.json"}
OPTIONAL_HOOK_FILES = {"scene.vert", "scene.vk.frag"}


def locally_stored_directory(path):
    return path.is_dir() and not path.is_symlink() and not path.is_junction()


def generated_assets(session):
    assets = session.root / "assets"
    if not locally_stored_directory(assets):
        return
    protected = set()
    for revision in session.state()["revisions"]:
        for proposal in (revision, *revision.get("directions", ())):
            clip = proposal.get("clip", {})
            protected.update(clip.get(role) for role in ("audio", "background", "fallback"))
            if "config" not in proposal:
                protected.add(proposal["hook"])
    for path in sorted(assets.iterdir()):
        if f"assets/{path.name}" in protected or path.is_symlink():
            continue
        if GENERATED_FILE.fullmatch(path.name) and path.is_file():
            yield path, path.stat().st_size
        elif HASH.fullmatch(path.name) and locally_stored_directory(path):
            children = {file.name: file for file in path.iterdir()}
            if HOOK_FILES <= children.keys() <= HOOK_FILES | OPTIONAL_HOOK_FILES and all(
                not file.is_symlink() and file.is_file() for file in children.values()
            ):
                yield path, sum(file.stat().st_size for file in children.values())


def clean_cache(root, *, apply=False):
    targets = [
        (path, size)
        for folder in sorted(root.iterdir())
        if SESSION_ID.fullmatch(folder.name) and locally_stored_directory(folder)
        and (folder / "session.sqlite3").is_file()
        for path, size in generated_assets(Session(folder))
    ]
    if apply:
        for path, _ in targets:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
    return {
        "applied": apply, "items": len(targets), "bytes": sum(size for _, size in targets),
    }


def main():
    parser = review_parser(__doc__)
    parser.add_argument("--apply", action="store_true", help="delete the generated assets")
    args = parser.parse_args()
    try:
        print_json(clean_cache(args.root.resolve(), apply=args.apply))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
