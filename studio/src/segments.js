import { materialValues, nativeFrame, sameValues } from "./renderer.js";

// A scheduler is scoped to one revision and one set of structural values.
export function segmentPlayer({
  proposal,
  snapshot,
  currentSnapshot,
  direction,
  api,
  requestPreview,
  wasmCompileWindow,
  renderer,
  media,
  canvas,
  fallback,
  present,
  redraw,
  status,
  reportError,
  active,
  resume,
  keepPlaying,
  prepareWhole,
}) {
  const clip = proposal.clip,
    fps = clip.fps,
    width = clip.segment_frames;
  const count = Math.ceil(clip.duration * fps);
  const entries = new Map();
  let wanted = -1,
    showing = -1,
    lookahead = -1,
    serial = 0,
    stopped = false;
  let whole = false,
    wholeTimer;
  const valid = () => !stopped && active();

  function windowBounds(first) {
    const offset = first / fps;
    let duration = Math.min(width, count - first) / fps;
    if (clip.continuous && first + width >= count) {
      duration = clip.duration - offset;
    }
    return { start: clip.start + offset, end: clip.start + offset + duration };
  }

  function requestHook(first, prefetch) {
    return requestPreview(
      () => {
        if (wasmCompileWindow) {
          const { start, end } = windowBounds(first);
          return wasmCompileWindow({ first, start, end, fps });
        }
        return api("render", {
          version: proposal.version,
          direction,
          ...snapshot,
          frame: first,
          prefetch,
        });
      },
      () =>
        valid() && (first === wanted || (prefetch && first === wanted + width)),
      prefetch ? "lookahead" : "current",
    );
  }

  function load(first, prefetch = false) {
    if (entries.has(first)) return entries.get(first);
    const promise = (async () => {
      const result = await requestHook(first, prefetch);
      if (!valid() || whole) return;
      const { hook, packed, cached, size_hints } = result;
      if (cached) return { hook, size_hints, activate: await cached };
      let activate;
      try {
        const r = renderer();
        activate = packed
          ? await r.preparePacked(hook, packed, clip.background, clip.motion)
          : await r.prepare(hook, clip.background, clip.motion);
      } catch {}
      if (!valid()) return;
      return { activate, hook, size_hints };
    })();
    entries.set(first, promise);
    promise.catch(() => entries.delete(first));
    return promise;
  }

  function prefetchNext(first) {
    const next = first + width;
    if (lookahead === first || next >= count) return;
    lookahead = first;
    load(next, true).catch(() => {});
  }

  function show(entry, first, until, native, wholeClip = false) {
    entry.activate?.();
    const displayed = native?.values ?? currentSnapshot();
    if (entry.activate)
      renderer().setParameters(materialValues(proposal, displayed.values));
    if (wholeClip) {
      whole = true;
      serial++;
    }
    showing = first;
    canvas.hidden = !!native;
    fallback.hidden = !native;
    present({
      clip,
      hook: entry.hook,
      size_hints: entry.size_hints,
      version: proposal.version,
      direction,
      ...displayed,
      fallback: native?.video,
      mediaOffset: first / fps,
      frame: -1,
      until,
    });
    canvas.dataset.hook = entry.hook;
    canvas.dataset.values = JSON.stringify(displayed.values);
    status(
      native
        ? "原生分段预览"
        : wasmCompileWindow
          ? "Wasm 实时预览"
          : "实时预览",
    );
    redraw();
    if (resume.current) {
      resume.current = false;
      media.play().catch(() => {});
    }
  }

  function scheduleWhole() {
    if (!prepareWhole || wholeTimer !== undefined) return;
    // Keep scrubbing on the available windows while this edit settles.
    wholeTimer = setTimeout(async () => {
      try {
        const entry = await prepareWhole(valid);
        if (!entry || !valid()) return;
        show(entry, 0, count, undefined, true);
        entries.clear();
      } catch {
        // Windows remain usable when the full scene exceeds a resource limit.
      }
    }, 1000);
  }

  async function switchTo(first) {
    const token = ++serial;
    wanted = first;

    // Cached chunks activate in a microtask, before the next paint.
    const timer = setTimeout(() => {
      if (!valid() || first !== wanted || token !== serial) return;
      if (!keepPlaying && !media.paused) {
        resume.current = true;
        media.pause();
      }
      if (keepPlaying) status("正在更新当前片段");
    }, 35);
    try {
      if (!valid() || token !== serial) return;
      const entry = await load(first);
      if (!valid() || token !== serial) return;
      let native;
      if (!entry.activate) {
        if (!media.paused) {
          resume.current = true;
          media.pause();
        }
        native = await nativeFrame(
          fallback,
          (state) =>
            api("native", {
              version: proposal.version,
              direction,
              ...state,
              frame: first,
            }),
          currentSnapshot,
          () => valid() && token === serial,
          (a, b) => sameValues(a.values, b.values),
        );
        if (!native) return;
      }
      if (!valid() || token !== serial) return;
      show(entry, first, Math.min(first + width, count), native);
      if (!native) scheduleWhole();
      for (const key of entries.keys())
        if (Math.abs(key - first) > width) entries.delete(key);
    } catch (e) {
      if (valid() && token === serial) reportError(e);
    } finally {
      clearTimeout(timer);
    }
  }

  let scrubTimer;
  return {
    select(frame, dragging = false) {
      clearTimeout(scrubTimer);
      if (whole) return true;
      const first =
        Math.floor(Math.min(count - 1, Math.max(0, frame)) / width) * width;
      // Do not queue compiles for every window crossed during a long drag.
      if (dragging && first !== wanted && !entries.has(first)) {
        scrubTimer = setTimeout(() => {
          if (valid() && !whole) switchTo(first);
        }, 90);
        return false;
      }
      if (first !== wanted) switchTo(first);
      if (!media.paused || resume.current) prefetchNext(first);
      return first === showing && first === wanted;
    },
    stop() {
      stopped = true;
      serial++;
      clearTimeout(wholeTimer);
      clearTimeout(scrubTimer);
    },
  };
}
