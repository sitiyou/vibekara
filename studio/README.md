# Vibekara Studio

在同一个工作台打开本地歌曲目录或浏览器草稿。日常调参、改代码和预览无需创建评审会话。正式评审与采用快照沿用 [kara-previwer](../kara-previwer/README.md)。

## 打开歌曲目录

开发环境先按[构建与检查](#构建与检查)生成 `studio/dist/`。从 vibekara 仓库根目录运行以下命令，或在使用新版 justfile 的歌曲目录运行 `just studio`。

```sh
.venv/bin/python scripts/studio.py "/path/to/song"
```

服务仅监听回环地址，默认打开浏览器。`--no-open` 只打印链接，`--port` 指定端口。链接含工程访问凭据，请留在本机。停止服务后旧链接失效。打开已有目录不会新建歌曲工程。

1. 工程需要 `song.nto`。可添加 `template.py`、`media/origin.wav`、`media/offvocal.wav`、`media/cover.png`、`media/clean.mp4` 和 `fonts/` 下的 TTF、OTF、TTC。工作台读取实际文件，跳过符号链接并在工程栏提示。素材列表在启动时扫描。选择 MV 时使用视频自己的音轨。
2. 左侧切换工程、样式、模板、历史和协作。没有模板时从内置基础模板开始，首次保存才写入。工程字体会在浏览器注册。已保存的内置 basic 模板与内置源码完全相同、指定了字体并带有工程字体时会自动预览。自定义模板只在你主动编译或导出时执行。**只运行可信脚本**，Pyodide 脚本可以访问网络和同源工程接口。本地编辑使用同一浏览器运行时，当前支持单文件 Python 模板。
3. Ctrl+S 或 ⌘S 保存 `template.py` 和 `.studio/project.json`。修改前的版本进入 `.studio/history/`。设置只用于 Studio，保存不修改 `song.nto`、justfile 或已采用的快照。外部变动会阻止旧草稿覆盖文件。先与磁盘比较，载入后可在历史中找回切换前的草稿。历史版本只恢复模板和设置，沿用当前歌词。
4. 选择「协作」可提交工程意见。先保存并编译，使用相机截帧、打点或框选。意见连同当时的源码、参数、歌词和截图保存在 `.studio/feedback/<ID>.json`。当前工程意见供外部 Agent 从目录读取，不自动发送通知。请勿公开含私有媒体截图或歌词的工程档案。

### 外部 Agent 返回修改

根据用户指定的反馈记录生成一份新的 Python 文件，保留原始 `template.py`。从仓库根目录执行下列命令，使用反馈文件名中的数字 ID。

```sh
.venv/bin/python scripts/studio.py "/path/to/song" --feedback ID --suggest "/path/to/proposed.py" --title "降低扫光亮度"
```

工作台会显示待检查修改。比较源码后点击「载入草稿」，再编译并保存。建议只替换源码，当前参数和打轴保留。基准有变化时检查差异，当前只支持整份源码载入。「移出待办」将建议归档。此流程不调用模型。

### 进入正式评审

检查已保存的源码，确认可由本机 Python 执行，再运行以下命令。发布要求单文件注册模板、整数帧率、唯一的原唱和封面，所需字体须已安装在本机。

```sh
.venv/bin/python scripts/studio.py "/path/to/song" --publish
```

这会新建会话、冻结当前版本并启动正式评审服务。在「协作」打开正式评审。之后保存草稿不会改变已发布版本。再次打开时用 `--session SESSION_ID` 替代 `--publish`。指定 `--review-port PORT` 可连接已在同一评审根目录运行的服务。随 Studio 启动的评审服务只负责本地评审，需要自动通知时使用已绑定的独立服务。

## 时间轴与对照

- 导入 `.nto` 即可查看钢琴卷帘和分句歌词，无需先运行模板。琴键按当前窗口音域排列，音符按通道着色，竖线标示节拍。音符和歌词使用 Namioto 原始录音时间，按通道固定行位。没有分配音符的读音在下方单独标记，字幕偏移只影响画面和导出。悬停可看音高、读音和起止时间。歌词映射失败时保留音符并提示原因。
- 点读音定位到对应的音符起点，用上一句、下一句跳至句首。开启「循环这句」后播放可反复查看当前句。拖动时间尺或音符区定位，使用加减号缩放。多声部重叠时分行展示。时间轴只读，修改音符与歌词请回到 Namioto。ASS 和结构化 JSON 使用歌词轨，没有音符的素材不生成模拟波形。
- 拖动进度条或时间轴时临时暂停，字幕预览最多为 640×360。视频画面会间隔更新，快速拖动时可能短暂落后于播放头。松手后按最终位置精确定位，恢复原来的播放或暂停状态。暂停检查和截帧仍用原始分辨率。
- 评审页时间尺上的菱形打开历史截帧。调整参数后可在同一歌曲时间切换 A（候选原样）和 B（当前调整），回到 B 再提交或采用。静态版的 A 是上一次成功预览，B 是当前预览，两次预览的起点和时长一致时可对照。编译失败保留并标明上次成功画面。
- 写模板时，宽屏左侧为代码，右侧为预览。其他布局把参数或意见放在右侧。拖动竖线调整宽度，专注模式隐藏侧栏和时间轴，按 Esc 恢复。

## 在本地评审

按[启动说明](../kara-previwer/README.md#启动)运行服务，使用原有的会话链接。已发布的方案、候选、评审记录和快照都沿用原来的存储。旧会话无需转换。评审服务只在本机回环地址监听。

1. 在「样式」里选择版本和候选，调整模板开放的参数。空格播放，左右方向键跳转五秒，配合 Shift 逐帧定位。
2. 按 S 截取当前画面，点击打点或拖框标记，填写本帧意见，再点「加入本轮意见」。可重复截取不同帧。
3. 在「意见」里补充文字，点「提交修改意见」。后台保存本轮参数、截图和意见，按[已绑定的会话](../kara-previwer/README.md#事件恢复与构建)通知外部 Agent。未绑定时可用脚本读取待处理事件。页面会加载新发布的修订。服务断开时保留页面和未提交文字，重新连接前暂停提交。
4. 核对无误才点「采用这版」。交付仍使用原来的采用记录、快照和整曲重建脚本。只读 Hook 不能生成可编译快照。

## 在浏览器创作

静态版没有本地服务权限。通过下文的静态构建启动，或将整份 `dist/` 部署到单独的 HTTPS 站点。不要和带有凭据的服务共用来源。**仅编译和导出你信任的脚本**，Pyodide Worker 能访问网络和同源资源。打开工程和导入脚本不会执行 Python。

1. 选择 UTF-8 的 Namioto 工程、ASS 或结构化歌词 JSON。可用「使用示例」试播，时间轴会显示两句英文和八个音符。默认只对 NTO 提前 100 ms。可以另选音频或视频。
2. 导入 TTF、OTF 或 TTC，也可在支持本机字体的浏览器中授权选择。首个字体会填入尚未设置的字体参数。可修改参数名或清空以关闭自动填写。固定字体须自行注册同名字体，重名时用 PostScript 名。
3. 「模板」使用 CodeMirror 编辑 Python。默认模板 ID 为 `basic`。导入评审模板时填写 `register(registry)` 注册的 ID。也可从 kara-templater 文档下载自包含的 Python 文件，先选导入类型再导入。选择 `build(song)` 会追加可检查的注册函数，ID 为 `example`。固定演示调用 `build()`，不读取歌词。外部依赖和字体不会随脚本自动安装。
4. 检查代码后点「编译预览」。在「样式」调参，材质参数直接更新，其他控件触发重编。编辑源码和一般 JSON 参数后手动重新编译。预览窗口使用原曲秒数，下载 Hook 时会重新编译。重置运行环境会终止 Worker 并清除字体。
5. 离开前点「保存工程」。下载的 `project.studio.json` 包含模板、歌词、参数及编译设置，上限 32 MiB。打开工程后重新关联媒体和字体。保存时也会写入当前浏览器来源的 IndexedDB 历史。刷新后可从「历史」载入，未保存的修改会丢失。

## 将浏览器工程交给后台

使用包含 `.nto` 的单文件注册模板和整数帧率。补字字体列表、固定演示、ASS 和普通 JSON 歌词不能直接转入整曲评审。在 vibekara 根目录用评审所用的 Python 运行以下命令。

```sh
python kara-previwer/scripts/import_studio.py project.studio.json song-draft \
  --audio media/origin.wav --background media/cover.png
```

导入只向新目录写入 `template.py`、`song.nto` 和 `proposal.json`，不会执行模板或覆盖已有目录。媒体保留源路径。按 1920×1080 和完整录音生成方案，浏览器的起点作为起播位置，终点仅用于浏览器片段预览。提供 16∶9 海报，动态背景可使用带原唱的 MP4 或 WebM。检查本机字体和脚本内容，确认可信后按[发布流程](../kara-previwer/README.md#for-ai-agents)提交 `song-draft/proposal.json`。已有歌曲工程继续使用原来的发布流程。

## 构建与检查

从 vibekara 根目录使用 Node.js 22.12+ 和共享 Python 环境。两条构建命令只打包各自的工作区。评审页面不会加载 Pyodide 或网页模板编辑器，静态版不会请求评审接口。

```sh
npm --prefix studio ci
npm --prefix studio run build
npm --prefix studio test
```

本地版产物写入 `kara-previwer/kara_previwer/web/`，随仓库提交。静态版需同级的 kara-templater 和 Namioto 源码，确保共享环境能导入这两个 checkout。

```sh
(cd ../kara-templater && uv run --no-sync python -m tools.build_wasm)
PATH="$PWD/.venv/bin:$PATH" npm --prefix studio run build:web
python -m http.server 18763 --bind 127.0.0.1 --directory studio/dist
```

在 <http://127.0.0.1:18763/> 试用。浏览器检查使用无头 Chromium，默认路径为 `/usr/bin/chromium`，可用 `CHROMIUM` 指定。先运行静态检查生成测试工程，再用该工程进行本地评审检查。需要 FFmpeg、ffprobe、DejaVu Sans 和已构建的本机编译器。

```sh
npm --prefix studio run test:web
npm --prefix studio run test:project
npm --prefix studio run test:review
```

`LOCAL_FONTS=1 STRESS=1 npm --prefix studio run test:web` 仅为临时测试来源预授权本机字体，并连续切换字体和字号。评审测试使用临时目录与随机端口，禁用通知绑定，验证断线重连、批注、后台修订、采用和整曲 Hook 重建。可设置 `PYTHON` 为共享解释器的绝对路径。
