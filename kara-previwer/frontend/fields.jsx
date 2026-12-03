import React, { useEffect, useRef, useState } from "react";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "./cult/base-select";
import { Check, ChevronDown, Search } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "./components/ui/popover";
import { ColorPicker } from "./cult/color-picker";

function rgb(color) {
  const ctx = document.createElement("canvas").getContext("2d");
  ctx.fillStyle = color;
  return ctx.fillStyle.slice(1).toUpperCase();
}

export function sizeSlider(field, tracks, values) {
  const current = values[field.name];
  const upper = [];
  for (const [i, track] of (tracks ?? []).entries()) {
    const prefix = `track.${i + 1}.`;
    if (field.name !== "size" && field.name !== prefix + "size") continue;
    const ratio = (values[prefix + "ruby_percent"] ?? values.ruby_percent ?? track.rubyPercent) / 100;
    const spacing = values[prefix + "spacing"] ?? values.spacing ?? track.spacing;
    const [along, across] = track.extent;
    const available = along - spacing * Math.max(0, track.count - 1);
    const alongLimit = available / Math.max(1, track.body, track.ruby * ratio);
    const acrossLimit = across / (track.rows * (track.ruby ? 1 + ratio : 1));
    upper.push(Math.floor(Math.min(alongLimit, acrossLimit)));
  }
  const estimate = Math.max(1, upper.length ? Math.min(...upper) : field.high ?? field.default);
  const low = Math.min(current, Math.max(1, Math.floor(Math.min(estimate, field.default) / 2)));
  const high = Math.max(current, low + 1, estimate);
  return { ...field, low, high, suggested: true };
}

function NumericRange({ id, field, value, change, onDraft, onCommit, referenceSize }) {
  const input = useRef(null);
  const [draft, setDraft] = useState(null);

  useEffect(() => {
    const slider = input.current;
    if (!slider) return;
    function commit() {
      const next = slider.valueAsNumber;
      setDraft(null);
      onDraft?.(null);
      if (onCommit) onCommit(next);
      else if (next !== value) change(next);
    }
    slider.addEventListener("change", commit);
    return () => slider.removeEventListener("change", commit);
  }, [change, onDraft, onCommit, value, field.high]);

  const shown = draft ?? value;
  const pct =
    100 * Math.min(1, Math.max(0, (shown - field.low) / (field.high - field.low || 1)));

  return (
    <>
      <input
        ref={input}
        id={id}
        className="studio-range"
        type="range"
        title={field.suggested ? `建议字号 ${field.low}–${field.high} px` : undefined}
        min={field.low}
        max={field.high}
        step={field.step || (field.kind === "int" ? 1 : 0.01)}
        value={shown}
        style={{ "--range-progress": pct + "%" }}
        onChange={(event) => {
          if (event.nativeEvent.type === "input") {
            const next = event.currentTarget.valueAsNumber;
            setDraft(next);
            onDraft?.(next);
          }
        }}
      />
      {field.suggested ? <label className="size-number">
        <input type="number" aria-label={field.caption + "数值"} key={shown} defaultValue={shown}
          step={field.kind === "int" ? 1 : "any"} min={field.kind === "int" ? 1 : 0}
          onInput={(e) => e.currentTarget.setCustomValidity("")}
          onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
          onBlur={(e) => {
            const el = e.currentTarget;
            if (el.valueAsNumber > 0 && el.validity.valid) {
              if (el.valueAsNumber !== value) change(el.valueAsNumber);
            } else {
              el.setCustomValidity(field.kind === "int" ? "请输入正整数" : "请输入大于零的字号");
              el.reportValidity();
              el.value = value;
            }
          }} /> px
      </label> : <output htmlFor={id}>
        {shown}
        {field.suffix || (/^(track\.\d+\.)?size$/.test(field.name) ? " px" : "")}
        {referenceSize != null && ` · ${Math.round((shown * referenceSize) / 100)} px`}
      </output>}
    </>
  );
}

