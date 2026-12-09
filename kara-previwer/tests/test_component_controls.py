import json

import pytest
from kara_previwer.compiler import run
from kara_previwer.proposals import decorate
from kara_templater import Document


def test_recipe_uses_stable_parameters_before_text_geometry_is_measured(tmp_path):
    recipe = tmp_path / "recipe.py"
    recipe.write_text('''
from kara_previwer.templates import ReviewField, body_size, font_family
from kara_templater import ChapterCue, Group, Rect, Scene, Track, WipeCue
from namioto.params import Field

def build(song, values):
    cue = ChapterCue(WipeCue(steps=values["steps"])) if values["lamps"] else None
    voice = Track(song, size=values["voice_em"], font=values["face"], chapter_cue=cue)
    harmony = Track(song, size=18, region=Rect(0, 0, 300, 300), anchor="top")
    group = Group((voice,))
    return Scene().add(harmony, group) if values["reverse"] else Scene().add(group, harmony)

def register(registry):
    registry.add(id="stable", title="Stable controls", build=build, parameters=(
        body_size("voice_em", 65.5),
        font_family("face", "DejaVu Sans"),
        Field("size", "int", 0, "Generic numeric parameter", low=0, high=5),
        Field("font", "text", "text", "Generic text parameter"),
        Field("reverse", "bool", False, "Swap painter order"),
        Field("lamps", "bool", False, "Count-in"),
        ReviewField("steps", "int", 3, "Count-in steps", low=1, high=6,
                    visible_when={"lamps": (True,)}),
    ))
''', encoding="utf-8")
    job = {"script": str(recipe), "template": "stable", "project": "lyrics.nto"}
    song = Document()
    schema = decorate(run({**job, "describe": True}, document=song))
    assert schema["size_fields"] == ["voice_em"]
    assert schema["fonts"] == {"face": []}
    condition = next(field for field in schema["parameters"] if field["name"] == "steps")
    assert condition["visible_when"] == {"lamps": (True,)}
    assert set(schema["values"]) == {field["name"] for field in schema["parameters"]}

    selected = run({**job, "describe": True, "inherited": {"voice_em": 100, "lamps": True, "retired": 0},
                    "values": {"voice_em": 111.25}}, document=song)
    assert selected["values"]["voice_em"] == 111.25
    assert selected["values"]["lamps"] is True
    assert "retired" not in selected["values"]
    selected = run({**job, "describe": True, "inherited": {
        "steps": 99, "voice_em": "obsolete", "lamps": True,
    }}, document=song)
    assert selected["values"]["steps"] == 3
    assert selected["values"]["voice_em"] == 65.5
    assert selected["values"]["lamps"] is True
    assert selected["not_inherited"] == ["steps", "voice_em"]

    for reverse in (False, True):
        path = tmp_path / f"scene-{reverse}.json"
        result = run({**job, "values": {"reverse": reverse, "voice_em": 111.25, "lamps": True, "steps": 4},
                      "portable_output": str(path), "font_dir": str(tmp_path / "fonts")}, document=song)
        draws = json.loads(path.read_text())["draws"]
        main = draws[int(reverse)]["group"]["draws"][0]["track"]["layout"]
        other = draws[int(not reverse)]["track"]["layout"]
        assert main["size"] == result["values"]["voice_em"] == 111.25
        assert main["track"]["chapterCue"]["preset"]["steps"] == 4
        assert other["size"] == 18

    for value in (0, -1, float("nan")):
        with pytest.raises(ValueError, match="voice_em"):
            run({**job, "describe": True, "values": {"voice_em": value}}, document=song)
    with pytest.raises(ValueError, match="unknown parameters.*track.1.size"):
        run({**job, "describe": True, "values": {"track.1.size": 72}}, document=song)


def test_material_bound_parameter_can_require_a_scene_rebuild():
    from kara_previwer.bundle import cache_values
    from kara_previwer.compiler import material_fields
    from kara_previwer.templates import Field, ReviewField
    from kara_templater import MaterialClip, PaintInput, PathDraw, Scene, VectorPath

    fields = (
        Field("color_gain", "float", 0.8, "Color gain"),
        ReviewField("scale", "float", 0.5, "Radius and paint scale", rebuild_scene=True),
    )
    defaults = {field.name: field.default for field in fields}
    draw = PathDraw(VectorPath.circle(12), 0, 2, materials=(
        MaterialClip("paint", arguments=(PaintInput("color_gain", 0.8), PaintInput("scale", 0.5))),
    ))
    fields_for_shader = material_fields(Scene().add(draw), fields, defaults)
    assert fields_for_shader == ["color_gain"]
    proposal = {"parameters": [], "material_fields": fields_for_shader, "values": defaults}
    assert cache_values(proposal, {"color_gain": 0.9, "scale": 0.75}) == {
        "color_gain": 0.8,
        "scale": 0.75,
    }


