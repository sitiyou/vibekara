"""Declarative review directions and revisions based on a submitted snapshot."""

import filecmp
import json
import re
from pathlib import Path

from .bundle import (
    compiled,
    portable_bundle,
    prepare,
    segment_clip,
    validate_values,
)
from .font_sizes import size_names

CATALOG = {
    "directions": "manifest paths in alternatives, same clip and clock",
    "presets": "title, description, values",
    "focus": "parameter names emphasized this round",
    "groups": "mapping from display title to parameter names",
    "percent_of": "mapping from integer percentage fields to integer size fields",
    "fonts": "mapping from parameter name to ordered font family names",
    "sample": "optional custom text used to preview fonts",
    "favorite": "saved template ID from preferences.py; supply target clip and compiler.project",
    "parameters": ["choice", "color", "bool", "int", "float", "text"],
}

def decorate(p):
    p["size_fields"] = size_names(p["parameters"])
    if "material_fields" in p:
        p["material_fields"] = [name for name in p["material_fields"] if name not in p["size_fields"]]
    names = {f["name"] for f in p["parameters"]}
    suggestions = p.setdefault("fonts", {})
    for f in p["parameters"]:
        name = f["name"]
        if f["kind"] == "text" and (
            name.lower() in {"font", "fontname", "font_family", "ruby_font"}
            or re.fullmatch(r"track\.\d+\.(font|rubyFont)", name)
        ):
            suggestions.setdefault(name, [])
    for field, options in suggestions.items():
        if field not in names or not isinstance(options, list):
            raise ValueError("invalid fonts field")
    for group in [p.get("focus", []), *p.get("groups", {}).values()]:
        if not isinstance(group, list) or not set(group) <= names:
            raise ValueError("unknown focus or group field")
    percent_of = p.get("percent_of", {})
    integers = {f["name"] for f in p["parameters"] if f["kind"] == "int"}
    if not isinstance(percent_of, dict) or any(
        not isinstance(size, str) or percent not in integers
        or size not in integers or size in percent_of
        for percent, size in percent_of.items()
    ):
        raise ValueError("percent_of must link integer percentages to integer sizes")
    return p


def media_clock(clip):
    return {k: v for k, v in clip.items() if k != "fallback"}


def same_reviewed_clip(session, reference, option):
    first = media_clock(reference["clip"])
    second = media_clock(option["clip"])
    for key in ("audio", "background"):
        source = first.pop(key, None)
        candidate = second.pop(key, None)
        if source != candidate and (
            source is None
            or candidate is None
            or not filecmp.cmp(
                session.media_path(source), session.media_path(candidate), shallow=False,
            )
        ):
            return False
    return first == second


def verify_direction(session, reference, option):
    if not same_reviewed_clip(session, reference, option):
        raise ValueError("directions must share the reviewed clip")


def directions(session, manifest, inherited):
    primary = decorate(prepare(session, manifest, inherited))
    alternatives = primary.pop("alternatives", [])
    primary["directions"] = []
    for path in alternatives:
        option = decorate(prepare(session, manifest.parent / path))
        option.setdefault("sample", primary.get("sample", ""))
        verify_direction(session, primary, option)
        primary["directions"].append(option)
    return primary


def selected(revision, index=0):
    if type(index) != int or not 0 <= index <= len(revision.get("directions", [])):
        raise ValueError("unknown direction")
    if index:
        return dict(revision["directions"][index - 1], version=revision["version"])
    return revision


def revise(session, base, token, patch, directory=Path(".")):
    event = next(
        (
            e
            for e in session.events(0)
            if e.get("token") == token and e["kind"] == "feedback"
        ),
        None,
    )
    if not event or event.get("base", event["version"]) != base:
        raise ValueError("feedback base differs from revision")
    revision = session.state()["revisions"][event["version"] - 1]
    option = selected(revision, event.get("direction", 0))
    if set(patch) - {
        "values",
        "focus",
        "groups",
        "summary",
        "presets",
        "alternatives",
        "manifest",
    }:
        raise ValueError("unknown revision field")
    patch = dict(patch)
    alternatives = patch.pop("alternatives", [])
    if "manifest" in patch:
        new = directions(session, directory / patch.pop("manifest"), {})
        if not same_reviewed_clip(session, option, new):
            raise ValueError("replacement template must share the reviewed clip")
        option = new
    values = dict(option["values"])
    dropped = []
    for name, value in event["values"].items():
        candidate = {**values, name: value}
        try:
            validate_values(option, candidate)
            values = candidate
        except ValueError:
            dropped.append(name)
    values.update(patch.get("values", {}))
    validate_values(option, values)
    result = {k: v for k, v in option.items() if k not in {"directions", "version"}}
    result.update(patch, values=values)
    if values != option["values"] and size_names(result["parameters"]):
        result["portable"] = portable_bundle(session, result, values)
    if values != option["values"]:
        result["clip"] = media_clock(option["clip"])
    result["not_inherited"] = dropped
    if alternatives:
        result["directions"] = []
        for path in alternatives:
            candidate = directions(session, directory / path, {})
            verify_direction(session, option, candidate)
            result["directions"].append(candidate)
    decorate(result)
    for preset in result.get("presets", []):
        validate_values(result, {**values, **preset["values"]})
    if "config" in option:
        clip = option["clip"]
        entry = (
            segment_clip(clip, clip.get("entry_frame", 0))
            if "segment_frames" in clip
            else clip
        )
        result["hook"] = compiled(session, {**result, "clip": entry}, values)
    return session.publish(base, result, token)


def save_package(session, option, values):
    from .bundle import local_config

    if not option.get("config"):
        raise ValueError("收藏需要能重建的模板源，当前只有编译好的 hook")
    cfg = local_config(session, option)
    return Path(cfg["script"]), {
        "template": option["template"],
        "version": option["version"],
        "values": values,
        "fonts": option.get("fonts", {}),
        "faces": option.get("faces", {}),
        "percent_of": option.get("percent_of", {}),
        "dependencies": list(
            dict.fromkeys(["namioto", "kara-templater>=2.1.0,<3", *cfg.get("dependencies", [])])
        ),
        "resources": cfg.get("resources", []),
    }


def reuse(session, option, package, base):
    from tempfile import TemporaryDirectory

    from .bundle import local_config

    if not option.get("config"):
        raise ValueError("目标歌曲需要 KRC 与 MIDI 编译源")
    directory, meta = package
    cfg = local_config(session, option)
    cfg["script"] = str(directory / "template.py")
    cfg["dependencies"] = meta.get("dependencies", [])
    cfg["resources"] = {
        name: str(directory / name) for name in meta.get("resources", [])
    }
    clip = media_clock(option["clip"])
    for key in ("background", "audio", "fallback"):
        if key in clip:
            clip[key] = str(session.media_path(clip[key]))
    manifest = {
        "template": meta["template"],
        "clip": clip,
        "values": meta["values"],
        "fonts": meta["fonts"],
        "faces": meta.get("faces", {}),
        "percent_of": meta.get("percent_of", {}),
        "compiler": cfg,
        "summary": "从我的模板开始",
        "sample": option.get("sample", ""),
    }
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "manifest.json"
        path.write_text(json.dumps(manifest))
        return session.publish(base, directions(session, path, {}))
