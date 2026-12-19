import { loadPyodide } from "./pyodide.mjs";
import { loadCore } from "./wrapper.mjs";

async function bytes(url) {
  const response = await fetch(url);
  if (!response.ok) throw Error(url + " HTTP " + response.status);
  return response.arrayBuffer();
}

async function init() {
  const [py, wasm, packageZip, archive] = await Promise.all([
    loadPyodide(),
    bytes("./kara_core.wasm"),
    bytes("./kara_templater.zip"),
    bytes("./python.zip"),
  ]);
  self.karaCore = await loadCore(wasm);
  py.unpackArchive(packageZip, "zip");
  py.unpackArchive(archive, "zip");
  py.runPython("from editor import compile_scene, read_timeline");
  return py;
}

let ready;
const fonts = new Map();
// Preserve registration order even when hashing large collections asynchronously.
let queue = Promise.resolve();
self.onmessage = ({ data }) => {
  queue = queue.then(() => processJob(data));
};

async function processJob(job) {
  const { id, type } = job;
  try {
    const py = await (ready ??= init());
    if (type === "font") {
      const hash = await crypto.subtle.digest("SHA-256", job.bytes);
      const key = Array.from(new Uint8Array(hash)).join(".");
      if (!fonts.has(key)) fonts.set(key, karaCore.registerFont(job.bytes));
      postMessage({ id, type, faces: fonts.get(key) });
      return;
    }
    if (type === "timeline") {
      py.FS.writeFile(job.path, new Uint8Array(job.lyrics));
      const read = py.globals.get("read_timeline");
      try {
        postMessage({ id, type, tracks: JSON.parse(read(job.path, job.offset)) });
      } finally {
        read.destroy();
      }
      return;
    }
    if (type !== "build") throw Error("Unknown editor command");
    const { source, lyrics, ...options } = job;
    karaCore.setFallbacks(job.fallbacks);
    py.FS.writeFile("template.py", source);
    if (options.path) py.FS.writeFile(options.path, new Uint8Array(lyrics));
    py.globals.set("job_json", JSON.stringify(options));
    const result = py.runPython("compile_scene(job_json)");
    try {
      const [data, width, height, duration, fields, controls] = result.toJs();
      postMessage(
        {
          id,
          type,
          hook: job.hook,
          width,
          height,
          duration,
          fields,
          data,
          controls: JSON.parse(controls),
        },
        [data.buffer],
      );
    } finally {
      result.destroy();
    }
  } catch (error) {
    postMessage({ id, type, error: String(error) });
  }
}
