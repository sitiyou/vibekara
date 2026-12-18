import { createRenderer } from "./renderer.js";

const el = (id) => document.getElementById(id);
const canvas = document.querySelector("canvas");
const video = el("video");
const seek = el("seek");
const status = el("status");
let preview;
let worker,
  renderer,
  generation = 0,
  clock = null,
  url;
function report(message, error = false) {
  status.textContent = message;
  status.classList.toggle("error", error);
  status.scrollTop = status.scrollHeight;
}
function invalidate() {
  preview = null;
  generation++;
  canvas.hidden = true;
  el("empty").hidden = !!url;
  report("待编译");
}
function action(fn) {
  return async () => {
    try {
      await fn();
    } catch (error) {
      report(String(error), true);
    }
  };
}
function draw(time) {
  seek.value = time;
  document.querySelector("output").value = Number(time).toFixed(2) + " s";
  if (!canvas.hidden) renderer.draw(Number(time));
}
function stop() {
  clock = null;
  video.pause();
  el("play").textContent = "播放";
}
function tick() {
  if (clock === null) return;
  const time = url ? video.currentTime : (performance.now() - clock) / 1000;
  draw(time);
  if (time >= Number(seek.max) || video.ended) stop();
  else requestAnimationFrame(tick);
}
el("play").onclick = action(async () => {
  if (clock !== null) return stop();
  if (seek.value === seek.max) seek.value = 0;
  if (url) await video.play();
  clock = performance.now() - Number(seek.value) * 1000;
  el("play").textContent = "暂停";
  tick();
});
seek.oninput = () => {
  if (url) video.currentTime = Number(seek.value);
  if (clock !== null) clock = performance.now() - Number(seek.value) * 1000;
  draw(seek.value);
};
el("media").onchange = () => {
  stop();
  if (url) URL.revokeObjectURL(url);
  url = URL.createObjectURL(el("media").files[0]);
  video.src = url;
  el("empty").hidden = true;
};
video.onloadedmetadata = () => {
  seek.max = video.duration;
  draw(0);
};
video.onerror = () => report("无法解码媒体文件", true);

