// Web Worker that loads kara_core.wasm once, shares fonts across scene loads,
// and compiles PreparedScene windows into packed WebGL2 resource buffers.

let corePromise = null;
const fontCache = new Map();
const sceneLoads = new Map();
let activeSceneUrl = null;
let activeFontUrls = new Set();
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
        if (fontCache.get(url) === promise) fontCache.delete(url);
        throw error;
      });
    fontCache.set(url, promise);
  }
  return fontCache.get(url);
}

function loadScene(sceneUrl, fonts) {
  let load = sceneLoads.get(sceneUrl);
  if (!load) {
    load = {
      users: 0,
      data: Promise.all([
        fetch(sceneUrl).then((res) => {
          if (!res.ok) throw new Error(`场景数据加载失败 (${res.status})`);
          return res.arrayBuffer();
        }),
        ...fonts.map((entry) => fetchFontBytes(entry.url)),
      ]),
    };
    sceneLoads.set(sceneUrl, load);
  }
  load.users++;
  return load;
}

function finishLoad(sceneUrl, load) {
  if (--load.users > 0) return;
  sceneLoads.delete(sceneUrl);
  // A pending scene may still use bytes already fetched for another scene.
  if (sceneLoads.size) return;
  for (const url of fontCache.keys()) {
    if (!activeFontUrls.has(url)) fontCache.delete(url);
  }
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
    activeFontUrls = new Set(fonts.map((face) => face.url));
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
    if (!sceneUrl) {
      await Promise.all([
        ensureCore(wrapperUrl, wasmUrl),
        ...fonts.map((entry) => fetchFontBytes(entry.url)),
      ]);
      self.postMessage({ id, ok: true });
      return;
    }
    let prepared = preparedScene;
    if (activeSceneUrl !== sceneUrl || !prepared) {
      const compiler = ensureCore(wrapperUrl, wasmUrl);
      const load = loadScene(sceneUrl, fonts);
      try {
        const [core, [sceneBytes, ...fontBytes]] = await Promise.all([compiler, load.data]);
        prepared = prepareScene(core, sceneUrl, fonts, sceneBytes, fontBytes);
      } finally {
        finishLoad(sceneUrl, load);
      }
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
