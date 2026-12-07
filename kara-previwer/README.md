# kara-previwer

在实际歌曲画面上评审外部 karaoke 模板。网页以音频驱动字幕，优先使用内置的 `kara_core.wasm` 在浏览器 Web Worker 内实时编译预览，保留每轮方案、播放时间、截帧和制作人的决定。

## 启动

使用[安装脚本](../INSTALL.md)打印的 CPython 3.14 解释器运行评审服务，
并用同一环境运行下文的操作脚本。服务只监听本机，发布时用 `ffprobe`
检查媒体时长和画面比例。下例使用 Linux 上的默认共享环境。

```sh
~/.vibekara/.venv/bin/python kara-previwer/scripts/serve.py
```

以上路径相对于 vibekara 仓库根目录。默认端口 18673，状态保存在 `~/.vibekara/review/`。设置 `VIBEKARA_HOME` 时用其 `review/` 子目录。也可以设置 `KARA_REVIEW_ROOT`，或使用 `--root` 和 `--port` 指定会话位置。Ctrl+C 停止服务后可于同一端口恢复。

## For AI agents

使用[评审 skill](../skills/kara-previwer/SKILL.md)制作候选和处理反馈。
用共享环境执行下列脚本。示例路径相对于仓库根目录。使用自定义目录时，为服务和会话
脚本传相同的 `--root`。自定义端口同时传给 `serve.py` 和 `create_session.py`。

```sh
python kara-previwer/scripts/create_session.py '歌名'
python kara-previwer/scripts/publish.py SESSION proposal.json --base 0
python kara-previwer/scripts/pending_events.py SESSION
python kara-previwer/scripts/claim_feedback.py SESSION FEEDBACK_UUID
python kara-previwer/scripts/revise.py SESSION patch.json --base 1 --feedback FEEDBACK_UUID
python kara-previwer/scripts/session_state.py SESSION
python kara-previwer/scripts/snapshot.py SESSION song/approved
python kara-previwer/scripts/rebuild_hook.py song/approved lyrics.hook
```

### 事件、恢复与构建

- 已绑定通知的会话由评审服务主动投递。用 `wait_for_events.py SESSION --after ID --timeout 0` 查询 ID 之后的反馈、采用和内部状态事件，第一次从 0 开始。修订发布或采用快照保存后再推进制作记录的用户事件游标。
- 续作先读会话状态。未采用时用 `pending_events.py` 查未处理的反馈，用 `wait_for_events.py --after ID --timeout 0` 查对应的事件 ID。已采用时用状态里的 `accepted` token 核对快照和实际交付文件。
- `create_session.py` 在 Codex 中会尝试绑定当前线程，服务通过本机 `codex queue --resume` 投递反馈。唤醒警告写入服务日志。旧会话可在原线程用 `connect_codex.py SESSION` 补接。隔离测试时给创建脚本传 `--no-notify`。
- 从本机 Antigravity CLI（agy）会话在歌曲项目目录运行 `create_session.py` 时，用脚本的绝对路径。脚本读取 agy 提供的会话 ID 并自动绑定，返回 `agy_conversation`。之后可以结束当前一轮。评审服务收到网页反馈或采用后，会把完整提交交给原会话继续处理。
- `snapshot.py` 保存采用版本、完整选值、模板资源和打轴数据。默认交付帧率是 60，可用 `--fps` 覆盖。相同快照可以重试。不同构建使用不同目录。`rebuild_hook.py` 从快照重建整曲 Hook，可用 `--python` 指向新的编译环境。当前会话也可以用 `export_hook.py SESSION lyrics.hook` 直接生成整曲 Hook。`kara-templater` 2.0 默认生成连续时间 Hook；使用只提供帧计数的宿主时，设置 `--fps 30000/1001` 等实际输入帧率。

