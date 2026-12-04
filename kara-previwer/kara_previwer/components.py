"""Review controls for standard components in a kara-templater portable scene."""

from copy import deepcopy
from typing import get_args
from urllib.parse import quote

from kara_templater import Scene, TransitionKind
from namioto.params import Field

from .templates import body_size_field, parameter_value

CUES = {
    "wipe": "连续扫灯",
    "signal": "逐拍灭灯",
    "volume": "音量柱",
    "bars": "倒数条",
    "text": "数字倒数",
}
PLACEMENTS = {
    "inline": "行内",
    "above": "行首上方",
    "below": "行首下方",
    "independent": "独立坐标",
}
TRANSITIONS = {
    "none": "无",
    "fade": "淡入淡出",
    "rise": "上浮",
    "slide_in": "滑入",
    "slide_out": "滑出",
    "wave_in": "波浪入场",
    "tracking_in": "字距收拢",
    "stretch_in": "拉伸入场",
    "stretch_out": "拉伸退场",
    "glow_in": "发光入场",
    "glow_out": "发光退场",
    "utopia": "光晕",
    "char_fade": "逐字渐隐渐显",
    "char_drip": "逐字滴落",
    "tilt_pop": "倾斜弹出",
    "spin_flip": "翻转",
    "scatter_out": "散开",
    "converge_out": "聚拢",
}
SIZE_KEYS = {
    "text": "fontSize",
    "bars": "height",
    "volume": "height",
    "signal": "size",
    "wipe": "size",
}


def tracks(draws):
    for draw in draws:
        if "track" in draw:
            yield draw["track"]
        elif "group" in draw:
            yield from tracks(draw["group"]["draws"])


class Controls:
    def __init__(self, edits, declared):
        self.edits = edits
        self.declared = declared
        self.fields = []
        self.groups = {}
        self.visible_when = {}

    def value(self, group, field):
        if field.name in self.declared:
            return field.default
        self.fields.append(field)
        self.groups.setdefault(group, []).append(field.name)
        return parameter_value(field, self.edits.get(field.name, field.default))

    def choice(self, group, key, caption, current, options):
        return self.value(
            group,
            Field(
                key,
                "choice",
                current,
                caption,
                choices=tuple(options),
                labels=tuple(options.values()),
            ),
        )


def cue_controls(track, name, cue, controls, prefix, group):
    original = cue.get("type")
    if original not in CUES:
        return
    chosen = controls.choice(group, prefix + "type", "导唱样式", original, CUES)
    source = track.get("source")
    markers = (
        [
            marker
            for line in source.get("lines", [])
            for marker in line.get("cues", [])
            if marker.get("preset") == name
        ]
        if isinstance(source, dict)
        else []
    )
    if markers:
        positions = {
            "inline" if marker.get("placement", "inline") == "inline" else cue.get("lineEdge", "independent")
            for marker in markers
        }
        placement = next(iter(positions)) if len(positions) == 1 else "mixed"
        options = dict(PLACEMENTS)
        if "position" not in cue and "independent" not in positions:
            options.pop("independent")
        if placement == "mixed":
            options["mixed"] = "各处沿用模板"
        selected = controls.choice(group, prefix + "placement", "导唱位置", placement, options)
        if selected != placement:
            for marker in markers:
                marker["placement"] = "inline" if selected == "inline" else "independent"
            cue.pop("lineEdge", None)
            if selected in ("above", "below"):
                cue["lineEdge"] = selected

    from kara_templater.types import DEFAULT_LYRIC_SIZE

    body = float(track["layout"].get("size", DEFAULT_LYRIC_SIZE))
    fixed = cue.get(SIZE_KEYS[original])
    ratio = (
        fixed / body
        if fixed is not None
        else cue.get("sizeRatio", 1.0)
        if original not in ("text", "bars")
        else 1.0
    )
    percent = round(ratio * 100, 6)
    size = controls.value(
        group,
        Field(
            prefix + "size",
            "float",
            percent,
            "导唱相对字号",
            low=min(1.0, percent),
            high=max(300.0, percent),
            step=1.0,
            suffix="%",
        ),
    )
    if chosen != original:
        # Only the clock, placement and common paint settings transfer between factories.
        common = {
            "step_duration_hint",
            "steps",
            "gap",
            "position",
            "lineEdge",
            "keepSpace",
            "before",
            "after",
            "color",
            "outlineColor",
        }
        if chosen in ("signal", "wipe") and original in ("signal", "wipe"):
            common.update(("shape", "spacing"))
        for key in set(cue) - common:
            del cue[key]
        cue["type"] = chosen
    steps = cue.get("steps", 3)
    selected_steps = controls.value(group, Field(
        prefix + "steps", "int", steps, "倒数步数", low=1, high=max(16, steps), step=1,
    ))
    if selected_steps != steps:
        cue["steps"] = selected_steps
    hint = cue.get("step_duration_hint", 1.0)
    selected_hint = number_control(controls, group, prefix + "step_duration_hint",
                                   "每步期望时长", hint, 0.01, 4, 0.01, "s")
    if selected_hint != hint:
        cue["step_duration_hint"] = selected_hint
    shapes = {
        "circle": "圆形",
        "square": "方形",
        "rounded": "圆角方形",
        "star": "星形",
        "petal": "花瓣",
        "note8": "八分音符",
        "note16": "十六分音符",
        "notepair": "双音符",
    }
    shape = cue.get("shape", "circle") if chosen in ("signal", "wipe") else "circle"
    if shape in shapes:
        controls.visible_when[prefix + "shape"] = {prefix + "type": ["signal", "wipe"]}
        selected = controls.choice(group, prefix + "shape", "灯号形状", shape, shapes)
        if chosen in ("signal", "wipe") and selected != shape:
            cue["shape"] = selected
    if chosen != original or size != percent:
        if chosen in ("bars", "text"):
            cue[SIZE_KEYS[chosen]] = body * size / 100
        else:
            cue.pop(SIZE_KEYS[chosen], None)
            cue["sizeRatio"] = size / 100


