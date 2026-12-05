// Web Worker that loads kara_core.wasm once, caches fetched OpenType fonts,
// and compiles PreparedScene windows into packed WebGL2 resource buffers.

let corePromise = null;
const fontCache = new Map();
const sceneLoads = new Map();
let activeSceneUrl = null;
let preparedScene = null;

async function ensureCore(wrapperUrl, wasmUrl) {
  if (!corePromise) {
    corePromise = (async () => {
      const [{ loadCore }, wasmResponse] = await Promise.all([
        import(/* @vite-ignore */ wrapperUrl),
        fetch(wasmUrl),
      ]);
      if (!wasmResponse.ok) {
        throw new Error(`无法加载 Wasm 编译器 (${wasmResponse.status})`);
      }
      const wasmBytes = await wasmResponse.arrayBuffer();
      return loadCore(wasmBytes);
    })().catch((error) => {
      corePromise = null;
      throw error;
    });
  }
  return corePromise;
}

async function fetchFontBytes(url) {
  if (!fontCache.has(url)) {
    const promise = fetch(url)
      .then((res) => {
        if (!res.ok) throw new Error(`字体加载失败 (${res.status})`);
        return res.arrayBuffer();
      })
      .then((buf) => new Uint8Array(buf))
      .catch((error) => {
        fontCache.delete(url);
        throw error;
      });
    fontCache.set(url, promise);
  }
  return fontCache.get(url);
}

function loadScene(sceneUrl, fonts) {
  if (!sceneLoads.has(sceneUrl)) {
    const load = Promise.all([
      fetch(sceneUrl).then((res) => {
        if (!res.ok) throw new Error(`场景数据加载失败 (${res.status})`);
        return res.arrayBuffer();
      }),
      ...fonts.map((entry) => fetchFontBytes(entry.url)),
    ]).finally(() => sceneLoads.delete(sceneUrl));
    sceneLoads.set(sceneUrl, load);
  }
  return sceneLoads.get(sceneUrl);
}

function prepareScene(core, sceneUrl, fonts, sceneBytes, fontBytes) {
  if (activeSceneUrl === sceneUrl && preparedScene) {
    return preparedScene;
  }
  const faces = [];
  try {
    for (let i = 0; i < fonts.length; i++) {
      faces.push(new core.FontFace(fontBytes[i], fonts[i].index ?? 0));
    }
    const payload = new Uint8Array(4 + sceneBytes.byteLength);
    new DataView(payload.buffer).setUint32(0, sceneBytes.byteLength, true);
    payload.set(new Uint8Array(sceneBytes), 4);
    const next = new core.PreparedScene(payload, faces);
    if (preparedScene) {
      preparedScene.close();
    }
    preparedScene = next;
    activeSceneUrl = sceneUrl;
    return preparedScene;
  } finally {
    for (const face of faces) {
      face.close();
    }
  }
}

self.onmessage = async (event) => {
  const { id, wrapperUrl, wasmUrl, sceneUrl, fonts = [], start, end, fps } = event.data;
  try {
    const core = await ensureCore(wrapperUrl, wasmUrl);
    let prepared = preparedScene;
    if (activeSceneUrl !== sceneUrl || !prepared) {
      const [sceneBytes, ...fontBytes] = await loadScene(sceneUrl, fonts);
      prepared = prepareScene(core, sceneUrl, fonts, sceneBytes, fontBytes);
    }
    const options = { sourceFps: fps };
    if (Number.isFinite(start)) options.start = start;
    if (Number.isFinite(end)) options.end = end;
    const packed = prepared.compile(options, true);
    const buffer =
      packed.byteOffset === 0 && packed.byteLength === packed.buffer.byteLength
        ? packed.buffer
        : packed.buffer.slice(packed.byteOffset, packed.byteOffset + packed.byteLength);
    self.postMessage({ id, ok: true, buffer }, [buffer]);
  } catch (error) {
    self.postMessage({
      id,
      ok: false,
      error: error instanceof Error ? error.message : String(error),
    });
  }
};
