"""Basic kara-templater Hook recipe for direct builds and interactive review."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, cast

from kara_templater import (
    Color,
    Document,
    Scene,
    SourceFilter,
    SwitchHighlight,
    Track,
    WipeHighlight,
)

if TYPE_CHECKING:
    from kara_previwer.templates import Registry


def _channels(value: object) -> tuple[int, ...]:
    if not isinstance(value, str):
        raise TypeError("harmony channels must be comma-separated MIDI channel numbers")
    entries = [part.strip() for part in value.split(",")] if value.strip() else []
    if any(not part.isdecimal() or not 0 <= int(part) < 16 for part in entries):
        raise ValueError("harmony channels must use MIDI channel numbers 0..15")
    return tuple(dict.fromkeys(map(int, entries)))


def _canvas_scale(document: Document) -> float:
    return min(document.width, document.height) / 1080


def build(document: Document, values: Mapping[str, object]) -> Scene:
    scale = _canvas_scale(document)
    harmony_channels = _channels(values["harmony_channels"])
    highlight = WipeHighlight if values["highlight"] == "wipe" else SwitchHighlight
    main = Track(
        source=document,
        id="lead",
        select=SourceFilter(exclude_midi_channels=harmony_channels),
        font=str(values["font"]),
        size=cast(int, values["size"]) * scale,
        border=3 * scale,
        highlight=highlight(color=Color.hex("#" + str(values["sung_color"]))),
    )
    scene = Scene(width=document.width, height=document.height).add(main)
    if harmony_channels:
        scene.add(replace(
            main,
            id="harmony",
            select=SourceFilter(midi_channels=harmony_channels),
            border=2.5 * scale,
            anchor="top",
            highlight=highlight(color=Color.hex("#f472b6")),
        ))
    return scene


def register(registry: Registry) -> None:
    from kara_previwer.templates import Field, body_size, font_family

    registry.add(
        id="basic",
        title="Basic karaoke",
        parameters=(
            font_family("font", "sans-serif"),
            body_size("size", 72, "正文字号（1080p 基准）", suffix=" px @ 1080p"),
            Field("sung_color", "color", "38BDF8", "已唱色"),
            Field("highlight", "choice", "wipe", "歌词高亮",
                  choices=("wipe", "switch"), labels=("连续扫色", "逐音换色")),
            Field("harmony_channels", "text", "", "顶部声部的 MIDI 通道"),
        ),
        build=build,
        size_bindings=lambda document, _values: {"size": {"lead": _canvas_scale(document)}},
    )
