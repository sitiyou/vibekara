# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only Studio tracks in absolute song seconds, independent of the template."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kara_templater import Document
    from namioto.karaoke.timed_lyrics import TimedLyrics


def lyrics(song: Document) -> list[dict]:
    lines = []
    for source in song.lyric_sources:
        units = []
        for unit in source.units:
            if not unit.segments:
                continue
            units.append(
                {
                    "start": min(s.start for s in unit.segments),
                    "end": max(s.end for s in unit.segments),
                    "text": source.text[unit.start : unit.end],
                    "reading": "".join(s.reading or "" for s in unit.segments),
                    "channel": unit.segments[0].midi_channel,
                }
            )
        lines.append(
            {
                "id": source.id,
                "start": source.start,
                "end": source.end,
                "text": source.text,
                "units": units,
                "channel": source.midi_channel,
            }
        )
    for event in song.events:
        if event.kind == "dialogue":
            lines.append(
                {
                    "id": f"ass-{event.index}",
                    "start": event.start,
                    "end": event.end,
                    "text": re.sub(r"\{[^}]*\}", "", event.text).replace(r"\N", " "),
                    "units": [],
                    "channel": None,
                }
            )
    return sorted(lines, key=lambda line: line["start"])


def _seconds(value: float) -> float:
    # A release computed as start + duration must equal the adjacent saved attack.
    return round(value, 9)


def sound_tracks(timing: TimedLyrics) -> dict:
    """Use Namioto's recording clock and Sound slots, before any subtitle fitting."""
    first_start = {}
    rows = list(zip(timing.lines, timing.spans, strict=True))
    for line, spans in rows:
        for sound, span in zip(line.sounds, spans, strict=True):
            if span is not None:
                first_start.setdefault(sound.channel, _seconds(span[0]))

    lines: list[dict] = []
    channels = set()
    previous_end = {}
    untimed = []
    for index, (line, spans) in enumerate(rows, 1):
        units = []
        for sound, span in zip(line.sounds, spans, strict=True):
            channel = sound.channel
            channels.add(channel)
            if span is None:
                # A .0 Sound consumes no NOTE. It never borrows its neighbour's duration.
                anchor = previous_end.get(channel, first_start.get(channel, 0))
                untimed.append(
                    {"channel": channel, "time": anchor, "text": sound.label}
                )
                continue
            start, end = map(_seconds, span)
            previous_end[channel] = end
            units.append(
                {
                    "start": start,
                    "end": end,
                    "text": sound.label,
                    "reading": sound.reading,
                    "channel": channel,
                }
            )
        if units:
            lines.append(
                {
                    "id": f"line-{index}",
                    "text": line.text,
                    "channel": line.track if line.track >= 0 else None,
                    "start": min(u["start"] for u in units),
                    "end": max(u["end"] for u in units),
                    "units": units,
                }
            )
    return {
        "lines": sorted(lines, key=lambda row: row["start"]),
        "voices": sorted(channels),
        "untimed": untimed,
    }


def nto_timeline(path: Path, offset_ms: int) -> dict:
    from namioto import project
    from namioto.karaoke.song_input import load_project_input

    source = project.load(path)
    # NOTE boundaries describe the recording. Only the subtitle clock has lead-in.
    result = {
        "notes": [
            {
                "start": _seconds(n.start),
                "end": _seconds(n.start + n.duration),
                "pitch": n.pitch,
                "channel": n.channel,
            }
            for n in sorted(source.notes, key=lambda note: note.start)
        ],
        "channels": {
            c.channel: {"color": c.color, "name": c.name} for c in source.channels
        },
        "bpm": source.settings.tempo.bpm,
        "grid": source.settings.editor.grid_offset_ms / 1000,
        "offset": offset_ms,
        "lines": [],
    }
    if not source.lyrics or not source.lyrics.text.strip():
        result["warning"] = "工程没有歌词"
    else:
        try:
            timing = load_project_input(path)
            result.update(sound_tracks(timing))
            readings = {}
            for line in result["lines"]:
                for unit in line["units"]:
                    readings.setdefault((unit["channel"], unit["start"]), []).append(
                        unit["reading"]
                    )
            for note in result["notes"]:
                note["reading"] = "".join(
                    readings.get((note["channel"], note["start"]), [])
                )
        except ValueError as error:
            result["warning"] = f"歌词映射失败：{error}"
    return result
