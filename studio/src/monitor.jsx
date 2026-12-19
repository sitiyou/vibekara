import { useEffect, useRef, useState } from "react";
import {
  Camera,
  Pause,
  Play,
  StepBack,
  StepForward,
  AudioLines,
} from "lucide-react";
import { useScrub } from "./scrub";
import { Timeline } from "./timeline.jsx";
import { playFrames, sizePreview } from "./playback";

export function Monitor({
  preview,
  media,
  canvas,
  fps,
  status,
  onError,
  tracks,
  stale,
  compare,
  showA,
  onSelect,
  cover,
  onCapture,
  markers,
  inspect,
}) {
  const video = useRef();
  const poster = useRef();
  const roll = useRef();
  const box = useRef();
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      box.current = entry.contentRect;
    });
    observer.observe(canvas.current);
    return () => observer.disconnect();
  }, [canvas]);
  const seek = useRef();
  const time = useRef();
  const clock = useRef(null);
  const [playing, setPlaying] = useState(false);
  const [duration, setDuration] = useState(null);

  const drag = useScrub(video, media, draw, jump, (error) => {
    stop();
    onError(error);
  });
  function draw(seconds) {
    const slider = seek.current;
    slider.value = seconds;
    roll.current?.sync(+slider.value);
    time.current.value = Number(slider.value).toFixed(2) + " s";
    if (preview) {
      const element = canvas.current;
      sizePreview(
        element,
        preview,
        clock.current === null ? null : box.current,
        devicePixelRatio,
        !!drag.state.current,
      );
      preview.renderer.draw(Number(slider.value));
    }
  }
  function stop() {
    clock.current = null;
    video.current.pause();
    setPlaying(false);
    draw(seek.current.value);
  }
  function jump(seconds) {
    draw(seconds);
    const position = Number(seek.current.value);
    if (media && duration) video.current.currentTime = position;
    if (clock.current !== null)
      clock.current = performance.now() - position * 1000;
  }
  function capture() {
    const movie = video.current;
    if (!preview || movie.seeking || drag.state.current) return;
    stop();
    const shot = document.createElement("canvas");
    shot.width = preview.width;
    shot.height = preview.height;
    const ctx = shot.getContext("2d");
    ctx.fillStyle = "#080a0c";
    ctx.fillRect(0, 0, shot.width, shot.height);
    const bg = movie.videoWidth ? movie : poster.current;
    if (bg) {
      const w = bg.videoWidth || bg.naturalWidth,
        h = bg.videoHeight || bg.naturalHeight;
      if (!w) return onError(Error("背景尚未载入"));
      const scale = Math.min(shot.width / w, shot.height / h);
      ctx.drawImage(
        bg,
        (shot.width - w * scale) / 2,
        (shot.height - h * scale) / 2,
        w * scale,
        h * scale,
      );
    }
    ctx.drawImage(canvas.current, 0, 0);
    onCapture({
      width: shot.width,
      height: shot.height,
      time: +seek.current.value,
      image: shot.toDataURL(),
    });
  }
  async function toggle() {
    if (playing) return stop();
    if (seek.current.value === seek.current.max) jump(0);
    if (media) {
      try {
        await video.current.play();
      } catch (error) {
        return onError(error);
      }
    }
    clock.current = performance.now() - Number(seek.current.value) * 1000;
    setPlaying(true);
  }
  useEffect(() => {
    if (!media) {
      if (video.current.hasAttribute("src")) {
        stop();
        video.current.removeAttribute("src");
        video.current.load();
        setDuration(null);
      }
      return;
    }
    stop();
    setDuration(null);
    const url = media.url || URL.createObjectURL(media);
    video.current.src = url;
    if (!media.url) return () => URL.revokeObjectURL(url);
  }, [media]);
  useEffect(() => {
    if (!drag.state.current) draw(seek.current.value);
    function play(seconds) {
      if (drag.state.current) return;
      const target = roll.current?.playback(seconds) ?? seconds;
      if (target !== seconds) jump(target);
      else draw(seconds);
    }
    if (!playing) return;
    if (media)
      return playFrames(video.current, { continuous: true, fps }, play);
    let raf;
    function tick(now) {
      if (clock.current === null) return;
      play((now - clock.current) / 1000);
      if (!drag.state.current && seek.current.value === seek.current.max)
        stop();
      else raf = requestAnimationFrame(tick);
    }
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, preview, media, duration, fps, tracks]);

  useEffect(() => {
    function key(e) {
      if (
        e.defaultPrevented ||
        e.isComposing ||
        e.ctrlKey ||
        e.metaKey ||
        e.altKey ||
        e.target.closest(
          "input, textarea, select, button, summary, [contenteditable], [role=separator]",
        )
      )
        return;
      if (e.code === "Space") {
        if (!e.repeat) toggle();
      } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        if (e.shiftKey) stop();
        jump(
          +seek.current.value +
            (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 / fps : 5),
        );
      } else return;
      e.preventDefault();
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  const trackEnd = Math.max(
    ...[tracks?.notes, tracks?.lines].map(
      (items) =>
        items?.reduce((last, item) => Math.max(last, item.end), 0) ?? 0,
    ),
  );
  const limit =
    duration ||
    Math.max(preview?.duration || 0, trackEnd ? trackEnd + 3 : 0) ||
    60;
  return (
    <>
      <div className="player-region">
        <div className="player-card">
          <div className="screen" onClick={toggle}>
            {cover && (
              <img className="stage-cover" src={cover} alt="" ref={poster} />
            )}
            <video
              ref={video}
              playsInline
              onEnded={(e) => {
                const end = e.currentTarget.duration;
                const from = roll.current?.playback(end) ?? end;
                if (from === end) return stop();
                jump(from);
                video.current.play().catch((error) => {
                  stop();
                  onError(error);
                });
              }}
              onLoadedMetadata={(e) => {
                setDuration(e.target.duration);
                jump(Math.min(+seek.current.value, e.target.duration));
              }}
              onError={() => onError(Error("无法解码媒体文件"))}
            />
            <canvas ref={canvas} hidden={!preview} />
            {!media && !preview && (
              <div className="empty-stage">
                <AudioLines size={42} strokeWidth={1.3} />
                <strong>在这里预览字幕</strong>
                <span>载入歌词和字体，检查模板后点击「编译预览」</span>
              </div>
            )}
          </div>
          <div className="web-transport">
            <button
              className="btn btn-icon btn-ghost"
              aria-label="上一帧"
              onClick={() => {
                stop();
                jump(+seek.current.value - 1 / fps);
              }}
            >
              <StepBack />
            </button>
            <button
              className="btn btn-icon"
              id="play"
              aria-label={playing ? "暂停" : "播放"}
              onClick={toggle}
            >
              {playing ? <Pause /> : <Play />}
            </button>
            <button
              className="btn btn-icon btn-ghost"
              aria-label="下一帧"
              onClick={() => {
                stop();
                jump(+seek.current.value + 1 / fps);
              }}
            >
              <StepForward />
            </button>
            <input
              ref={seek}
              id="seek"
              type="range"
              min="0"
              max={limit}
              step="any"
              defaultValue="1"
              aria-label="时间轴"
              onPointerDown={drag.begin}
              onInput={(e) => drag.move(Number(e.target.value))}
            />
            <output ref={time} />
            <button
              className="btn btn-icon btn-ghost"
              aria-label="截帧批注"
              title="截帧批注"
              disabled={!preview || stale || showA}
              onClick={capture}
            >
              <Camera />
            </button>
            {stale && preview && (
              <span className="roll-warning">上次成功预览</span>
            )}
            {compare && (
              <button
                type="button"
                className="btn btn-sm btn-ghost ab-switch"
                aria-label="切换 A/B 对照"
                aria-pressed={showA}
                title="A 上次预览 · B 当前预览"
                onClick={compare}
              >
                {showA ? "A · 上次" : "B · 当前"}
              </button>
            )}
          </div>
          <div className="status-strip">
            <pre
              id="status"
              role="status"
              className={status.error ? "error" : ""}
            >
              {status.text}
            </pre>
          </div>
        </div>
      </div>
      <Timeline
        onSelect={onSelect}
        markers={markers}
        inspect={(m) => {
          stop();
          jump(m.time);
          inspect(m);
        }}
        ref={roll}
        tracks={tracks}
        duration={limit}
        drag={drag}
        seek={jump}
      />
    </>
  );
}