已有评审可以从原 agy 会话在歌曲项目目录运行 `connect_agy.py SESSION`，也可以从终端运行 `connect_agy.py SESSION CONVERSATION_ID --workdir PROJECT_DIR`。用 `agy conversations list --sort age --limit 0` 查看本机对话 ID。一个评审会话绑定一个 Agent 会话。保持评审服务运行，提交会在服务重启后继续投递。agy 后台续跑使用已登录的账户和正常工具权限，投递失败会在服务日志里显示，并保留原事件供重试。修订是否发布或采用文件是否生成，以实际产物为准。[agy 后台权限](https://antigravity.google/docs/cli/headless/#permissions-in-headless-mode)

### 聊天确认采用

用户在聊天中明确说“没问题，导出”时，先用 `session_state.py SESSION` 核对这句话对应的版本、候选和完整 `values`。已发布方案的选值在 `revisions[version - 1]` 中，候选编号 0 指主方案，编号 1 起对应其 `directions`。如果用户确认的是某次已提交的调参，用那条反馈事件的 `version`、`direction` 和 `values`。新修订已经继承反馈时，以用户确认的新修订为准。

已有匹配的 `accepted` token 时直接保存快照。若 `accepted` 为空，可在原评审页选中已确认的版本和候选，核对控件选值后代为点击「采用这版」。使用本地 API 时，向原会话的 `POST /s/<sid>/submit` 提交同一选择。

- 确认的是已发布候选时，从该候选取 `values`、`hook`、`clip.id`，用 `clip.entry_frame`（省略时为 0）作为 `frame`。确认的是已提交的调参时，从对应反馈取 `values`、`hook`、`clip` 和 `frame`。
- 用 JSON 发送 `action: "accept"`、新 UUID `token`、核对时的会话版本 `base`、所选 `version` 和 `direction`，以及上述 `values`、`hook`、`clip` 和 `frame`。若版本冲突或响应中断，重读会话核对实际采用结果。

如果“这版”可能指多个候选，只问清所选方案。用户指的是浏览器里尚未提交的调整时，从原标签页采用以保留当前控件值；无法访问该页时，请用户在该页点「采用这版」。收到采用事件后运行 `snapshot.py SESSION song/approved`，核对 `accepted.json` 的版本、候选和完整选值，再用 `rebuild_hook.py song/approved lyrics.hook` 导出。

## 方案文件

媒体文件以片段开头为本地零点。`clip.start` 是该点在原曲中的秒数，`clip.duration` 与提供的媒体时长一致。相对路径以方案 JSON 所在目录为基准。`clip.fps` 为 1–240 的整数。
评审会话只登记 `clip.audio`、`clip.background` 和 `clip.fallback` 的源文件路径，播放和原生渲染直接读取这些文件。需要回看评审时，请保留原路径和文件内容。移走源文件后，对应媒体无法加载。
只评审片段时，可以使用 kara-templater 为相同时间窗口导出的单 MAIN pass Hook，并保留其 PTS 参数。

评审页默认使用 `kara-templater` 2.0 的连续时间 Hook，按歌曲时间渲染。播放视频时，支持视频帧回调的浏览器以最近提交给合成器的视频帧时间为参考，按媒体时钟推进两帧之间的动画。暂停跳转使用选定的时间。连续预览截帧时，批注和历史对照使用画面实际呈现的歌曲时间。批注同时保存所属帧号，供定位对应资源窗口。`clip.fps` 决定逐帧步长和原生视频回退的帧率。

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

整曲交付需要可编译方案。`compiler.project` 指向保存好的 `.nto`，`compiler.python` 填写[安装脚本](../INSTALL.md)返回的解释器路径，或复用已验证的编译环境。可选的 `compiler.offset_ms` 设置预览与交付偏移，默认 `-100`，让歌词时间提前 100 ms。`compiler.harmony_tracks` 可列出逗号分隔的和声 MIDI 渠道。服务在发布时复制可信模板、资源和工程。采用快照保留这些输入和构建规格。模板注册范例见[基础模板](../skills/vibekara-export/assets/template.py)。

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

模板通过 `register(registry)` 注册，构建函数接收 `kara_previwer.timing.TemplateSong` 和参数值，再返回 `kara_templater.Scene`。评审和整曲构建共用这个入口。已有采用快照换用渲染环境时，可给 `rebuild_hook.py` 传 `--python`。

模板可以用 `kara-templater` 的 `PaintInput` 将 WGSL 材质专用的颜色或数值绑定到同名字段。浏览器直接更新 WebGL 2 uniform，正式 Hook 在编译时使用完整选值。参与布局、字体、描边、时序或跨字段校验的参数会触发浏览器请求 `POST /s/<sid>/scene`。服务返回场景和字体资源的路径，浏览器按需加载，由 Web Worker 中的 `kara_core.wasm` 编译为 WebGL 2 资源。

浏览器端编译使用的 `kara_core.wasm` 与 `wrapper.mjs` 由 `kara-templater` wheel 自带，评审服务通过 `/s/<sid>/wasm/*` 强缓存提供，字体通过 `/s/<sid>/assets/<sha256>.font` 按内容去重缓存。浏览器不支持 WebGL 2 或纹理超限时，服务调用含 Vulkan/libplacebo 和 libvpx-vp9 的 FFmpeg 渲染所选片段，或使用 `clip.fallback` 中已提供的原生短片。

`wait_for_events.py` 与 `pending_events.py` 返回的 `session_dir` 是本机绝对路径。把它与每条批注的 `image`、`annotated` 相连即可读取原图和标记图。多个完整候选可放在 manifest 的 `presets` 数组中，每项含 `title` 和对当前方案的 `values` 覆盖。比较旧版时仍可明确采用该版，后续整曲导出沿用当时的快照。

## 标准组件选项

发布可编译模板时，评审器按轨道和导唱预设生成控件。正文和注音各有字体选择器，可搜索本机字库或直接输入名称。字号、注音比例、字距、描边和原场景中的待唱色、阴影色、扫光强度可独立调整。高级选项收起常用参数之外的设置，方案可用 `focus` 指定常用项。歌词高亮可切换连续扫色或逐音换色。使用入离场预设的轨道可选入场、离场和同行变形时长。导唱符提供扫灯、逐拍灭灯、音量柱、倒数条和数字倒数。结构化歌词标记支持切换行内和行首上下方的位置。灯号还可以选择形状。导唱可调步数和每步期望秒数，有 BPM 时自动吸附到最接近的二次幂拍长。初始选值来自模板生成的场景，编辑后的值随候选、反馈和采用快照保存。模板通过自己的参数继续控制歌曲专属效果。

正文和注音的字号由方案的编译器解释。kara-templater 的字号以每 em 的画布像素数表示。滑杆根据轨道区域、歌词长度、字距和注音比例估算建议范围。换字体即可预览，也可在滑杆旁输入任意合法正字号；实际效果以预览为准。发布时会保存编译器配套的 Wasm，采用快照记录编译器指纹。独立重建需使用相同编译器。

## 候选与差量修订

用 [catalog.py](scripts/catalog.py) 查询声明字段。同一模板的预设使用 `presets`。首轮需比较不同模板时，主 manifest 加入 `"alternatives": ["quiet.json", "particles.json"]`，各 manifest 提供自己的模板、参数、`title` 与 `summary`，以及相同音频、背景和时间区间。本机字体按日文、中文、中日通用和其他字体分组。字体样张默认使用对应语言的短句，区分简体和繁体，可用 `sample` 指定要看的文字。`fonts` 按字段列出候选族名、字体全名、PostScript 名或 `sans-serif` 等通用名。这些名称优先显示，其他名称也可直接预览和采用。渲染器按实际字库解析字体和缺字回退。采用快照保存评审场景使用的字体文件和字库索引，重建时按轨道复用正文字体、注音字体和缺字回退字面。

```json
{
  "sample": "気まぐれで青い海を",
  "fonts": {"font": ["FOT-TsukuMin Pro B", "Noto Serif CJK JP"]},
  "groups": {"文字": ["font", "size"], "动效": ["highlight", "stars"]}
}
```

用 `"percent_of": {"ruby_percent": "size"}` 为一个整数比例字段显示换算后的字号。示例中的 `ruby_percent` 和 `size` 都由模板声明，分别用 `%` 和 ` px` 作为字段后缀。浏览器拖动时显示四舍五入的字号，模板按相同规则应用。

收到反馈后，将 patch 交给 `revise.py`。`values` 只写本轮改动，`focus` 控制首屏细调字段。用户随时可展开其他参数或回看旧版。需要替换模板时传 `manifest` 路径，需要增添候选时传 `alternatives` 路径数组。无法继承的字段列在 `not_inherited`。模板附带的数据文件用 `compiler.resources` 指定，例如 `{"textures/star.png": "art/star.png"}`，脚本以自身所在目录为基准读取。发布、收藏和导出都会复制这些资源。

```json
{"values":{"border":7,"rate":0.5},"focus":["border","rate"],"summary":"加厚描边，减少星屑"}
```

## 播放与收藏

单击画面或按空格播放、暂停。左右方向键或暂停画面上的滚轮逐帧定位，`S` 截帧，点选或拖框后可附上意见。右侧面板可切换「样式」与「意见」分区，也可收起以放大画面。WebGL 与原生回退共用控制栏和音频时钟。

可以在「收藏」保存当前模板和选值。下一首歌发布可编译候选后，即可将收藏「在本曲使用」。已有收藏可以改名、更新或另存。[偏好与收藏存储](../docs/preferences.md)

用收藏发起首轮时，读取 [preferences.py](scripts/preferences.py) 返回的 `templates`，把目标 ID 填到 manifest 的 `favorite`，同时提供本曲的 `clip`、`compiler.python` 和 `compiler.project`。模板脚本、资源和选值取自收藏。

### 整曲时间轴

从整曲零点开始时使用 `clip.start: 0`，填写媒体的实际 `duration` 和预览 `fps`。动态和静态方案都需要 `clip.audio` 与 `clip.background`。动态方案将带原唱的无字幕 MP4 填入 `clip.audio`，启用 `motion: true`。`clip.background` 填与预览宽高比一致的静态海报，可以用 `ffmpeg -n -ss 10 -i review.mp4 -frames:v 1 poster.jpg` 从视频抽取一帧。静态方案分别填写音频与底图。[完整方案示例](#方案文件)

`entry_frame` 是片段内从零计数的起播帧，可定位在第一次有代表性的入唱前。要更改交付帧率，从同一采用事件按所需帧率保存新快照。[验证编译环境](../docs/preferences.md#验证字幕编译环境)

如果正在编码供反复拖动评审的 H.264 预览视频，可以在 FFmpeg 编码命令里加上 `-force_key_frames 'expr:gte(t,n_forced*0.25)'`，让每次随机跳转只需从较近的关键帧开始解码。对变帧率视频，实际关键帧落在相应时间点附近的源帧上。这个选项只影响预览视频的编码，字幕仍按目标 PTS 求值。

已有对齐的 H.264/AAC MP4 时，如果频繁跨段跳转仍有明显等待，可以生成一份每帧都能独立解码的评审副本。下面的命令保留变帧率画面的时间间隔，复制第一条音轨，并将副本写入新文件：

```sh
ffmpeg -n -i aligned.mp4 -map 0:v:0 -map 0:a:0 \
  -c:v libx264 -preset veryfast -crf 20 -g 1 -fps_mode passthrough -enc_time_base demux \
  -c:a copy -movflags +faststart review-seek.mp4
```

将 `clip.audio` 指向副本并启用 `motion: true`。副本会占用更多空间，最终压制继续使用原视频。

省略 `segment_frames` 会在初始预览时编译整个预览范围；长曲（超过 8 秒）在修改参数后自动先按 2 秒窗口在浏览器 Wasm `PreparedScene` 中即时编译播放位置附近的字幕，稳定后再后台准备整曲资源。若采用显式按需分段（例如 60 fps 下 `segment_frames: 480`），浏览器 Worker 复用已加载的 `PreparedScene` 按段即时编译并预取下一段，导出采用版本时会重新编译整曲。

## 开发验证

用装有 `pytest` 的开发解释器，在 `kara-previwer/` 目录运行
`python -m pytest`。测试覆盖方案、反馈、快照、分段和导出。

前端需要 Node.js 20.19+（20.x）或 22.12+。从 `kara-previwer/` 运行
`npm ci` 和 `npm run build`，将结果写入 `kara_previwer/web/`。
发布源码改动时同步检查提交的静态产物。
