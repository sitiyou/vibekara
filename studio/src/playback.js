// Video presentation callbacks can repeat or skip a PTS even with no decoder
// drops. Sample the media clock at paint time, independently of video cadence.
export function playFrames(media, clip, draw) {
  const interval = clip.continuous ? 1000 / Math.max(60, clip.fps) : 0;
  let raf;
  let previous = 0;
  let lastDraw;

  function tick(now) {
    raf = undefined;
    if (media.paused) return;
    // Skip a refresh only if the next one would still meet the target.
    // This spaces draws evenly on fast displays (e.g. every third refresh
    // at 200 Hz). Allow 0.5 ms for rounding of animation timestamps.
    const refresh = now - previous;
    previous = now;
    if (lastDraw === undefined || now - lastDraw + refresh > interval + 0.5) {
      draw(media.currentTime);
      lastDraw = now;
    }
    if (!media.paused) raf = requestAnimationFrame(tick);
  }

  function start() {
    if (raf === undefined && !media.paused) raf = requestAnimationFrame(tick);
  }

  function stop() {
    if (raf !== undefined) cancelAnimationFrame(raf);
    raf = undefined;
    lastDraw = undefined;
  }

  media.addEventListener("play", start);
  media.addEventListener("pause", stop);
  start();
  return () => {
    stop();
    media.removeEventListener("play", start);
    media.removeEventListener("pause", stop);
  };
}

// The screen uses object-fit: contain. Paused review and captures need every
// source pixel, even when the editing panel leaves little room for playback.
export function sizePreview(canvas, clip, box, pixelRatio, scrubbing = false) {
  const scale = scrubbing
    ? Math.min(1, 640 / clip.width, 360 / clip.height)
    : box?.width && box.height
      ? Math.min(
          1,
          (pixelRatio * box.width) / clip.width,
          (pixelRatio * box.height) / clip.height,
        )
      : 1;
  const width = Math.max(1, Math.round(clip.width * scale));
  const height = Math.max(1, Math.round(clip.height * scale));
  if (canvas.width === width && canvas.height === height) return false;
  if (canvas.width !== width) canvas.width = width;
  if (canvas.height !== height) canvas.height = height;
  return true;
}