def number_control(controls, group, key, caption, current, low, high, step, suffix):
    field = Field(key, "float", current, caption, low=min(low, current),
                  high=max(high, current), step=step, suffix=suffix)
    return controls.value(group, field)


def typography_controls(track, controls, prefix, group, original_size):
    for key, stack, aliases, caption, inherit in (
        ("font", "fonts", ("font", "fontname", "font_family"), "正文字体", "沿用模板字体"),
        ("rubyFont", "rubyFonts", ("ruby_font",), "注音字体", "跟随正文"),
    ):
        if stack in track or any(alias in controls.declared for alias in aliases):
            continue
        spec = track.get(key)
        family = spec.get("family") if isinstance(spec, dict) else spec
        current = family or ""
        selected = controls.value(group, Field(prefix + key, "text", current, caption, inherit))
        if selected != current:
            track[key] = dict(spec, family=selected) if isinstance(spec, dict) else selected

    layout = track["layout"]
    for key, caption, low, high in (("border", "正文描边", 0, 12), ("spacing", "正文字距", -4, 20)):
        if key in controls.declared or key not in layout:
            continue
        current = layout[key]
        selected = number_control(controls, group, prefix + key, caption, current, low, high, 0.1, " px")
        if selected != current:
            layout[key] = selected

    # With no explicit rubyStyle the renderer inherits the body style at half size and border.
    style = layout.get("rubyStyle")
    body = layout["size"]
    if style is None:
        style = {key: layout[key] for key in ("bold", "italic", "palt", "spacing") if key in layout}
        style.update(size=body / 2, border=layout.get("border", 2) / 2)
    current_ratio = 100 * style["size"] / (original_size if "rubyStyle" in layout else body)
    if "ruby_percent" not in controls.declared:
        ratio = number_control(controls, group, prefix + "ruby_percent", "注音比例", current_ratio, 20, 100, 1, "%")
        if ratio != current_ratio or (original_size != body and "rubyStyle" in layout):
            style["size"] = body * ratio / 100
            layout["rubyStyle"] = style
    if "ruby_border" not in controls.declared:
        border = number_control(controls, group, prefix + "ruby_border", "注音描边", style["border"], 0, 10, 0.1, " px")
        if border != style["border"]:
            style["border"] = border
            layout["rubyStyle"] = style


def paint_control(controls, group, prefix, paint, key, caption):
    packed = paint.get(key)
    if type(packed) is int:
        rgb = f"{packed >> 8:06X}"
        value = controls.value(group, Field(prefix + key, "color", rgb, caption))
        if value != rgb:
            paint[key] = int(value, 16) << 8 | (packed & 255)


def transition_control(controls, group, key, caption, spec, side, options):
    current = spec.get(side, "none")
    if isinstance(current, dict):
        choices = {"recipe": "模板动作", **options}
        selected = controls.choice(group, key, caption, "recipe", choices)
        if selected != "recipe":
            spec[side] = selected
    elif current in options:
        selected = controls.choice(group, key, caption, current, options)
        if selected != current:
            spec[side] = selected