function selectFont() {
  if (!el("registered").value || !el("key").value) return;
  const values = JSON.parse(el("values").value);
  values[el("key").value] = el("registered").value;
  el("values").value = JSON.stringify(values, null, 2);
  invalidate();
}
el("registered").onchange = action(selectFont);
function reset() {
  worker?.terminate();
  worker = new Worker("./worker.js", { type: "module" });
  worker.onerror = (event) => report(event.message, true);
  worker.onmessage = actionMessage;
  el("registered").length = 1;
  invalidate();
}
async function actionMessage({ data }) {
  try {
    if (data.type === "build" && data.id !== generation) return;
    if (data.error) throw Error(data.error);
    if (data.type === "font") {
      const list = el("registered");
      for (const face of data.faces) {
        for (const name of [...face.families, face.postScriptName].filter(
          Boolean,
        )) {
          if (![...list.options].some((o) => o.value === name))
            list.add(new Option(name, name));
        }
      }
      if (!list.value) {
        const first = data.faces[0];
        list.value =
          (first.italic || first.weight >= 600) && first.postScriptName
            ? first.postScriptName
            : first.families[0];
        selectFont();
      }
      report("字体已注册，可编译预览");
    } else if (data.hook) {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([data.data]));
      link.download = el("recipe").value + ".hook";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      report("已导出 Hook");
    } else {
      renderer ??= createRenderer(canvas);
      const activate = await renderer.preparePacked(
        data.id,
        data.data,
        null,
        true,
      );
      if (data.id !== generation) return;
      activate();
      canvas.width = data.width;
      canvas.height = data.height;
      el("stage").style.aspectRatio = data.width + "/" + data.height;
      preview = { fields: data.fields, values: JSON.parse(el("values").value) };
      if (!url) seek.max = data.duration;
      canvas.hidden = false;
      el("empty").hidden = true;
      draw(seek.value);
      report("预览已更新");
    }
  } catch (error) {
    if (data.type !== "build" || data.id === generation)
      report(String(error), true);
  }
}
async function register(file) {
  const bytes = await file.arrayBuffer();
  invalidate();
  report("正在读取字体…");
  worker.postMessage({ type: "font", bytes }, [bytes]);
}
el("font").onchange = action(async () => {
  for (const file of el("font").files) await register(file);
  el("font").value = "";
});
el("local").onclick = action(async () => {
  if (!window.queryLocalFonts)
    throw Error("此环境无法访问本机字体，请手动导入字体文件");
  const fonts = await window.queryLocalFonts();
  if (!fonts.length)
    throw Error("未获得可用的本机字体，请检查权限或导入字体文件");
  const list = el("installed");
  list.replaceChildren(new Option("选择本机字体", ""));
  fonts.forEach((font, i) => list.add(new Option(font.fullName, i)));
  list.hidden = false;
  list.onchange = action(async () => {
    if (list.value) await register(await fonts[list.value].blob());
  });
});
el("template").onchange = action(async () => {
  el("source").value = await el("template").files[0].text();
  el("values").value = "{}";
  invalidate();
});
async function build(hook) {
  const id = ++generation;
  const file = el("song").files[0];
  if (!file) throw Error("请先载入歌词");
  const window = { fps: el("fps").valueAsNumber };
  if (!(window.fps > 0) || !el("offset").checkValidity() || !el("offset").value)
    throw Error("请检查帧率和偏移");
  for (const k of ["start", "end"])
    if (el(k).value) window[k] = el(k).valueAsNumber;
  if (window.start >= window.end) throw Error("终点须晚于起点");

  const lyrics = await file.arrayBuffer();
  if (id !== generation) return;
  const path = "song." + file.name.split(".").pop().toLowerCase();
  const values = JSON.parse(el("values").value);
  if (!values || typeof values !== "object" || Array.isArray(values))
    throw Error("参数须为 JSON 对象");
  report("正在编译…");
  worker.postMessage(
    {
      id,
      type: "build",
      source: el("source").value,
      lyrics,
      path,
      hook,
      window,
      fallbacks: el("fallbacks")
        .value.split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      recipe: el("recipe").value,
      offset: el("offset").valueAsNumber,
      values,
    },
    [lyrics],
  );
}
for (const id of [
  "song",
  "recipe",
  "source",
  "fallbacks",
  "start",
  "end",
  "fps",
  "offset",
])
  el(id).oninput = invalidate;
el("values").oninput = () => {
  if (!preview || canvas.hidden) return invalidate();
  let next;
  try {
    next = JSON.parse(el("values").value);
  } catch {
    return invalidate();
  }
  if (!next || Array.isArray(next) || typeof next !== "object")
    return invalidate();
  for (const key of new Set([
    ...Object.keys(next),
    ...Object.keys(preview.values),
  ])) {
    if (next[key] === preview.values[key]) continue;
    if (!preview.fields.includes(key)) return invalidate();
    if (typeof next[key] !== "number" && !/^[0-9a-f]{6}$/i.test(next[key]))
      return invalidate();
  }
  generation++;
  renderer.setParameters(
    Object.fromEntries(
      preview.fields.filter((k) => k in next).map((k) => [k, next[k]]),
    ),
  );
  draw(seek.value);
  report("已更新材质，导出时将重新编译");
};
el("build").onclick = action(() => build(false));
el("export").onclick = action(() => build(true));
el("reset").onclick = reset;
reset();
await action(async () => {
  const response = await fetch("./template.py");
  if (!response.ok) throw Error("基础模板加载失败");
  if (!el("source").value) el("source").value = await response.text();
  report("请导入歌词与字体，或载入自定义模板");
})();
