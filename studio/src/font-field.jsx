import { useLayoutEffect, useMemo, useState } from "react";
import { Check, ChevronDown, Search } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "./components/ui/popover";

const overscan = 3;
const languageGroups = [
  ["ja", "日文"],
  ["zh", "中文"],
  ["shared", "中日通用"],
  ["other", "其他"],
];
const languageFilters = [["", "全部"], ...languageGroups];
const simplifiedSample = "学而时习之，不亦说乎";
const traditionalSample = "學而時習之，不亦說乎";
const specimens = {
  ja: "吾輩は猫である。",
  "zh-CN": simplifiedSample,
  "zh-SG": simplifiedSample,
  "zh-Hans": simplifiedSample,
  "zh-TW": traditionalSample,
  "zh-HK": traditionalSample,
  "zh-MO": traditionalSample,
  "zh-Hant": traditionalSample,
  zh: "山高月小，水落石出",
  ko: "다람쥐 헌 쳇바퀴에 타고파.",
  en: "The quick brown fox",
};

export function FontField({ id, field, value, change, suggestions, systemFonts, sample }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [language, setLanguage] = useState("");
  const [activeKey, setActiveKey] = useState(null);
  const [list, setList] = useState(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewport, setViewport] = useState({ height: 340, rowHeight: 34 });
  const inherited = field.tooltip || "沿用模板字体";
  const requested = query.trim();
  const listId = id + "-fonts";

  const rows = useMemo(() => {
    if (!open) return [];
    const search = requested.toLowerCase();
    const matches = (name) => name.toLowerCase().includes(search);
    const preferred = new Set([value, field.default, ...suggestions].filter(Boolean));
    const groups = language
      ? [["", (systemFonts.groups[language] ?? []).filter(matches)]]
      : [
          ["方案字体", [...preferred].filter(matches)],
          ...languageGroups.map(([key, title]) => [
            title + "字体",
            (systemFonts.groups[key] ?? []).filter((name) => !preferred.has(name) && matches(name)),
          ]),
        ];
    const rows = [];
    let position = 0;
    const installed = Object.values(systemFonts.groups).some((names) => names.includes(requested));
    if (requested && !preferred.has(requested) && !installed) {
      rows.push({ key: "custom", name: requested, caption: `使用「${requested}」`, position: ++position });
    } else if (!requested && !field.default) {
      rows.push({ key: "inherit", name: "", caption: inherited, position: ++position });
    }
    for (const [title, names] of groups) {
      if (!names.length) continue;
      if (title) rows.push({ key: title, title });
      for (const name of names) {
        rows.push({ key: "font:" + name, name, position: ++position });
      }
    }
    return rows;
  }, [open, requested, language, value, field.default, suggestions, systemFonts.groups, inherited]);

  useLayoutEffect(() => {
    if (!list) return;
    const measure = () => {
      const height = list.clientHeight;
      const rowHeight = parseFloat(getComputedStyle(list).getPropertyValue("--font-row-height"));
      setViewport((old) => old.height === height && old.rowHeight === rowHeight
        ? old : { height, rowHeight });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(list);
    observer.observe(list.firstElementChild);
    return () => observer.disconnect();
  }, [list]);

  const active = rows.findIndex((row) => row.key === activeKey);
  const { height, rowHeight } = viewport;
  const first = Math.max(0, Math.floor(scrollTop / rowHeight) - overscan);
  const last = Math.min(rows.length, Math.ceil((scrollTop + height) / rowHeight) + overscan);
  const visible = rows.slice(first, last).map((row, index) => [row, first + index]);
  if (active >= 0 && active < first) visible.unshift([rows[active], active]);
  if (active >= last) visible.push([rows[active], active]);
  const positions = rows.at(-1)?.position;

  function updateQuery(next) {
    setQuery(next);
    setActiveKey(null);
    setScrollTop(0);
    if (list) list.scrollTop = 0;
  }

  function choose(name) {
    change(name);
    setOpen(false);
    updateQuery("");
  }

  function handleKey(event) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Enter" && (active >= 0 || requested)) {
      event.preventDefault();
      choose(active >= 0 ? rows[active].name : requested);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      let next = active + step;
      while (rows[next]?.title) next += step;
      if (next < 0) {
        setActiveKey(null);
      } else if (rows[next] && list) {
        setActiveKey(rows[next].key);
        const top = next * rowHeight;
        const bottom = top + rowHeight;
        if (top < list.scrollTop) list.scrollTop = top;
        if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight;
        setScrollTop(list.scrollTop);
      }
    }
  }

  function specimen(name) {
    const fontLocale = systemFonts.locales[name?.toLowerCase()];
    const locale = typeof fontLocale === "string" ? fontLocale : "en";
    return (
      <span className="font-specimen" lang={locale} style={{ fontFamily: JSON.stringify(name) }}>
        {sample || specimens[locale]}
      </span>
    );
  }

  return (
    <Popover open={open} onOpenChange={(next) => { setOpen(next); updateQuery(""); }}>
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
          <input type="search" role="combobox" aria-autocomplete="list"
            aria-expanded={open} aria-controls={listId}
            aria-activedescendant={active < 0 ? undefined : listId + "-" + active}
            value={query} aria-label={field.caption + "名称"} placeholder="搜索或输入字体名"
            onChange={(event) => updateQuery(event.target.value)} onKeyDown={handleKey} />
        </div>
        <div className="font-language-filters" role="group" aria-label="字体语言">
          {languageFilters.map(([key, caption]) =>
            <button type="button" key={key} aria-pressed={language === key}
              onClick={() => { setLanguage(key); updateQuery(query); }}>{caption}</button>
          )}
        </div>
        <div id={listId} role="listbox" aria-label={field.caption} tabIndex={-1}
          className="font-results" ref={setList} onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}>
          <div className="font-rows" style={{ height: `calc(${rows.length} * var(--font-row-height))` }}>
            {visible.map(([row, index]) => {
              const style = { top: `calc(${index} * var(--font-row-height))` };
              if (row.title) return <div key={row.key} style={style} className="font-group-label" aria-hidden="true">{row.title}</div>;
              return (
                <button type="button" role="option" tabIndex={-1} key={row.key} style={style}
                  id={listId + "-" + index}
                  className={row.caption ? "font-custom" : "font-option"}
                  aria-label={row.caption ?? row.name} aria-selected={row.name === value}
                  aria-posinset={row.position} aria-setsize={positions} data-active={index === active}
                  onClick={() => choose(row.name)}>
                  <span className="font-name">{row.caption ?? row.name}</span>
                  {!row.caption && specimen(row.name)}
                  {!row.caption && row.name === value && <Check size={14} aria-hidden="true" />}
                </button>
              );
            })}
          </div>
        </div>
        {systemFonts.loading && <p className="font-status" role="status">正在读取本机字体…</p>}
        {systemFonts.error && <p className="font-status" role="status" title={systemFonts.error}>无法读取本机字体，可直接输入字体名。</p>}
      </PopoverContent>
    </Popover>
  );
}