def test_wire_rgb_and_fractional_reference_sizes_match_template_fields():
    from kara_previwer.bundle import validate_values
    from kara_previwer.templates import Field, parameter_value

    field = Field("ink", "color", "#a0b1c2", "Ink")
    value = parameter_value(field, field.default)
    assert value == "a0b1c2"
    validate_values({"parameters": [{"name": "ink", "kind": "color"}]}, {"ink": value})
    for bad in ("abc", "abcdefff", 123456):
        with pytest.raises(ValueError, match="six-digit RGB"):
            parameter_value(field, bad)

    assert decorate({
        "parameters": [{"name": "base", "kind": "float"}, {"name": "scale", "kind": "int"}],
        "percent_of": {"scale": "base"},
    })["percent_of"] == {"scale": "base"}


def body_size_hint(scene):
    [track] = scene.layout().tracks
    return track.body_size_hint


def test_size_suggestion_uses_shaped_width_for_same_character_count():
    from kara_templater import Group, LyricSegment, LyricSource, LyricUnit, Rect, Scene, Track

    def hint(text):
        units = (LyricUnit(0, len(text), (LyricSegment(1, 2),)),)
        line = LyricSource("verse", 1, 2, text, units)
        track = Track((line,), rows=1, region=Rect(0, 0, 440, 640), font="DejaVu Sans")
        return body_size_hint(Scene(width=720, height=720).add(Group((track,))))

    assert hint("WWWWWWWWWW") < hint("iiiiiiiiii")


def test_size_suggestion_uses_the_ass_ruby_and_allocated_rows():
    from kara_templater import Rect, RowFit, Scene, SoloLine, Track

    def scene(text, **options):
        doc = Document.parse(
            "[Script Info]\nPlayResX: 720\nPlayResY: 720\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            f"Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{text}"
        )
        return Scene(width=720, height=720).add(
            Track(doc, region=Rect(0, 0, 720, 200), font="DejaVu Sans", row_reference="top", **options)
        )

    annotated = scene(r"{\k40}森|も{\k30}#|り")
    plain = scene(r"{\k70}森")
    [track] = annotated.layout().tracks
    [line] = track.lines
    assert body_size_hint(annotated) < body_size_hint(plain)
    assert body_size_hint(annotated) == pytest.approx(line.em_size * (200 - 80 - 30) / (2 * line.bounds.height))
    fitted = scene(r"{\k40}森|も{\k30}#|り", row_fit=RowFit(clearance=16))
    assert body_size_hint(fitted) == pytest.approx(line.em_size * (200 - 80 - 16) / (2 * line.bounds.height))
    fixed = scene(r"{\k40}森|も{\k30}#|り", row_step=65)
    assert body_size_hint(fixed) == pytest.approx(line.em_size * (200 - 80 - 65) / line.bounds.height)
    solo = scene(r"{\k40}森|も{\k30}#|り", line_placements={
        line.id: SoloLine(region=Rect(0, 0, 720, 150))
    })
    assert body_size_hint(solo) == pytest.approx(line.em_size * (150 - 75) / line.bounds.height)


def test_size_suggestion_uses_native_record_selection():
    from kara_templater import Scene, SourceFilter, Track

    doc = Document.parse(
        "[Script Info]\nPlayResX: 720\nPlayResY: 720\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        r"Dialogue: 0,0:00:01.00,0:00:02.00,A,,0,0,0,,{\k100}WWWWWWWWWWWWWW" "\n"
        r"Dialogue: 0,0:00:03.00,0:00:04.00,B,,0,0,0,,{\k100}日" "\n"
    )

    def hint(*styles):
        return body_size_hint(Scene(width=720, height=720).add(
            Track(doc, rows=1, select=SourceFilter(styles=styles), font="DejaVu Sans")
        ))

    assert hint("A", "B") == pytest.approx(hint("A"))
    assert hint("A") < hint("B")
    assert hint("missing") is None


def test_size_bindings_use_selected_tracks_and_convert_before_combining():
    from kara_previwer.font_sizes import size_hints
    from kara_previwer.templates import Registry, body_size
    from kara_templater import LyricSegment, LyricSource, LyricUnit, Rect, Scene, Track

    text = "wide lyrics"
    line = LyricSource("verse", 1, 2, text, (LyricUnit(0, len(text), (LyricSegment(1, 2),)),))
    scene = Scene(width=1280, height=720).add(
        Track((line,), id="lead", rows=1, region=Rect(0, 350, 800, 360), font="DejaVu Sans"),
        Track((line,), id="harmony", rows=1, region=Rect(0, 0, 200, 300), font="DejaVu Sans"),
    )
    lead, harmony = (track.body_size_hint for track in scene.layout().tracks)
    assert harmony < lead
    registry = Registry()
    registry.add(
        id="recipe", title="Size bindings", build=lambda *_: scene,
        parameters=tuple(body_size(name, 72) for name in ("main", "shared", "unbound")),
        size_bindings={
            "main": {"lead": 2 / 3, "optional": 1},
            "shared": {"lead": 1, "harmony": harmony / (2 * lead)},
        },
    )
    assert size_hints(scene, registry.get("recipe"), None, {}) == pytest.approx({
        "main": lead * 1.5,
        "shared": lead,
    })
