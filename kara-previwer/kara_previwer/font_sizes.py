"""Collect inexpensive text and region estimates for the review sliders."""

import re
from unicodedata import combining, east_asian_width


def is_body_size(name, kind):
    return kind in ("int", "float") and re.fullmatch(r"(track\.\d+\.)?size", name) is not None


def size_names(parameters):
    return [f["name"] for f in parameters if is_body_size(f["name"], f["kind"])]


def text_width(text):
    return sum(1 if east_asian_width(c) in ("F", "W") else 0.55 for c in text if not combining(c))


def size_tracks(payload):
    from kara_templater import Document
    from kara_templater.types import DEFAULT_LYRIC_SIZE

    from .components import tracks

    summary = []
    for track in tracks(payload["draws"]):
        layout = track["layout"]
        options = layout.get("track", {})
        source = track["source"]
        lines = source.get("lines", []) if isinstance(source, dict) else []
        ass = source.get("ass") if isinstance(source, dict) else source
        if not lines and ass:
            lines = []
            styles = options.get("select", {}).get("style")
            records = options.get("records")
            for event in Document.parse(ass).events:
                if event.kind != "dialogue" or (styles and event.style not in styles):
                    continue
                if records is not None and event.record_index not in records:
                    continue
                body_parts, readings = [], []
                for chunk in re.split(r"\{[^}]*\}", event.text):
                    base, _, reading = chunk.partition("|")
                    if base != "#":
                        body_parts.append(base.replace(r"\N", " ").replace(r"\n", " ").replace(r"\h", " "))
                    readings.append({"reading": reading})
                lines.append({"text": "".join(body_parts), "units": [{"segments": readings}]})
        width, height = payload["width"], payload["height"]
        x, y, w, h = options.get("region", [0, 0, width, height])
        extent = [min(width, x + w) - max(0, x), min(height, y + h) - max(0, y)]
        if layout.get("vertical"):
            extent.reverse()
        body = ruby = count = 0
        for line in lines:
            text = line["text"]
            body = max(body, text_width(text))
            count = max(count, len(text))
            readings = (seg.get("reading") or "" for unit in line.get("units", []) for seg in unit["segments"])
            ruby = max(ruby, sum(text_width(reading) for reading in readings))
        summary.append({
            "extent": extent, "body": body, "ruby": ruby, "count": count,
            "rows": options.get("rows", 2), "spacing": layout.get("spacing", 0),
            "rubyPercent": 100 * layout["rubyStyle"]["size"] / layout.get("size", DEFAULT_LYRIC_SIZE) if "rubyStyle" in layout else 50,
        })
    return summary
