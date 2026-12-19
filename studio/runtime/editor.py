"""Trusted template execution inside a Pyodide worker."""

import json
import runpy
from dataclasses import asdict
from pathlib import Path

from kara_previwer.compiler import material_fields
from kara_previwer.templates import load_templates
from kara_previwer.timing import load_nto
from kara_templater import Document, LyricSegment, LyricSource, LyricUnit


def read_song(path, offset):
    if path.suffix == ".nto":
        return load_nto(path, offset_ms=offset)
    if path.suffix == ".ass":
        return Document.load(path)
    if path.suffix != ".json":
        raise ValueError("Expected .nto, .ass or .json")
    data = json.loads(path.read_text())
    for line in data["lines"]:
        for unit in line["units"]:
            unit["segments"] = tuple(LyricSegment(**seg) for seg in unit["segments"])
        line["units"] = tuple(LyricUnit(**unit) for unit in line["units"])
    data["lines"] = [LyricSource(**line) for line in data["lines"]]
    return Document.from_lyrics(**data)


def read_timeline(path, offset):
    from kara_previwer.timeline import lyrics, nto_timeline

    file = Path(path)
    tracks = (
        nto_timeline(file, offset)
        if file.suffix == ".nto"
        else {"notes": [], "lines": lyrics(read_song(file, offset))}
    )
    return json.dumps(tracks, ensure_ascii=False)


def compile_scene(job_json):
    job = json.loads(job_json)
    if job["path"] is None:
        scene = runpy.run_path("template.py")["build"]()
        fields, parameters, values = [], [], {}
        duration = scene.end or 3
    else:
        song = read_song(Path(job["path"]), job["offset"])
        registry = load_templates(["template.py"])
        recipe = registry.get(job["recipe"])
        values = recipe.resolve(job["values"])
        scene = recipe.build(song, values)
        fields = (
            material_fields(scene, recipe.parameters, values)
            if recipe.validate is None
            else []
        )
        parameters = [asdict(field) for field in recipe.parameters]
        duration = scene.end
        if duration is None:
            duration = (
                max(
                    (line.end for line in (*song.events, *song.lyric_sources)),
                    default=0,
                )
                + 3
            )
    with scene.prepare() as prepared:
        if job["hook"]:
            data = prepared.export_hook(**job["window"])
        else:
            job["window"]["sourceFps"] = job["window"].pop("fps")
            data = prepared._draws.compile(job["window"], resources=True)
    duration = job["window"].get("end") or duration
    controls = json.dumps({"parameters": parameters, "values": values})
    return data, scene.width, scene.height, duration, fields, controls
