"""Initialize the standard layout for a vibekara song project."""

import argparse
import json
import os
import re
import shlex
import shutil
import sys
from fractions import Fraction
from pathlib import Path


def version_slug(value: str) -> str:
    if (
        not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", value)
        or value in {"default", "versions", "root", "main"}
    ):
        raise ValueError(f"invalid version slug: {value!r}")
    return value


def justfile(fps: str, offset_ms: int, *, dev: bool = False) -> str:
    repo = 'vibekara / "checkout"'
    python = 'vibekara / ".venv" / if os_family() == "windows" { "Scripts/python.exe" } else { "bin/python" }'
    if dev:
        repo = json.dumps(Path(__file__).resolve().parents[1].as_posix(), ensure_ascii=False)
        python = json.dumps(Path(sys.executable).absolute().as_posix(), ensure_ascii=False)
    header = f'''set windows-shell := ["powershell.exe", "-NoLogo", "-Command"]

vibekara := env_var_or_default("VIBEKARA_HOME", home_directory() / ".vibekara")
repo := env_var_or_default("VIBEKARA_REPO", {repo})
python := env_var_or_default("VIBEKARA_PYTHON", {python})
builder := repo / "scripts/project_build.py"
fps := "{fps}"
offset := "{offset_ms}"
encoder := "auto"
version := ""
force := ""
invoke := if os_family() == "windows" {{ "& " }} else {{ "" }}

default:
    @just --list
'''
    command = '{{invoke}}"{{python}}" "{{builder}}"'
    common = '--version "{{version}}" --force-flag "{{force}}"'
    timing = '--fps "{{fps}}" --offset-ms "{{offset}}"'
    encode = '--encoder "{{encoder}}"'
    recipes = (
        ("hook", f"hook {timing}"),
        ('pitch channel=""', f'pitch --channel "{{{{channel}}}}" {timing}'),
        ("vocal", f"render --kind vocal {timing} {encode}"),
        ("offvocal", "remux"),
        ("visualizer", f"render --kind visualizer {timing} {encode}"),
        ('sample t="12.0"', f'sample --time "{{{{t}}}}" {timing}'),
        ("review-video", f"review-video {timing}"),
        ("verify", f"verify {timing}"),
        ("checksums", "checksums"),
        ("all", f"all {timing} {encode}"),
        ("all-versions", f"all-versions {timing} {encode}"),
    )
    builds = "".join(
        f"\n{recipe}:\n    {command} {arguments} {common}\n" for recipe, arguments in recipes
    )
    cleanup = "".join(
        f"\n{recipe}:\n    {command} {arguments}\n"
        for recipe, arguments in (
            ("clean", "clean"),
            ("clean-preview", "clean --dry-run"),
            ("clean-all", "clean --all"),
        )
    )
    studio = '\nstudio:\n    {{invoke}}"{{python}}" "{{repo}}/scripts/studio.py" . --fps "{{fps}}" --offset-ms "{{offset}}"\n'
    return header + studio + builds + cleanup


def initialize(project: Path, version: str | None, fps: str, offset_ms: int,
               *, force_justfile: bool = False, dev: bool = False) -> dict:
    if version is not None:
        version_slug(version)
    try:
        rate = Fraction(fps)
    except (ValueError, ZeroDivisionError) as error:
        raise ValueError("--fps must be a number or a ratio such as 30000/1001") from error
    if not 1 <= rate <= 240:
        raise ValueError("--fps must be between 1 and 240")

    project = project.expanduser().resolve()
    project.mkdir(parents=True, exist_ok=True)
    created, skipped = [], []
    directories = ["media"]
    production = f"# {project.name}\n\n" + "\n".join(
        f"## {section}\n" for section in ("制作范围", "素材", "打轴", "评审", "交付")
    )
    files = {"justfile": justfile(fps.strip(), offset_ms, dev=dev), "production.md": production}
    if version is not None:
        directories.append(f"versions/{version}/media")
        files[f"versions/{version}/version.json"] = "{}\n"
    for name in directories:
        path = project / name
        if path.is_dir():
            skipped.append(name)
        else:
            path.mkdir(parents=True)
            created.append(name)
    for name, content in files.items():
        mode = "w" if name == "justfile" and force_justfile else "x"
        try:
            with (project / name).open(mode, encoding="utf-8", newline="\n") as stream:
                stream.write(content)
        except FileExistsError:
            skipped.append(name)
        else:
            created.append(name)
    result = {"project": str(project), "created": created, "skipped": skipped}
    if version is not None:
        result["version"] = version
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", type=Path, default=Path("."))
    parser.add_argument("--version")
    parser.add_argument("--fps", default="60")
    parser.add_argument("--offset-ms", type=int, default=-100)
    parser.add_argument("--dev", action="store_true",
                        help="use this checkout and Python interpreter in the generated justfile")
    parser.add_argument("--force-justfile", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = initialize(args.project, args.version, args.fps, args.offset_ms,
                            force_justfile=args.force_justfile, dev=args.dev)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    if shutil.which("just") is None:
        command = [sys.executable, str(Path(__file__).resolve().with_name("project_build.py")),
                   "--project", result["project"], "hook", "--fps", args.fps.strip(),
                   "--offset-ms", str(args.offset_ms)]
        if args.version:
            command.extend(("--version", args.version))
        if os.name == "nt":
            example = "& " + " ".join("'" + part.replace("'", "''") + "'" for part in command)
        else:
            example = shlex.join(command)
        print(f"just is not installed. To build a Hook after song.nto is ready:\n{example}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
