"""Resolve track-local size suggestions in the template's parameter units."""

import math


def size_names(parameters):
    return [field["name"] for field in parameters if field.get("role") == "body_size"]


def size_hints(scene, recipe, document, values):
    from .templates import editor_role

    bindings = recipe.size_bindings
    if callable(bindings):
        bindings = bindings(document, values)
    if not bindings:
        return {}
    fields = {field.name for field in recipe.parameters if editor_role(field) == "body_size"}
    tracks = {track.id: track.body_size_hint for track in scene.layout().tracks if track.id is not None}
    result = {}
    for field, binding in bindings.items():
        if field not in fields:
            raise ValueError(f"{recipe.id}: {field!r} is not a body-size field")
        suggestions = []
        for track, pixels_per_unit in binding.items():
            if (type(pixels_per_unit) not in (int, float) or not math.isfinite(pixels_per_unit)
                    or pixels_per_unit <= 0):
                raise ValueError(f"{recipe.id}.{field}: scale for {track!r} must be finite and positive")
            hint = tracks.get(track)
            if hint is not None:
                estimate = hint / pixels_per_unit
                if math.isfinite(estimate) and estimate > 0:
                    suggestions.append(estimate)
        if suggestions:
            result[field] = min(suggestions)
    return result
