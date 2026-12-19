import assert from "node:assert/strict";
import { test } from "node:test";
import { playFrames, sizePreview } from "../src/playback.js";

function player(t, fps = 60, continuous = true) {
  const callbacks = new Map();
  let id = 0;
  globalThis.requestAnimationFrame = (callback) => {
    callbacks.set(++id, callback);
    return id;
  };
  globalThis.cancelAnimationFrame = (key) => callbacks.delete(key);
  t.after(() => {
    delete globalThis.requestAnimationFrame;
    delete globalThis.cancelAnimationFrame;
  });

  const media = Object.assign(new EventTarget(), {
    currentTime: 0,
    paused: false,
    requestVideoFrameCallback: () =>
      assert.fail("must not wait for video frames"),
  });
  const times = [];
  const dispose = playFrames(media, { fps, continuous }, (time) =>
    times.push(time),
  );
  function refresh(timestamp, time = timestamp / 1000) {
    media.currentTime = time;
    for (const [key, callback] of [...callbacks]) {
      callbacks.delete(key);
      callback(timestamp);
    }
  }
  return { media, times, callbacks, refresh, dispose };
}

test("continuous playback samples media time even between video frames", (t) => {
  const { media, times, callbacks, refresh, dispose } = player(t, 24);
  for (let i = 0; i < 60; i++) refresh((i * 1000) / 60, i / 60);
  assert.deepEqual(
    times,
    Array.from({ length: 60 }, (_, i) => i / 60),
  );

  refresh(1200, 0.15); // loop or seek after a delayed paint
  assert.equal(times.at(-1), 0.15);
  media.paused = true;
  media.dispatchEvent(new Event("pause"));
  assert.equal(callbacks.size, 0);
  media.paused = false;
  media.dispatchEvent(new Event("play"));
  refresh(1205, 2);
  assert.equal(times.at(-1), 2);
  dispose();
  media.dispatchEvent(new Event("play"));
  assert.equal(callbacks.size, 0);
});

test("high refresh playback skips redundant paints at a steady cadence", (t) => {
  const { times, refresh } = player(t);
  for (let i = 0; i < 12; i++) refresh(i * 5);
  assert.deepEqual(times, [0, 0.015, 0.03, 0.045]);
  refresh(100);
  assert.equal(times.at(-1), 0.1);
});

test("120 fps previews can use every refresh of a 120 Hz display", (t) => {
  const { times, refresh } = player(t, 120);
  for (let i = 0; i < 120; i++) refresh((i * 1000) / 120);
  assert.equal(times.length, 120);
});

test("frame-clock clips leave frame selection to the existing frame index", (t) => {
  const { times, refresh } = player(t, 24, false);
  refresh(0);
  refresh(5);
  assert.deepEqual(times, [0, 0.005]);
});

test("playback fits the visible physical pixels and restores full-size captures", () => {
  const clip = { width: 1920, height: 1080 };
  const canvas = { ...clip };
  const narrow = { width: 640, height: 480 };
  assert.equal(sizePreview(canvas, clip, narrow, 1), true);
  assert.deepEqual(canvas, { width: 640, height: 360 });
  assert.equal(sizePreview(canvas, clip, narrow, 1), false);
  sizePreview(canvas, clip, { width: 960, height: 360 }, 2);
  assert.deepEqual(canvas, { width: 1280, height: 720 });
  assert.equal(sizePreview(canvas, clip, null, 1), true);
  assert.deepEqual(canvas, clip);
  assert.equal(
    sizePreview(canvas, clip, { width: 1600, height: 900 }, 2),
    false,
  );
  assert.deepEqual(canvas, clip);
});

test("drag preview bounds the pixel count independently of DPR and restores paused size", () => {
  const clip = { width: 1920, height: 1080 };
  const canvas = { ...clip };
  assert.ok(sizePreview(canvas, clip, null, 2, true));
  assert.deepEqual(canvas, { width: 640, height: 360 });
  assert.equal(sizePreview(canvas, clip, null, 2, true), false);
  assert.ok(sizePreview(canvas, clip, null, 2, false));
  assert.deepEqual(canvas, clip);
});
