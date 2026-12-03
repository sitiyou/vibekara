import React, { useState, useEffect, useRef } from "react";
import {
  Bookmark,
  Camera,
  Check,
  ChevronRight,
  Layers,
  Maximize,
  MessageSquare,
  Minimize,
  PanelRightClose,
  PanelRightOpen,
  StepBack,
  StepForward,
  Trash2,
  Type,
  X,
} from "lucide-react";
import { createRoot } from "react-dom/client";
import { segmentPlayer } from "./segments";
import {
  createRenderer,
  materialValues,
  nativeFrame,
  sameValues,
} from "./renderer";
import { createWasmCompiler } from "./wasm-compiler";
import { Field } from "./fields";
import { Annotation } from "./annotations";
import "media-chrome/media-controller";
import "media-chrome/media-control-bar";
import "media-chrome/media-play-button";
import "media-chrome/media-time-range";
import "media-chrome/media-volume-range";
import "media-chrome/media-mute-button";
import { Library } from "./library";
import { useWorkspaceLayout } from "./workspace-layout";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "./cult/base-select";
import "./style.css";

async function api(path, body) {
  const r = await fetch(
    path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  const result = await r.json();
  if (!r.ok) throw Error(result.error);
  return result;
}

const mediaMicrosecond = 1e-6;

function mediaTimeForFrame(clip, frame, continuous = clip.continuous) {
  const seconds = frame / clip.fps;
  // Some media clocks truncate seeks to microseconds. Stay inside the selected frame.
  return continuous && frame > 0
    ? Math.min((Math.ceil(seconds * 1e6) + 1) * mediaMicrosecond, clip.duration)
    : seconds;
}

function frameAtTime(clip, seconds) {
  if (!clip.continuous) return Math.floor(seconds * clip.fps + 0.001);
  // Compare song timestamps just as the capture endpoint does. At 60 fps,
  // 2.05 * 60 rounds below 123 even though 2.05 is exactly its boundary.
  const nearest = Math.round(seconds * clip.fps);
  return clip.start + seconds < clip.start + nearest / clip.fps
    ? nearest - 1
    : nearest;
}

function App() {
  const [state, setState] = useState(null);
  const [proposal, setProposal] = useState(null);
  const [values, setValues] = useState({});
  const [systemFonts, setSystemFonts] = useState([]);
  useEffect(() => {
    api("font-families").then(setSystemFonts).catch(() => {});
  }, []);
  const [rangeDrafts, setRangeDrafts] = useState({});
  const [editTab, setEditTab] = useState("style");
  const [panelOpen, setPanelOpen] = useState(true);
  const [libraryOpen, setLibraryOpen] = useState(false);

  const layout = useWorkspaceLayout();
  const [status, setStatus] = useState("正在加载");
  const [history, setHistory] = useState([]);
  const [note, setNote] = useState("");
  const [frames, setFrames] = useState([]);
  const [capture, setCapture] = useState(null);
  const [compare, setCompare] = useState(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);

  const canvas = useRef();
  const audio = useRef();
  const renderer = useRef();
  const wasmCompiler = useRef(null);
  const portableCache = useRef(new Map());
  const presented = useRef();
  const pendingStep = useRef();
  const clock = useRef();
  const fallback = useRef();

  const cached = useRef(new Map());
  const latest = useRef(0);
  const receipt = useRef();
  const eventId = useRef(0);
  const stateVersion = useRef(-1);
  const acceptedToken = useRef(null);
  const segments = useRef(null);
  const resume = useRef(false);
  const segmentHooks = useRef(new Map());
  const renderRequests = useRef({});
  const [connection, setConnection] = useState(0);
  const [direction, setDirection] = useState(0);

  const current = useRef({ values });
  current.current = { values };
  const [nativeActive, setNativeActive] = useState(false);

  const materialDefaults = proposal
    ? materialValues(proposal, proposal.values)
    : {};
  const geometryKey = JSON.stringify([
    proposal?.version,
    direction,
    { ...values, ...materialDefaults },
  ]);
  const renderKey = nativeActive
    ? JSON.stringify([geometryKey, values])
    : geometryKey;

  const [measurement, setMeasurement] = useState(null);
  const bodySizes = proposal?.size_fields ?? [];
  // Changing the only size slider does not change its own limit.
  const sizeSettings = { ...values, ...materialDefaults };
  if (bodySizes.length === 1) delete sizeSettings[bodySizes[0]];
  const sizeKey = JSON.stringify([proposal?.version, direction, sizeSettings]);
  useEffect(() => {
    if (!bodySizes.length) return;
    let active = true;
    const settings = { ...values };
    for (const name of bodySizes) settings[name] = Math.max(50, settings[name]);
    api("size-limits", { version: proposal.version, direction, values: settings })
      .then((limits) => { if (active) setMeasurement({ key: sizeKey, limits }); })
      .catch((error) => { if (active) setMeasurement({ key: sizeKey, error: error.message }); });
    return () => { active = false; };
  }, [sizeKey, connection]);

  const limits = measurement?.key === sizeKey ? measurement.limits : null;
  let sizeStatus = "";
  if (bodySizes.length && !limits) {
    sizeStatus = (measurement?.key === sizeKey && measurement.error) || "正在测量歌词字号范围";
  } else {
    for (const name of bodySizes) {
      if (limits[name] == null) sizeStatus = "当前字体和歌词在 50 px 时已超出排版区域";
      else if (values[name] < 50) sizeStatus = "请将正文字号调至 50 px 或以上";
      else if (values[name] > limits[name]) sizeStatus = `请将正文字号调至 ${limits[name]} px 或以下`;
    }
  }

  useEffect(() => {
    return () => {
      wasmCompiler.current?.dispose();
      wasmCompiler.current = null;
    };
  }, []);

  function getWasmCompiler() {
    const stamp = proposal.compiler_stamp ?? "";
    if (wasmCompiler.current?.stamp !== stamp) {
      wasmCompiler.current?.dispose();
      wasmCompiler.current = createWasmCompiler(stamp);
    }
    return wasmCompiler.current;
  }

  async function requestPreview(start, isCurrent, lane = "current") {
    while (isCurrent()) {
      const running = renderRequests.current[lane];
      if (running) {
        await running.catch(() => {});
        continue;
      }
      const request = start();
      renderRequests.current[lane] = request;
      try {
        return await request;
      } finally {
        delete renderRequests.current[lane];
      }
    }
    throw new DOMException("Preview selection changed", "AbortError");
  }

  function changeValue(name, value) {
    const next = { values: { ...current.current.values, [name]: value } };
    current.current = next;
    setValues(next.values);
  }

  function choose(revision, snapshot, index = 0) {
    const p = index
      ? { ...revision.directions[index - 1], version: revision.version }
      : revision;
    const key = `${p.version}:${index}`;
    sessionStorage.setItem(location.pathname + ":direction", key);
    const selected = snapshot ?? p;
    setCompare(null);
    setDirection(index);
    setProposal(p);
    setValues(selected.values ?? {});
    setRangeDrafts({});
    setReady(false);
  }

  async function refresh(onlyChanges = false) {
    const path = onlyChanges ? "state?after=" + eventId.current : "state";
    const next = await api(path);
    if (!next || next.cursor < eventId.current) return;
    const history = await api("history");
    if (next.cursor < eventId.current) return;
    setHistory(history);
    setState(next);
    eventId.current = next.cursor;
    if (
      stateVersion.current !== next.version ||
      acceptedToken.current !== next.accepted
    ) {
      const first = stateVersion.current < 0;
      acceptedToken.current = next.accepted;
      stateVersion.current = next.version;
      if (next.version) {
        const [priorVersion, priorDirection] = (
          sessionStorage.getItem(location.pathname + ":direction") ?? ""
        )
          .split(":")
          .map(Number);
        const submitted = next.saved;
        const version = next.accepted
          ? submitted?.version ?? next.version
          : first && next.revisions[priorVersion - 1]
            ? priorVersion
            : next.version;
        const revision = next.revisions[version - 1];
        const priorIndex =
          first &&
          priorVersion === version &&
          priorDirection <= (revision.directions?.length ?? 0)
            ? priorDirection
            : 0;
        const index = next.accepted ? submitted?.direction ?? 0 : priorIndex;
        const saved =
          submitted?.version === version && submitted?.direction === index
            ? submitted
            : null;
        choose(revision, next.accepted ? submitted : saved, index);
      }
    }
  }

  useEffect(() => {
    let alive = true;
    let pending = false;
    let timer;
    async function poll() {
      clearTimeout(timer);
      if (!alive || pending || document.hidden) return;
      pending = true;
      try {
        await refresh(stateVersion.current >= 0);
      } catch (error) {
        if (alive && stateVersion.current < 0) setStatus(error.message);
      } finally {
        pending = false;
        if (alive && !document.hidden) timer = setTimeout(poll, 1500);
      }
    }
    function online() {
      setConnection((n) => n + 1);
      poll();
    }
    poll();
    window.addEventListener("online", online);
    document.addEventListener("visibilitychange", poll);
    return () => {
      alive = false;
      clearTimeout(timer);
      window.removeEventListener("online", online);
      document.removeEventListener("visibilitychange", poll);
    };
  }, []);

  function drawPausedSeek(event) {
    const media = event.currentTarget;
    const step = pendingStep.current;
    const matches =
      step &&
      step.clip === presented.current?.clip &&
      media.paused &&
      Math.abs(media.currentTime - step.seconds) <= 2 * mediaMicrosecond;
    if (!matches || event.type === "seeked") pendingStep.current = null;
    if (media.paused) draw(matches ? step.frame : undefined);
  }

  function draw(frame, force = false, mediaTime = audio.current?.currentTime) {
    const view = presented.current;
    if (segments.current) {
      const { player, clip } = segments.current;
      const active =
        frame ??
        frameAtTime(
          clip,
          Math.max(0, Math.min(mediaTime ?? 0, clip.duration)),
        );
      if (
        !player.select(active) &&
        (!view ||
          view.clip.id !== clip.id ||
          active < view.mediaOffset * clip.fps ||
          active >= view.until)
      )
        return;
    }
    if (!view || !canvas.current || !audio.current) return;
    const c = view.clip;
    const raw =
      frame !== undefined
        ? frame / c.fps
        : Math.max(0, Math.min(mediaTime ?? 0, c.duration));
    const count = Math.ceil(c.duration * c.fps);
    const index = Math.min(
      count - 1,
      Math.max(0, frame ?? frameAtTime(c, raw)),
    );
    const continuous = c.continuous && !view.fallback;
    const seconds = continuous ? raw : index / c.fps;
    if (
      !force &&
      (continuous ? view.seconds === seconds : view.frame === index)
    )
      return;
    view.frame = index;
    view.seconds = seconds;
    if (view.fallback) {
      const video = fallback.current;
      const target = Math.max(0, seconds - (view.mediaOffset || 0));
      if (audio.current.paused) {
        if (!video.paused) video.pause();
        if (Math.abs(video.currentTime - target) > 0.005)
          video.currentTime = target;
      } else {
        if (Math.abs(video.currentTime - target) > 0.1)
          video.currentTime = target;
        if (video.paused) video.play().catch(() => {});
      }
    } else {
      renderer.current.draw(c.start + seconds);
    }
    if (clock.current) {
      const t = c.start + seconds;
      const minutes = Math.floor(t / 60);
      const sec = (t % 60).toFixed(2).padStart(5, "0");
      clock.current.textContent = `${minutes}:${sec} · #${index}`;
    }
  }

  useEffect(() => {
    let raf;
    let videoCallback;
    let videoTime;
    const media = audio.current;
    const clear = () => {
      videoTime = undefined;
    };
    const record = (_, metadata) => {
      videoTime = metadata.mediaTime;
      videoCallback = media.requestVideoFrameCallback(record);
    };
    if (
      proposal?.clip?.motion &&
      proposal?.clip?.continuous &&
      media?.requestVideoFrameCallback
    ) {
      videoCallback = media.requestVideoFrameCallback(record);
      for (const event of ["seeking", "pause", "emptied"])
        media.addEventListener(event, clear);
    }
    const tick = () => {
      if (media && !media.paused) {
        const time =
          videoCallback !== undefined && videoTime !== undefined
            ? videoTime
            : media.currentTime;
        const view = presented.current;
        if (view?.clip.motion && !view.clip.continuous && !view.fallback) {
          media.currentTime;
        }
        draw(undefined, false, time);
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      if (videoCallback !== undefined) {
        media.cancelVideoFrameCallback(videoCallback);
        for (const event of ["seeking", "pause", "emptied"])
          media.removeEventListener(event, clear);
      }
    };
  }, [proposal?.clip?.motion, proposal?.clip?.continuous]);

  async function fetchPortableBundle(targetProposal, targetValues, extra = {}) {
    const cacheKey = JSON.stringify([
      targetProposal.version,
      direction,
      { ...targetValues, ...materialDefaults },
      extra.frame ?? null,
      extra.whole ?? false,
    ]);
    if (
      !extra.frame &&
      !extra.whole &&
      targetProposal.portable &&
      sameValues(
        { ...targetValues, ...materialDefaults },
        { ...targetProposal.values, ...materialDefaults },
      )
    ) {
      return {
        scene: targetProposal.portable.scene,
        fonts: targetProposal.portable.fonts,
        hook: targetProposal.hook,
      };
    }
    if (!portableCache.current.has(cacheKey)) {
      const req = api("scene", {
        version: targetProposal.version,
        direction,
        values: targetValues,
        ...extra,
      }).catch((err) => {
        portableCache.current.delete(cacheKey);
        throw err;
      });
      portableCache.current.set(cacheKey, req);
    }
    return portableCache.current.get(cacheKey);
  }

  useEffect(() => {
    if (!proposal) return;
    if (sizeStatus) {
      setReady(false);
      setStatus(sizeStatus);
      return;
    }
    const snapshot = current.current;
    const { values: snapValues } = snapshot;
    const seq = ++latest.current;
    const changed = Object.entries(snapValues).some(
      ([key, value]) =>
        !(key in materialDefaults) && value !== proposal.values[key],
    );
    const clip =
      changed &&
      proposal.clip.edit_segment_frames &&
      !cached.current.has(geometryKey)
        ? { ...proposal.clip, segment_frames: proposal.clip.edit_segment_frames }
        : proposal.clip;
    const canUseWasm =
      typeof WebAssembly !== "undefined" &&
      typeof Worker !== "undefined" &&
      Boolean(proposal.config);

    if (clip.segment_frames) {
      const media = audio.current;
      const previous = presented.current;
      setReady(false);
      if (media.getAttribute("src") !== clip.audio) {
        const position =
          previous && previous.clip.audio !== clip.audio
            ? previous.clip.start + media.currentTime - clip.start
            : mediaTimeForFrame(clip, clip.entry_frame || 0);
        media.src = clip.audio;
        media.currentTime = Math.max(0, Math.min(position, clip.duration));
      }
      let portablePromise = null;
      const getPortableForClip = (frame, whole = false) => {
        if (!portablePromise) {
          portablePromise = fetchPortableBundle(proposal, snapValues, {
            frame,
            whole,
          });
        }
        return portablePromise;
      };
      const wasmCompileWindow = canUseWasm
        ? async ({ first, start, end, fps }) => {
            const bundle = await fetchPortableBundle(proposal, snapValues, {
              frame: first,
            });
            const packed = await getWasmCompiler().compileWindow({
              sceneUrl: bundle.scene,
              fonts: bundle.fonts,
              start,
              end,
              fps,
            });
            return { hook: bundle.hook, packed };
          }
        : undefined;

      const player = segmentPlayer({
        proposal: { ...proposal, clip },
        snapshot,
        currentSnapshot: () => current.current,
        geometry: geometryKey,
        keepPlaying: !!previous && previous.clip.audio === clip.audio && changed,
        direction,
        media,
        api,
        requestPreview,
        wasmCompileWindow,
        resume,
        hookCache: segmentHooks.current,
        prepareWhole:
          changed && clip.continuous && !proposal.clip.segment_frames
            ? async (valid) => {
                if (canUseWasm) {
                  const bundle = await getPortableForClip(0, true);
                  if (!valid()) return;
                  const packed = await getWasmCompiler().compileWindow({
                    sceneUrl: bundle.scene,
                    fonts: bundle.fonts,
                    start: clip.start,
                    end: clip.start + clip.duration,
                    fps: clip.fps,
                  });
                  if (!valid()) return;
                  const r = (renderer.current ??= createRenderer(canvas.current));
                  const activate = await r.preparePacked(
                    bundle.hook,
                    packed,
                    clip.background,
                    clip.motion,
                  );
                  if (!valid()) return;
                  cached.current.set(geometryKey, bundle.hook);
                  return { hook: bundle.hook, activate };
                }
                const { hook } = await requestPreview(
                  () =>
                    api("render", {
                      version: proposal.version,
                      direction,
                      ...snapshot,
                      whole: true,
                      prefetch: true,
                    }),
                  valid,
                  "whole",
                );
                if (!valid()) return;
                const activate = await renderer.current.prepare(
                  hook,
                  clip.background,
                  clip.motion,
                );
                if (!valid()) return;
                cached.current.set(geometryKey, hook);
                return { hook, activate };
              }
            : undefined,
        canvas: canvas.current,
        fallback: fallback.current,
        renderer: () => (renderer.current ??= createRenderer(canvas.current)),
        present: (view) => {
          presented.current = view;
          setNativeActive(!!view.fallback);
          setReady(true);
        },
        redraw: () => draw(undefined, true),
        status: setStatus,
        active: () => latest.current === seq,
      });
      segments.current = { player, clip };
      draw();
      return () => {
        player.stop();
        segments.current = null;
        ++latest.current;
      };
    }

    const geometry = { ...snapValues, ...materialDefaults };
    const key = geometryKey;
    setReady(false);
    const hit = cached.current.get(key);

    async function apply() {
      try {
        let hook = hit;
        let packed = null;
        let usedWasm = false;
        const rendererInst = (renderer.current ??= createRenderer(
          canvas.current,
        ));
        if (canUseWasm && (!hook || !rendererInst.has(hook))) {
          try {
            const bundle = await requestPreview(
              () => fetchPortableBundle(proposal, snapValues),
              () => seq === latest.current,
            );
            if (seq !== latest.current) return;
            hook = bundle.hook;
            packed = await getWasmCompiler().compileWindow({
              sceneUrl: bundle.scene,
              fonts: bundle.fonts,
              start: clip.start,
              end: clip.start + clip.duration,
              fps: clip.fps,
            });
            usedWasm = true;
          } catch {
            // Fall back transparently to server-side compilation below.
            hook = hit;
            packed = null;
          }
        }
        if (
          !hook &&
          JSON.stringify(geometry) ===
            JSON.stringify({ ...proposal.values, ...materialDefaults })
        ) {
          hook = proposal.hook;
        }
        if (!hook) {
          ({ hook } = await requestPreview(
            () =>
              api("render", {
                version: proposal.version,
                direction,
                ...snapshot,
              }),
            () => seq === latest.current,
          ));
        }
        cached.current.set(key, hook);
        if (seq !== latest.current) return;
        let native;
        try {
          const activate = packed
            ? await rendererInst.preparePacked(
                hook,
                packed,
                clip.background,
                clip.motion,
              )
            : await rendererInst.prepare(hook, clip.background, clip.motion);
          if (seq !== latest.current) return;
          activate();
          const live = current.current;
          rendererInst.setParameters(materialValues(proposal, live.values));
        } catch {
          setStatus("正在生成原生预渲染片段");
          native = await nativeFrame(
            fallback.current,
            (snap) =>
              api("native", { version: proposal.version, direction, ...snap, hook }),
            () => current.current,
            () => seq === latest.current,
            (a, b) => sameValues(a.values, b.values),
          );
          if (!native) return;
        }
        const previous = presented.current;
        if (audio.current.getAttribute("src") !== clip.audio) {
          const position = previous
            ? previous.clip.start + audio.current.currentTime - clip.start
            : mediaTimeForFrame(clip, clip.entry_frame || 0);
          const playing = !audio.current.paused;
          audio.current.src = clip.audio;
          audio.current.currentTime = Math.max(
            0,
            Math.min(position, clip.duration),
          );
          if (playing) audio.current.play().catch(() => {});
        }
        canvas.current.hidden = !!native;
        fallback.current.hidden = !native;
        const displayed = native?.values ?? current.current;
        presented.current = {
          clip,
          hook,
          version: proposal.version,
          direction,
          ...displayed,
          frame: -1,
          fallback: native?.video,
        };
        setNativeActive(!!native);
        setReady(true);
        draw(undefined, true);
        setStatus(
          native ? "原生预渲染片段" : usedWasm ? "Wasm 实时预览" : "实时预览",
        );
        canvas.current.dataset.hook = hook;
        canvas.current.dataset.values = JSON.stringify(displayed.values);
        if (resume.current) {
          resume.current = false;
          audio.current.play().catch(() => {});
        }
      } catch (e) {
        if (seq === latest.current) setStatus(e.message);
      }
    }

    if (!hit && changed) setStatus("正在更新当前片段");
    if (hit || !changed) {
      apply();
      return () => {
        latest.current++;
      };
    }
    const timer = setTimeout(apply, 35);
    return () => {
      clearTimeout(timer);
      latest.current++;
    };
  }, [proposal, renderKey, connection, direction, sizeStatus]);

  useEffect(() => {
    const view = presented.current;
    if (
      !view ||
      view.fallback ||
      view.version !== proposal?.version ||
      view.direction !== direction
    )
      return;
    const changed = Object.keys(values).filter(
      (name) => values[name] !== view.values[name],
    );
    if (!changed.length || changed.some((name) => !(name in materialDefaults)))
      return;
    renderer.current?.setParameters(materialValues(proposal, values));
    view.values = values;
    canvas.current.dataset.values = JSON.stringify(values);
    draw(undefined, true);
  }, [proposal, values, direction]);

  function step(n) {
    const v = presented.current;
    if (!v) return;
    audio.current.pause();
    const previous = pendingStep.current;
    const from = previous?.clip === v.clip ? previous.frame : v.frame;
    const i = Math.max(
      0,
      Math.min(Math.ceil(v.clip.duration * v.clip.fps) - 1, from + n),
    );
    const seconds = i / v.clip.fps;
    const continuous = v.clip.continuous && !v.fallback;
    pendingStep.current = continuous ? { clip: v.clip, seconds, frame: i } : null;
    audio.current.currentTime = mediaTimeForFrame(v.clip, i, continuous);
    draw(i);
    return i;
  }

  function matchesCurrent(v) {
    return (
      ready &&
      v?.version === proposal?.version &&
      v?.direction === direction &&
      sameValues(v.values, values)
    );
  }

  async function grab() {
    const v = presented.current;
    const media = audio.current;
    if (!matchesCurrent(v) || media.seeking) return;
    const continuous = v.clip.continuous && !v.fallback;
    const target = continuous ? v.seconds : v.frame / v.clip.fps;
    if (!Number.isFinite(target)) return;
    media.pause();
    if (Math.abs(media.currentTime - target) > 0.00001)
      media.currentTime = target;
    const position = media.currentTime;
    const stillAtCapture = () =>
      presented.current === v &&
      media.paused &&
      Math.abs(media.currentTime - position) <= mediaMicrosecond;
    if (v.clip.motion && media.seeking) {
      await new Promise((resolve) =>
        media.addEventListener("seeked", resolve, { once: true }),
      );
    }
    if (!stillAtCapture()) return;
    draw(continuous ? undefined : Math.round(target * v.clip.fps), true, target);
    if (v.fallback && fallback.current.seeking) {
      await new Promise((resolve) =>
        fallback.current.addEventListener("seeked", resolve, { once: true }),
      );
    }
    if (!stillAtCapture() || v.seconds !== target) return;
    let pixels = canvas.current;
    if (v.fallback || v.clip.motion) {
      pixels = document.createElement("canvas");
      pixels.width = canvas.current.width;
      pixels.height = canvas.current.height;
      const ctx = pixels.getContext("2d");
      ctx.drawImage(
        v.fallback ? fallback.current : media,
        0,
        0,
        pixels.width,
        pixels.height,
      );
      if (!v.fallback) {
        ctx.drawImage(canvas.current, 0, 0, pixels.width, pixels.height);
      }
    }
    setCompare(null);
    setCapture({
      width: pixels.width,
      height: pixels.height,
      image: pixels.toDataURL(),
      values: v.values,
      hook: v.hook,
      version: v.version,
      direction: v.direction,
      clip: v.clip.id,
      fps: v.clip.fps,
      frame: v.frame,
      start: v.clip.start,
      time: v.clip.start + target,
    });
  }

  async function submit(action) {
    const v = presented.current;
    if (busy || !matchesCurrent(v)) return;
    const data = {
      action,
      base: state.version,
      version: v.version,
      direction: v.direction,
      values: v.values,
      hook: v.hook,
      clip: v.clip.id,
      frame: v.frame,
      time: v.clip.start + v.seconds,
      note,
      frames,
    };
    const fingerprint = JSON.stringify({
      ...data,
      frame: undefined,
      time: undefined,
    });
    if (receipt.current?.fingerprint !== fingerprint) {
      receipt.current = {
        fingerprint,
        payload: { ...data, token: crypto.randomUUID() },
      };
    }
    setBusy(true);
    try {
      await api("submit", receipt.current.payload);
      receipt.current = null;
      setStatus(action === "accept" ? "已采用这版" : "意见已保存");
      setFrames([]);
      setNote("");
      await refresh();
    } catch (e) {
      setStatus(e.message);
    } finally {
      setBusy(false);
    }
  }

  function toggle() {
    if (!presented.current || capture || libraryOpen) return;
    if (audio.current.paused) {
      audio.current.play().catch((e) => setStatus(e.message));
    } else {
      audio.current.pause();
    }
  }

  // Global keyboard shortcuts (Space, Left/Right, S, Escape)
  useEffect(() => {
    function onKey(e) {
      if (e.key === "Escape") {
        if (libraryOpen) {
          setLibraryOpen(false);
          e.preventDefault();
          return;
        }
      }
      if (
        !ready ||
        capture ||
        libraryOpen ||
        e.defaultPrevented ||
        e.isComposing ||
        e.ctrlKey ||
        e.altKey ||
        e.metaKey ||
        e.target.closest(
          'input, textarea, select, button, summary, [contenteditable], [role="dialog"], media-control-bar',
        ) ||
        document.querySelector('[role="dialog"]:not([hidden])')
      )
        return;
      if (e.code === "Space") toggle();
      else if (e.key === "ArrowLeft" || e.key === "ArrowRight")
        step(e.key === "ArrowLeft" ? -1 : 1);
      else if (e.key.toLowerCase() === "s") grab();
      else return;
      e.preventDefault();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const [fullscreen, setFullscreen] = useState(false);
  useEffect(() => {
    const sync = () =>
      setFullscreen(document.fullscreenElement?.id === "review-playback");
    document.addEventListener("fullscreenchange", sync);
    return () => document.removeEventListener("fullscreenchange", sync);
  }, []);

  const clip = proposal?.clip;
  const Media = clip?.motion ? "video" : "audio";
  const revision = state?.revisions[proposal?.version - 1];
  const allCandidates = revision
    ? [revision, ...(revision.directions ?? [])]
    : [];
  const canCompare = allCandidates.length > 1;

  const updating = !ready && status === "正在更新当前片段";
  const canSubmit =
    matchesCurrent(presented.current) && !busy && !state?.accepted;

  const percentOf = proposal?.percent_of ?? {};
  const sizeFields = new Set(Object.values(percentOf));

  function renderField(f) {
    const reference = percentOf[f.name];
    const live = f.name in materialDefaults;
    return (
      <Field
        key={f.name}
        field={bodySizes.includes(f.name) ? { ...f, low: 50, high: limits?.[f.name], step: 1, measured: true } : f}
        fonts={proposal.fonts?.[f.name]}
        systemFonts={systemFonts}
        sample={proposal.sample}
        value={values[f.name]}
        referenceSize={rangeDrafts[reference] ?? values[reference]}
        onDraft={
          sizeFields.has(f.name) || live
            ? (draft) => {
                if (sizeFields.has(f.name)) {
                  setRangeDrafts((cur) => ({ ...cur, [f.name]: draft }));
                }
                if (live && draft != null) changeValue(f.name, draft);
              }
            : undefined
        }
        onCommit={live ? (value) => changeValue(f.name, value) : undefined}
        change={(value) => changeValue(f.name, value)}
      />
    );
  }

  const typography = (proposal?.parameters ?? []).filter((f) =>
    /^(track\.\d+\.)?(font|ruby_font|rubyFont|size|ruby_percent)$/.test(f.name),
  );
  const focus = proposal?.focus ?? (proposal?.component_fields?.length
    ? typography.map((f) => f.name)
    : []);
  const advanced = (proposal?.parameters ?? []).filter((f) => !focus.includes(f.name));
  const groups = proposal?.groups || {};
  const grouped = new Set(Object.values(groups).flat());

  function renderFields(fields) {
    const list = fields.filter((field) =>
      Object.entries(proposal?.visible_when?.[field.name] || {}).every(
        ([key, allowed]) => allowed.includes(values[key]),
      ),
    );
    return (
      <div className="property-groups">
        {Object.entries(groups).map(([groupTitle, ids]) => {
          const members = ids.map((id) => list.find((f) => f.name === id)).filter(Boolean);
          return members.length ? (
            <section className="property-group" key={groupTitle}>
              <div className="property-heading">
                <h3>{groupTitle}</h3>
              </div>
              <div className="property-fields">{members.map(renderField)}</div>
            </section>
          ) : null;
        })}
        {list.some((f) => !grouped.has(f.name)) && (
          <div className="property-fields">
            {list.filter((f) => !grouped.has(f.name)).map(renderField)}
          </div>
        )}
      </div>
    );
  }

  const statusText = state?.accepted
    ? "已采用此版本"
    : state?.working
      ? "正在修订中…"
      : !ready
        ? status || "正在更新…"
        : (status === "实时预览" || status === "Wasm 实时预览") &&
            state?.saved?.action === "feedback"
          ? `意见已保存 · ${status}`
          : status;
  const statusState =
    updating || !ready || state?.working ? "busy" : "ready";

  return (
    <div className="studio-shell">
      <header className="topbar">
        <div className="topbar-brand">
          <span className="brand-mark">Kara</span>
          <h1 className="topbar-title" title={state?.title || "样式评审"}>
            {state?.title || "打开评审"}
          </h1>

          <div className="topbar-pickers">
            {canCompare && (
              <Select
                value={String(direction)}
                items={allCandidates.map((p, i) => ({
                  value: String(i),
                  label: p.title || p.template || `候选 ${i + 1}`,
                }))}
                onValueChange={(value) => {
                  const idx = Number(value);
                  if (!Number.isNaN(idx) && idx !== direction) {
                    choose(revision, null, idx);
                  }
                }}
              >
                <SelectTrigger size="sm" aria-label="切换候选方向">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent align="start">
                  {allCandidates.map((p, i) => (
                    <SelectItem key={i} value={String(i)}>
                      {p.title || p.template || `候选 ${i + 1}`}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}

            {state && state.revisions.length > 1 && (
              <Select
                value={String(proposal?.version ?? state.version)}
                items={state.revisions.map((p) => ({
                  value: String(p.version),
                  label: `第 ${p.version} 版`,
                }))}
                onValueChange={(value) =>
                  value && choose(state.revisions[Number(value) - 1])
                }
              >
                <SelectTrigger size="sm" aria-label="切换方案版本">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent align="start">
                  {state.revisions.map((p) => (
                    <SelectItem key={p.version} value={String(p.version)}>
                      第 {p.version} 版
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </div>
        </div>

        <div className="topbar-actions">
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            title="收藏与个人偏好"
            aria-label="收藏与个人偏好"
            onClick={() => setLibraryOpen(true)}
          >
            <Bookmark />
          </button>

          <button
            type="button"
            className="btn btn-ghost btn-icon"
            title={panelOpen ? "收起右侧面板" : "展开右侧面板"}
            aria-label={panelOpen ? "收起侧栏" : "展开侧栏"}
            aria-expanded={panelOpen}
            onClick={() => setPanelOpen((v) => !v)}
          >
            {panelOpen ? <PanelRightClose /> : <PanelRightOpen />}
          </button>

          <span className="topbar-divider" aria-hidden="true" />

          {state?.accepted ? (
            <span className="accepted-pill">
              <Check />
              已采用
            </span>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              disabled={!canSubmit}
              title="确定当前方案为最终交付版本，用于整曲导出"
              onClick={() => submit("accept")}
            >
              采用这版
            </button>
          )}
        </div>
      </header>

      <main
        ref={layout.workspace}
        className="workspace mode-edit"
        data-wide={layout.wide}
        data-shelf={false}
        data-panel-open={panelOpen}
        style={{
          "--monitor-width": layout.width + "px",
          "--frame-ratio": (clip?.width || 1280) / (clip?.height || 720),
        }}
      >
        <div className="monitor-column">
          <div id="review-playback" className="player-region">
            <div className="player-card">
              <div
                className="screen"
                onClick={toggle}
                onWheel={(e) => {
                  if (
                    !capture &&
                    !libraryOpen &&
                    audio.current?.paused &&
                    !e.ctrlKey &&
                    e.deltaY
                  ) {
                    step(Math.sign(e.deltaY));
                  }
                }}
              >
                <media-controller id="clock-controller" audio="" nohotkeys="">
                  <Media
                    playsInline
                    ref={audio}
                    slot="media"
                    loop
                    onPlay={() => {
                      pendingStep.current = null;
                    }}
                    onPause={() => {
                      fallback.current?.pause();
                      draw();
                    }}
                    onSeeking={drawPausedSeek}
                    onLoadedData={() => draw()}
                    onSeeked={drawPausedSeek}
                  />
                </media-controller>
                <canvas
                  ref={canvas}
                  width={clip?.width || 1280}
                  height={clip?.height || 720}
                />
                <video hidden muted ref={fallback} />
                {compare && (
                  <>
                    <img className="original" src={compare.annotated} />
                    <div
                      className="compare-banner"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <span>正在对照历史截帧</span>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setCompare(null)}
                      >
                        退出对照
                      </button>
                    </div>
                  </>
                )}
              </div>

              <div className="transport">
                <media-control-bar mediacontroller="clock-controller">
                  <media-play-button />
                  <button
                    type="button"
                    aria-label="上一帧"
                    title="上一帧 (←)"
                    disabled={!ready}
                    onClick={() => step(-1)}
                  >
                    <StepBack />
                  </button>
                  <button
                    type="button"
                    aria-label="下一帧"
                    title="下一帧 (→)"
                    disabled={!ready}
                    onClick={() => step(1)}
                  >
                    <StepForward />
                  </button>
                  <media-time-range
                    onKeyDown={(e) => {
                      if (
                        e.code !== "Space" ||
                        e.ctrlKey ||
                        e.altKey ||
                        e.metaKey ||
                        e.isComposing ||
                        capture
                      )
                        return;
                      e.preventDefault();
                      if (!e.repeat) toggle();
                    }}
                  />
                  <span className="playback-clock" ref={clock} />
                  <media-mute-button />
                  <media-volume-range />
                  <button
                    type="button"
                    aria-label="截帧提意见"
                    title="截帧提意见 (S)"
                    disabled={!ready}
                    onClick={grab}
                  >
                    <Camera />
                  </button>
                  {compare && (
                    <button
                      type="button"
                      aria-label="退出历史对照"
                      title="退出历史对照"
                      onClick={() => setCompare(null)}
                    >
                      <Layers />
                    </button>
                  )}
                  <button
                    type="button"
                    aria-label={fullscreen ? "退出全屏" : "全屏"}
                    title={fullscreen ? "退出全屏" : "全屏"}
                    onClick={(e) =>
                      fullscreen
                        ? document.exitFullscreen()
                        : e.currentTarget
                            .closest(".player-region")
                            .requestFullscreen()
                    }
                  >
                    {fullscreen ? <Minimize /> : <Maximize />}
                  </button>
                </media-control-bar>
              </div>

              <div className="status-strip">
                <output role="status">
                  <span className="status-dot" data-state={statusState} />
                  <span>{statusText}</span>
                </output>
                <span className="status-hints">
                  Space 播放 · ←/→ 逐帧 · S 截帧
                </span>
              </div>
            </div>
          </div>
        </div>

        {layout.wide && panelOpen && (
          <div
            className="workspace-resizer"
            role="separator"
            aria-label="调整画面与编辑区宽度"
            aria-orientation="vertical"
            aria-valuemin={layout.min}
            aria-valuemax={layout.max}
            aria-valuenow={layout.width}
            tabIndex={0}
            {...layout.separator}
          />
        )}

        <aside className="editor-panel" hidden={!panelOpen}>
          <div className="panel-header">
            <nav className="panel-tabs" aria-label="编辑分区">
              <button
                type="button"
                className="panel-tab"
                aria-pressed={editTab === "style"}
                onClick={() => setEditTab("style")}
              >
                <Type />
                样式
              </button>
              <button
                type="button"
                className="panel-tab"
                aria-pressed={editTab === "feedback"}
                onClick={() => setEditTab("feedback")}
              >
                <MessageSquare />
                意见
                {frames.length > 0 && (
                  <span className="tab-badge">{frames.length}</span>
                )}
              </button>
            </nav>
          </div>

          <div className="panel-body">
            {editTab === "style" && (
              <div className="legacy-section">
                {canCompare && (
                  <div className="review-directions">
                    <div className="direction-choices" role="group" aria-label="样式方案">
                      {allCandidates.map((p, i) => (
                        <button key={i} type="button" className="direction-choice"
                          aria-pressed={direction === i} onClick={() => choose(revision, null, i)}>
                          {p.title || p.template}
                        </button>
                      ))}
                    </div>
                    {proposal?.summary && <p>{proposal.summary}</p>}
                  </div>
                )}
                {!canCompare && proposal?.summary && (
                  <p className="legacy-summary">{proposal.summary}</p>
                )}
                {proposal?.not_inherited?.length > 0 && (
                  <p className="legacy-summary">
                    新模板未继承：{proposal.not_inherited.join("、")}
                  </p>
                )}
                {proposal?.presets?.length > 0 && (
                  <div className="legacy-presets">
                    {proposal.presets.map((p) => (
                      <button
                        key={p.title}
                        type="button"
                        className="btn btn-sm"
                        onClick={() => {
                          setRangeDrafts({});
                          setValues({ ...proposal.values, ...p.values });
                        }}
                      >
                        {p.title}
                      </button>
                    ))}
                  </div>
                )}
                {renderFields(
                  (proposal?.parameters || []).filter(
                    (f) => !focus?.length || focus.includes(f.name),
                  ),
                )}
                {focus.length > 0 && advanced.length > 0 && (
                  <details className="studio-details">
                    <summary>
                      <ChevronRight />
                      高级选项
                    </summary>
                    <div className="studio-details-body">
                      {renderFields(advanced)}
                    </div>
                  </details>
                )}
              </div>
            )}

            {editTab === "feedback" && (
              <div className="feedback-panel">
                {frames.length > 0 ? (
                  <div className="feedback-frames">
                    {frames.map((f, i) => (
                      <div className="frame-card" key={i}>
                        <img src={f.annotated} alt={`截帧 ${i + 1}`} />
                        <textarea
                          className="studio-textarea"
                          aria-label="编辑批注"
                          placeholder="补充这帧的修改意见…"
                          value={f.note}
                          onChange={(e) =>
                            setFrames(
                              frames.map((item, j) =>
                                i === j
                                  ? { ...item, note: e.target.value }
                                  : item,
                              ),
                            )
                          }
                        />
                        <button
                          type="button"
                          className="btn btn-danger-ghost btn-icon btn-sm"
                          aria-label="移除截帧"
                          title="移除截帧"
                          onClick={() =>
                            setFrames(frames.filter((_, j) => i !== j))
                          }
                        >
                          <Trash2 />
                        </button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="feedback-empty">
                    在播放器中按 <strong>S</strong> 或点击相机图标，可截帧框选具体画面问题并附到这里。
                  </div>
                )}

                <div className="feedback-compose">
                  <textarea
                    className="studio-textarea"
                    aria-label="修改意见"
                    placeholder="描述整体想调整的地方…"
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                  />
                  <div className="feedback-compose-actions">
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={!canSubmit || (!note.trim() && !frames.length)}
                      onClick={() => submit("feedback")}
                    >
                      提交修改意见
                    </button>
                  </div>
                </div>

                {history.length > 0 && (
                  <div className="history-list">
                    <h3>历史记录</h3>
                    {history.map((h) => (
                      <section className="history-entry" key={h.id}>
                        <div className="history-entry-header">
                          <strong>
                            第 {h.version} 版 ·{" "}
                            {h.action === "accept" ? "已采用" : "修改意见"}
                          </strong>
                        </div>
                        {h.note && <p>{h.note}</p>}
                        {h.frames?.map((f, i) => (
                          <button
                            key={i}
                            type="button"
                            className="history-frame-btn"
                            onClick={() => {
                              audio.current.pause();
                              audio.current.currentTime = f.time - clip.start;
                              const target = f.time - clip.start;
                              const continuous =
                                clip.continuous && !presented.current?.fallback;
                              draw(
                                continuous
                                  ? undefined
                                  : Math.round(target * clip.fps),
                                true,
                                target,
                              );
                              setCapture(null);
                              setCompare(f);
                            }}
                          >
                            <img src={f.annotated} alt="" />
                            <span>
                              {f.time.toFixed(3)}s · {f.note || "点击对照此帧"}
                            </span>
                          </button>
                        ))}
                      </section>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </aside>
      </main>

      {capture && (
        <Annotation
          key={capture.time + "-" + capture.version}
          frame={capture}
          onAdd={(f) => {
            setFrames([...frames, f]);
            setCapture(null);
            setPanelOpen(true);
            setEditTab("feedback");
          }}
          onClose={() => setCapture(null)}
        />
      )}

      {libraryOpen && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="收藏与个人偏好"
          onClick={(e) => {
            if (e.target === e.currentTarget) setLibraryOpen(false);
          }}
        >
          <div className="modal-dialog modal-dialog-sm">
            <div className="modal-header">
              <h2>收藏与个人偏好</h2>
              <button
                type="button"
                className="btn btn-ghost btn-icon btn-sm"
                aria-label="关闭"
                onClick={() => setLibraryOpen(false)}
              >
                <X />
              </button>
            </div>
            <div className="modal-body">
              <Library
                api={api}
                ready={ready}
                canSave={ready}
                accepted={!!state?.accepted}
                refresh={refresh}
                snapshot={() => ({
                  version: proposal.version,
                  base: state.version,
                  direction,
                  values,
                  hook: presented.current?.hook,
                  frame: presented.current?.frame,
                })}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

createRoot(document.querySelector("#root")).render(<App />);
