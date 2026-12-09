import assert from "node:assert/strict";
import { test } from "node:test";

test("the compiler releases inactive font bytes after overlapping scene loads", async (t) => {
  const requested = [];
  const replies = [];
  const releaseCore = Promise.withResolvers();
  const sceneLoading = Promise.withResolvers();
  const releaseScene = Promise.withResolvers();
  t.mock.method(globalThis, "fetch", async (url) => {
    requested.push(url);
    if (url === "core") await releaseCore.promise;
    if (url === "scene:slow") {
      sceneLoading.resolve();
      await releaseScene.promise;
    }
    return new Response(new Uint8Array([0]));
  });
  const priorSelf = globalThis.self;
  t.after(() => {
    if (priorSelf === undefined) delete globalThis.self;
    else globalThis.self = priorSelf;
  });
  const worker = { postMessage: (reply) => replies.push(reply) };
  globalThis.self = worker;
  await import("../frontend/wasm-compiler.worker.js");
  const wrapper = `export const loadCore = () => ({
    FontFace: class { close() {} },
    PreparedScene: class {
      compile() { return new Uint8Array([1]); }
      close() {}
    }
  });`;
  let nextId = 0;
  const request = (scene, names) => worker.onmessage({ data: {
    id: ++nextId,
    wrapperUrl: `data:text/javascript,${encodeURIComponent(wrapper)}`,
    wasmUrl: "core",
    sceneUrl: scene && `scene:${scene}`,
    fonts: names.map((name) => ({ url: `font:${name}` })),
    fps: 60,
  } });
  const count = (name) => requested.filter((url) => url === `font:${name}`).length;

  const warm = request(null, ["start", "shared"]);
  assert.deepEqual(requested, ["core", "font:start", "font:shared"]);
  const first = request("start", ["start", "shared"]);
  assert.deepEqual(requested, ["core", "font:start", "font:shared", "scene:start"]);
  assert.equal(replies.length, 0);
  releaseCore.resolve();
  await Promise.all([warm, first]);
  assert.ok(replies.some(({ ok, buffer }) => ok && buffer === undefined));
  const slow = request("slow", ["slow", "shared"]);
  await sceneLoading.promise;
  const sameScene = request("slow", ["slow", "shared"]);
  await request("fast", ["fast", "shared"]);
  await request("also-slow", ["slow", "shared"]);
  assert.equal(count("slow"), 1);
  releaseScene.resolve();
  await Promise.all([slow, sameScene]);
  assert.equal(requested.filter((url) => url === "scene:slow").length, 1);

  // The shared face stays resident. Returning to an inactive face reads its HTTP resource again.
  await request("back", ["start", "shared"]);
  assert.equal(count("start"), 2);
  assert.equal(count("shared"), 1);
  assert.equal(replies.length, 7);
  assert.ok(replies.every((reply) => reply.ok));
});
