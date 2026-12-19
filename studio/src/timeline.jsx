import {
  useState,
  useRef,
  useLayoutEffect,
  useImperativeHandle,
  useMemo,
} from "react";
import {
  ChevronDown,
  ChevronUp,
  Minus,
  Plus,
  Repeat,
  SkipBack,
  SkipForward,
} from "lucide-react";
import {
  pitchName,
  pitchRange,
  stamp,
  segment,
  packLines,
  soundLanes,
  timeWindow,
} from "./timeline.js";

const palette = [
  "#80dac1",
  "#f9b875",
  "#95bafa",
  "#e499bb",
  "#c1a4ff",
  "#8dd6ea",
];
const empty = [];
const clamp = (t, min, max) => Math.max(min, Math.min(max, t));

export function Timeline({
  ref,
  tracks,
  start = 0,
  duration,
  seek,
  drag,
  onSelect,
  markers = empty,
  inspect,
  hidden = false,
}) {
  const notes = tracks?.notes ?? empty;
  const lines = tracks?.lines ?? empty;
  const end = start + duration;
  const [zoom, setZoom] = useState(12);
  const [center, setCenter] = useState(start);
  const [collapsed, setCollapsed] = useState(false);
  const [selected, select] = useState(null);
  const [loop, setLoop] = useState(false);
  const head = useRef();
  const laneBox = useRef();
  const words = useRef([]);
  const current = useRef(start);
  const dragging = useRef(null);
  const { left, right, span } = timeWindow(center, zoom, start, duration || 1);
  const visible = (item) => item.start < right && item.end > left;
  const slice = useMemo(() => notes.filter(visible), [notes, left, right]);
  const pitches = useMemo(() => pitchRange(slice), [slice]);
  const lanes = useMemo(
    () => (tracks?.voices ? soundLanes(tracks.voices, tracks.untimed) : null),
    [tracks],
  );
  const { rows, count } = useMemo(
    () =>
      lanes
        ? { rows: lines.filter(visible) }
        : packLines(lines.filter(visible)),
    [lines, left, right, lanes],
  );
  const candidates = useMemo(
    () => lines.filter((l) => l.start < end && l.end > start),
    [lines, start, end],
  );
  const chosen = candidates.includes(selected) ? selected : null;
  const from = chosen && Math.max(start, chosen.start);
  const to = chosen && Math.min(end, chosen.end);
  const color = (channel) =>
    tracks?.channels?.[channel]?.color ||
    palette[(channel ?? 0) % palette.length];

  function sync(time) {
    current.current = time;
    if (head.current)
      head.current.style.left = clamp((time - left) / span, 0, 1) * 100 + "%";
    for (const word of words.current) {
      const active = word.start <= time && time < word.end;
      if (active !== word.active) {
        word.node.toggleAttribute("data-current", active);
        word.active = active;
      }
    }
    if (
      !dragging.current &&
      (time < left - 0.000001 || time > right + 0.000001)
    )
      setCenter(time);
  }
  useImperativeHandle(ref, () => ({
    sync,
    playback(time) {
      if (chosen && loop && (time >= to || time < from - 0.001)) return from;
      return time;
    },
  }));
  useLayoutEffect(() => {
    words.current = Array.from(
      laneBox.current?.querySelectorAll("[data-time]") ?? [],
      (node) => ({
        node,
        start: Number(node.dataset.time),
        end: Number(node.dataset.end),
      }),
    );
    // Prefer the full ruby label, then its reading, then elide in the original slot.
    const box = laneBox.current;
    const fit = () => {
      const labels = words.current
        .map((w) => w.node)
        .filter(
          (node) =>
            node.dataset.label && node.dataset.reading !== node.dataset.label,
        );
      for (const node of labels) node.textContent = node.dataset.label;
      const clipped = labels.filter(
        (node) => node.scrollWidth > node.clientWidth && node.dataset.reading,
      );
      for (const node of clipped) node.textContent = node.dataset.reading;
    };
    const observer = new ResizeObserver(fit);
    if (box && lanes) observer.observe(box);
    sync(current.current);
    return () => observer.disconnect();
  }, [left, right, hidden, collapsed, tracks]);
  useLayoutEffect(() => {
    select(null);
    setLoop(false);
  }, [tracks, start]);
  function pick(line, time = line.start) {
    onSelect?.(line);
    select(line);
    seek(Math.max(start, time));
  }
  function near(step) {
    const now = current.current;
    const line =
      step > 0
        ? candidates.find((l) => l.start > now + 0.005)
        : candidates.findLast((l) => l.start < now - 0.005);
    if (line) pick(line);
  }
  function toggleLoop() {
    if (loop) {
      setLoop(false);
      return;
    }
    const now = current.current;
    const line =
      chosen ??
      candidates.find((l) => l.start <= now && now < l.end) ??
      candidates.find((l) => l.start > now) ??
      candidates[0];
    if (!line) return;
    pick(line);
    setLoop(true);
  }
  function scrub(e) {
    const box = dragging.current.box;
    const time = left + clamp((e.clientX - box.left) / box.width, 0, 1) * span;
    dragging.current.time = time;
    drag.move(time - start);
  }
  function endScrub(e) {
    if (!dragging.current) return;
    const { time } = dragging.current;
    dragging.current = null;
    drag.finish(e);
    if (loop && (time < from || time >= to)) setLoop(false);
    if (!loop || time < from || time >= to)
      select(candidates.find((l) => l.start <= time && time < l.end) ?? null);
  }
  const ticks = [];
  const step = span <= 4 ? 0.5 : span <= 14 ? 1 : span <= 30 ? 2 : 5;
  for (let i = Math.ceil(left / step) * step; i < right; i += step)
    ticks.push(
      <span key={i} style={{ left: (100 * (i - left)) / span + "%" }}>
        {stamp(i).slice(0, step < 1 ? -2 : -4)}
      </span>,
    );
  const beat = tracks?.bpm > 0 ? 60 / tracks.bpm : 0;
  const grid = beat
    ? {
        backgroundSize: (100 * beat) / span + "% 100%",
        backgroundPositionX:
          (((tracks.grid - left) % beat) / span) * 100 + "cqw",
      }
    : {};
  function tool(label, Icon, action, disabled, pressed) {
    return (
      <button
        className="btn btn-ghost btn-icon btn-sm"
        aria-label={label}
        title={label}
        onClick={action}
        disabled={disabled}
        aria-pressed={pressed}
      >
        <Icon />
      </button>
    );
  }
  return (
    <section
      className="timeline"
      hidden={hidden}
      data-collapsed={collapsed}
      aria-label="只读时间轴"
    >
      <div className="roll-tools">
        {tool(
          collapsed ? "展开时间轴" : "收起时间轴",
          collapsed ? ChevronUp : ChevronDown,
          () => setCollapsed(!collapsed),
        )}
        <b>时间轴</b>
        {tracks?.bpm && <span className="tempo">{tracks.bpm} BPM</span>}
        {tracks?.offset != null && (
          <span className="tempo">
            字幕 {tracks.offset > 0 ? "+" : ""}
            {tracks.offset} ms
          </span>
        )}
        <span
          className={tracks?.warning ? "roll-warning" : "roll-info"}
          title={tracks?.warning || chosen?.text}
        >
          {tracks?.warning ||
            chosen?.text ||
            (lines.length ? "点击歌词定位" : "")}
        </span>
        {tool("上一句", SkipBack, () => near(-1), !candidates.length)}
        {tool(
          "循环这句",
          Repeat,
          toggleLoop,
          !candidates.length,
          !!chosen && loop,
        )}
        {tool("下一句", SkipForward, () => near(1), !candidates.length)}
        <i />
        {tool(
          "缩小时间轴",
          Minus,
          () => {
            setZoom(Math.min(48, zoom * 2));
            setCenter(current.current);
          },
          span >= duration || zoom >= 48,
        )}
        {tool(
          "放大时间轴",
          Plus,
          () => {
            setZoom(Math.max(1, span / 2));
            setCenter(current.current);
          },
          span <= 1,
        )}
      </div>
      {!collapsed && (
        <div
          className="roll-body"
          data-notes={!!notes.length}
          data-lyrics={!!lines.length}
          style={{
            "--lyrics-height":
              Math.min(100, lanes ? lanes.height : 30 * count) + "px",
          }}
        >
          <div className="roll-labels">
            <span>时间</span>
            {notes.length > 0 && (
              <div className="keys">
                {pitches.map((p) => (
                  <div key={p} data-black={pitchName(p).includes("♯")}>
                    {p % 12 === 0 ||
                    (p === pitches[0] && !pitches.some((q) => q % 12 === 0))
                      ? pitchName(p)
                      : ""}
                  </div>
                ))}
              </div>
            )}
            {lines.length > 0 && <span>歌词</span>}
          </div>
          <div
            className="roll-track"
            onPointerDown={(e) => {
              if (e.button !== 0 || e.target.closest("button")) return;
              if (!drag.begin(e)) return;
              dragging.current = {
                box: e.currentTarget.getBoundingClientRect(),
              };
              e.currentTarget.setPointerCapture(e.pointerId);
              scrub(e);
            }}
            onPointerMove={(e) => {
              if (
                dragging.current &&
                e.currentTarget.hasPointerCapture(e.pointerId)
              )
                scrub(e);
            }}
            onLostPointerCapture={endScrub}
          >
            <div className="roll-ruler">{ticks}</div>
            {notes.length > 0 && (
              <div className="pitches" style={grid}>
                {pitches.map((p) => (
                  <div
                    className="pitch-row"
                    data-black={pitchName(p).includes("♯")}
                    key={p}
                  />
                ))}
                {slice.map((n, i) => (
                  <span
                    className="pitch-note"
                    onPointerDown={() => onSelect?.(n)}
                    key={i}
                    title={`${n.reading ? n.reading + " · " : ""}${pitchName(n.pitch)} · ${tracks.channels?.[n.channel]?.name || "CH " + n.channel} · ${stamp(n.start)} – ${stamp(n.end)}`}
                    style={{
                      ...segment(n.start, n.end, left, span),
                      backgroundColor: color(n.channel),
                      top:
                        (100 * (pitches[0] - n.pitch)) / pitches.length + "%",
                      height: 100 / pitches.length + "%",
                    }}
                  />
                ))}
              </div>
            )}
            {lines.length > 0 && (
              <div ref={laneBox} className="lyric-lanes">
                {lanes && (
                  <Untimed
                    items={tracks.untimed}
                    {...{ lanes, left, right, span, seek }}
                  />
                )}
                {lanes
                  ? rows.flatMap((line) =>
                      line.units.filter(visible).map((unit, i) => {
                        const label = unit.text;
                        const title = [
                          label,
                          tracks.channels[unit.channel]?.name ||
                            "CH " + unit.channel,
                          stamp(unit.start) + " – " + stamp(unit.end),
                          Math.round((unit.end - unit.start) * 1000) + " ms",
                        ].join(" · ");
                        return (
                          <button
                            key={line.id + "-" + i}
                            className="lyric-line sound-slot"
                            aria-pressed={chosen === line}
                            title={title}
                            aria-label={"定位 " + title}
                            onClick={() => pick(line, unit.start)}
                            style={{
                              ...segment(unit.start, unit.end, left, span),
                              top: lanes.tops.get(unit.channel) + "px",
                              "--tint": color(unit.channel),
                            }}
                          >
                            <span
                              data-time={unit.start}
                              data-end={unit.end}
                              data-label={label}
                              data-reading={unit.reading}
                            >
                              {label}
                            </span>
                          </button>
                        );
                      }),
                    )
                  : rows.map((line) => {
                      const a = Math.max(left, line.start),
                        b = Math.min(right, line.end);
                      const units = line.units.filter(visible);
                      return (
                        <button
                          key={line.id}
                          className="lyric-line"
                          aria-pressed={chosen?.id === line.id}
                          title={
                            line.id +
                            " · " +
                            (tracks.channels?.[line.channel]?.name ||
                              (line.channel != null
                                ? "CH " + line.channel
                                : "")) +
                            " · " +
                            line.text +
                            " · " +
                            stamp(line.start) +
                            " – " +
                            stamp(line.end)
                          }
                          aria-label={"定位歌词 " + line.text}
                          onClick={(e) =>
                            pick(
                              lines.find((l) => l.id === line.id),
                              Number(e.target.dataset.time ?? line.start),
                            )
                          }
                          style={{
                            ...segment(a, b, left, span),
                            top: line.lane * 30 + "px",
                            "--tint": color(line.channel),
                          }}
                        >
                          {units.length
                            ? units.map((unit, i) => (
                                <span
                                  key={i}
                                  data-time={unit.start}
                                  data-end={unit.end}
                                  style={segment(
                                    unit.start,
                                    unit.end,
                                    a,
                                    b - a,
                                  )}
                                  title={[
                                    unit.text,
                                    unit.reading,
                                    stamp(unit.start),
                                  ]
                                    .filter(Boolean)
                                    .join(" · ")}
                                >
                                  {unit.text}
                                </span>
                              ))
                            : line.text}
                        </button>
                      );
                    })}
              </div>
            )}
            {markers
              .filter((m) => m.time >= left && m.time <= right)
              .map((m, i) => (
                <button
                  key={i}
                  className="roll-marker"
                  title={m.note || "历史截帧"}
                  aria-label={"对照截帧 " + stamp(m.time)}
                  style={{ left: (100 * (m.time - left)) / span + "%" }}
                  onClick={() => inspect(m)}
                >
                  ◆
                </button>
              ))}
            <div ref={head} className="roll-head" />
          </div>
        </div>
      )}
    </section>
  );
}

function Untimed({ items, lanes, left, right, span, seek }) {
  const labels = useRef();
  useLayoutEffect(() => {
    const box = labels.current;
    const place = () => {
      const ends = new Map();
      for (const item of box.children) {
        const row = item.style.top;
        const x = Math.max(
          ((Number(item.dataset.anchor) - left) * box.clientWidth) / span,
          ends.get(row) ?? 0,
        );
        item.style.left = x + "px";
        ends.set(row, x + item.offsetWidth + 3);
      }
    };
    const observer = new ResizeObserver(place);
    observer.observe(box);
    return () => observer.disconnect();
  }, [items, left, span]);
  return (
    <div ref={labels} className="untimed-sounds">
      {items
        .filter((item) => item.time >= left && item.time < right)
        .map((item, i) => (
          <button
            key={i}
            data-anchor={item.time}
            title={item.text + " · 不占音符 · " + stamp(item.time)}
            onClick={() => seek(item.time)}
            style={{ top: lanes.tops.get(item.channel) + 29 + "px" }}
          >
            {item.text}
          </button>
        ))}
    </div>
  );
}
