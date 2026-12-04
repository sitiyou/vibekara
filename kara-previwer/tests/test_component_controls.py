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


def test_size_suggestions_use_only_text_and_track_geometry():
    from kara_previwer.font_sizes import size_tracks

    track = {"layout": {"size": 40, "vertical": True, "track": {"region": [0, 0, 300, 640]}},
             "source": {"lines": [{"text": "星a", "units": [{"segments": [{"reading": "ほし"}]}]}]}}
    [summary] = size_tracks({"width": 720, "height": 720, "draws": [{"track": track}]})
    assert summary["extent"] == [640, 300]
    assert (summary["body"], summary["ruby"], summary["count"]) == (1.55, 2, 2)


def test_generated_body_size_preserves_finite_positive_values():
    import pytest

    graph = {"draws": [{"track": {"layout": {"size": 40}, "output": {}}}]}
    fields = inspect_components(graph, {})
    size = next(field for field in fields.fields if field.name == "track.1.size")
    assert size.default == graph["draws"][0]["track"]["layout"]["size"] == 40
    for bad in (0, -1, float("nan")):
        with pytest.raises(ValueError):
            inspect_components(graph, {"track.1.size": bad})


def test_ass_size_estimate_counts_karaoke_body_and_ruby():
    from kara_previwer.font_sizes import size_tracks
    from kara_templater import Document, Track

    doc = Document.parse(
        "[Script Info]\nPlayResX: 720\nPlayResY: 720\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        r"Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\k40}森|も{\k30}#|り"
    )
    [summary] = size_tracks({"width": 720, "height": 720, "draws": [{"track": Track(source=doc).to_portable()}]})
    assert (summary["body"], summary["ruby"], summary["count"]) == (1, 2, 1)


def test_ass_size_estimate_uses_native_record_ids_and_style_selection():
    from kara_previwer.font_sizes import size_tracks
    from kara_templater import Document, SourceFilter, Track

    text = """[Script Info]
PlayResX: 720
PlayResY: 720
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:02.00,A,,0,0,0,,{\\k100}日
Dialogue: 0,0:00:03.00,0:00:04.00,B,,0,0,0,,{\\k100}日本語
"""
    doc = Document.parse(text)
    track = Track(source=doc, select=SourceFilter(styles=("B",))).to_portable()
    track["layout"]["track"]["records"] = [doc.events[1].record_index]
    [summary] = size_tracks({"width": 720, "height": 720, "draws": [{"track": track}]})
    assert summary["count"] == 3
    track["layout"]["track"]["records"] = [doc.events[0].record_index]
    [empty] = size_tracks({"width": 720, "height": 720, "draws": [{"track": track}]})
    assert empty["count"] == 0


def test_review_round_trip_keeps_authored_phase_and_only_changes_selected_outline():
    import json

    phase = {"cycle": [{"type": "slide", "offset": [0, .5], "curve": "smooth"}]}
    output = {"effects": [{"binding": "edge", "span": {"line": "verse", "phrase": "AB", "occurrence": 2},
                           "mode": "replace", "sungOutline": 0xFFFFFF80}]}
    track = {"layout": {"track": {"transitions": {"entryByLine": {"verse": phase}}}}, "output": output}
    graph = {"draws": [{"track": track}]}
    saved = json.dumps(graph)
    fields = inspect_components(graph, {})
    assert json.dumps(graph) == saved
    keys = {f.name: f.default for f in fields.fields}
    assert keys["track.1.entryByLine.verse"] == "recipe"
    reopened = json.loads(saved)
    inspect_components(reopened, {"track.1.effects.1.edge.sungOutline": "FEDCAB"})
    expected = json.loads(saved)
    expected["draws"][0]["track"]["output"]["effects"][0]["sungOutline"] = 0xFEDCAB80
    assert reopened == expected
