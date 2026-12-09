# SPDX-License-Identifier: AGPL-3.0-only
"""Read an editable Namioto project as a kara-templater lyric document."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kara_templater import Document, LyricSource
    from namioto.karaoke.sounds import Container, SoundLine
    from namioto.karaoke.timed_lyrics import TimedLyrics


DEFAULT_OFFSET_MS = -100


@dataclass(frozen=True, slots=True)
class _Segment:
    start_ms: float
    end_ms: float
    midi_channel: int
    color_channel: int
    reading: str | None = None
    silent: bool = False

    @property
    def duration_ms(self) -> float:
        return self.end_ms - self.start_ms


@dataclass(frozen=True, slots=True)
class _TextUnit:
    text: str
    midi_channel: int
    color_channel: int
    segments: tuple[_Segment, ...] = ()
    ruby_continuation: bool = False

    def at(self, time_ms: float, *, silent: bool = False) -> _TextUnit:
        return replace(self, segments=(
            _Segment(time_ms, time_ms, self.midi_channel, self.color_channel, silent=silent),
        ))


def _plain_unit(container: Container, index: int) -> _TextUnit:
    midi_channel = container.channels[index]
    color_channel = container.color_channels[index]
    return _TextUnit(container.atoms[index], midi_channel, midi_channel if color_channel is None else color_channel)


def _fit_releases(segments: tuple[_Segment, ...], text: str) -> tuple[_Segment, ...]:
    if len(segments) < 2:
        return segments
    from namioto.document import OVERLAP_SLACK

    latest_by_channel: dict[int, int] = {}
    fitted = list(segments)
    for index, current in enumerate(segments):
        previous_index = latest_by_channel.get(current.midi_channel)
        latest_by_channel[current.midi_channel] = index
        if previous_index is None:
            continue
        previous = fitted[previous_index]
        if previous.end_ms <= current.start_ms:
            continue
        if current.start_ms < max(previous.start_ms, previous.end_ms - OVERLAP_SLACK * 1000):
            raise ValueError(f"overlapping segments in {text!r}, MIDI channel {current.midi_channel}")
        # Saved starts and durations may round independently. Preserve the next attack.
        fitted[previous_index] = replace(previous, end_ms=current.start_ms)
    return tuple(fitted)


def _source_units(
    line: SoundLine, spans: tuple[tuple[float, float] | None, ...], offset_ms: int
) -> tuple[list[_TextUnit], list[_Segment]]:
    sounds_by_container = defaultdict(list)
    for sound in line.sounds:
        sounds_by_container[sound.container].append(sound)

    # A wholly unvoiced ruby after the last note is displayed at release.
    # A dropped reading within a sung ruby still shares that phrase's sweep.
    last_sung = -1
    sung_rubies: set[int] = set()
    for sound, span in zip(line.sounds, spans, strict=True):
        if span is not None and span[1] > span[0] and span[1] * 1000 + offset_ms > 0:
            last_sung = sound.index
            if sound.rubied:
                sung_rubies.add(line.containers[sound.container].key[1])

    units = []
    timed = []
    for index, container in enumerate(line.containers):
        is_plain = container.key[0] == "top"
        cursor = 0
        for position, sound in enumerate(sounds_by_container[index]):
            if is_plain:
                units.extend(_plain_unit(container, i) for i in range(cursor, sound.first_atom))
            midi = sound.channel
            color = midi if sound.color_channel is None else sound.color_channel
            reading = sound.reading if sound.rubied else None
            span = spans[sound.index]
            segment = None
            if span is not None:
                start, end = (seconds * 1000 + offset_ms for seconds in span)
                if end < start:
                    raise ValueError(f"reversed interval {start}..{end} for {sound.label!r}")
                if end > 0 or offset_ms >= 0:
                    segment = _Segment(max(0, start), max(0, end), midi, color, reading)
                    timed.append(segment)
            if sound.rubied and segment is None:
                previous = units[-1].segments if position else ()
                anchor = previous[-1].end_ms if previous else next(
                    (max(0, span[0] * 1000 + offset_ms) for span in spans[sound.index:] if span is not None),
                    timed[-1].end_ms if timed else 0,
                )
                silent = sound.index > last_sung and container.key[1] not in sung_rubies
                segment = _Segment(anchor, anchor, midi, color, reading, silent=silent)
            if sound.rubied and position and segment is not None:
                unit = units[-1]
                units[-1] = replace(unit, segments=(*unit.segments, segment))
            else:
                units.append(_TextUnit(
                    sound.base if sound.rubied else sound.reading,
                    midi,
                    color,
                    (segment,) if segment is not None else (),
                    ruby_continuation=container.key[0] == "part" and container.key[2] > 0,
                ))
            cursor = sound.last_atom + 1
        if is_plain:
            units.extend(_plain_unit(container, i) for i in range(cursor, len(container.atoms)))
    for index, unit in enumerate(units):
        if len(unit.segments) > 1:
            units[index] = replace(unit, segments=_fit_releases(unit.segments, unit.text))
    return units, timed


def _anchor_untimed_units(units: list[_TextUnit], first_ms: float) -> list[_TextUnit]:
    preceding = []
    previous = None
    for unit in units:
        preceding.append(previous)
        if unit.segments:
            previous = unit
    following = None
    for index in range(len(units) - 1, -1, -1):
        unit = units[index]
        if unit.segments:
            following = (unit.color_channel, unit.segments[0].start_ms)
            continue
        previous = preceding[index]
        if following is not None and (
            previous is None or (previous.color_channel != unit.color_channel and unit.color_channel == following[0])
        ):
            units[index] = unit.at(following[1])
        else:
            segment = previous.segments[-1] if previous is not None else None
            anchor = segment.end_ms if segment is not None else first_ms
            units[index] = unit.at(anchor, silent=segment is not None and segment.silent)
    return units


def _give_visible_time(units: list[_TextUnit], offset_ms: int) -> list[_TextUnit]:
    """Give zero-duration characters a sweep without shifting notes across a rest."""
    entries = [(i, j, segment) for i, unit in enumerate(units) for j, segment in enumerate(unit.segments)]
    durations = [segment.duration_ms for _, _, segment in entries]
    bounds = [0]
    for index, ((_, _, before), (_, _, after)) in enumerate(zip(entries, entries[1:]), 1):
        if before.midi_channel != after.midi_channel or after.start_ms - before.end_ms > 1e-6:
            bounds.append(index)
    bounds.append(len(entries))

    adjusted = [list(unit.segments) for unit in units]
    next_attack: dict[int, float] = {}
    for first, stop in reversed(list(zip(bounds, bounds[1:]))):
        if first == stop:
            continue
        onset = entries[first][2]
        release = max(segment.end_ms for _, _, segment in entries[first:stop])
        spare = max(0, next_attack.get(onset.midi_channel, float("inf")) - release)
        next_attack[onset.midi_channel] = onset.start_ms
        for index in range(first, stop):
            i, _, segment = entries[index]
            if (segment.silent or durations[index] or not units[i].text.strip()
                    or (offset_ms < 0 and segment.end_ms == 0)):
                continue
            for donors in (range(index - 1, first - 1, -1), range(index + 1, stop)):
                donor = next((j for j in donors if durations[j] >= 160), None)
                if donor is not None:
                    durations[donor] -= 80
                    durations[index] = 80
                    break
            else:
                durations[index] = min(10, spare)
                spare -= durations[index]

        shift = 0
        for index in range(first, stop):
            i, j, segment = entries[index]
            duration = durations[index]
            start = max(0, segment.start_ms + shift)
            end = start + duration
            if start != segment.start_ms or end != segment.end_ms:
                adjusted[i][j] = replace(segment, start_ms=start, end_ms=end)
            shift += duration - segment.duration_ms
    return [
        replace(unit, segments=_fit_releases(tuple(segments), unit.text))
        for unit, segments in zip(units, adjusted, strict=True)
    ]


def _lyric_source(
    line: SoundLine, spans: tuple[tuple[float, float] | None, ...], offset_ms: int, identity: str
) -> LyricSource | None:
    from kara_templater import LyricSegment, LyricSource, LyricUnit

    if len(spans) != len(line.sounds):
        raise ValueError(f"expected {len(line.sounds)} sound timings, found {len(spans)}")
    units, timed = _source_units(line, spans, offset_ms)
    if not timed:
        return None
    voiced = [segment for segment in timed if segment.duration_ms > 0] or timed
    first_ms = min(segment.start_ms for segment in voiced)
    last_ms = max(segment.end_ms for segment in voiced)
    units = _give_visible_time(_anchor_untimed_units(units, first_ms), offset_ms)
    last_ms = max(last_ms, max(segment.end_ms for unit in units for segment in unit.segments))

    position = 0
    lyric_units = []
    for unit in units:
        end = position + len(unit.text)
        segments = tuple(
            LyricSegment(
                start=segment.start_ms / 1000,
                end=segment.end_ms / 1000,
                reading=segment.reading or None,
                mode="join" if unit.ruby_continuation or i > 0 else "spill",
                color_channel=segment.color_channel,
                midi_channel=segment.midi_channel,
            )
            for i, segment in enumerate(unit.segments)
        )
        lyric_units.append(LyricUnit(start=position, end=end, segments=segments))
        position = end
    return LyricSource(
        id=identity,
        start=first_ms / 1000,
        end=max(first_ms + 1, last_ms) / 1000,
        text="".join(unit.text for unit in units),
        units=tuple(lyric_units),
        chapter=str(line.chapter),
        midi_channel=None if line.track == -1 else line.track,
    )


def document_from_timing(
    timing: TimedLyrics,
    *,
    offset_ms: int = DEFAULT_OFFSET_MS,
    width: int = 1920,
    height: int = 1080,
) -> Document:
    """Convert Namioto's timings, readings and channel metadata once."""
    from kara_templater import Color, Document

    if type(offset_ms) is not int or not -2147483647 <= offset_ms <= 2147483647:
        raise ValueError("offset_ms must be an integer between -2147483647 and 2147483647")
    if len(timing.lines) != len(timing.spans):
        raise ValueError(f"expected timings for {len(timing.lines)} lyric lines, found {len(timing.spans)}")

    palette = {}
    for channel, color in timing.channel_colors.items():
        if type(channel) is not int or not 0 <= channel < 16:
            raise ValueError("a color channel must be between 0 and 15")
        if not isinstance(color, str):
            raise TypeError("channel colors must be six-digit RGB colors")
        rgb = color.removeprefix("#")
        if len(rgb) != 6:
            raise ValueError(f"channel {channel}: expected a six-digit RGB color")
        palette[channel] = Color.hex("#" + rgb)

    lyrics = []
    for number, (line, spans) in enumerate(zip(timing.lines, timing.spans, strict=True), 1):
        identity = f"line-{number}"
        try:
            source = _lyric_source(line, spans, offset_ms, identity)
        except ValueError as error:
            raise ValueError(f"{identity}: {error}") from error
        if source is not None:
            lyrics.append(source)
    return Document.from_lyrics(lyrics, width=width, height=height, bpm=timing.bpm, channel_colors=palette)


def load_nto(
    path: str | Path,
    *,
    offset_ms: int = DEFAULT_OFFSET_MS,
    width: int = 1920,
    height: int = 1080,
) -> Document:
    """Load a saved Namioto project without applying template-specific voice roles."""
    from namioto.karaoke.song_input import load_project_input

    return document_from_timing(load_project_input(path), offset_ms=offset_ms, width=width, height=height)
