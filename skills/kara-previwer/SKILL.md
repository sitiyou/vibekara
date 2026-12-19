---
name: kara-previwer
description: 在浏览器交给用户审核首次制作或修改的 karaoke 字幕，支持比较、调参、截帧反馈和采用快照。
---

# 评审外部模板

使用已保存的 `.nto` 和对齐后的媒体提交样式审核。首次设计或大改演出风格前，先确认已完成[作品解构](../../docs/song-analysis.md)（写入 `records/analysis.md`），再读[特效设计指南](../../docs/effect-design.md)、[字体选型指南](../../docs/typography.md)与[首轮设计](../../docs/first-review.md)制定视听映射简表，并用 `kara-templater` 作者指南核对实现。评审和整曲导出复用同一个 `Scene` 构建函数。默认提前 100 ms，给观众留出看到歌词提示并反应的时间。回放后需要微调时，在方案中设置 `compiler.offset_ms`，并记录导出时使用的同一值。后续需要整曲交付时，从第一版起就用 `register(registry)` 注册可编译模板，并在方案中填写 `compiler.project`。[可运行模板](../vibekara-export/assets/template.py) · [方案格式](../../kara-previwer/README.md#方案文件)

只评审现成片段时，用 `hook` 指向匹配时间窗且保留 `PTS` 的预编译 `.hook`，省略 `compiler`，直接使用下文的发布和反馈流程。该方案可播放、逐帧、截帧和提交意见；调参、采用快照和整曲重建需可编译方案。

复用旧方案或升级排版库时，核对 `compiler.python` 实际加载的本地库、评审页请求的 Wasm 与导出环境。不同构建可能共用版本号。遇到字形挤碰，比较正文和注音的字形原点，并在同一唱点核对浏览器与导出帧。行框与字形边界都可能相同，绘制位置仍有差异。

首次缺少环境时，按[安装教程](../../INSTALL.md)配置共享 uv 环境，并将返回的解释器填入 `compiler.python`。

评审模板通过 `register(registry)` 注册 `build(song, values) -> Scene`，其中 `song` 是从本曲 `.nto` 加载的 `kara_templater.Document`。用 `compiler.python` 运行 `render_hook.py SONG.nto candidate.hook --script TEMPLATE.py --template ID` 即可单独试编候选。用 MIDI 通道选择器分轨，颜色通道由各计时片段携带。 [试编脚本](../vibekara-export/assets/render_hook.py) · [试编与布局检查](../../docs/first-review.md#试编与布局检查) · [导唱预设](../../deps/kara-templater/docs/guides/text-and-cues.md) · [矢量导唱示例](../../deps/kara-templater/examples/paw_countdown.py)

在 `register` 中用稳定的参数名声明控件。用 `body_size` 开放字号滑杆和正字号输入，`font_family` 开放本机字体搜索和自由输入。导唱可开放步数和每步期望秒数，有 BPM 时自动吸附到最接近的二次幂拍长。预览和采用快照使用相同选值。`build` 先应用排版参数，再测量字形、定位自绘效果。

首轮默认发布一套完整主案。同模板内可逆的机制切换优先用 `Field` 的 `choice`，用 `ReviewField(visible_when=...)` 显示相关参数，把切换项放进 `focus`。在 `build` 中按选值实现分支。用 `presets` 联动多项或恢复发布推荐值（`"values": {}`），提醒用户预设会重置未提交的手调。仅构建逻辑不同或方案互斥时用 `alternatives`，先比较共用同一份 `.nto`、偏移、媒体与时间窗的短片。[控件示例](../../docs/first-review.md#组织评审控件)

整曲评审把起播点设在有代表性的入唱前，有对齐的 MV 或故事板时，`clip.audio` 填带原唱的无字幕 MP4，设置 `motion: true`，并在 `clip.background` 填同画幅的静态海报。评审直接读取这些源文件，保留原路径供回看。指定片段时只发布对应时间范围。
[首轮设计](../../docs/first-review.md) · [时间轴](../../kara-previwer/README.md#整曲时间轴)

## 发布、反馈与采用

会话链接直接打开 [Vibekara Studio](../../studio/README.md#在本地评审)。评审意见由后台保存并交给绑定的外部 Agent。用户提供静态版工程时，先[导入到新目录](../../studio/README.md#将浏览器工程交给后台)，检查模板来源、歌词、字体和媒体后再发布可信方案。

用 Python 直接运行[评审脚本](../../kara-previwer/README.md#for-ai-agents)。用相同的 root 和 port 启动 `serve.py` 和 `create_session.py`，再用 `publish.py SESSION proposal.json --base 0` 发布。在 agy 里从歌曲项目目录用脚本的绝对路径创建会话。打开会话验证画面、音频和字幕后，发给用户会话链接及起播位置。确认创建结果里的 `codex_thread` 或 `agy_conversation`，保留评审服务供用户提交。已绑定时，服务会在收到网页提交后续接原线程。需要补接或手动恢复时，见[会话事件说明](../../kara-previwer/README.md#事件恢复与构建)。

- 按通知中的事件 ID 和 token 处理本次反馈。通知只有摘要时，用 `wait_for_events.py SESSION --after CURSOR --timeout 0` 从上次已处理的 ID 读取，或用 `pending_events.py` 读取待处理提交（含所选方向、当前参数值、截帧批注与文字意见）。用 `claim_feedback.py SESSION TOKEN` 标记处理中，再用 `revise.py SESSION patch.json --base BASE --feedback TOKEN` 发布修订。优先用事件的 `base`，早期事件只有 `version`。修改模板脚本时，在 patch 中填指向新脚本的 `manifest`。修订继承反馈提交的有效选值。如要用新默认值覆盖继承值，将本轮改动的字段填入 patch 的 `values`。
- 没有网页反馈 token 时，用 `publish.py SESSION proposal.json --base N` 发布完整新方案，`N` 为当前版本。服务使用自定义端口时，发布和修订也传对应的 `--port`。若命令提示服务代码版本不同，从当前 checkout 重启服务后打开评审链接验证。
- 用户在聊天中确认某版并要求导出时，先读 `session_state.py SESSION`。若 `accepted` 为空，在 Codex 中用 `accept_from_chat.py SESSION --base BASE --version VERSION --direction INDEX` 记录采用，避免向本线程重复发送通知。采用已提交的调参时加 `--feedback TOKEN`。详见[聊天确认采用](../../kara-previwer/README.md#聊天确认采用)。若已有采用事件，核对是否与本次确认一致。
- 对含 `compiler` 的可编译方案，从事件流读到「采用这版」后运行 `snapshot.py SESSION APPROVED`。新工程主版默认保存到 `approved/`，附加版本保存到 `versions/<slug>/approved/`。核对版本、候选编号和 token 与采用事件一致。快照保留完整选值、模板和打轴输入。有指定交付帧率时传 `--fps`。在 `production.md` 记录采用来源（网页或聊天）、事件 ID、版本、候选、token 和快照位置，再交给导出阶段。
- 续作先运行 `session_state.py`。可编译方案已有采用时核对快照。未采用时用 `pending_events.py` 查待处理事件，从本地最后处理的用户事件继续。只有反馈修订发布或采用输入保存后才记录对应事件 ID。已有处理结果时按 token 复用。将会话位置、游标和已有的采用快照写入 `production.md` 的评审段。

评审服务在临时目录保存编译和预渲染的派生文件。歌曲工程内可重建的评审辅助文件放在 `build/cache/review/`，需要长期回放的媒体放在 `media/`。[评审存储](../../kara-previwer/README.md#评审存储) · [项目布局规范](../../docs/project-layout.md)