function FontField({ id, field, value, change, suggestions, systemFonts, sample }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const list = useRef(null);
  const inherited = field.tooltip || "沿用模板字体";
  function choose(name) {
    change(name);
    setOpen(false);
  }
  function specimen(name) {
    return sample && <span className="font-specimen" style={{ fontFamily: JSON.stringify(name) }}>{sample}</span>;
  }
  const requested = query.trim();
  const matches = (name) => name.toLowerCase().includes(requested.toLowerCase());
  const preferred = new Set([value, field.default, ...suggestions].filter(Boolean));
  const groups = open ? [
    ["方案字体", [...preferred].filter(matches)],
    ["本机字体", systemFonts.filter((name) => !preferred.has(name) && matches(name))],
  ] : [];
  const custom = requested && !groups.some(([, names]) => names.includes(requested));
  return (
    <Popover open={open} onOpenChange={(next) => { setOpen(next); setQuery(""); }}>
      <PopoverTrigger asChild>
        <button id={id} type="button" className="studio-select-trigger font-trigger" aria-label={field.caption}>
          <span className="font-name">{value || inherited}</span>
          {specimen(value)}
          <ChevronDown size={14} aria-hidden="true" />
        </button>
      </PopoverTrigger>
      <PopoverContent className="font-menu" align="end" collisionPadding={10} aria-label={field.caption}>
        <div className="font-search">
          <Search size={15} aria-hidden="true" />
          <input type="search" value={query} aria-label={field.caption + "名称"} placeholder="搜索或输入字体名"
            onChange={(event) => { setQuery(event.target.value); list.current.scrollTop = 0; }}
            onKeyDown={(event) => {
              if (event.nativeEvent.isComposing) return;
              if (event.key === "Enter" && requested) {
                event.preventDefault();
                choose(requested);
              } else if (event.key === "ArrowDown") {
                event.preventDefault();
                list.current.querySelector("button")?.focus();
              }
            }} />
        </div>
        <div className="font-results" ref={list} onKeyDown={(event) => {
          if (!["ArrowUp", "ArrowDown"].includes(event.key)) return;
          event.preventDefault();
          const rows = Array.from(list.current.querySelectorAll("button"));
          const next = rows.indexOf(event.target) + (event.key === "ArrowDown" ? 1 : -1);
          if (next < 0) list.current.previousElementSibling.querySelector("input").focus();
          else rows[next]?.focus();
        }}>
          {custom && <button className="font-custom" onClick={() => choose(requested)}>使用「{requested}」</button>}
          {!field.default && !requested &&
            <button className="font-custom" onClick={() => choose("")}>{inherited}</button>}
          {groups.map(([title, names]) => names.length > 0 && <section key={title}>
            <h4>{title}</h4>
            {names.map((name) => (
              <button type="button" className="font-option" key={name} aria-label={name}
                aria-pressed={name === value} onClick={() => choose(name)}>
                <span className="font-name">{name}</span>
                {specimen(name)}
                {name === value && <Check size={14} aria-hidden="true" />}
              </button>
            ))}
          </section>)}
        </div>
      </PopoverContent>
    </Popover>
  );
}

export function Field({
  field: f,
  value,
  change,
  fonts,
  systemFonts,
  sample,
  onDraft,
  onCommit,
  referenceSize,
  compact,
}) {
  const id = "field-" + f.name;
  let control;

  if (f.kind === "text" && (fonts || f.font)) {
    control = <FontField id={id} field={f} value={value} change={change}
      suggestions={fonts ?? []} systemFonts={systemFonts} sample={sample} />;
  } else if (f.kind === "choice") {
    const items = f.choices.map((val, i) => ({
      value: val,
      label: f.labels?.[i] ?? val,
    }));
    control =
      !compact && items.length <= 3 ? (
        <div className="segmented segmented-sm">
          {items.map((item) => (
            <button
              key={item.value}
              type="button"
              aria-pressed={value === item.value}
              onClick={() => change(item.value)}
            >
              {item.label}
            </button>
          ))}
        </div>
      ) : (
        <Select items={items} value={value} onValueChange={change}>
          <SelectTrigger id={id}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent align="start" alignItemWithTrigger={false}>
            {items.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      );
  } else if (f.kind === "color") {
    const components = value.match(/../g).map((v) => parseInt(v, 16));
    const peak = Math.max(...components);
    const base = peak
      ? components
      : f.default.match(/../g).map((v) => parseInt(v, 16));
    const brightness = (
      <div className="color-lightness">
        <label htmlFor={id}>亮度</label>
        <input
          id={id}
          className="studio-range"
          aria-label={f.caption + "亮度"}
          type="range"
          min="0"
          max="255"
          value={peak}
          style={{ "--range-progress": (100 * peak) / 255 + "%" }}
          onChange={(e) =>
            change(
              base
                .map((c) =>
                  Math.round(
                    (Math.max(...base) ? c / Math.max(...base) : 1) *
                      Number(e.target.value),
                  )
                    .toString(16)
                    .padStart(2, "0"),
                )
                .join("")
                .toUpperCase(),
            )
          }
        />
      </div>
    );
    control = (
      <ColorPicker
        id={id + "-color"}
        color={"#" + value}
        extra={brightness}
        onChange={(c) => {
          const next = rgb(c);
          if (next !== value) change(next);
        }}
      />
    );
  } else if (f.kind === "bool") {
    control = (
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={!!value}
        className="studio-switch"
        onClick={() => change(!value)}
      >
        <span className="studio-switch-thumb" />
      </button>
    );
  } else if (["float", "int"].includes(f.kind)) {
    control = (
      <NumericRange
        id={id}
        field={f}
        value={value}
        change={change}
        onDraft={onDraft}
        onCommit={onCommit}
        referenceSize={referenceSize}
      />
    );
  } else {
    control = (
      <input
        id={id}
        className="studio-input"
        value={value}
        onChange={(e) => change(e.target.value)}
      />
    );
  }

  return (
    <div className="field" data-kind={f.kind}>
      <label htmlFor={f.kind === "color" ? id + "-color" : id}>{f.caption}</label>
      <div className="field-control">{control}</div>
    </div>
  );
}
