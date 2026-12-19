import React, { useEffect, useRef, useState } from "react";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "./cult/base-select";
import { FontField } from "./font-field";
import { ColorPicker } from "./cult/color-picker";

function rgb(color) {
  const ctx = document.createElement("canvas").getContext("2d");
  ctx.fillStyle = color;
  return ctx.fillStyle.slice(1).toUpperCase();
}

export function sizeSlider(field, hint, current) {
  const estimate = hint ?? (field.high > 0 ? field.high : field.default * 2);
  const low = Math.min(current, field.low > 0 ? field.low
    : Math.max(1, Math.floor(Math.min(estimate, field.default) / 2)));
  const step = field.step || (field.kind === "int" ? 1 : 0.01);
  const upper = low + Math.floor((estimate - low) / step) * step;
  const high = Math.max(current, low + step, upper);
  const suggestedMax = hint == null ? null : upper > 0 ? upper : Number(hint.toPrecision(3));
  return { ...field, low, high, sizeControl: true, suggestedMax };
}

function NumericRange({ id, field, value, change, onDraft, onCommit, referenceSize, referenceSuffix }) {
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
        title={field.suggestedMax == null ? undefined : `建议最大字号 ${field.suggestedMax}${field.suffix || ""}`}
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
      {field.sizeControl ? <label className="size-number">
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
          }} />{field.suffix}
      </label> : <output htmlFor={id}>
        {shown}
        {field.suffix}
        {referenceSize != null && ` · ${Math.round((shown * referenceSize) / 100)}${referenceSuffix}`}
      </output>}
    </>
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
  referenceSuffix,
  compact,
}) {
  const id = "field-" + f.name;
  let control;

  if (f.kind === "text" && (f.role === "font" || fonts || f.font)) {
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
        referenceSuffix={referenceSuffix}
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
