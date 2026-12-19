import { useEffect, useRef, useState } from "react";
import {
  Download,
  FileCode2,
  FolderOpen,
  Play,
  SlidersHorizontal,
  Upload,
  Maximize,
  Minimize,
  History,
  MessagesSquare,
  Save,
  PanelLeft,
  AudioLines,
} from "lucide-react";
import { Brand, SplitWorkspace } from "./shell";
import { Field, sizeSlider } from "./fields";
import { Code } from "./code";
import { Monitor } from "./monitor";
import { createRenderer } from "./renderer";
import {
  compileOptions,
  createCompiler,
  download,
  parseDraft,
} from "./browser";
import template from "../../skills/vibekara-export/assets/template.py?raw";
import example from "./demo.nto?raw";
import "./editor.css";

import { Annotation } from "./annotations";
import {
  ProjectEntry,
  Assets,
  Inspect,
  HistoryList,
  Comparison,
  browserHistory,
  request,
} from "./project";
import { stamp } from "./timeline";

const initial = {
  fixed: false,
  source: template,
  recipe: "basic",
  values: '{"size": 72}',
  key: "font",
  fallbacks: "",
  start: "",
  end: "",
  fps: "60",
  offset: "-100",
  song: null,
};
const tabs = [
  ["工程", FolderOpen],
  ["样式", SlidersHorizontal],
  ["模板", FileCode2],
  ["历史", History],
  ["协作", MessagesSquare],
];

function FilePicker({
  id,
  label,
  accept,
  multiple,
  onFiles,
  icon: Icon = Upload,
}) {
  const input = useRef();
  return (
    <>
      <input
        hidden
        ref={input}
        id={id}
        type="file"
        accept={accept}
        multiple={multiple}
        onChange={(event) => {
          const files = Array.from(event.target.files);
          event.target.value = "";
          if (files.length) onFiles(files);
        }}
      />
      <button
        type="button"
        className="btn"
        title={label}
        aria-label={label}
        onClick={() => input.current.click()}
      >
        <Icon />
        <span>{label}</span>
      </button>
    </>
  );
}

