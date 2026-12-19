export function stamp(seconds) {
  const ms = Math.round(Math.max(0, seconds) * 1000);
  return (
    Math.floor(ms / 60000) +
    ":" +
    String(Math.floor(ms / 1000) % 60).padStart(2, "0") +
    "." +
    String(ms % 1000).padStart(3, "0")
  );
}

export function pitchName(n) {
  return (
    ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"][n % 12] +
    (Math.floor(n / 12) - 1)
  );
}

export function segment(start, end, left, span) {
  const x = Math.max(0, start - left);
  const stop = Math.min(span, end - left);
  if (stop <= x) return null;
  return {
    left: (100 * x) / span + "%",
    width: (100 * (stop - x)) / span + "%",
  };
}

// ASS and structured subtitles without NOTE mapping use interval packing.
export function packLines(lines) {
  const ends = [];
  const rows = lines.map((line) => {
    let lane = ends.findIndex((end) => end - line.start <= 1e-9);
    if (lane < 0) lane = ends.length;
    ends[lane] = line.end;
    return { ...line, lane };
  });
  return { rows, count: ends.length };
}

export function timeWindow(center, span, start, duration) {
  const size = Math.min(span, duration);
  const left = Math.max(
    start,
    Math.min(start + duration - size, center - size / 2),
  );
  return { left, span: size, right: left + size };
}

export function pitchRange(notes) {
  let low = 127,
    high = 0;
  for (const n of notes) {
    low = Math.min(low, n.pitch);
    high = Math.max(high, n.pitch);
  }
  if (!notes.length) low = high = 60;
  const count = Math.min(128, Math.max(9, high - low + 3));
  const base = Math.max(
    0,
    Math.min(128 - count, Math.floor((high + low - count + 1) / 2)),
  );
  return Array.from({ length: count }, (_, i) => base + count - 1 - i);
}

// Channel order belongs to the song, independent of the current viewport.
export function soundLanes(voices, untimed) {
  const extra = new Set(untimed.map((item) => item.channel));
  let height = 0;
  const tops = new Map();
  for (const channel of voices) {
    tops.set(channel, height);
    height += 30 + (extra.has(channel) ? 20 : 0);
  }
  return { tops, height };
}
