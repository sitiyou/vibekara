from copy import deepcopy

from kara_previwer.components import inspect_components


def test_controls_follow_tracks_and_presets_without_changing_the_template_graph():
    markers = [
        {"id": "a", "preset": "start", "placement": "inline"},
        {"id": "b", "preset": "start", "placement": "independent"},
    ]
    track = {
        "source": {"lines": [{"cues": markers}]},
        "layout": {
            "size": 100,
            "track": {
                "transitions": {"morph": 0.3, "entry": "tracking_in"},
                "cues": {
                    "start": {
                        "type": "wipe",
                        "lineEdge": "above",
                        "size": 70,
                        "steps": 4,
                        "direction": "top_to_bottom",
                    }
                },
            },
        },
        "output": {"highlight": {"type": "wipe", "color": 123, "rubyColor": 456, "scanline": {}}},
    }
    payload = {"draws": [{"group": {"draws": [{"track": track}]}}, {"track": deepcopy(track)}]}
    original = deepcopy(payload)
    schema = inspect_components(payload, {}, {"size": 100})
    defaults = {field.name: field.default for field in schema.fields}
    cue = "track.1.cue.start."
    assert defaults[cue + "step_duration_hint"] == 1.0
    assert payload == original
    assert defaults[cue + "placement"] == "mixed" and defaults[cue + "size"] == 70
    assert "track.1.size" not in defaults
    assert schema.visible_when[cue + "shape"] == {cue + "type": ["signal", "wipe"]}
    inspect_components(
        payload,
        {
            cue + "type": "text",
            cue + "size": 85,
            cue + "steps": 5,
            cue + "step_duration_hint": 0.3,
            cue + "placement": "below",
            "track.1.highlight": "switch",
            "track.1.morph": 0,
        },
        {"size": 100},
    )
    spec = track["layout"]["track"]
    assert spec["cues"]["start"] == {
        "type": "text",
        "steps": 5,
        "lineEdge": "below",
        "step_duration_hint": 0.3,
        "fontSize": 85,
    }
    assert all(m["placement"] == "independent" for m in markers)
    assert spec["transitions"] == {"entry": "tracking_in"}
    assert track["output"]["highlight"] == {"type": "switch", "color": 123, "rubyColor": 456}
    assert payload["draws"][1] == original["draws"][1]


def test_font_inputs_keep_arbitrary_names_and_scale_ruby_with_body():
    track = {"layout": {"size": 100, "border": 4, "rubyStyle": {"size": 45, "border": 2}},
             "font": {"family": "Original", "italic": True}, "output": {"color": 0x22446680}}
    graph = {"draws": [{"track": track}]}
    original = deepcopy(graph)
    fields = {f.name: f for f in inspect_components(graph, {}).fields}
    assert graph == original
    assert fields["track.1.rubyFont"].default == ""
    assert fields["track.1.font"].kind == "text"
    inspect_components(graph, {"track.1.font": "Unlisted body", "track.1.rubyFont": "Unlisted ruby",
                               "track.1.size": 120, "track.1.color": "FEDCBA"})
    assert track["font"] == {"family": "Unlisted body", "italic": True}
    assert track["rubyFont"] == "Unlisted ruby"
    assert track["layout"]["rubyStyle"]["size"] == 54
    assert track["output"]["color"] == 0xFEDCBA80


def test_body_size_limit_measures_all_rows_with_the_selected_font_and_region():
    from kara_previwer.font_sizes import fits_region, maximum_body_size
    from kara_templater import (
        LyricSegment,
        LyricSource,
        LyricUnit,
        Rect,
        Scene,
        Track,
        layout_tracks,
    )

    def line(text, start):
        return LyricSource(str(start), start, start + 1, text, (
            LyricUnit(0, len(text), (LyricSegment(start, start + 1),)),
        ))

    def scene(size, font="sans-serif", width=1280):
        return Scene(width=1280, height=720).add(Track(
            source=(line("i", 1), line("i" * 24, 8)), size=size, font=font,
            region=Rect(0, 0, width, 720),
        )).to_portable()

    def limit(font, width):
        return maximum_body_size("track.1.size", lambda size: scene(size, font, width))

    upper = limit("monospace", 1280)
    assert 50 < upper < limit("sans-serif", 1280)
    assert limit("monospace", 800) < upper
    assert limit("monospace", 100) is None
    for candidate, expected in [(upper, True), (upper + 1, False)]:
        track = scene(candidate, "monospace")["draws"][0]["track"]
        assert fits_region(track, layout_tracks([track])["tracks"][0]) is expected


def test_generated_body_size_starts_at_the_floor_even_when_the_template_is_smaller():
    import pytest

    graph = {"draws": [{"track": {"layout": {"size": 40}, "output": {}}}]}
    fields = inspect_components(graph, {})
    size = next(field for field in fields.fields if field.name == "track.1.size")
    assert size.default == size.low == graph["draws"][0]["track"]["layout"]["size"] == 50
    assert fields.source_sizes == {"track.1.size": 40}
    with pytest.raises(ValueError):
        inspect_components(graph, {"track.1.size": 49})
