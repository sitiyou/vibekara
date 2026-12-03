"""Measure whole-song body size controls against their track layout regions."""

import re

MIN_BODY_SIZE = 50


def is_body_size(name, kind):
    return kind in ("int", "float") and re.fullmatch(r"(track\.\d+\.)?size", name) is not None


def size_names(parameters):
    return [f["name"] for f in parameters if is_body_size(f["name"], f["kind"])]


def fits_region(track, measured):
    width, height = measured["width"], measured["height"]
    x, y, w, h = track["layout"].get("track", {}).get("region", (0, 0, width, height))
    left, top = max(0, x), max(0, y)
    right, bottom = min(width, x + w), min(height, y + h)
    for row in measured["lines"]:
        dx, dy = row["position"]
        x, y, w, h = row["layout"]["bounds"]
        if dx + x < left or dy + y < top or dx + x + w > right or dy + y + h > bottom:
            return False
    return True


def maximum_body_size(name, scene_at):
    """Probe the same template and component edits used to render the candidate."""
    from kara_templater import layout_tracks

    from .components import tracks

    def measure(scene):
        parts = list(tracks(scene["draws"]))
        if name != "size":
            parts = [parts[int(name.split(".")[1]) - 1]]
        measured = layout_tracks(parts)["tracks"] if parts else []
        return all(fits_region(track, result) for track, result in zip(parts, measured, strict=True))

    low = MIN_BODY_SIZE
    scene = scene_at(low)
    if not measure(scene):
        return None
    # One canvas extent also bounds controls on empty tracks or empty songs.
    ceiling = max(scene["width"], scene["height"])
    high = min(low * 2, ceiling)
    while high > low and measure(scene_at(high)):
        low, high = high, min(high * 2, ceiling)
    while high - low > 1:
        middle = (high + low) // 2
        if measure(scene_at(middle)):
            low = middle
        else:
            high = middle
    return low
