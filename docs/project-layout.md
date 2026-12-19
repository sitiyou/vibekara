# 歌曲项目布局规范

本规范适用于新建的 vibekara 歌曲工程。已有工程继续原地续作，新生成的中间产物采用下面的路径。

核心原则：

- **按生命周期分层**：素材与无字底片（`media/`）、自定义脚本（`scripts/`）、评审采用快照（`approved/`）、制作档案（`records/`）、投稿档案（`publish/`）和验收后的交付文件（`dist/`）长期保留。可从工程重建的中间产物集中在 `build/cache/`，用 `just clean` 清空。
- **内部文件名不含歌名**：歌名由顶层歌曲目录名承担，工程内部一律使用固定语义名（`song.nto`、`media/origin.wav`、`dist/on-vocal.mp4` 等）。
- **单份全平台 `justfile`**：`justfile` 作为薄入口，不写平台专用 shell 分支；跨平台编码器选择、原子写入和轻量增量构建统一交给 [`scripts/project_build.py`](../scripts/project_build.py)。

## 标准目录结构

新建工程时运行 [`scripts/init_project.py`](../scripts/init_project.py) 初始化 `media/`、`justfile` 和 `production.md`。其余目录按需创建。

```text
<歌名目录>/
├── justfile                 # 全平台通用构建入口
├── production.md            # 制作范围、素材来源、偏移、评审游标与交付记录
├── song.nto                 # 主版本 Namioto 打轴工程
├── template.py              # 本曲字幕模板（可选；附属资源放 template/）
│
├── .studio/                 # 可选，工作台参数、保存历史、截帧意见与待检查修改
├── fonts/                   # 可选，浏览器预览使用的工程字体
├── media/                   # 权威输入素材与可复用无字底片（clean 不删）
│   ├── origin.wav           # 原唱时间零点基准（也可 .flac 等无损/音频）
│   ├── offvocal.wav         # 对齐后的伴奏（可选）
│   ├── clean.mp4            # 对齐后的无字幕底片 / 渲染好的 MAD / 超分插帧底片（可选）
│   ├── cover.png            # 静态底图或封面（可选，支持 .png/.jpg/.jpeg/.webp）
│   ├── lyrics.txt           # 核对过的歌词文本（可选）
│   ├── stems/               # 人声分离产物（可选）
│   └── refs/                # 外部素材链接、游戏 CG/OP 或参考资料（可选）
│
├── scripts/                 # 本曲自定义构建脚本（可选，如底片剪辑、轴转移，clean 不删）
├── approved/                # 当前有效的评审采用快照（snapshot.py 产出，clean 不删）
├── records/                 # 可选，留存打轴备份、人工审计报告和需要回看的验收证据
├── publish/                 # 投稿档案（可选：cover.png、description.txt、published.json、parts.json，clean 不删）
│
├── build/
│   └── cache/               # 可再生中间产物（just clean 的清理范围）
│       ├── .stamps/         # 轻量增量构建指纹
│       ├── lyrics.hook
│       ├── lyrics-with-pitch.hook
│       ├── review/          # 可重建的评审视频、试编和预检文件
│       ├── samples/         # 指定时间样张、临时验收抽帧
│       └── analysis/        # 可重跑的对齐、扒谱与预检结果
│
└── dist/                    # 当前唯一有效成片（直接输出，不建软链，不堆历史副本）
    ├── on-vocal.mp4
    ├── off-vocal.mp4
    ├── on-vocal-visualizer.mp4
    └── SHA256SUMS
```

### 关键约定

- **无字底片放 `media/clean.mp4`**：对齐后的 MV、2× Adore 超分或插帧底片、以及耗时渲染的静止画 MAD 均保存为 `media/clean.*`（而非 `build/`）。只调整字幕时直接叠加新 Hook，不重渲画面；`just clean` 也不会误删底片。
- **投稿档案放 `publish/`**：B 站封面原图、简介文本、`published.json` 与分 P 换源清单 `parts.json` 放在 `publish/`，与 `dist/` 中的成片分离。分 P 展示标题在 `publish/parts.json` 中映射，不写入视频文件名。 [准备与投稿](publishing.md)
- **只留当前交付版**：`dist/` 保存当前验收的成片和 `dist/SHA256SUMS`。Hook 需要作为独立文件交付时，将验收后的 Hook 保存到 `dist/`。历史评审会话、采用 token 与变更原因记在 `production.md`。
- **留存制作证据**：将打轴备份、手写报告和需要回看的验收文件保存在 `records/`，并在 `production.md` 中链接。需要长期回放的评审应引用 `media/` 中的媒体。引用缓存评审视频的会话在清理后可用相同构建参数重新生成该文件。

