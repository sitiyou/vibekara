import { useEffect, useRef } from "react";

// The pointer owns the clock until release. Skip intermediate positions when input
// arrives faster than paint, and keep at most one decoder seek in flight.
export function useScrub(media, source, preview, commit, onError) {
  const callbacks = useRef();
  callbacks.current = { preview, commit, onError };
  const state = useRef(null);

  function cancel() {
    const drag = state.current;
    if (!drag) return;
    state.current = null;
    drag.events.abort();
    cancelAnimationFrame(drag.raf);
    return drag;
  }

  function finish(e) {
    if (e?.pointerId != null && state.current?.id !== e.pointerId) return;
    const drag = cancel();
    if (!drag || drag.time == null) return;
    callbacks.current.commit(drag.time);
    if (drag.resume) media.current.play().catch(callbacks.current.onError);
  }

  function begin(e) {
    if (e.button !== 0 || state.current) return false;
    const events = new AbortController();
    state.current = { id: e.pointerId, events, lastSeek: -Infinity };
    for (const event of ["pointerup", "pointercancel", "blur"])
      window.addEventListener(event, finish, {
        capture: event !== "blur",
        signal: events.signal,
      });
    return true;
  }

  function move(time) {
    const drag = state.current;
    if (!drag) return callbacks.current.commit(time);
    if (drag.time == null) {
      drag.resume = !media.current.paused;
      if (drag.resume) media.current.pause();
    }
    drag.time = time;
    if (drag.raf != null) return;
    drag.raf = requestAnimationFrame((now) => {
      drag.raf = null;
      const el = media.current;
      if (el.videoWidth && !el.seeking && now - drag.lastSeek >= 80) {
        el.currentTime = drag.time;
        drag.lastSeek = now;
      }
      callbacks.current.preview(drag.time);
    });
  }

  useEffect(
    () => () => {
      cancel();
    },
    [source],
  );
  return { begin, move, finish, state };
}
