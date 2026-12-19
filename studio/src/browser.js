export function createCompiler() {
  const worker = new Worker("./worker.js", { type: "module" });
  const pending = new Map();
  let sequence = 0;
  let failure;
  function close(reason = "运行环境已重置") {
    failure = new Error(reason);
    worker.terminate();
    for (const { reject, timer } of pending.values()) {
      clearTimeout(timer);
      reject(failure);
    }
    pending.clear();
  }
  worker.onerror = (event) => close(event.message || "编译器启动失败");
  worker.onmessageerror = () => close("无法读取编译结果");
  worker.onmessage = ({ data }) => {
    const job = pending.get(data.id);
    if (!job) return;
    clearTimeout(job.timer);
    pending.delete(data.id);
    if (data.error) job.reject(Error(data.error));
    else job.resolve(data);
  };
  return {
    close,
    run(job, transfer) {
      if (failure) return Promise.reject(failure);
      return new Promise((resolve, reject) => {
        const id = ++sequence;
        worker.postMessage({ ...job, id }, transfer);
        const timer = setTimeout(
          () => close("编译超时，请重置运行环境"),
          60000,
        );
        pending.set(id, { resolve, reject, timer });
      });
    },
  };
}

export function download(name, content) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([content]));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}

export function compileOptions(draft) {
  const { recipe, source, offset, fps, start, end, fallbacks, song } = draft;
  const values = JSON.parse(draft.values);
  if (!values || Array.isArray(values) || typeof values !== "object")
    throw Error("参数须为 JSON 对象");
  if (!recipe.trim() || !source.trim()) throw Error("请检查模板和模板 ID");
  if (!draft.fixed && (!song || !/\.(nto|ass|json)$/i.test(song.name)))
    throw Error("请先载入歌词");
  if (draft.fixed && Object.keys(values).length)
    throw Error("固定示例不接受模板参数");
  const window = { fps: Number(fps) };
  if (
    !(window.fps > 0 && window.fps <= 240) ||
    offset === "" ||
    !Number.isInteger(Number(offset))
  )
    throw Error("请检查帧率和偏移");
  if (start !== "") window.start = Number(start);
  if (end !== "") window.end = Number(end);
  if (!(Number(start) >= 0) || (end !== "" && !(Number(end) > Number(start))))
    throw Error("请检查片段起止时间");
  return {
    type: "build",
    source,
    recipe,
    values,
    window,
    offset: Number(offset),
    path: draft.fixed
      ? null
      : "song." + song.name.split(".").pop().toLowerCase(),
    fallbacks: fallbacks
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean),
  };
}

export function parseDraft(text) {
  const { format, draft } = JSON.parse(text);
  if (
    format !== "vibekara-studio/1" ||
    !draft ||
    ![
      "source",
      "recipe",
      "values",
      "start",
      "end",
      "offset",
      "fps",
      "fallbacks",
      "key",
    ].every((k) => typeof draft[k] === "string") ||
    typeof draft.fixed !== "boolean" ||
    (draft.song !== null &&
      (typeof draft.song?.text !== "string" ||
        typeof draft.song.name !== "string"))
  )
    throw Error("无效的 Studio 工程");
  compileOptions(draft);
  return draft;
}
