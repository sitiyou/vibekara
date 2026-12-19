import { useEffect, useRef, useState } from "react";

const desktopQuery = "(min-width: 856px) and (min-height: 500px)";

function readRatio(preferenceKey) {
  try {
    const saved = JSON.parse(localStorage.getItem(preferenceKey));
    if (Number.isFinite(saved?.ratio) && saved.ratio > 0 && saved.ratio < 1) {
      return saved.ratio;
    }
  } catch {}
  return null;
}

export function useWorkspaceLayout(code) {
  const preferenceKey = "studio:layout:" + (code ? "code" : "inspector");

  const workspace = useRef(null);
  const resize = useRef(null);
  const [ratios, setRatios] = useState(() => ({
    "studio:layout:code": readRatio("studio:layout:code") ?? 0.38,
    "studio:layout:inspector": readRatio("studio:layout:inspector"),
  }));
  const ratio = ratios[preferenceKey];
  const [wide, setWide] = useState(() => matchMedia(desktopQuery).matches);
  const [available, setAvailable] = useState(0);
  const [dragWidth, setDragWidth] = useState(null);

  const min = code ? 330 : Math.max(360, available - 530);
  const max = Math.max(min, available - (code ? 400 : 312));
  const clamp = (value) => Math.max(min, Math.min(max, value));
  const fallbackWidth =
    ratio == null
      ? available - Math.min(380, Math.max(330, Math.round(available * 0.23)))
      : Math.round(available * ratio);
  const width = clamp(dragWidth ?? fallbackWidth);

  useEffect(() => {
    const media = matchMedia(desktopQuery);
    const onChange = (event) => {
      resize.current = null;
      setDragWidth(null);
      setWide(event.matches);
    };
    const observer = new ResizeObserver(([entry]) => {
      setAvailable(Math.floor(entry.contentRect.width));
    });
    if (workspace.current) observer.observe(workspace.current);
    media.addEventListener("change", onChange);
    return () => {
      observer.disconnect();
      media.removeEventListener("change", onChange);
    };
  }, []);

  function commitWidth(nextWidth) {
    if (!available) return;
    const ratio = clamp(nextWidth) / available;
    setRatios((prev) => ({ ...prev, [preferenceKey]: ratio }));
    try {
      localStorage.setItem(preferenceKey, JSON.stringify({ ratio }));
    } catch (error) {
      console.warn("无法保存工作区布局", error);
    }
  }

  function endResize(event, save = false) {
    const drag = resize.current;
    if (!drag || drag.id !== event.pointerId) return;
    resize.current = null;
    setDragWidth(null);
    if (save) commitWidth(drag.width);
  }

  function onKeyDown(event) {
    const step = event.shiftKey ? 48 : 16;
    let next = null;
    if (event.key === "ArrowLeft") next = width - step;
    else if (event.key === "ArrowRight") next = width + step;
    else if (event.key === "Home") next = min;
    else if (event.key === "End") next = max;
    if (next === null) return;
    event.preventDefault();
    commitWidth(next);
  }

  return {
    workspace,
    wide,
    min,
    max,
    width,
    resizing: dragWidth !== null,
    separator: {
      onKeyDown,
      onPointerDown(event) {
        if (event.button !== 0 || resize.current) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        resize.current = {
          id: event.pointerId,
          x: event.clientX,
          start: width,
          width,
        };
        setDragWidth(width);
      },
      onPointerMove(event) {
        const drag = resize.current;
        if (!drag || drag.id !== event.pointerId) return;
        drag.width = clamp(drag.start + (event.clientX - drag.x));
        setDragWidth(drag.width);
      },
      onPointerUp: (event) => endResize(event, true),
      onPointerCancel: (event) => endResize(event, false),
      onLostPointerCapture: (event) => endResize(event, false),
    },
  };
}
