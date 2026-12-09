// Browser Wasm compiler client backed by a dedicated ES module Web Worker.

const decoder = new TextDecoder();

export function unpackResources(buffer) {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  if (bytes.byteLength < 12) {
    throw new Error("无效的打包资源头部");
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const metaLen = view.getUint32(0, true);
  const fragLen = view.getUint32(4, true);
  const maskLen = view.getUint32(8, true);
  const dataStart = 12 + metaLen + fragLen + maskLen;
  if (dataStart > bytes.byteLength) {
    throw new Error("打包资源长度截断");
  }
  const meta = JSON.parse(decoder.decode(bytes.subarray(12, 12 + metaLen)));
  const frag = decoder.decode(bytes.subarray(12 + metaLen, 12 + metaLen + fragLen));
  const maskOffset = bytes.byteOffset + 12 + metaLen + fragLen;
  const mask = new Uint8Array(bytes.buffer, maskOffset, maskLen);
  const dataOffset = bytes.byteOffset + dataStart;
  const dataLen = bytes.byteLength - dataStart;
  const data =
    dataOffset % 4 === 0
      ? new Float32Array(bytes.buffer, dataOffset, dataLen / 4)
      : new Float32Array(bytes.slice(dataStart).buffer);
  return { meta, frag, mask, data };
}

export function createWasmCompiler(stamp, assets) {
  let worker = null;
  let seq = 0;
  const pending = new Map();

  function getWorker() {
    if (!worker) {
      worker = new Worker(new URL("./wasm-compiler.worker.js", import.meta.url), {
        type: "module",
      });
      worker.onmessage = (event) => {
        const { id, ok, buffer, error } = event.data;
        const entry = pending.get(id);
        if (!entry) return;
        pending.delete(id);
        if (ok) {
          entry.resolve(buffer);
        } else {
          entry.reject(new Error(error || "Wasm 编译失败"));
        }
      };
      worker.onerror = (event) => {
        const err = new Error(event.message || "Wasm Worker 异常退出");
        for (const entry of pending.values()) entry.reject(err);
        pending.clear();
        worker?.terminate();
        worker = null;
      };
    }
    return worker;
  }

  function resolveUrl(rel) {
    return new URL(rel, window.location.href).href;
  }

  const version = stamp ? "?v=" + encodeURIComponent(stamp) : "";
  function request(fields) {
    const id = ++seq;
    const w = getWorker();
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      w.postMessage({
        id,
        wrapperUrl: resolveUrl(assets?.wrapper ?? "wasm/wrapper.mjs" + version),
        wasmUrl: resolveUrl(assets?.module ?? "wasm/kara_core.wasm" + version),
        ...fields,
      });
    });
  }
  const resolveFonts = (fonts) => (fonts ?? []).map((font) => ({
    url: resolveUrl(font.url),
    index: font.index ?? 0,
  }));
  return {
    stamp,
    async warm(fonts) {
      return request({ fonts: resolveFonts(fonts) });
    },
    compileWindow({ sceneUrl, fonts, start, end, fps }) {
      return request({
        sceneUrl: resolveUrl(sceneUrl),
        fonts: resolveFonts(fonts),
        start,
        end,
        fps,
      });
    },
    dispose() {
      if (worker) {
        worker.terminate();
        worker = null;
      }
      for (const entry of pending.values()) {
        entry.reject(new Error("Wasm 编译器已关闭"));
      }
      pending.clear();
    },
  };
}
