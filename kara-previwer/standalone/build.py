"""Assemble the local static editor from the three development checkouts."""

from importlib.metadata import distribution
from pathlib import Path
from shutil import copy2
from zipfile import ZipFile

import kara_templater
import lark
import namioto
import platformdirs

HERE = Path(__file__).resolve().parent
PREVIEW = HERE.parent
OUT = HERE / "dist"


def build():
    OUT.mkdir(exist_ok=True)
    for name in ("index.html", "main.js", "worker.js", "style.css"):
        copy2(HERE / name, OUT)
    for name in ("renderer.js", "wasm-compiler.js"):
        copy2(PREVIEW / "frontend" / name, OUT)
    copy2(PREVIEW.parent / "skills/vibekara-export/assets/template.py", OUT)
    for name in (
        "pyodide.mjs",
        "pyodide.asm.mjs",
        "pyodide.asm.wasm",
        "python_stdlib.zip",
        "pyodide-lock.json",
    ):
        copy2(HERE / "node_modules/pyodide" / name, OUT)
    wasm = Path(kara_templater.__file__).parents[1] / "build" / "wasm"
    for name in (
        "kara_core.wasm",
        "kara_templater.zip",
        "wrapper.mjs",
        "core-licenses.txt",
        "wgsl-licenses.txt",
    ):
        copy2(wasm / name, OUT)
    copy2(wasm / "LICENSE", OUT / "kara-templater-LICENSE")
    copy2(Path(namioto.__file__).parents[1] / "LICENSE", OUT / "namioto-LICENSE")
    with ZipFile(OUT / "python.zip", "w") as archive:

        def include(root, patterns):
            for pattern in patterns:
                for path in sorted(root.glob(pattern)):
                    archive.write(path, path.relative_to(root.parent))

        include(
            PREVIEW / "kara_previwer",
            ["__init__.py", "templates.py", "timing.py", "compiler.py"],
        )
        include(
            Path(namioto.__file__).parent,
            [
                "__init__.py",
                "analysis/__init__.py",
                "analysis/choices.py",
                "params.py",
                "i18n.py",
                "channels.py",
                "document.py",
                "lyric_colors.py",
                "project.py",
                "utils.py",
                "karaoke/*.py",
                "lyricmap/*.py",
            ],
        )
        for package in (platformdirs, lark):
            include(Path(package.__file__).parent, ["**/*.py", "**/*.lark"])
            dist = distribution(package.__name__)
            license_file = next(
                p for p in dist.files if p.as_posix().endswith("/licenses/LICENSE")
            )
            copy2(dist.locate_file(license_file), OUT / f"{package.__name__}-LICENSE")
        archive.write(HERE / "editor.py", "editor.py")
    print(OUT)


if __name__ == "__main__":
    build()
