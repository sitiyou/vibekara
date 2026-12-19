<div align="center">

<img src="docs/assets/vibekara-logo.png" alt="vibekara logo" width="420" />

### 交给 AI Agent，端到端制作卡拉 OK 特效字幕视频

从素材对齐、多声部打轴、浏览器调参评审到 1080p60 原唱 / 伴奏成片导出。

[核心功能](#核心功能) · [快速开始](#快速开始) · [工作流与组件](#工作流与组件) · [For AI Agents](#for-ai-agents)

</div>

---

## 核心功能

把一首歌的音频或 MV 链接交给你的 AI Agent，就可以用 vibekara 制作卡拉 OK 视频。

- Agent 会按实际录音对齐歌词，让**字幕跟着演唱亮起**。主唱和和声的歌词可以分别显示。
- 你可以**在浏览器里边看边调**，比较不同样式、调整字号和配色，也可以在截图上标出想让 Agent 修改的地方。
- 选定样式后可以**导出成片**。原唱版可以用来跟练，有匹配的伴奏时也能另出一版自己唱。歌词和字幕样式都能保存，下次接着改。

<div align="center">
  <img src="docs/assets/previewer-ui.jpg" alt="浏览器实时评审界面" width="88%" />
</div>

## 快速开始

### 1. 安装

把下面这段话发给你的 AI Agent，也可以按[安装向导](INSTALL.md)手动安装。

```text
请按 https://github.com/sitiyou/vibekara/blob/main/INSTALL.md 安装 vibekara，
复用本机已有工具，并为当前 Agent 注册 Skill。完成后告诉我安装结果。
```

### 2. 开始制作

只要给 Agent **一条能找到目标录音的线索**（本地音频、歌曲目录、MV 链接或歌名/版本），说明想要的输出即可（详见 [输入格式](docs/media.md#可以提供什么)）：

- **从零制作**：`用这个 MV 做一版原唱卡拉 OK，歌词帮我找，画面就用 MV，再出一版 off vocal。`
- **多声部 / 定制特效**：`音频和伴奏在这里，出双语 on/off vocal；打轴分好不同角色和声轨，特效按画面风格做细节设计。`
- **续修旧工程**：`打开 ./my-song/ 目录，把副歌和声补齐后给我浏览器预览。`

---

## 打开已有歌曲工程

按 [Studio 构建与使用说明](studio/README.md)准备工作台后，可在带新版 justfile 的歌曲目录运行 `just studio`，直接预览、编辑、保存模板和提交批注。已有目录也可从仓库运行 `.venv/bin/python scripts/studio.py <歌曲目录>`。

## 工作流与组件

```mermaid
flowchart LR
    A["1. 素材与对齐"] --> B["2. 歌词打轴"]
    B --> C["3. 作品解构"]
    C --> D["4. 样式评审"]
    D -- "调参 / 截帧反馈" --> D
    D -- "采用" --> E["5. 导出成片"]
```

| 阶段 | 做什么 | 工具 / 文档 |
| --- | --- | --- |
| **1. 素材与对齐** | 核对录音版本、校准音画起点、按需分离人声与伴奏 | `PyMSS` · [媒体准备](docs/media.md) |
| **2. 歌词打轴** | 节拍对齐、读音与分轨标注，保存可编辑工程（`.nto`） | [Namioto](https://github.com/sitiyou/namioto) |
| **3. 作品解构** | 考证出处与剧情，分媒介分析旋律、歌词与分镜，梳理情绪轨迹与母题 | [作品解构](docs/song-analysis.md) |
| **4. 样式评审** | 基于解构简报设计字样与特效，浏览器 Wasm 实时预览、调参与批注 | [特效设计](docs/effect-design.md) · [Studio](studio/README.md) · [kara-previwer](kara-previwer/README.md) · [首轮评审](docs/first-review.md) |
| **5. 导出成片** | 编译独立着色器并渲染 1080p60 原唱 / 伴奏视频 | [kara-templater](https://github.com/sitiyou/python-kara-templater) · [投稿指南](docs/publishing.md) |

Agent 在歌曲目录的 `production.md` 记录已完成阶段，新建歌曲工程遵循[项目布局规范](docs/project-layout.md)（含跨平台 `justfile` 构建入口），便于续作。本机素材库、字体习惯与模板收藏可保存在[本地偏好](docs/preferences.md)。

成片验收通过后，[清理历史中间产物和旧成片](docs/project-layout.md#验收后清理)，保留各有效版本和重建所需的输入。在歌曲目录运行 `just clean-preview` 查看缓存范围，运行 `just clean` 删除可重建的 `build/cache/`。旧版评审生成的磁盘缓存可按[评审存储说明](kara-previwer/README.md#评审存储)清理。

<details>
<summary><b>进阶：从 Python 直接导出</b></summary>

在仓库根目录可直接把打好轴的 `.nto` 导出为字幕着色器：

```sh
~/.vibekara/.venv/bin/python skills/vibekara-export/assets/render_hook.py song.nto lyrics.hook
```

在仓库根目录运行下面的 Python 示例，可读取保存好的歌词和注音，设置走字颜色，再导出整曲 Hook。需要分别设置主唱与和声时，可参考[基础模板](skills/vibekara-export/assets/template.py)。

```python
import sys

from kara_templater import Color, Scene, Track, WipeHighlight

sys.path.insert(0, "kara-previwer")
from kara_previwer.timing import load_nto

document = load_nto("song.nto")
scene = Scene(width=document.width, height=document.height)
body_size = round(document.height * 0.07)
scene.add(
    Track(
        source=document,
        font="sans-serif",
        size=body_size,
        ruby_size=round(body_size * 0.45),
        border=3.0,
        highlight=WipeHighlight(color=Color.hex("#38bdf8")),
    )
)
scene.export("lyrics.hook")
```

已注册供评审的模板可以传给 `render_hook.py --script TEMPLATE.py --template ID`。
[整曲导出指南](skills/vibekara-export/SKILL.md)

</details>

---

## For AI Agents

整曲制作或续作先读 [vibekara 总流程](skills/vibekara/SKILL.md)，单阶段任务直接进入对应入口：

| 任务 | Skill 入口 |
| --- | --- |
| 整曲编排、续作与进度记录 | [skills/vibekara/SKILL.md](skills/vibekara/SKILL.md) |
| 素材查找、版本核对与音画对齐 | [skills/vibekara-assets/SKILL.md](skills/vibekara-assets/SKILL.md) |
| 歌词、读音、多声部打轴 | `deps/namioto/skills/namioto-nicokara/SKILL.md` |
| 字幕排版、粒子与着色器模板 | `deps/kara-templater/skills/kara-templater/SKILL.md` |
| 浏览器评审、反馈修订与快照 | [skills/kara-previwer/SKILL.md](skills/kara-previwer/SKILL.md) |
| 整曲构建与视频合成 | [skills/vibekara-export/SKILL.md](skills/vibekara-export/SKILL.md) |

评审脚本与事件协议见 [kara-previwer/README.md](kara-previwer/README.md#for-ai-agents)。
