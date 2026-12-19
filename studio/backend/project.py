"""One Studio project per server. The browser never selects filesystem paths."""

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from kara_previwer.store import Conflict

ROOT = Path(__file__).resolve().parents[2]
BASIC = ROOT / "skills/vibekara-export/assets/template.py"
OPTIONS = (
    "recipe",
    "values",
    "start",
    "end",
    "fps",
    "key",
    "offset",
    "fallbacks",
    "fixed",
)
MEDIA = {
    "origin": {"wav", "flac", "mp3", "m4a", "ogg"},
    "offvocal": {"wav", "flac", "mp3", "m4a", "ogg"},
    "clean": {"mp4", "webm"},
    "cover": {"png", "jpg", "jpeg", "webp"},
}
DEFAULTS = {
    "recipe": "basic",
    "values": '{"size": 72}',
    "start": "",
    "end": "",
    "fps": "60",
    "key": "font",
    "offset": "-100",
    "fallbacks": "",
    "fixed": False,
}


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def atomic(path, text):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            name.unlink(missing_ok=True)
            raise
    try:
        name.replace(path)
    finally:
        name.unlink(missing_ok=True)


def validate(settings):
    if (
        any(not isinstance(settings[k], str) for k in OPTIONS if k != "fixed")
        or type(settings["fixed"]) is not bool
    ):
        raise TypeError("工程设置格式错误")
    if not isinstance(json.loads(settings["values"]), dict):
        raise TypeError("参数须为 JSON 对象")
    return {k: settings[k] for k in OPTIONS}


class Project:
    def __init__(self, directory):
        self.root = Path(directory).resolve(strict=True)
        self.lock = threading.Lock()
        self.defaults = DEFAULTS.copy()
        self.song = self.file("song.nto")
        if not self.song.is_file():
            raise ValueError("请选择含 song.nto 的歌曲目录")
        self.summary = {}
        self.warnings = []
        self.media = {}
        self.fonts = {}
        for folder in ("media", "fonts"):
            parent = self.file(folder)
            if not parent.is_dir():
                continue
            for p in sorted(parent.iterdir()):
                suffix = p.suffix.lower().lstrip(".")
                if p.is_symlink():
                    self.warnings.append(f"未读取符号链接 · {folder}/{p.name}")
                    continue
                if not p.is_file():
                    continue
                if folder == "media" and suffix in MEDIA.get(p.stem, set()):
                    self.media[p.name] = p
                if folder == "fonts" and suffix in ("ttf", "otf", "ttc"):
                    self.fonts[p.name] = p

    def file(self, name):
        path = self.root / name
        if path.is_symlink() or not path.resolve().is_relative_to(self.root):
            raise ValueError(f"工程路径不能是外部链接 · {name}")
        return path

    def read(self):
        script = self.file("template.py")
        settings = self.file(".studio/project.json")
        source = script.read_text(encoding="utf-8") if script.exists() else None
        params = (
            validate(json.loads(settings.read_text(encoding="utf-8")))
            if settings.exists()
            else None
        )
        song = self.file("song.nto").read_text(encoding="utf-8")
        version = hashlib.sha256(encode([source, params, song]).encode()).hexdigest()
        draft = dict(
            params or self.defaults,
            source=source if source is not None else BASIC.read_text(encoding="utf-8"),
            song={"name": "song.nto", "text": song},
        )
        return {"base": version, "draft": draft, "exists": source is not None}

    def snapshot(self):
        return dict(
            **self.read(),
            title=self.root.name,
            warnings=self.warnings,
            media=list(self.media),
            fonts=list(self.fonts),
            history=self.records("history"),
        )

    def save(self, data):
        with self.lock:
            state = self.read()
            if data["base"] != state["base"]:
                raise Conflict("磁盘工程已变化，请先比较磁盘版本，当前草稿仍保留")
            draft = data["draft"]
            source = draft["source"]
            if not isinstance(source, str) or not source.strip():
                raise ValueError("模板源码不能为空")
            settings = encode(validate(draft))
            if draft["song"] != state["draft"]["song"]:
                raise ValueError("song.nto 只读，请使用 Namioto 修改")
            directory = self.file(".studio")
            directory.mkdir(exist_ok=True)
            history = self.file(".studio/history")
            history.mkdir(exist_ok=True)
            if state["exists"] and draft != state["draft"]:
                atomic(history / f"{time.time_ns()}.json", encode(state["draft"]))
            path = self.file("template.py")
            config = self.file(".studio/project.json")
            if not state["exists"] or source != state["draft"]["source"]:
                atomic(path, source)
            try:
                atomic(config, settings)
            except OSError:
                if state["exists"]:
                    atomic(path, state["draft"]["source"])
                else:
                    path.unlink(missing_ok=True)
                raise
            return self.snapshot()

    def records(self, kind):
        folder = self.file(".studio/" + kind)
        return [
            p.stem
            for p in sorted(folder.glob("*.json"), reverse=True)
            if re.fullmatch(r"\d+", p.stem)
        ]

    def record(self, kind, identity):
        if not re.fullmatch(r"\d+", identity):
            raise ValueError("无效的记录 ID")
        return json.loads(
            self.file(f".studio/{kind}/{identity}.json").read_text(encoding="utf-8")
        )

    def append(self, kind, record):
        self.file(".studio").mkdir(exist_ok=True)
        folder = self.file(".studio/" + kind)
        folder.mkdir(exist_ok=True)
        identity = str(time.time_ns())
        atomic(folder / f"{identity}.json", encode(record))
        return identity

    def activity(self):
        items = []
        for identity in self.records("feedback")[:20]:
            if identity not in self.summary:
                item = self.record("feedback", identity)
                self.summary[identity] = {
                    "id": identity,
                    "note": item["note"],
                    "count": len(item["frames"]),
                    "times": [frame["time"] for frame in item["frames"]],
                }
            items.append(self.summary[identity])
        pending = None
        ids = self.records("suggestions")
        if ids:
            item = self.record("suggestions", ids[0])
            pending = {"id": ids[0], "title": item["title"], "base": item["base"]}
        return {"base": self.read()["base"], "items": items, "pending": pending}

    def feedback(self, data):
        with self.lock:
            state = self.read()
            if data["base"] != state["base"] or not state["exists"]:
                raise Conflict("请核对磁盘版本并保存工程后提交意见")
            if not isinstance(data["note"], str) or not isinstance(
                data["frames"], list
            ):
                raise TypeError("意见数据无效")
            if not data["note"].strip() and not data["frames"]:
                raise ValueError("请填写意见或添加截帧")
            if any(
                not isinstance(frame["time"], (int, float))
                or not isinstance(frame["annotated"], str)
                for frame in data["frames"]
            ):
                raise ValueError("截帧数据无效")
            if any(frame["base"] != state["base"] for frame in data["frames"]):
                raise Conflict("批注版本不同")
            self.append(
                "feedback", dict(**state, note=data["note"], frames=data["frames"])
            )
            return self.activity()

    def suggest(self, feedback, source, title):
        state = self.record("feedback", feedback)
        draft = state["draft"]
        draft["source"] = source.read_text(encoding="utf-8")
        return self.append(
            "suggestions",
            {
                "base": state["base"],
                "title": title,
                "feedback": feedback,
                "draft": draft,
            },
        )

    def dismiss(self, identity):
        with self.lock:
            self.record("suggestions", identity)
            archive = self.file(".studio/archive")
            archive.mkdir(exist_ok=True)
            self.file(f".studio/suggestions/{identity}.json").rename(
                archive / f"{identity}.json"
            )
            return self.activity()
