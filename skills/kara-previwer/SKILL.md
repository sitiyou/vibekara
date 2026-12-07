---
name: kara-previwer
description: 在浏览器交给用户审核首次制作或修改的 karaoke 字幕，支持比较、调参、截帧反馈和采用快照。
---

# 评审外部模板

使用已保存的 `.nto` 和对齐后的媒体提交样式审核。模板设计参见 `kara-templater` 作者指南。评审和整曲导出复用同一个 `Scene` 构建函数，默认统一使用 `offset_ms: -100`，让歌词时间提前 100 ms。用户指定偏移时，两个阶段采用同一值。后续需要整曲交付时，从第一版起就用 `register(registry)` 注册可编译模板，并在方案中填写 `compiler.project`。[可运行模板](../vibekara-export/assets/template.py) · [方案格式](../../kara-previwer/README.md#方案文件)

优先沿用已验证的编译环境。首次缺少环境时，按[安装教程](../../INSTALL.md)配置共享 uv 环境，并将返回的解释器填入 `compiler.python`。

评审模板通过 `register(registry)` 注册 `build(song, values) -> Scene`，其中 `song` 是从本曲 `.nto` 加载的 `TemplateSong`。用 `compiler.python` 运行 [render_hook.py](../vibekara-export/assets/render_hook.py) `SONG.nto candidate.hook --script TEMPLATE.py --template ID` 即可单独试编候选。要查看布局或只渲染几句，见[试编与布局检查](../../docs/first-review.md#试编与布局检查)。写段首导唱或自绘图形时，分别从[导唱预设](../../deps/kara-templater/docs/guides/text-and-cues.md)和[矢量导唱示例](../../deps/kara-templater/examples/paw_countdown.py)取相应用法。

可编译模板发布时，评审器自动读取各歌词轨的正文、注音、高亮、入离场和导唱组件，为它们生成调参控件。导唱可调步数和每步期望秒数，有 BPM 时自动吸附到最接近的二次幂拍长。预览候选或保存快照时沿用面板选值。可用 `focus` 指定常用项，其余字段可在高级选项中调整。字体支持搜索本机字库和自由输入。模板只指定正文字号的初始值。字号滑杆按歌词长度和轨道区域即时估算范围，可直接输入其他正字号。以预览检查长句与密集注音。花印、钟面等依赖字形位置的自绘效果，在模板的 `build` 中先将排版参数传入轨道，再用布局结果定位。

首轮默认发布一个完整打磨的主方案。方向开放时，在发评审链接时附上简短的备选构想，需要看实际动效时可加短片段。用户要求比较多套完整方案时，候选共用同一份 `.nto`、媒体和时间区间。整曲评审把起播点设在有代表性的入唱前，有对齐的 MV
或故事板时，`clip.audio` 填带原唱的无字幕 MP4，设置 `motion: true`，并在 `clip.background` 填同画幅的静态海报。评审直接读取这些源文件，保留原路径供回看。指定片段时只发布对应时间范围。
[首轮设计](../../docs/first-review.md) · [时间轴](../../kara-previwer/README.md#整曲时间轴)

## 发布、反馈与采用

用 Python 直接运行[评审脚本](../../kara-previwer/README.md#for-ai-agents)。用相同的 root 和 port 启动 `serve.py` 和 `create_session.py`，再用 `publish.py SESSION proposal.json --base 0` 发布。在 agy 里从歌曲项目目录用脚本的绝对路径创建会话。打开会话验证画面、音频和字幕后，发给用户会话链接及起播位置。确认创建结果里的 `codex_thread` 或 `agy_conversation`，保留评审服务供用户提交。已绑定时，服务会在收到网页提交后续接原线程。需要补接或手动恢复时，见[会话事件说明](../../kara-previwer/README.md#事件恢复与构建)。

- 按通知中的事件 ID 和 token 处理本次反馈。通知只有摘要时，用 `wait_for_events.py SESSION --after CURSOR --timeout 0` 从上次已处理的 ID 读取，或用 `pending_events.py` 读取待处理提交（含所选方向、当前参数值、截帧批注与文字意见）。用 `claim_feedback.py SESSION TOKEN` 标记处理中，再用 `revise.py SESSION patch.json --base BASE --feedback TOKEN` 发布修订。优先用事件的 `base`，早期事件只有 `version`。更换模板时，在 patch 中填 `manifest`。
- 用户在聊天中确认某版并要求导出时，先读 `session_state.py SESSION`。若 `accepted` 为空，按[聊天确认采用](../../kara-previwer/README.md#聊天确认采用)把已确认的版本、候选和完整选值提交到同一会话。若已有采用事件，核对是否与本次确认一致。
- 从事件流读到「采用这版」后运行 `snapshot.py SESSION APPROVED`，其中 `APPROVED` 为输出目录。核对返回的版本、候选编号和 token 与采用事件一致。快照保留实际使用的参数值、模板和打轴输入。有指定交付帧率时，给 `snapshot.py` 加 `--fps`。将 `production.md` 的评审状态更新为已采用，记录采用来源（网页或聊天）、事件 ID、版本、候选、token 和快照位置，再交给导出阶段。
- 续作先运行 `session_state.py`。已有采用时核对快照。未采用时用 `pending_events.py` 查待处理事件，从本地最后处理的用户事件继续。只有反馈修订发布或采用输入保存后才记录对应事件 ID。已有处理结果时按 token 复用。将会话位置、游标和采用快照写入 `production.md` 的评审段。
