# SPDX-License-Identifier: AGPL-3.0-only
"""Registration and typed parameters for explicitly loaded review recipes."""

from __future__ import annotations

import math
import re
import runpy
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from kara_templater import Document, Scene
from namioto.params import Field


SizeTracks = Mapping[str, Mapping[str, float]]
SizeBindings = SizeTracks | Callable[["Document", Mapping[str, object]], SizeTracks]


@dataclass(frozen=True)
class ReviewField(Field):
    """A parameter with an explicit editor, visibility condition, or scene rebuild."""

    role: Literal["body_size", "font"] | None = None
    visible_when: Mapping[str, tuple[str | bool | int | float, ...]] | None = None
    rebuild_scene: bool = False


def body_size(
    name: str, default: float, caption: str = "正文字号", *,
    high: float | None = None, suffix: str = " px",
) -> ReviewField:
    """Display a size slider and accept any finite positive size in field units."""
    return ReviewField(name, "int" if type(default) is int else "float", default, caption,
                       low=0, high=default * 2 if high is None else high, step=1,
                       suffix=suffix, role="body_size")


def font_family(name: str, default: str, caption: str = "正文字体") -> ReviewField:
    """Display a searchable font picker with support for a typed family name."""
    return ReviewField(name, "text", default, caption, role="font")


def editor_role(field: Field) -> Literal["body_size", "font"] | None:
    return field.role if isinstance(field, ReviewField) else None


def parameter_value(field: Field, value):
    if field.kind == "color":
        if not isinstance(value, str) or not re.fullmatch(r"#?[0-9a-fA-F]{6}", value):
            raise ValueError("expected a six-digit RGB color")
        return value.removeprefix("#")
    if field.kind == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        raise ValueError("expected true or false")
    if field.kind in ("int", "float"):
        if isinstance(value, bool):
            raise ValueError("expected a number")
        number = float(value)
        if editor_role(field) == "body_size":
            if not math.isfinite(number) or number <= 0:
                raise ValueError("body size must be finite and positive")
        elif not math.isfinite(number) or not field.low <= number <= field.high:
            raise ValueError(f"expected {field.low:g}..{field.high:g}")
        if field.kind == "int" and not number.is_integer():
            raise ValueError("expected an integer")
        return int(number) if field.kind == "int" else number
    if field.kind == "choice" and value not in field.choices:
        raise ValueError(f"expected one of {field.choices}")
    if field.kind not in ("text", "choice"):
        raise ValueError(f"unknown parameter kind {field.kind!r}")
    if not isinstance(value, str):
        raise TypeError("expected text")
    return value


@dataclass(frozen=True)
class Template:
    id: str
    title: str
    parameters: tuple[Field, ...]
    build: Callable[[Document, Mapping[str, object]], Scene]
    validate: Callable[[Mapping[str, object]], None] | None = None
    size_bindings: SizeBindings | None = None

    def resolve(self, overrides: Mapping[str, object]) -> dict[str, object]:
        result = {}
        unknown = set(overrides).difference(field.name for field in self.parameters)
        if unknown:
            raise ValueError(f"{self.id}: unknown parameters {sorted(unknown)}")
        for field in self.parameters:
            value = overrides.get(field.name, field.default)
            try:
                result[field.name] = parameter_value(field, value)
            except (TypeError, ValueError) as error:
                raise ValueError(f"{self.id}.{field.name}: {error}") from error
        if self.validate is not None:
            try:
                self.validate(result)
            except ValueError as error:
                raise ValueError(f"{self.id}: {error}") from error
        return result

    def resolve_with_inherited(
        self, overrides: Mapping[str, object], inherited: Mapping[str, object]
    ) -> tuple[dict[str, object], list[str]]:
        names = {field.name for field in self.parameters}
        dropped = [name for name in inherited if name not in names]
        candidates = {
            name: value for name, value in inherited.items() if name in names and name not in overrides
        }
        try:
            return self.resolve({**candidates, **overrides}), dropped
        except ValueError:
            # A group of inherited values can be valid together. Try the full
            # group first, then keep the compatible values if it fails.
            values = self.resolve(overrides)
            choices = dict(overrides)
            for name, value in candidates.items():
                trial = {**choices, name: value}
                try:
                    values = self.resolve(trial)
                except ValueError:
                    dropped.append(name)
                else:
                    choices = trial
            return values, dropped


class Registry:
    def __init__(self) -> None:
        self.templates: dict[str, Template] = {}
        self.origins: dict[str, str] = {}
        self.source = "built-in"

    def add(
        self,
        *,
        id: str,
        title: str,
        build: Callable[[Document, Mapping[str, object]], Scene],
        parameters: Iterable[Field] = (),
        validate: Callable[[Mapping[str, object]], None] | None = None,
        size_bindings: SizeBindings | None = None,
    ) -> None:
        if not id or id in self.templates:
            raise ValueError(f"duplicate or empty template {id!r}: {self.origins.get(id)} and {self.source}")
        fields = tuple(parameters)
        by_name = {f.name: f for f in fields}
        if len(by_name) != len(fields) or not all(by_name) or not callable(build):
            raise ValueError(f"{id}: invalid parameters or builder")
        for field in fields:
            if not isinstance(field, ReviewField):
                continue
            if (field.role not in (None, "body_size", "font")
                or (field.role == "body_size" and field.kind not in ("int", "float"))
                or (field.role == "font" and field.kind != "text")):
                raise ValueError(f"{id}.{field.name}: invalid editor for {field.kind}")
            for name, choices in (field.visible_when or {}).items():
                if name == field.name or name not in by_name or not choices:
                    raise ValueError(f"{id}.{field.name}: invalid visibility condition {name!r}")
                for value in choices:
                    if parameter_value(by_name[name], value) != value:
                        raise ValueError(f"{id}.{field.name}: invalid condition value for {name!r}")
        template = Template(id, title, fields, build, validate, size_bindings)
        template.resolve({})
        self.templates[id] = template
        self.origins[id] = self.source

    def get(self, id: str) -> Template:
        if id not in self.templates:
            raise ValueError(f"unknown template {id!r}; load its Python script")
        return self.templates[id]


def load_templates(scripts: Iterable[str | Path] = ()) -> Registry:
    registry = Registry()
    for path in map(Path, scripts):
        if path.suffix.lower() != ".py":
            raise ValueError(f"{path}: expected a Python template file (.py)")
        registry.source = str(path)
        try:
            namespace = runpy.run_path(str(path))
            register = namespace.get("register")
            if not callable(register):
                raise TypeError("expected register(registry)")
            register(registry)
        except Exception as error:
            raise ValueError(f"{path}: {error}") from error
    return registry
