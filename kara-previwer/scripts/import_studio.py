"""Prepare a new review manifest from a browser draft without executing its Python."""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

from _common import print_json


def unpack(package: Path, output: Path, audio: Path, background: Path) -> Path:
    if package.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Studio project exceeds 32 MiB")
    content = json.loads(package.read_text(encoding="utf-8"))
    if content["format"] != "vibekara-studio/1":
        raise ValueError("unknown Studio project version")
    draft = content["draft"]
    if draft["fixed"] is not False:
        raise ValueError("fixed demos cannot be submitted for full-song review")
    song = draft["song"]
    if Path(song["name"]).suffix.lower() != ".nto":
        raise ValueError("editable local review requires a Namioto .nto project")
    if draft["fallbacks"].strip():
        raise ValueError(
            "browser fallback fonts cannot be transferred to native review"
        )
    fps = float(draft["fps"])
    if not fps.is_integer() or not 1 <= fps <= 240:
        raise ValueError("review requires integer fps in 1..240")
    values = json.loads(draft["values"])
    if not isinstance(values, dict):
        raise TypeError("expected a parameter object")
    if not all(
        isinstance(value, str) and value.strip()
        for value in (draft["source"], draft["recipe"], song["text"])
    ):
        raise ValueError("missing template, recipe or lyrics")
    audio = audio.resolve(strict=True)
    background = background.resolve(strict=True)
    duration = float(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(audio),
            ],
            text=True,
        )
    )
    start = float(draft["start"] or 0)
    if not math.isfinite(duration) or not 0 <= start < duration:
        raise ValueError("invalid media duration or preview start")
    if draft["end"] and not start < float(draft["end"]) <= duration:
        raise ValueError("preview end is outside the supplied media")
    # Browser windows are in song time. Review the full recording, entering at
    # the selected time, so an accepted snapshot can rebuild the whole song.
    manifest = {
        "template": draft["recipe"],
        "values": values,
        "compiler": {
            "script": "template.py",
            "project": "song.nto",
            "python": sys.executable,
            "offset_ms": int(draft["offset"]),
        },
        "clip": {
            "id": "full",
            "start": 0,
            "duration": duration,
            "width": 1920,
            "height": 1080,
            "fps": int(fps),
            "entry_frame": int(start * fps),
            "audio": str(audio),
            "background": str(background),
            "motion": audio.suffix.lower() in {".mp4", ".webm"},
        },
    }
    text = json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False)
    output.mkdir(parents=True, exist_ok=False)
    (output / "template.py").write_text(draft["source"], encoding="utf-8")
    (output / "song.nto").write_text(song["text"], encoding="utf-8")
    path = output / "proposal.json"
    path.write_text(text + "\n", encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path, help="new directory")
    parser.add_argument(
        "--audio", required=True, type=Path, help="full song audio or video"
    )
    parser.add_argument(
        "--background", required=True, type=Path, help="16:9 still image"
    )
    args = parser.parse_args()
    try:
        path = unpack(args.package, args.output, args.audio, args.background)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.CalledProcessError,
    ) as error:
        parser.error(str(error))
    print_json(
        {
            "manifest": str(path),
            "next": "Review template.py before publishing trusted code.",
        }
    )


if __name__ == "__main__":
    main()
