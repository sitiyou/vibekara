"""Basic kara-templater Hook recipe for direct builds and interactive review."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from kara_templater import (
    Color,
    Document,
    Scene,
    Track,
    WipeHighlight,
)

if TYPE_CHECKING:
    from kara_previwer.templates import Registry
    from kara_previwer.timing import TemplateSong


def build(document: Document) -> Scene:
    scale = min(document.width, document.height) / 1080
    lyric_size = 72 * scale
    lead = [line for line in document.lyric_sources if line.style != "top"]
    harmony = [line for line in document.lyric_sources if line.style == "top"]
    scene = Scene(width=document.width, height=document.height)
    if lead:
        scene.add(
            Track(
                source=lead,
                font="sans-serif",
                size=lyric_size,
                border=3 * scale,
                highlight=WipeHighlight(color=Color.hex("#38bdf8")),
                bpm=document.bpm,
            )
        )
    if harmony:
        scene.add(
            Track(
                source=harmony,
                font="sans-serif",
                size=lyric_size,
                border=2.5 * scale,
                anchor="top",
                highlight=WipeHighlight(color=Color.hex("#f472b6")),
                bpm=document.bpm,
            )
        )
    return scene


def _build_review(song: TemplateSong, _values: Mapping[str, object]) -> Scene:
    document = Document(
        width=1920, height=1080, lyric_sources=song.sources, bpm=song.bpm,
    )
    return build(document)


def register(registry: Registry) -> None:
    registry.add(id="basic", title="Basic karaoke", formats=("hook",), semantic=True, build=_build_review)
