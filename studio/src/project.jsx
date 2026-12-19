import { useEffect, useState } from "react";
import {
  Music2,
  Film,
  Folder,
  FileCode2,
  Captions,
  Image,
  History,
  ArrowDownToLine,
} from "lucide-react";
import { createPatch } from "diff";
import { pitchName, stamp } from "./timeline.js";

export async function request(path, body) {
  const response = await fetch(
    path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : { cache: "no-store" },
  );
  const data = await response.json();
  if (!response.ok) throw Error(data.error || response.statusText);
  return data;
}

export function ProjectEntry({ Workspace }) {
  const [project, setProject] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    request("project")
      .then(setProject)
      .catch((e) => setError(String(e)));
  }, []);
  return project ? (
    <Workspace project={project} />
  ) : (
    <main className="project-opening">{error || "正在打开歌曲工程…"}</main>
  );
}

function stored(action) {
  return new Promise((resolve, reject) => {
    const db = indexedDB.open("vibekara-studio", 1);
    db.onupgradeneeded = () => db.result.createObjectStore("history");
    db.onerror = () => reject(db.error);
    db.onsuccess = () => {
      const tx = db.result.transaction("history", "readwrite");
      const result = action(tx.objectStore("history"));
      tx.oncomplete = () => resolve(result.result);
      tx.onabort = () => reject(tx.error);
      db.result.close();
    };
  });
}

export const browserHistory = {
  save: (draft) => stored((store) => store.add(draft, Date.now())),
  list: async () => (await stored((store) => store.getAllKeys())).reverse(),
  read: (id) => stored((store) => store.get(id)),
};

function fileButton(name, Icon, selected, onClick, detail) {
  return (
    <button
      key={name}
      className="asset"
      aria-pressed={selected}
      onClick={onClick}
      title={name}
    >
      <Icon size={15} />
      <span>{name}</span>
      {detail && <small>{detail}</small>}
    </button>
  );
}
export function Assets({
  project,
  media,
  choose,
  tab,
  navigate,
  tracks,
  draft,
}) {
  return (
    <div className="asset-tree">
      <h3>
        <Folder size={14} /> 素材
      </h3>
      {draft.song &&
        fileButton(
          draft.song.name,
          Captions,
          false,
          () => navigate("工程"),
          tracks?.lines ? tracks.lines.length + " 行" : "",
        )}
      {project?.media.map((name) => {
        const [kind] = name.split(".");
        if (kind === "cover")
          return fileButton(name, Image, false, () => navigate("工程"));
        return fileButton(
          name,
          kind === "clean" ? Film : Music2,
          media?.name === name,
          () => choose(name),
          { origin: "原唱", offvocal: "伴奏", clean: "MV" }[kind],
        );
      })}
      {!project &&
        media &&
        fileButton(media.name, Music2, true, () => navigate("工程"))}
      {!project && (
        <button className="asset" onClick={() => navigate("工程")}>
          ＋ 添加素材
        </button>
      )}
      <h3>
        <FileCode2 size={14} /> 模板
      </h3>
      {fileButton("template.py", FileCode2, tab === "模板", () =>
        navigate("模板"),
      )}
      <button className="asset recipe" onClick={() => navigate("样式")}>
        {draft.recipe}
      </button>
    </div>
  );
}

export function Inspect({ item }) {
  const note = item.pitch != null;
  return (
    <section className="selection">
      <h3>{note ? "音符" : "歌词"} · 只读</h3>
      <strong>
        {note ? pitchName(item.pitch) + "  " + (item.reading || "") : item.text}
      </strong>
      <p>
        {stamp(item.start)} – {stamp(item.end)}
      </p>
      <p>
        {Math.round((item.end - item.start) * 1000)} ms{" "}
        {item.channel != null && " · CH " + item.channel}
      </p>
    </section>
  );
}

export function Comparison({ candidate, current, apply, close }) {
  const { draft, title } = candidate;
  const settings = ({ source, song, ...rest }) => JSON.stringify(rest, null, 2);
  const changes = [
    ["template.py", current.source, draft.source],
    ["设置", settings(current), settings(draft)],
  ];
  return (
    <section className="changes">
      <h3>{title}</h3>
      <p>
        左侧减号表示草稿内容，加号表示待载入内容。载入后需要重新编译和保存。
      </p>
      {changes.map(
        ([name, a, b]) =>
          a !== b && (
            <pre key={name}>
              {createPatch(name, a, b)
                .split("\n")
                .slice(2)
                .map((line, i) => (
                  <div data-sign={line[0]} key={i}>
                    {line}
                  </div>
                ))}
            </pre>
          ),
      )}
      {changes.every(([, a, b]) => a === b) && <p>模板和设置相同</p>}
      <div className="picker-row">
        <button className="btn btn-primary" onClick={apply}>
          <ArrowDownToLine />
          载入草稿
        </button>
        <button className="btn" onClick={close}>
          取消
        </button>
      </div>
    </section>
  );
}

export function HistoryList({ items, local, read }) {
  return (
    <section className="history-stack">
      <h3>
        <History size={15} /> {local ? "保存前的版本" : "本浏览器保存的工程"}
      </h3>
      {!items.length && <p>暂无保存记录</p>}
      {items.map((id) => (
        <button key={id} className="asset" onClick={() => read(id)}>
          <History size={14} />
          {new Date(local ? Math.floor(Number(id) / 1e6) : id).toLocaleString()}
          <small>比较</small>
        </button>
      ))}
    </section>
  );
}
