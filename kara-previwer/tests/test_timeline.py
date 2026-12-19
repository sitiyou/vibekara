# SPDX-License-Identifier: AGPL-3.0-only
import json
from pathlib import Path

import pytest
from kara_previwer.timeline import nto_timeline

EXAMPLE = Path(__file__).resolve().parents[2] / "studio/tests/example.nto"


def test_song_clock_is_independent_of_subtitle_offset():
    tracks = nto_timeline(EXAMPLE, -100)
    assert tracks["notes"] == [
        {"start": 1, "end": 2, "pitch": 60, "channel": 0, "reading": "A"}
    ]
    (line,) = tracks["lines"]
    (unit,) = line["units"]
    assert line["start"] == unit["start"] == 1
    assert line["end"] == unit["end"] == 2
    assert unit["text"] == "A"


@pytest.mark.parametrize("text", ["", "あいうえお"])
def test_missing_or_unmapped_lyrics_keep_notes_and_report_problem(tmp_path, text):
    data = json.loads(EXAMPLE.read_text())
    data["lyrics"]["text"] = text
    data["editor"]["grid_offset_ms"] = 125
    path = tmp_path / "song.nto"
    path.write_text(json.dumps(data))
    tracks = nto_timeline(path, 0)
    assert tracks["warning"]
    assert tracks["grid"] == 0.125
    assert tracks["lines"] == []
    assert tracks["notes"][0]["pitch"] == 60


def test_raw_sounds_preserve_releases_and_detached_kana(tmp_path):
    data = json.loads(EXAMPLE.read_text())
    data["lyrics"]["text"] = "るっ.0て\nずっ.0と離[はな]"
    data["notes"] = [
        {"start": start, "duration": duration, "pitch": 60, "channel": 0}
        for start, duration in [
            (169.8911, 0.9722),
            (170.8633, 0.2778),
            (171.1411, 0.5556),
            (171.6967, 0.2777),
            (171.9744, 0.2778),
            (172.2522, 0.2778),
        ]
    ]
    data["note_id"] = len(data["notes"])
    path = tmp_path / "song.nto"
    path.write_text(json.dumps(data))
    tracks = nto_timeline(path, -100)
    assert tracks["voices"] == [0]
    first, second = tracks["lines"]
    assert first["end"] == second["start"] == 171.1411
    assert [unit["reading"] for unit in second["units"]] == ["ず", "と", "は", "な"]
    assert second["units"][0]["end"] == pytest.approx(171.6967)
    assert [item["text"] for item in tracks["untimed"]] == ["っ", "っ"]
    assert [item["time"] for item in tracks["untimed"]] == pytest.approx(
        [170.8633, 171.6967]
    )
    assert nto_timeline(path, 150)["lines"] == tracks["lines"]