export default function Editor() {
  return document.querySelector('meta[name="studio-project"]') ? (
    <ProjectEntry Workspace={Workspace} />
  ) : (
    <Workspace />
  );
}
function Workspace({ project }) {
  const [epoch, restart] = useState(0);
  const [draft, setDraft] = useState(project?.draft || initial);
  const [saved, setSaved] = useState(project?.draft || initial);
  const [base, setBase] = useState(project?.base);
  const [history, setHistory] = useState(project?.history || []);
  const [candidate, setCandidate] = useState(null);
  const [outside, setOutside] = useState("");
  const [tree, setTree] = useState(true);
  const [selection, setSelection] = useState(null);
  const [capture, setCapture] = useState(null);
  const [frames, setFrames] = useState([]);
  const [note, setNote] = useState("");
  const [inbox, setInbox] = useState([]);
  const [recovery, setRecovery] = useState(null);
  const [past, setPast] = useState(null);
  const [pending, setPending] = useState(null);
  const saving = useRef(false);
  const dirty = Object.keys(draft).some((key) => draft[key] !== saved[key]);
  const file = (name) =>
    name ? { name, url: "media/" + encodeURIComponent(name) } : null;
  const asset = (kind) =>
    project?.media.find((name) => name.startsWith(kind + "."));
  const [media, setMedia] = useState(() =>
    file(asset("origin") || asset("clean")),
  );
  const [cover, setCover] = useState(true);
  function navigate(name) {
    setTab(name);
    setFocused(false);
  }
  function select(item) {
    setSelection(item);
    if (!focused && tab !== "模板") navigate("样式");
  }
  function compareDraft(next, title, origin = null) {
    if (!parseValues(next.values) || !parseValues(draft.values))
      throw Error("待比较版本的参数格式错误");
    setCandidate({ draft: next, title, origin });
    navigate("历史");
  }
  function applyCandidate() {
    const { draft: next, origin } = candidate;
    setRecovery(draft);
    if (origin?.base) {
      setBase(origin.base);
      setSaved(origin.draft);
      setHistory(origin.history);
      setOutside("");
    }
    const restored = project && !origin ? { ...next, song: draft.song } : next;
    if (!project && draft.song?.text !== next.song?.text) setMedia(null);
    change(restored);
    setEditorKey((n) => n + 1);
    setEntry(restored.fixed ? "fixed" : "register");
    setCandidate(null);
    navigate("模板");
    report("已载入，核对源码后编译");
  }
  async function readHistory(id) {
    const next = project
      ? await request("history/" + id)
      : await browserHistory.read(id);
    compareDraft(next, project ? "历史版本" : next.song?.name || "浏览器工程");
  }
  async function readDisk() {
    const state = await request("project");
    compareDraft(state.draft, "磁盘版本", state);
  }
  async function submitNotes() {
    if (dirty || !project) throw Error("请先保存当前工程");
    if (frames.some((f) => f.base !== base))
      throw Error("截帧所用版本与当前版本不同，请检查批注");
    const result = await request("feedback", { base, note, frames });
    setInbox(result.items);
    setFrames([]);
    setNote("");
    report("意见已写入工程，等待处理");
  }
  useEffect(() => {
    if (!project) {
      browserHistory.list().then(setHistory).catch(fail);
      return;
    }
    let live = true;
    async function poll() {
      try {
        const state = await request("version");
        if (!live) return;
        setOutside(state.base === base ? "" : "磁盘有更新");
        setInbox(state.items);
        setPending(state.pending);
      } catch (e) {
        if (live) setOutside("工程连接异常 · " + e.message);
      }
    }
    poll();
    const timer = setInterval(() => {
      if (!document.hidden) poll();
    }, 4000);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [base]);
  useEffect(() => {
    if (!project?.fonts.length) return;
    const startRevision = revision.current;
    action(async () => {
      const files = await Promise.all(
        project.fonts.map(async (name) => {
          const res = await fetch("fonts/" + encodeURIComponent(name));
          if (!res.ok) throw Error("字体载入失败 " + name);
          return res.blob();
        }),
      );
      if (startRevision !== revision.current) return;
      await register(files, false);
      if (
        startRevision + 1 === revision.current &&
        !epoch &&
        project.exists &&
        draft.source === template &&
        draft.recipe === "basic" &&
        parseValues(draft.values)?.font
      ) {
        await build(false);
      }
    })();
  }, [epoch]);
  useEffect(() => {
    function key(event) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        action(save)();
      }
    }
    function leave(event) {
      if (dirty || frames.length || note.trim()) {
        event.preventDefault();
        event.returnValue = "";
      }
    }
    window.addEventListener("keydown", key);
    window.addEventListener("beforeunload", leave);
    return () => {
      window.removeEventListener("keydown", key);
      window.removeEventListener("beforeunload", leave);
    };
  });
  const [fonts, setFonts] = useState([]);
  const [installed, setInstalled] = useState([]);
  const [tab, setTab] = useState(
    project?.exists && project.fonts.length ? "样式" : "工程",
  );
  const [status, setStatus] = useState({
    text: project
      ? "本地工程 · 核对模板后编译"
      : "浏览器工作区 · 文件只在本页处理",
  });
  const [preview, setPreview] = useState(null);
  const [previous, setPrevious] = useState(null);
  const [showA, setShowA] = useState(false);
  const [stale, setStale] = useState(false);
  function display(scene) {
    scene.activate();
    if (scene.material) scene.renderer.setParameters(scene.material);
  }
  function invalidate(clear = false) {
    if (showA && preview) display(preview);
    setShowA(false);
    setStale(true);
    if (clear) {
      setPrevious(null);
      setPreview(null);
    }
  }
  function applyMaterial(material) {
    if (showA) display(preview);
    setShowA(false);
    if (!previous) setPrevious(preview);
    preview.renderer.setParameters(material);
    setPreview({ ...preview, material });
  }
  const [tracks, setTracks] = useState(null);
  const [focused, setFocused] = useState(false);
  useEffect(() => {
    function key(e) {
      if (e.key === "Escape") setFocused(false);
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  useEffect(() => {
    setSelection(null);
    const song = draft.song;
    if (!song || draft.fixed) {
      setTracks(null);
      return;
    }
    if (
      song.name.toLowerCase().endsWith(".nto") &&
      (!draft.offset || !Number.isInteger(+draft.offset))
    ) {
      setTracks({ warning: "请检查歌词偏移" });
      return;
    }
    let live = true;
    setTracks({ warning: "正在读取时间轴…" });
    const timer = setTimeout(async () => {
      try {
        const lyrics = new TextEncoder().encode(song.text).buffer;
        const path = "timeline." + song.name.split(".").pop().toLowerCase();
        const data = await runtime().run(
          { type: "timeline", path, offset: +draft.offset, lyrics },
          [lyrics],
        );
        if (live) setTracks(data.tracks);
      } catch (error) {
        if (live) setTracks({ warning: String(error) });
      }
    }, 100);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [draft.song, draft.fixed, draft.offset, epoch]);
  const [controls, setControls] = useState(null);
  const [editorKey, setEditorKey] = useState(0);
  const [entry, setEntry] = useState("register");
  const compiler = useRef();
  const canvas = useRef();
  const renderer = useRef();
  const revision = useRef(0);
  const report = (text) => setStatus({ text });
  const fail = (error) => setStatus({ text: String(error), error: true });
  function action(fn) {
    return async (...args) => {
      try {
        await fn(...args);
      } catch (error) {
        fail(error);
      }
    };
  }
  function change(patch) {
    revision.current++;
    setDraft((prev) => ({ ...prev, ...patch }));
    if (
      "source" in patch ||
      "recipe" in patch ||
      "values" in patch ||
      "song" in patch
    )
      setControls(null);
    invalidate("song" in patch || "fixed" in patch);
    report("待编译");
  }
  function reset() {
    compiler.current?.close();
    compiler.current = null;
    restart((n) => n + 1);
    setPrevious(null);
    setPreview(null);
    setFonts([]);
    setControls(null);
    change({});
  }
  function runtime() {
    return (compiler.current ??= createCompiler());
  }
  async function register(files, fill = true) {
    const worker = runtime();
    report("正在读取字体…");
    const names = [];
    for (const file of files) {
      const bytes = await file.arrayBuffer();
      const { faces } = await worker.run({ type: "font", bytes }, [bytes]);
      for (const face of faces) {
        if (face.italic || face.weight >= 600) names.push(face.postScriptName);
        names.push(...face.families, face.postScriptName);
      }
    }
    const available = names.filter(Boolean);
    if (!available.length) throw Error("未读取到字体");
    if (worker !== compiler.current) return;
    setFonts((prev) => Array.from(new Set([...prev, ...available])));
    change({});
    if (fill && !fonts.length && draft.key) {
      setDraft((prev) => {
        const values = parseValues(prev.values);
        if (!values || values[prev.key]) return prev;
        return {
          ...prev,
          values: JSON.stringify(
            { ...values, [prev.key]: available[0] },
            null,
            2,
          ),
        };
      });
      setControls(null);
    }
    report("字体已注册，可编译预览");
  }
  function parseValues(text) {
    try {
      const value = JSON.parse(text);
      if (value && typeof value === "object" && !Array.isArray(value))
        return value;
    } catch {
      return null;
    }
  }
  function editValues(text) {
    const next = parseValues(text);
    const current = parseValues(draft.values);
    if (
      preview &&
      !stale &&
      next &&
      current &&
      [...new Set([...Object.keys(current), ...Object.keys(next)])].every(
        (key) =>
          current[key] === next[key] ||
          (preview.fields.includes(key) &&
            (typeof next[key] === "number" ||
              /^[0-9a-f]{6}$/i.test(next[key]))),
      )
    ) {
      revision.current++;
      setDraft((prev) => ({ ...prev, values: text }));
      setControls({ ...controls, values: { ...controls.values, ...next } });
      applyMaterial(next);
      report("已更新材质，导出时将重新编译");
    } else change({ values: text });
  }
  function setValue(key, value) {
    const values = parseValues(draft.values);
    if (!values) return fail("参数须为 JSON 对象");
    const next = { ...values, [key]: value };
    const text = JSON.stringify(next, null, 2);
    revision.current++;
    setDraft((prev) => ({ ...prev, values: text }));
    if (controls)
      setControls({
        ...controls,
        values: { ...controls.values, [key]: value },
      });
    if (!stale && preview?.fields.includes(key)) {
      applyMaterial(next);
      report("已更新材质，导出时将重新编译");
    } else {
      invalidate();
      report("待编译");
      if (controls) {
        const id = revision.current;
        setTimeout(() => {
          if (id === revision.current)
            build(false, { ...draft, values: text }).catch(fail);
        }, 160);
      }
    }
  }
  async function build(hook, input = draft) {
    const id = ++revision.current;
    if (!hook) invalidate();
    const options = compileOptions(input);
    const lyrics = new TextEncoder().encode(
      input.fixed ? "" : input.song.text,
    ).buffer;
    report("正在编译…");
    try {
      const data = await runtime().run({ ...options, hook, lyrics }, [lyrics]);
      if (id !== revision.current) return;
      if (hook) {
        download(input.recipe + ".hook", data.data);
        return report("已导出 Hook");
      }
      const target = (renderer.current ??= createRenderer(canvas.current));
      const activate = await target.preparePacked(id, data.data, null, true);
      if (id !== revision.current) return;
      activate();
      setShowA(false);
      setStale(false);
      setPrevious(preview && target.has(preview.id) ? preview : null);
      setControls(data.controls);
      setPreview({
        id,
        activate,
        renderer: target,
        start: input.start,
        width: data.width,
        height: data.height,
        duration: data.duration,
        fields: data.fields,
      });
      report("预览已更新 · WebGL 2");
    } catch (error) {
      if (id === revision.current) fail(error);
    }
  }
  async function save() {
    if (saving.current) return;
    saving.current = true;
    try {
      if (project) {
        const state = await request("save", { base, draft });
        setBase(state.base);
        setHistory(state.history);
        setOutside("");
        setSaved(draft);
        report("已保存到歌曲目录");
      } else {
        downloadDraft();
        await browserHistory.save(draft);
        setSaved(draft);
        setHistory(await browserHistory.list());
      }
    } finally {
      saving.current = false;
    }
  }
  function downloadDraft() {
    compileOptions(draft);
    const data = JSON.stringify(
      { format: "vibekara-studio/1", draft },
      null,
      2,
    );
    if (new Blob([data]).size > 32 * 1024 * 1024)
      throw Error("工程文件不能超过 32 MiB");
    download("project.studio.json", data);
    report("已下载工程，包含模板、参数和歌词。媒体与字体请另行保留");
  }
  async function open([file]) {
    if (file.size > 32 * 1024 * 1024) throw Error("工程文件不能超过 32 MiB");
    const next = parseDraft(await file.text());
    reset();
    setDraft(next);
    setSaved(next);
    setEntry(next.fixed ? "fixed" : "register");
    setMedia(null);
    setEditorKey((n) => n + 1);
    setTab("工程");
    report("工程已打开，请重新关联字体和媒体，核对脚本后编译");
  }
  async function importSource([file]) {
    let source = await file.text();
    if (entry === "song") {
      source +=
        '\n\ndef register(registry):\n    registry.add(id="example", title="Example", build=lambda song, values: build(song))\n';
    }
    change({
      source,
      values: "{}",
      fixed: entry === "fixed",
      recipe: entry === "register" ? "basic" : "example",
      key: entry === "register" ? "font" : "",
    });
    setEditorKey((n) => n + 1);
    report(
      entry === "fixed"
        ? "固定示例只调用 build()，不读取歌词"
        : "已导入，请核对源码和字体后编译",
    );
  }
  function input(id, caption, type = "text") {
    return (
      <label>
        {caption}
        <input
          className="studio-input"
          id={id}
          type={type}
          value={draft[id]}
          onChange={(e) => change({ [id]: e.target.value })}
        />
      </label>
    );
  }
  return (
    <div className="studio-shell browser-studio">
      <header className="topbar">
        <Brand title={project?.title || draft.song?.name || "未命名工程"}>
          <span className="project-state" data-dirty={dirty}>
            {dirty ? "● 未保存" : project ? "本地工程" : "浏览器"}
          </span>
        </Brand>
        {outside && (
          <button className="btn external" onClick={action(readDisk)}>
            {outside} · 比较
          </button>
        )}
        {pending && (
          <button className="btn external" onClick={() => navigate("协作")}>
            待检查修改
          </button>
        )}
        <div className="topbar-actions">
          <button
            className="btn btn-ghost btn-icon"
            title={focused ? "退出专注" : "专注画面"}
            aria-label={focused ? "退出专注" : "专注画面"}
            onClick={() => setFocused(!focused)}
          >
            {focused ? <Minimize /> : <Maximize />}
          </button>
          {!project && (
            <FilePicker
              id="open"
              accept=".json"
              label="打开工程"
              icon={FolderOpen}
              onFiles={action(open)}
            />
          )}
          <button
            className="btn"
            aria-label="保存工程"
            title="保存工程"
            onClick={action(save)}
          >
            {project ? <Save /> : <Download />}
            <span>保存工程</span>
          </button>
          <button
            className="btn"
            id="export"
            onClick={action(() => build(true))}
          >
            下载 Hook
          </button>
          <button
            className="btn btn-primary"
            id="build"
            onClick={action(() => build(false))}
          >
            <Play />
            编译预览
          </button>
        </div>
      </header>
      <div className="workbench" data-focused={focused}>
        {!focused && (
          <nav className="tool-rail" aria-label="编辑分区">
            <button
              className="bin-toggle"
              aria-label="素材栏"
              title="素材栏"
              aria-pressed={tree}
              onClick={() => setTree(!tree)}
            >
              <PanelLeft />
            </button>
            {tabs.map(([name, Icon]) => (
              <button
                key={name}
                aria-pressed={name === tab}
                onClick={() => navigate(name)}
              >
                <Icon />
                {name}
              </button>
            ))}
          </nav>
        )}
        {!focused && tree && tab !== "模板" && (
          <aside className="bin">
            <div className="bin-title">
              <AudioLines size={16} /> 工程资源
            </div>
            <Assets
              {...{ project, media, tab, navigate, tracks, draft }}
              choose={(name) => setMedia(file(name))}
            />
            <div className="bin-meta">
              {tracks?.notes?.length || 0} 音符　{tracks?.lines?.length || 0}{" "}
              句歌词
            </div>
          </aside>
        )}
        <SplitWorkspace
          code={tab === "模板"}
          open={!focused}
          monitor={
            <Monitor
              {...{ media, canvas, status, tracks, stale, showA }}
              onSelect={select}
              cover={
                cover && asset("cover") && !media?.name.startsWith("clean.")
                  ? file(asset("cover")).url
                  : null
              }
              onCapture={(frame) => {
                if (project && dirty) return fail("请先保存工程再截帧");
                setCapture({ ...frame, base });
              }}
              markers={[
                ...frames,
                ...inbox.flatMap((item) =>
                  item.times.map((time) => ({
                    time,
                    id: item.id,
                    note: item.note,
                  })),
                ),
              ]}
              inspect={action(async (marker) => {
                navigate("协作");
                if (marker.id)
                  setPast({
                    id: marker.id,
                    frames: await request("feedback/" + marker.id),
                  });
              })}
              preview={showA ? previous : preview}
              compare={
                previous &&
                !stale &&
                previous.duration === preview.duration &&
                previous.start === preview.start
                  ? () => {
                      display(showA ? preview : previous);
                      setShowA(!showA);
                    }
                  : null
              }
              fps={+draft.fps || 60}
              onError={fail}
            />
          }
        >
          <div className="panel-header">
            <strong>
              {tab === "模板"
                ? "template.py"
                : tab === "样式"
                  ? "模板参数"
                  : tab === "工程"
                    ? "歌曲工程"
                    : tab === "历史"
                      ? "版本历史"
                      : "协作与批注"}
            </strong>
            {tab === "工程" && (
              <button
                className="btn btn-ghost btn-sm"
                id="reset"
                onClick={reset}
              >
                重置运行环境
              </button>
            )}
          </div>
          <div className="panel-body" hidden={tab !== "工程"}>
            <section className="inputs">
              <h2>歌曲素材</h2>
              {project?.warnings.map((message) => (
                <p className="roll-warning" key={message}>
                  {message}
                </p>
              ))}
              {project ? (
                <>
                  <p>song.nto · {tracks?.lines?.length || 0} 句歌词 · 只读</p>
                  <select
                    className="studio-input"
                    aria-label="播放素材"
                    value={media?.name || ""}
                    onChange={(e) => setMedia(file(e.target.value))}
                  >
                    <option value="">无媒体</option>
                    {project.media
                      .filter((name) => !name.startsWith("cover."))
                      .map((name) => (
                        <option key={name}>{name}</option>
                      ))}
                  </select>
                  {asset("cover") && (
                    <label>
                      <input
                        type="checkbox"
                        checked={cover}
                        onChange={(e) => setCover(e.target.checked)}
                      />{" "}
                      显示封面
                    </label>
                  )}
                  <button className="btn" onClick={action(downloadDraft)}>
                    下载工程副本
                  </button>
                </>
              ) : (
                <>
                  <div className="picker-row">
                    <FilePicker
                      id="song"
                      label={draft.song?.name || "载入歌词"}
                      accept=".nto,.ass,.json"
                      onFiles={action(async ([file]) =>
                        change({
                          song: { name: file.name, text: await file.text() },
                        }),
                      )}
                    />
                    <button
                      className="btn btn-ghost"
                      onClick={() =>
                        change({ song: { name: "example.nto", text: example } })
                      }
                    >
                      使用示例
                    </button>
                  </div>
                  <p>支持 Namioto 工程、ASS 和结构化歌词 JSON</p>
                  <FilePicker
                    id="media"
                    label={media?.name || "添加视频或音频（可选）"}
                    accept="audio/*,video/*"
                    onFiles={([file]) => setMedia(file)}
                  />
                </>
              )}
              <h2>字体</h2>
              <div className="picker-row">
                <FilePicker
                  id="font"
                  label="导入字体"
                  multiple
                  accept=".ttf,.otf,.ttc"
                  onFiles={action(register)}
                />
                <button
                  id="local"
                  className="btn"
                  onClick={action(async () => {
                    if (!window.queryLocalFonts)
                      throw Error("此环境无法访问本机字体，请导入字体文件");
                    const list = await window.queryLocalFonts();
                    if (!list.length) throw Error("未获得本机字体，请检查权限");
                    setInstalled(list);
                  })}
                >
                  使用本机字体
                </button>
              </div>
              {installed.length > 0 && (
                <select
                  className="studio-input"
                  id="installed"
                  aria-label="本机字体"
                  value=""
                  onChange={action(async (e) => {
                    const font = installed[e.target.value];
                    if (font) await register([await font.blob()]);
                  })}
                >
                  <option value="">选择本机字体</option>
                  {installed.map((f, i) => (
                    <option key={i} value={i}>
                      {f.fullName}
                    </option>
                  ))}
                </select>
              )}
              <select
                id="registered"
                className="studio-input"
                aria-label="已注册字体"
                disabled={!draft.key || !fonts.length}
                value={parseValues(draft.values)?.[draft.key] ?? ""}
                onChange={(e) => setValue(draft.key, e.target.value)}
              >
                <option disabled value="">
                  {fonts.length ? "选择已注册字体" : "尚未注册字体"}
                </option>
                {fonts.map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </select>
              <details>
                <summary>字体映射和编译范围</summary>
                <div className="input-grid">
                  {input("key", "字体参数名")}
                  {input("fallbacks", "补字字体（逗号分隔）")}
                  {input("fps", "帧率", "number")}
                  {input("offset", "NTO 偏移 · ms", "number")}
                  {input("start", "起点 · 秒", "number")}
                  {input("end", "终点 · 秒", "number")}
                </div>
              </details>
              <p>请仅编译可信 Python 脚本。脚本可访问本站资源和网络。</p>
            </section>
          </div>
          <div className="panel-body" hidden={tab !== "样式"}>
            {selection && <Inspect item={selection} />}
            <div className="property-fields">
              {!controls && <p>编译预览后可使用模板声明的参数控件。</p>}
              {controls?.parameters
                .filter((f) =>
                  Object.entries(f.visible_when || {}).every(([key, values]) =>
                    values.includes(controls.values[key]),
                  ),
                )
                .map((f) => (
                  <Field
                    key={f.name}
                    field={
                      f.role === "body_size"
                        ? sizeSlider(f, null, controls.values[f.name])
                        : f
                    }
                    value={controls.values[f.name]}
                    systemFonts={{ groups: {}, locales: {} }}
                    fonts={f.role === "font" ? fonts : undefined}
                    change={(v) => setValue(f.name, v)}
                  />
                ))}
            </div>
            <label>
              参数 · JSON
              <textarea
                id="values"
                className="studio-textarea"
                spellCheck={false}
                value={draft.values}
                onChange={(e) => editValues(e.target.value)}
              />
            </label>
          </div>
          <div className="panel-body code-body" hidden={tab !== "模板"}>
            <div className="picker-row">
              <label>
                导入类型
                <select
                  id="entry"
                  className="studio-input"
                  value={entry}
                  onChange={(e) => setEntry(e.target.value)}
                >
                  <option value="register">评审模板</option>
                  <option value="song">示例 build(song)</option>
                  <option value="fixed">固定 build()</option>
                </select>
              </label>
              <FilePicker
                id="template"
                label="导入 Python"
                accept=".py"
                onFiles={action(importSource)}
              />
              <button
                className="btn"
                onClick={() => download("template.py", draft.source)}
              >
                下载源码
              </button>
              {!draft.fixed && input("recipe", "模板 ID")}
            </div>
            <Code
              key={editorKey}
              source={draft.source}
              change={(source) => change({ source })}
            />
            <p>
              仅编译可信脚本。
              {draft.fixed
                ? "固定演示不会读取歌词，无法转入整曲评审。"
                : "导入 build(song) 会追加可编辑的注册函数。"}
            </p>
          </div>
          <div className="panel-body" hidden={tab !== "历史"}>
            {candidate ? (
              <Comparison
                current={draft}
                candidate={candidate}
                close={() => setCandidate(null)}
                apply={applyCandidate}
              />
            ) : (
              <>
                {recovery && (
                  <button
                    className="btn"
                    onClick={action(() =>
                      compareDraft(recovery, "切换前的草稿"),
                    )}
                  >
                    找回切换前草稿
                  </button>
                )}
                {project && (
                  <button className="btn" onClick={action(readDisk)}>
                    与磁盘比较
                  </button>
                )}
                <HistoryList
                  items={history}
                  local={!!project}
                  read={action(readHistory)}
                />
              </>
            )}
          </div>
          <div className="panel-body" hidden={tab !== "协作"}>
            {project?.review && (
              <a
                className="btn"
                href={project.review}
                target="_blank"
                rel="noreferrer"
              >
                打开正式评审
              </a>
            )}
            {pending && (
              <section className="selection">
                <h3>待检查修改</h3>
                <p>{pending.title}</p>
                {pending.base !== base && (
                  <p>建议基于其他版本，应用前请检查差异</p>
                )}
                <button
                  className="btn"
                  onClick={action(async () =>
                    compareDraft(
                      {
                        ...draft,
                        source: (await request("suggestion/" + pending.id))
                          .source,
                      },
                      pending.title,
                    ),
                  )}
                >
                  查看差异
                </button>
                <button
                  className="btn btn-ghost"
                  onClick={action(async () => {
                    await request("dismiss", { id: pending.id });
                    setPending(null);
                  })}
                >
                  移出待办
                </button>
              </section>
            )}
            <h3>本轮意见</h3>
            <p>用播放条的相机按钮截帧和标记。</p>
            {frames.map((f, i) => (
              <div key={i} className="note-card">
                <img src={f.annotated} alt="截帧" />
                <p>
                  {stamp(f.time)} · {f.note}
                </p>
                <button
                  className="btn btn-sm"
                  onClick={() => setFrames(frames.filter((x) => x !== f))}
                >
                  移除
                </button>
              </div>
            ))}
            <textarea
              className="studio-textarea"
              aria-label="工程意见"
              placeholder="希望修改什么？"
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
            <button
              className="btn btn-primary"
              disabled={!note.trim() && !frames.length}
              onClick={action(
                project
                  ? submitNotes
                  : () =>
                      download(
                        "feedback.json",
                        JSON.stringify({ draft, note, frames }),
                      ),
              )}
            >
              {project ? "提交到工程" : "下载意见"}
            </button>
            {project && (
              <p>意见存入歌曲目录的 .studio/feedback，供外部 Agent 读取。</p>
            )}
            {inbox.map((item) => (
              <div key={item.id} className="note-card">
                <button
                  onClick={action(async () =>
                    setPast(
                      past?.id === item.id
                        ? null
                        : {
                            id: item.id,
                            frames: await request("feedback/" + item.id),
                          },
                    ),
                  )}
                >
                  {item.note || "截帧批注"} · {item.count} 帧
                </button>
                {past?.id === item.id &&
                  past.frames.map((f, i) => (
                    <div key={i}>
                      <img src={f.annotated} alt="历史截帧" />
                      <p>
                        {stamp(f.time)} · {f.note}
                      </p>
                    </div>
                  ))}
              </div>
            ))}
          </div>
        </SplitWorkspace>
      </div>
      {capture && (
        <Annotation
          frame={capture}
          onClose={() => setCapture(null)}
          onAdd={(frame) => {
            setFrames((prev) => [...prev, frame]);
            setCapture(null);
            navigate("协作");
          }}
        />
      )}
    </div>
  );
}