def inspect_components(payload, edits, declared=()):
    controls = Controls(edits, declared)
    for index, track in enumerate(tracks(payload["draws"]), 1):
        prefix = f"track.{index}."
        group = f"歌词轨 {index}"
        layout = track.get("layout", {})
        size = layout.get("size")
        if isinstance(size, (int, float)) and "size" not in declared and prefix + "size" not in declared:
            selected = controls.value(
                group,
                body_size_field(Field(prefix + "size", "float", size, "正文字号", suffix=" px")),
            )
            if selected != size:
                layout["size"] = selected
        if isinstance(size, (int, float)) and size > 0:
            typography_controls(track, controls, prefix, group + " · 字体排版", size)
        output = track.get("output", {})
        paint_group = group + " · 色彩与扫色"
        for key, caption, alias in (("color", "待唱色", "wait_color"), ("outlineColor", "待唱描边色", "outline_color"),
                                    ("shadowColor", "阴影颜色", "shadow_color")):
            if alias not in declared:
                paint_control(controls, paint_group, prefix, output, key, caption)
        high = output.get("highlight", {})
        kind = high.get("type")
        if kind in ("wipe", "switch"):
            scan = high.get("scanline")
            if isinstance(scan, dict) and "strength" in scan and "scanline_strength" not in declared:
                key = prefix + "scanline_strength"
                controls.visible_when[key] = {prefix + "highlight": ["wipe"]}
                strength = number_control(controls, paint_group, key, "扫光强度", scan["strength"], 0, 2, 0.05, "")
                if strength != scan["strength"]:
                    scan["strength"] = strength
            selected = controls.choice(
                group,
                prefix + "highlight",
                "歌词高亮",
                kind,
                {"wipe": "连续扫色", "switch": "逐音换色"},
            )
            if selected != kind:
                output["highlight"] = {
                    k: v
                    for k, v in high.items()
                    if k in ("color", "rubyColor", "outlineColor", "rubyOutlineColor")
                }
                output["highlight"]["type"] = selected
        for n, effect in enumerate(output.get("effects", ()), 1):
            if not effect.get("binding"):
                continue
            name = effect["binding"]
            scope = effect["span"].get("phrase") or effect["span"].get("line") or "整轨"
            key = f"{prefix}effects.{n}.{quote(name, safe='')}."
            for channel, caption in (("sungFill", "已唱色"), ("sungOutline", "已唱描边")):
                paint_control(controls, paint_group, key, effect, channel, f"{scope} · {name} {caption}")
        spec = track.get("layout", {}).get("track", {})
        transitions = spec.get("transitions")
        if isinstance(transitions, dict):
            options = {k: TRANSITIONS.get(k, k) for k in get_args(TransitionKind)}
            for side, label in (("entry", "入场"), ("exit", "离场")):
                transition_control(controls, group, prefix + side, label, transitions, side, options)
                overrides = transitions.get(side + "ByLine", {})
                for line in overrides:
                    key = f"{prefix}{side}ByLine.{quote(line, safe='')}"
                    transition_control(controls, group, key, f"{line} {label}", overrides, line, options)
                duration = side + "Duration"
                if duration in transitions:
                    before = transitions[duration]
                    value = number_control(controls, group, prefix + duration, label + "时长", before, 0, 3, 0.01, " s")
                    if value != before:
                        transitions[duration] = value
            morph = transitions.get("morph") or 0.0
            if isinstance(morph, (int, float)):
                value = controls.value(
                    group,
                    Field(
                        prefix + "morph",
                        "float",
                        morph,
                        "同行变形时长",
                        "设为 0 时沿用入场和离场。",
                        low=0.0,
                        high=max(3.0, morph),
                        step=0.05,
                        suffix=" s",
                    ),
                )
                if value != morph:
                    if value:
                        transitions["morph"] = value
                    else:
                        transitions.pop("morph", None)
        for name, cue in spec.get("cues", {}).items():
            cue_controls(
                track,
                name,
                cue,
                controls,
                prefix + "cue." + quote(name, safe="") + ".",
                f"{group} · 导唱 {name}",
            )
    return controls


class ReviewedScene(Scene):
    """Use the edited portable graph for every renderer, including snapshot export."""

    def __init__(self, scene, edits, declared):
        super().__init__(width=scene.width, height=scene.height, fps=scene.fps)
        self.source = scene
        self.payload = deepcopy(scene.to_portable())
        inspect_components(self.payload, edits, declared)

    def to_portable(self, *, max_bytes=None):
        payload = dict(self.payload, sourceFps=self.fps)
        if max_bytes is not None:
            payload["maxBytes"] = max_bytes
        return payload

    def material_inputs(self):
        return self.source.material_inputs()
