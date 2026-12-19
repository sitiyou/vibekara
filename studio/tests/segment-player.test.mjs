import assert from "node:assert/strict";
import { setImmediate } from "node:timers/promises";
import { test } from "node:test";
import { segmentPlayer } from "../src/segments.js";

test("paused seeking loads only the selected window and playback loads ahead", async () => {
  const windows = [];
  const presented = [];
  const media = { paused: true };
  const snapshot = { values: {} };
  const player = segmentPlayer({
    proposal: { clip: { start: 0, fps: 10, duration: 6, segment_frames: 20 } },
    snapshot,
    currentSnapshot: () => snapshot,
    requestPreview: (start) => start(),
    wasmCompileWindow: async ({ first }) => {
      windows.push(first);
      return { hook: `hook-${first}`, cached: Promise.resolve(() => {}) };
    },
    renderer: () => ({ setParameters() {} }),
    active: () => true,
    resume: { current: false },
    media,
    canvas: { dataset: {} },
    fallback: {},
    present: ({ hook }) => presented.push(hook),
    redraw() {},
    status() {},
    reportError: assert.fail,
  });

  player.select(0);
  await setImmediate();
  assert.deepEqual(windows, [0]);
  player.select(40, true);
  await setImmediate();
  assert.deepEqual(windows, [0]);
  player.select(20);
  await setImmediate();
  assert.deepEqual(windows, [0, 20]);
  assert.deepEqual(presented, ["hook-0", "hook-20"]);

  media.paused = false;
  player.select(20);
  player.select(20);
  await setImmediate();
  assert.deepEqual(windows, [0, 20, 40]);
  player.select(40);
  await setImmediate();
  assert.deepEqual(windows, [0, 20, 40]);
  assert.deepEqual(presented, ["hook-0", "hook-20", "hook-40"]);
  player.stop();
});
