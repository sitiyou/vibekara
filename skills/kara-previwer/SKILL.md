---
name: kara-previwer
description: 在浏览器交给用户审核首次制作或修改的 karaoke 字幕，支持比较、调参、截帧反馈和采用快照。
---

# 评审外部模板

使用已保存的 `.nto` 和对齐后的媒体提交样式审核。模板设计参见 `kara-templater` 作者指南。评审和整曲导出复用同一个 `Scene` 构建函数，默认统一使用 `offset_ms: -100`（提前 100 ms 显示扫色，保证预览与成片所见即所得；仅在用户明确指定其他偏移时覆盖）。后续需要整曲交付时，从第一版起就用 `register(registry)` 注册可编译模板，并在方案中填写 `compiler.project`。[可运行模板](../vibekara-export/assets/template.py) · [方案格式](../../kara-previwer/README.md#方案文件)

优先沿用已验证的编译环境。首次缺少环境时，按[安装教程](../../INSTALL.md)配置共享 uv 环境，并将返回的解释器填入 `compiler.python`。

首轮多方向比选为**可选项**，而非强制流程：

- **方向开放时**：用同一份 `.nto` 和对齐媒体发布 2–3 套有明显视觉差异的候选（通过主 manifest 的 `alternatives`），每套写清 `title` 与 `summary`，方便用户在顶部或「样式」面板同一时刻切换对比。
- **用户已有明确方向或要求定制细节特效时**：可直接提交 1 套主打定制模板（或 2–3 套聚焦候选），暴露字体、独立字号、描边、配色、WGSL 材质强度等关键细调参数；用户已指定收藏或效果时，直接围绕指定方案制作。拿不准用户偏好时可先简短询问。

各方案沿用默认的双行左右交替布局，用户主动要求时再调整。[首轮方案、导唱符和验收](../../docs/first-review.md)

整曲评审默认提供可拖动时间轴，把起播位置设在代表性入唱前，便于核对注音和换行。有对齐的 MV 或故事板时使用带原唱音轨的无字幕 MP4，由评审器实时叠字幕。指定片段时只发布对应时间范围。比较多个候选时共用媒体和时间区间，写清可见差异并核对字体候选（由 `kara-templater` 内置的 `fontdb` 校验）。查询声明字段用 [catalog.py](../../kara-previwer/scripts/catalog.py)。[画面与时间轴](../../kara-previwer/README.md#整曲时间轴) · [复用收藏](../../kara-previwer/README.md#播放与收藏)

评审页实时预览优先由浏览器 Web Worker 加载随 `kara-templater` 分发的 `kara_core.wasm` 编译渲染，调参和拖动无需等待服务端全量编译；绑定 `PaintInput` 的 WGSL 材质参数可直接实时更新 GPU uniform。

## 发布、反馈与采用

用 Python 直接运行[评审脚本](../../kara-previwer/README.md#for-ai-agents)。用相同的 root 和 port 启动 `serve.py` 和 `create_session.py`，再用 `publish.py SESSION proposal.json --base 0` 发布。打开会话验证画面、音频和字幕后，发给用户会话链接及起播位置。保留会话供用户反馈或采用，确认线程通知是否已绑定。用户要求持续处理或等待采用时，按[会话事件说明](../../kara-previwer/README.md#事件恢复与构建)持续收取事件。

- 用 `wait_for_events.py` 或 `pending_events.py` 读取用户提交的反馈事件（含所选方向、当前参数值、截帧批注与文字意见）。用 `claim_feedback.py SESSION TOKEN` 标记处理中，再用 `revise.py SESSION patch.json --base BASE --feedback TOKEN` 发布修订。优先用事件的 `base`，早期事件只有 `version`。更换模板时，在 patch 中填 `manifest`。
- 从事件流读到「采用这版」后运行 `snapshot.py SESSION APPROVED`，其中 `APPROVED` 为输出目录。核对返回的版本、候选编号和 token 与采用事件一致。快照保留实际使用的参数值、模板和打轴输入。有指定交付帧率时，给 `snapshot.py` 加 `--fps`。把快照和输出要求交给导出阶段。
- 续作先运行 `session_state.py`。已有采用时核对快照。未采用时用 `pending_events.py` 查待处理事件，从本地最后处理的用户事件继续。只有反馈修订发布或采用输入保存后才记录对应事件 ID。已有处理结果时按 token 复用。将会话位置、游标和采用快照写入 `production.md` 的评审段。