## 多版本扩展（`versions/<slug>/`）

当同一首歌需要交付多个版本——无论是不同录音/变速改编（如多支 Remix、翻唱、TV size）、不同交付规格（如 `720p30`），还是同录音下的不同样式/尾声（如 `coda`）——统一放在 `versions/<slug>/` 下。

`<slug>` 只写版本标识，不含歌名，仅允许小写字母、数字、`-` 和 `_`（正则 `^[a-z0-9][a-z0-9_-]{0,63}$`，且不能为 `default`、`versions`、`root`、`main`）。

### 就近覆盖、缺省继承

构建 `--version <slug>` 时，[`scripts/project_build.py`](../scripts/project_build.py) 按**版本目录优先、缺失则回退根工程**解析输入：

| 资源 | 解析顺序（命中即止） |
| --- | --- |
| 打轴工程 | `versions/<slug>/song.nto` → `song.nto` |
| 采用快照 | `versions/<slug>/approved/`（含 `accepted.json`）→ `approved/` → 无 |
| 模板脚本 | `version.json["script"]` → `versions/<slug>/template.py` → `template.py` → 内置基础模板 |
| 原唱音轨 | `version.json["audio"]` → `versions/<slug>/media/origin.*` → `media/origin.*` |
| 伴奏音轨 | `version.json["offvocal"]` → `versions/<slug>/media/offvocal.*` → `media/offvocal.*` |
| 画面底片 | `version.json["bg"]` → `versions/<slug>/media/clean.*` → `media/clean.*` → `versions/<slug>/media/cover.*` → `media/cover.*` |

可选的 `versions/<slug>/version.json` 用于记录该版本相对主版本的局部覆盖，允许字段如下（未知字段会报错）：

- 时序与画幅：`offset_ms`、`fps`、`width`、`height`
- 模板与参数：`script`、`template`、`parameters`（继承根 `approved/accepted.json` 时，仅覆盖 `parameters` 中列出的键，其余沿用主版采用选值）
- 媒体与交付开关：`audio`、`offvocal`、`bg`、`visualizer`（布尔值）、`pitch_channel`、`vaapi_device`

多版本的中间产物与成片自动按 `<slug>` 隔离，不与主版冲突：

- 中间产物位于 `build/cache/versions/<slug>/`，例如 `lyrics.hook`、`samples/...`。
- 最终成片：`dist/versions/<slug>/on-vocal.mp4`、`dist/versions/<slug>/off-vocal.mp4`、`dist/versions/<slug>/on-vocal-visualizer.mp4`

| 常见多版本场景 | `versions/<slug>/` 只需放入 | 自动继承根工程 |
| --- | --- | --- |
| 同稿件 Remix / 改编分 P | `song.nto`、`media/origin.*`、`media/clean.mp4`、`version.json`（如 `offset_ms: 0` 与配色微调） | `template.py`、`approved/`、`media/refs/`、`publish/` |
| 不同分辨率/帧率规格（如 `720p30`） | `version.json`（`width`/`height`/`fps`） | `song.nto`、`media/*`、`approved/` |
| 同录音不同样式/尾声（如 `coda`） | `approved/`（及可选 `template.py`） | `song.nto`、`media/*`、`publish/` |
| 独立翻唱 / TV size | 各自的 `song.nto`、`media/*`、`approved/` | 仅共用歌曲顶层目录及可选 `publish/` |

## 初始化与构建命令

在歌曲目录（或指定路径）初始化工程：

```sh
~/.vibekara/.venv/bin/python ~/.vibekara/checkout/scripts/init_project.py path/to/song-dir
~/.vibekara/.venv/bin/python ~/.vibekara/checkout/scripts/init_project.py path/to/song-dir --version symphonic-spring
```

从开发仓库初始化时，使用 `.venv/bin/python scripts/init_project.py path/to/song-dir --dev`，让生成的 `justfile` 默认使用当前 checkout 和解释器。换机器时可以用 `VIBEKARA_REPO` 和 `VIBEKARA_PYTHON` 覆盖这两个路径。已有工程需要重新生成入口时，先核对自定义任务，再使用 `--force-justfile`。

进入歌曲目录后，通过 `just` 执行标准任务。未安装 `just` 时，初始化会打印可直接运行的 `project_build.py` 示例。

