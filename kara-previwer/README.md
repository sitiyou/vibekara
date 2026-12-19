# kara-previwer · Studio 评审服务

在实际歌曲画面上评审外部 karaoke 模板。网页以音频驱动字幕，优先使用内置的 `kara_core.wasm` 在浏览器 Web Worker 内实时编译预览，保留每轮方案、播放时间、截帧和制作人的决定。

## Vibekara Studio

[Studio](../studio/README.md) 提供浏览器编辑和本地评审两个入口。会话链接直接打开本地评审工作区，意见、批注和采用仍提交给本服务。用静态版制作的 NTO 工程可[导入为新方案](../studio/README.md#将浏览器工程交给后台)。

## 启动

使用[安装脚本](../INSTALL.md)打印的 CPython 3.14 解释器运行评审服务，
并用同一环境运行下文的操作脚本。服务只监听本机，发布时用 `ffprobe`
检查媒体时长和画面比例。下例使用 Linux 上的默认共享环境。

```sh
~/.vibekara/.venv/bin/python kara-previwer/scripts/serve.py
```

以上路径相对于 vibekara 仓库根目录。默认端口 18673，状态保存在 `~/.vibekara/review/`。设置 `VIBEKARA_HOME` 时用其 `review/` 子目录。也可以设置 `KARA_REVIEW_ROOT`，或使用 `--root` 和 `--port` 指定会话位置。Ctrl+C 停止服务后可于同一端口恢复。

## 评审存储

会话长期保存模板及其资源、打轴输入、修订与选值、反馈截图和采用记录。只读评审还会保存用户提供的预编译 Hook。音视频引用源路径，Wasm 直接从发布所用的编译器读取。

服务生成的 Hook、浏览器场景、字体副本、原生预览视频和缩略图写入系统临时目录。服务正常退出时清理，重新打开评审时按需生成。重建使用原模板和打轴输入，并依赖相应的编译器、字体及源媒体。

旧版写到会话 `assets/` 的预览副本可以清理。从新版 checkout 执行，应用清理前先停止旧版评审服务和正在运行的发布任务。默认只统计待清理项和文件字节数，显式传 `--apply` 才删除。自定义评审目录时传入与服务相同的 `--root`。

```sh
python kara-previwer/scripts/clean_cache.py
python kara-previwer/scripts/clean_cache.py --apply
```

## For AI agents

使用[评审 skill](../skills/kara-previwer/SKILL.md)制作候选和处理反馈。
用共享环境执行下列脚本。示例路径相对于仓库根目录。使用自定义目录时，为服务和会话
脚本传相同的 `--root`。自定义端口同时传给 `serve.py`、`create_session.py`、`publish.py` 和 `revise.py`。

```sh
python kara-previwer/scripts/create_session.py '歌名'
python kara-previwer/scripts/publish.py SESSION proposal.json --base 0
python kara-previwer/scripts/pending_events.py SESSION
python kara-previwer/scripts/claim_feedback.py SESSION FEEDBACK_UUID
python kara-previwer/scripts/revise.py SESSION patch.json --base 1 --feedback FEEDBACK_UUID
python kara-previwer/scripts/session_state.py SESSION
```

`GET /health` 返回评审服务启动时的后端代码指纹和会话目录。发布或修订时，如果运行中的服务代码或会话目录跟当前命令不一致，脚本会向 stderr 输出提示。代码指纹不同时，从运行发布命令的 checkout 重启 `serve.py`。

可编译方案采用后可保存快照并重建整曲：

```sh
python kara-previwer/scripts/snapshot.py SESSION song/approved
python kara-previwer/scripts/rebuild_hook.py song/approved lyrics.hook
```

### 事件、恢复与构建

- 已绑定通知的会话由评审服务主动投递。用 `wait_for_events.py SESSION --after ID --timeout 0` 查询 ID 之后的反馈、采用和内部状态事件，第一次从 0 开始。修订发布或采用快照保存后再推进制作记录的用户事件游标。
- 续作先读会话状态。未采用时用 `pending_events.py` 查未处理的反馈，用 `wait_for_events.py --after ID --timeout 0` 查对应的事件 ID。可编译方案已采用时，用状态里的 `accepted` token 核对快照和实际交付文件。
- `create_session.py` 在 Codex 中会尝试绑定当前线程，服务通过本机 `codex queue --resume` 投递反馈。唤醒警告写入服务日志。旧会话可在原线程用 `connect_codex.py SESSION` 补接。隔离测试时给创建脚本传 `--no-notify`。
- 评审服务启动时会升级已有的 Codex 通知绑定记录，沿用绑定的线程和已投递的事件游标。
- 从本机 Antigravity CLI（agy）会话在歌曲项目目录运行 `create_session.py` 时，用脚本的绝对路径。脚本读取 agy 提供的会话 ID 并自动绑定，返回 `agy_conversation`。之后可以结束当前一轮。评审服务收到网页反馈或采用后，会把完整提交交给原会话继续处理。
- 以下构建命令适用于含 `compiler` 的方案。`snapshot.py` 保存采用版本、完整选值、模板资源和打轴数据。默认交付帧率是 60，可用 `--fps` 覆盖。相同快照可以重试。不同构建使用不同目录。`rebuild_hook.py` 从快照重建整曲 Hook，可用 `--python` 指向新的编译环境。也可以用 `export_hook.py SESSION lyrics.hook` 从已采用的会话直接生成整曲 Hook。`kara-templater` 2.0 默认生成连续时间 Hook；使用只提供帧计数的宿主时，设置 `--fps 30000/1001` 等实际输入帧率。

已有评审可以从原 agy 会话在歌曲项目目录运行 `connect_agy.py SESSION`，也可以从终端运行 `connect_agy.py SESSION CONVERSATION_ID --workdir PROJECT_DIR`。用 `agy conversations list --sort age --limit 0` 查看本机对话 ID。一个评审会话绑定一个 Agent 会话。保持评审服务运行，提交会在服务重启后继续投递。agy 后台续跑使用已登录的账户和正常工具权限，投递失败会在服务日志里显示，并保留原事件供重试。修订是否发布或采用文件是否生成，以实际产物为准。[agy 后台权限](https://antigravity.google/docs/cli/headless/#permissions-in-headless-mode)

### 聊天确认采用

可编译方案的整曲导出需要采用记录。用户在聊天中明确说“没问题，导出”时，先用 `session_state.py SESSION` 核对这句话对应的版本、候选和完整 `values`。已发布方案的选值在 `revisions[version - 1]` 中，候选编号 0 指主方案，编号 1 起对应其 `directions`。如果用户确认的是某次已提交的调参，用那条反馈事件的 `version`、`direction` 和 `values`。新修订已经继承反馈时，以用户确认的新修订为准。

已有匹配的 `accepted` token 时直接保存快照。若 `accepted` 为空，在确认采用的 Codex 线程中运行以下命令。BASE 是刚核对的会话版本，VERSION 是选中的版本，INDEX 是候选编号。

```sh
python kara-previwer/scripts/accept_from_chat.py SESSION --base BASE --version VERSION --direction INDEX
```

命令从已发布的候选读取完整选值和预览位置。用户确认的是某次网页调参时，加上 `--feedback FEEDBACK_UUID` 读取该次反馈的参数与帧。版本冲突或命令中断时，重新读取会话，核对采用记录后再继续。

聊天采用仍会产生可供快照和回放使用的 `accept` 事件。评审服务识别发起采用的 Codex 线程并跳过回送给该线程的通知。网页提交会正常通知绑定的会话。升级后请重启评审服务。其他环境可以在原评审页核对完整选值后采用。

如果“这版”可能指多个候选，只问清所选方案。用户指的是浏览器里尚未提交的调整时，从原标签页采用以保留当前控件值；无法访问该页时，请用户在该页点「采用这版」。收到采用事件后运行 `snapshot.py SESSION song/approved`，核对 `accepted.json` 的版本、候选和完整选值，再用 `rebuild_hook.py song/approved lyrics.hook` 导出。

## 方案文件

媒体文件以片段开头为本地零点。`clip.start` 是该点在原曲中的秒数，`clip.duration` 与提供的媒体时长一致。相对路径以方案 JSON 所在目录为基准。`clip.fps` 为 1–240 的整数。
评审会话只登记 `clip.audio`、`clip.background` 和 `clip.fallback` 的源文件路径，播放和原生渲染直接读取这些文件。需要回看评审时，请保留原路径和文件内容。移走源文件后，对应媒体无法加载。
只评审现成片段时，用 `hook` 指向预编译 `.hook`，省略 `compiler`。`template` 仍须提供，不能留空或填 `"default"`。只读片段评审支持播放、逐帧定位、截帧批注和提交意见。可用 `alternatives` 比较同一片段的多个候选，也可用 `revise.py` 的 `manifest` 发布修订。

预编译方案不提供模板调参、按需分段或模板收藏。网页可以记录采用事件；没有可编译模板和 `.nto`，该方案无法保存采用快照或生成整曲 Hook。

预编译 `.hook` 必须是 `kara-templater` 为同一时间窗口导出的单 `MAIN` pass Hook，包含 `KARAMASK` 与 `KARADATA` 纹理并保留 `//!PARAM PTS` 参数：

- **连续时间 Hook**（`kara-templater` 2.0 默认）：窗口起点须与 `clip.start` 一致（按单精度浮点核对），窗口终点须覆盖至 `clip.start + clip.duration` 或更晚；发布后会话自动启用连续时间模式。
- **帧时钟 Hook**：不要设置 `clip.continuous: true`。`clip.start * clip.fps` 须对齐到整帧；Hook 的帧率须等于 `clip.fps`，起始帧须等于 `clip.start * clip.fps`，帧数须覆盖 `clip.duration`。

评审页默认使用 `kara-templater` 2.0 的连续时间 Hook。播放时，字幕按浏览器刷新节奏读取媒体当前时间，24 fps 和 30 fps 的视频也能以 60 fps 显示扫色动画。在高刷新率屏幕上，评审页以 `60` 和 `clip.fps` 中较高的值为目标，按整次屏幕刷新间隔安排绘制。实际帧率取决于屏幕刷新率和设备性能。

播放时 WebGL 按画面在屏幕上占用的物理像素绘制，最大为 `clip.width` × `clip.height`。暂停、逐帧和截帧使用方案原分辨率。连续预览截帧时，批注和历史对照使用字幕实际绘制的歌曲时间。批注同时保存所属帧号，供定位对应资源窗口。`clip.fps` 决定逐帧步长和原生视频回退的帧率。

```json
{
  "template": "amber-verse",
  "summary": "保留原画的蓝色，用暖色突出扫色。",
  "hook": "verse.hook",
  "clip": {
    "id": "verse", "start": 30, "duration": 9, "fps": 60,
    "width": 1280, "height": 720, "audio": "verse.ogg", "background": "cover.png"
  }
}
```

需要在线调参、浏览器 Wasm 重编、模板收藏或整曲交付时，使用 `.nto` 加可编译模板方案（含 `compiler`，由服务生成预览资源而非手填 `hook`）。`compiler.project` 指向保存好的 `.nto`，`compiler.python` 填写安装脚本返回的解释器路径，或复用已验证的编译环境。可选的 `compiler.offset_ms` 设置预览与交付偏移，默认 `-100`，让歌词时间提前 100 ms。声部分轨由模板的 `SourceFilter(midi_channels=...)` 指定。服务在发布时复制可信模板、资源和工程。采用快照保留这些输入和构建规格。 [安装脚本](../INSTALL.md) · [基础模板](../skills/vibekara-export/assets/template.py)

下面是用基础模板 `basic` 评审整曲动态视频的完整方案。示例录音长 180 秒，起播点为第 10 秒。按实际媒体填写时长、画幅和起播帧，将 `compiler.python` 换为共享环境的解释器，并填写相对于方案文件的模板、工程和媒体路径。

```json
{
  "template": "basic",
  "compiler": {
    "python": "/path/to/venv/bin/python",
    "script": "skills/vibekara-export/assets/template.py",
    "project": "song.nto"
  },
  "clip": {
    "id": "full", "start": 0, "duration": 180, "fps": 60,
    "width": 1920, "height": 1080, "entry_frame": 600,
    "audio": "review.mp4", "motion": true, "background": "poster.jpg"
  }
}
```

模板通过 `register(registry)` 注册，构建函数接收同一个 `kara_templater.Document` 和参数值，返回 `kara_templater.Scene`。评审和整曲构建共用这个入口。整句的 MIDI 通道、各计时片段的颜色通道和章节分别记录。采用快照换用渲染环境时，可给 `rebuild_hook.py` 传 `--python`，该环境需提供快照所用的代码版本。

模板可以用 `kara-templater` 的 `PaintInput` 将 WGSL 材质专用的颜色或数值绑定到同名字段。浏览器直接更新 WebGL 2 uniform，正式 Hook 在编译时使用完整选值。参与布局、字体、描边、时序或跨字段校验的参数会触发浏览器请求 `POST /s/<sid>/scene`。服务返回场景和字体资源的路径，浏览器按需加载，由 Web Worker 中的 `kara_core.wasm` 编译为 WebGL 2 资源。

同一个字段同时绑定 `PaintInput` 和参与场景计算时，用 `ReviewField(..., rebuild_scene=True)` 声明。该字段每次修改都会重建场景，使材质、绘制和布局共同使用新值。

浏览器端编译使用的 `kara_core.wasm` 与 `wrapper.mjs` 由 `kara-templater` wheel 自带。发布时，服务将这两份文件和字体按内容散列保存到 `/s/<sid>/assets/`，供该版评审使用。可编辑预览用已发布的 Hook 绘制首帧后，可以在后台预载 Wasm 和当前字体，首次结构编辑直接复用这些资源。浏览器不支持 WebGL 2 或纹理超限时，服务调用含 Vulkan/libplacebo 和 libvpx-vp9 的 FFmpeg 渲染所选片段，或使用 `clip.fallback` 中已提供的原生短片。

`wait_for_events.py` 与 `pending_events.py` 返回的 `session_dir` 是本机绝对路径。把它与每条批注的 `image`、`annotated` 相连即可读取原图和标记图。多个完整候选可放在 manifest 的 `presets` 数组中，每项含 `title` 和对当前方案的 `values` 覆盖。比较旧版时仍可明确采用该版，后续整曲导出沿用当时的快照。

## 模板参数

评审控件由模板在 `register` 中声明。用 `kara_previwer.templates.body_size` 和 `font_family` 指定字号与字体编辑器，用 `Field` 声明颜色、开关、选择和数值。`ReviewField.visible_when` 按其他参数的值显示控件，例如只在导唱启用时显示步数。给参数起能在修订间保留的名字，例如 `voice_em`、`chorus_color`、`count_in_steps`。`build(song, values)` 应用这些值，浏览器和采用重建使用同一套参数。方案可用 `focus` 指定常用项。

```python
from kara_previwer.templates import Field, body_size, font_family
from kara_templater import Color, Scene, SwitchHighlight, Track, WipeHighlight


def build(song, values):
    effect = WipeHighlight if values["highlight"] == "wipe" else SwitchHighlight
    return Scene(width=song.width, height=song.height).add(Track(
        source=song, font=values["voice_font"], size=values["voice_em"],
        highlight=effect(color=Color.hex("#38bdf8")),
    ))


def register(registry):
    registry.add(
        id="lead",
        title="主唱字幕",
        build=build,
        parameters=(
            font_family("voice_font", "sans-serif", caption="主唱字体"),
            body_size("voice_em", 72.0, caption="主唱字号"),
            Field("highlight", "choice", "wipe", caption="高亮方式",
                  choices=("wipe", "switch"), labels=("连续扫色", "逐音换色")),
        ),
    )
```

`build` 收到的 `song` 是 `kara_templater.Document`。需要遍历歌词时用 `song.lyric_sources`。`choices` 是交给 `build` 的值，`labels` 按相同顺序提供界面名称。方案的 `summary` 写在 manifest 中。`body_size` 的初始值用整数时只接受整数，用浮点数时接受小数。`visible_when` 控制面板显示，模板按自己的开关决定是否绘制该组件。

显式 `focus` 指定首屏字段。未指定时，最多五个字段的模板直接显示全部可见控件；字段更多时突出字号和字体，其余可见控件归入「高级选项」。

`registry.add(..., size_bindings={"voice_em": {"lead": 1}})` 用 `Track(id="lead")` 的实测字形和行位空间给 `voice_em` 建议滑杆范围。内层值表示一个控件单位对应多少轨道本地像素。跟分辨率或其他参数相关时，`size_bindings` 可用返回同一格式的函数 `(document, values) -> bindings`。同一控件绑定多轨时，先分别换回控件单位，再取最小值；缺席或无可测量唱句的轨道不参与。例如基准字号在 720p 下乘 `2/3`，轨道测得 `60` px 就建议到 `90`。

未获得测量建议时，滑杆用 `body_size(..., high=...)` 声明的范围（默认上端为初始值的两倍）。`suffix` 可标注控件单位，例如 ` px @ 1080p`。换字体或排版后，新场景显示成功时刷新建议；切换播放窗口时复用测量。输入框可接受超出建议的正字号，刷新建议也会保留当前值。发布时会保存编译器配套的 Wasm，采用快照记录编译器指纹。独立重建需使用相同编译器。

## 候选与差量修订

用 [catalog.py](scripts/catalog.py) 查询声明字段。同一模板的预设使用 `presets`。首轮需比较不同模板时，主 manifest 加入 `"alternatives": ["quiet.json", "particles.json"]`，各 manifest 提供自己的模板、参数、`title` 与 `summary`，以及相同音频、背景和时间区间。本机字体按日文、中文、中日通用和其他字体分组。字体样张默认使用对应语言的短句，区分简体和繁体，可用 `sample` 指定要看的文字。`fonts` 按字段列出候选族名、字体全名、PostScript 名或 `sans-serif` 等通用名。这些名称优先显示，其他名称也可直接预览和采用。渲染器按实际字库解析字体和缺字回退。采用快照保存评审场景使用的字体文件和字库索引，重建时按轨道复用正文字体、注音字体和缺字回退字面。

```json
{
  "sample": "気まぐれで青い海を",
  "fonts": {"font": ["FOT-TsukuMin Pro B", "Noto Serif CJK JP"]},
  "groups": {"文字": ["font", "size"], "动效": ["highlight", "stars"]}
}
```

用 `"percent_of": {"ruby_percent": "size"}` 为一个整数比例字段显示换算后的字号。基准字号 `size` 可以是整数或小数。两个字段都由模板声明，分别用 `%` 和基准字号的单位作后缀。浏览器拖动时显示四舍五入的字号，模板按相同规则应用。

收到反馈后，将 patch 交给 `revise.py`。`values` 只写本轮改动，`focus` 控制首屏细调字段。用户随时可展开其他参数或回看旧版。需要替换模板时传 `manifest` 路径，需要增添候选时传 `alternatives` 路径数组。无法继承的字段列在 `not_inherited`。模板附带的数据文件用 `compiler.resources` 指定，例如 `{"textures/star.png": "art/star.png"}`，脚本以自身所在目录为基准读取。发布、收藏和导出都会复制这些资源。

修订会继承反馈里提交的有效选值，即使这些值最初来自旧模板的默认值。若本轮改了模板脚本，提供指向新脚本的 `manifest`。若本轮要用新默认值覆盖继承值，在 patch 的 `values` 中显式填入这些值。没有网页反馈 token 时，用 `publish.py SESSION proposal.json --base N` 发布完整方案，`N` 为当前版本。

```json
{"values":{"border":7,"rate":0.5},"focus":["border","rate"],"summary":"加厚描边，减少星屑"}
```

收藏会记录方案在 `compiler.dependencies` 中声明的依赖。复用收藏时使用目标工程的 `compiler.python`；默认环境按[安装说明](../INSTALL.md)准备。

## 播放与收藏

单击画面或按空格播放、暂停。按左右方向键或点击控制栏上的 `−5s` / `+5s`，可前后跳 5 秒，
跳转后保持原来的播放或暂停状态。按 `Shift` 加左右方向键可暂停并逐帧定位，暂停时也可在画面上滚动鼠标滚轮逐帧。
按 `S` 截帧，点选或拖框后可附上意见。右侧面板可切换「样式」与「意见」分区，也可收起以放大画面。
WebGL 与原生回退共用控制栏和音频时钟。

可以在「收藏」保存当前模板和选值。下一首歌发布可编译候选后，即可将收藏「在本曲使用」。已有收藏可以改名、更新或另存。[偏好与收藏存储](../docs/preferences.md)

用收藏发起首轮时，读取 [preferences.py](scripts/preferences.py) 返回的 `templates`，把目标 ID 填到 manifest 的 `favorite`，同时提供本曲的 `clip`、`compiler.python` 和 `compiler.project`。模板脚本、资源和选值取自收藏。

### 整曲时间轴

从整曲零点开始时使用 `clip.start: 0`，填写媒体的实际 `duration` 和预览 `fps`。动态和静态方案都需要 `clip.audio` 与 `clip.background`。动态方案将带原唱的无字幕 MP4 填入 `clip.audio`，启用 `motion: true`。`clip.background` 填与预览宽高比一致的静态海报，可以用 `ffmpeg -n -ss 10 -i review.mp4 -frames:v 1 poster.jpg` 从视频抽取一帧。静态方案分别填写音频与底图。[完整方案示例](#方案文件)

`entry_frame` 是片段内从零计数的起播帧，可定位在第一次有代表性的入唱前。要更改交付帧率，从同一采用事件按所需帧率保存新快照。[验证编译环境](../docs/preferences.md#验证字幕编译环境)

已有对齐底片时，可以用 `just review-video` 生成评审副本。副本沿用工程帧率和画幅比例，通常缩至 1280×720 以内，约每 0.25 秒有一个关键帧。把 `clip.audio` 指向 `build/cache/review/review-seek.mp4` 并设置 `motion: true`。需要在清理歌曲缓存后持续回放时，把评审媒体放入 `media/` 再发布。[构建命令](../docs/project-layout.md#初始化与构建命令)

给变帧率底片单独编码时，可以加上 `-force_key_frames 'expr:gte(t,n_forced*0.25)'`。关键帧落在目标时间附近的源帧上，字幕按目标 PTS 求值。

省略 `segment_frames` 会在初始预览时编译整个预览范围；长曲（超过 8 秒）在修改参数后自动先按 2 秒窗口在浏览器 Wasm `PreparedScene` 中即时编译播放位置附近的字幕，稳定后再后台准备整曲资源。若采用显式按需分段（例如 60 fps 下 `segment_frames: 480`），浏览器 Worker 复用已加载的 `PreparedScene` 按段即时编译并预取下一段，导出采用版本时会重新编译整曲。

## 开发验证

用装有 `pytest` 的开发解释器，在 `kara-previwer/` 目录运行
`python -m pytest`。测试覆盖方案、反馈、快照、分段和导出。
前端源码、Node 测试和依赖锁位于 [studio/](../studio/README.md#构建与检查)。从 vibekara 根目录运行
`npm --prefix studio ci`、`npm --prefix studio run build` 和 `npm --prefix studio test`。
发布时同步提交 `kara_previwer/web/` 中的本地版产物。