| 命令 | 作用 |
| --- | --- |
| `just` | 列出全部可用任务 |
| `just hook` | 从 `approved/` 重建（或直出构建）`build/cache/lyrics.hook` |
| `just pitch` | 合入旋律音高轨生成 `build/cache/lyrics-with-pitch.hook`（可传 `channel=...`） |
| `just vocal` | 叠加 `lyrics.hook`、底片与原唱，渲染 `on-vocal.mp4` |
| `just offvocal` | 以 `-c:v copy` 复用 `on-vocal.mp4` 视频流并换入伴奏，输出 `off-vocal.mp4` |
| `just visualizer` | 叠加 `lyrics-with-pitch.hook` 渲染 `on-vocal-visualizer.mp4` |
| `just sample t=12.0` | 在指定原曲时间截取单帧样张到 `build/cache/samples/` |
| `just review-video` | 从 `media/clean.*` 与原唱生成约每 0.25 秒有一个关键帧的评审视频 `build/cache/review/review-seek.mp4` |
| `just verify` | 用 `ffprobe` 校验成片分辨率、帧率、音视频流及与原唱的时长一致性 |
| `just checksums` | 为 `dist/` 下所有成片写入 `dist/SHA256SUMS` |
| `just all` | 按当前版本配置顺序完成 Hook、成片、核验与校验和 |
| `just all-versions` | 依次构建主版本与全部 `versions/*/` 并刷新 `dist/SHA256SUMS` |
| `just clean-preview` | 查看将在整首歌范围内删除的缓存目录 |
| `just clean` | 删除 `build/cache/`，含主版及所有版本的缓存 |
| `just clean-all` | 删除 `build/cache/` 和 `dist/` |

评审视频保留工程画幅比例，通常缩至 1280×720 以内。特殊比例在该尺寸内无法用偶数宽高表示时，使用能精确保留比例的最小偶数宽高。

### 验收后清理

全部目标成片验收通过后、交付前，清除本曲历史版本的中间产物和已被替代的最终文件。构建或验收失败时保留上一份有效成片。

1. 列出主版与各 `versions/<slug>/` 仍有效的交付文件。原唱、伴奏、改编等可并存。仅凭版本号、修改时间或本次未重建，无法判定某个文件已废弃。
2. 确认构建已经结束，核对重建脚本、当前评审和投稿引用。保留源素材、有效底片、可编辑工程、模板和脚本、采用快照、必要验收证据、投稿档案及用户指定留存项。
3. 运行 `just clean-preview` 核对范围，再用 `just clean` 清理可重建缓存。逐项核对缓存外的旧底片、临时 Hook、试片、比较视频和历史成片，删除已被替代且无保留需求的文件。不要按后缀或通配符清空素材、档案或版本目录。避免使用会删除整个 `dist/` 的 `just clean-all`。
4. 按有效版本运行 `just verify` 和 `just version=<slug> verify`，执行 `just checksums` 并核对 `dist/SHA256SUMS` 中的文件和摘要。更新 `production.md`，记下清理范围、当前交付路径及受影响的历史回放。

### 清理已有工程

旧工程的 `build/` 其他内容、`work/`、`.work/` 和 `analysis/` 可能混有正式素材、制作记录和成片。核对具体文件后，可把确定可重建的旧文件归入 `build/cache/` 再清理。依赖旧路径的脚本和评审链接应继续使用原路径，或在迁移时一并更新。清理前结束正在写缓存的构建任务。

已有 `just clean` 的工程在指向新版构建脚本后使用新清理范围。自定义 `justfile` 或未安装 `just` 时，直接执行相应的 Python 命令。以下从开发仓库运行，替换歌曲目录。

```sh
.venv/bin/python scripts/project_build.py --project "/path/to/song" clean --dry-run
.venv/bin/python scripts/project_build.py --project "/path/to/song" clean
```

### 构建参数

常用变量覆盖示例：

```sh
just version=kors-k-mix all
just encoder=libx264 force=1 vocal
just fps=30000/1001 hook
```

### 轻量增量构建与原子写入

`just` 负责任务编排，增量跳过由 [`scripts/project_build.py`](../scripts/project_build.py) 维护：

- 每个构建产物完成后，在 `build/cache/.stamps/` 记录实际参与构建的输入文件指纹（相对路径、字节数、`mtime_ns`）、生效构建参数（如 `fps`、`offset_ms`、`encoder`、`version.json`）以及输出文件指纹。清理后，下次构建会重新生成所需的产物和指纹。
- 再次运行同一任务时，若输出存在且输入与参数均未变化，则直接跳过；任一输入或参数变动、或显式传 `force=1`（CLI `--force`）时重新构建。
- 所有 Hook、成片与 `SHA256SUMS` 均先写入同目录临时文件，成功后再原子替换；中途失败会清理临时文件且不写入 stamp。
- `just offvocal` 只依赖已生成的 `on-vocal.mp4` 换音轨，不会误触发整支原唱视频重压。
