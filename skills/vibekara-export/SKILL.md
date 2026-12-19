---
name: vibekara-export
description: 从 Namioto 工程和模板或评审采用快照构建整曲 Hook，并按请求合成原唱、伴奏或可视化视频。
---

# 构建整曲 Hook 与视频

按请求决定只交付 Hook 还是继续合成视频。默认视频规格为 **1920×1080、60 fps**。用户指定时采用目标规格。视频合成时按交付帧率设置 FFmpeg，设计画布的比例应与 Hook 所叠加的画面一致。遵循[项目布局规范](../../docs/project-layout.md)的新工程优先通过根目录 `justfile`（或直接调用 `scripts/project_build.py`）执行增量构建、样张、核验与 `dist/SHA256SUMS`，成片统一输出至 `dist/`（多版本至 `dist/versions/<slug>/`），内部文件名不带歌名。

样式评审采用后，从快照重建整曲 Hook。用户在聊天里确认评审版时，也先由评审阶段[记录采用并保存快照](../../kara-previwer/README.md#聊天确认采用)，使导出沿用所选候选、参数和字体。预览与交付可以按各自的帧率编译。[整曲工作流](../vibekara/SKILL.md#从素材到交付)

复用工程或采用快照指定的编译环境。重建会核对编译器指纹。首次缺少环境时，按[安装教程](../../INSTALL.md)配置共享 uv 环境。评审与导出都应加载同一份 Namioto 和 kara-templater。[验证编译环境](../../docs/preferences.md#验证字幕编译环境)

| 已有输入 | 构建方式 |
| --- | --- |
| `.nto`，使用基础样式 | 用装有 Namioto 和 kara-templater 的 Python 运行 [`render_hook.py`](assets/render_hook.py) `SONG.nto lyrics.hook`。 |
| `.nto` 和指定设计 | 调用 `kara_previwer.timing.load_nto()`，将返回的 `Document` 交给模板。模板定义样式、轨道和特效。已注册的模板可用 `--script TEMPLATE.py --template ID` 构建整曲。 [从 Python 直接导出](../../README.md#工作流与组件) |
| 已采用快照 | 用 Python 运行 [rebuild_hook.py](../../kara-previwer/scripts/rebuild_hook.py) `APPROVED lyrics.hook`。重建沿用快照帧率，换解释器时加 `--python`。有采用事件但缺快照时，由评审阶段补齐。 |

Hook 优先使用宿主提供的 PTS。只有帧计数时，`--fps` 必须与进入滤镜的视频恒定帧率一致，例如 `--fps 30000/1001`。

直接构建用 `--fps` 覆盖默认帧率。默认字幕提前 100 ms（`--offset-ms -100`），给观众留出看到歌词提示并反应的时间。沿用本曲评审确认的偏移。如果更改过该值，把同一数值写入 `justfile` 的 `offset`，或直接调用构建脚本时传 `--offset-ms`。声部的分轨和摆放由模板决定，基础模板可用 `--set harmony_channels=1,2` 指定顶部声部。采用方案改变交付帧率时，从同一采用事件保存对应帧率的新快照，然后重建。回放抽查首次入唱、声部交接、换行和实际字体覆盖。

自定义导出见 README 的「进阶：从 Python 直接导出」。[工作流与组件](../../README.md#工作流与组件)

## 合成与续作

用现有歌曲构建入口，或按 kara-templater 的 [快速入门与 Hook 播放指南](https://github.com/sitiyou/python-kara-templater/blob/main/docs/getting-started.md) 使用 FFmpeg 的 Vulkan/libplacebo 叠加。视频沿用原曲零点和对齐的原始素材。先生成目标帧率和画幅的画面，再叠加 Hook。只有音频时，优先用已确认的封面。用户未指定画面且无可用封面时，可用匹配画布比例的中性底色。

低清动画可先试 2× Adore 超分。优先用 ONNX Runtime，NVIDIA 显卡选 CUDA，其他兼容显卡可选 WebGPU。需要更高吞吐时，可比较本机的 PyTorch GPU 后端。[超分用法](../../docs/media.md#2-adore-超分)

默认 60 fps 交付可用 FFmpeg 的 `fps=60` 通过重复或丢弃帧来准备底片。需要生成中间画面时，再选用运动补偿插帧并检查切镜和停格。处理后的画面沿用歌曲的音画对齐量，验收后再叠加 Hook。[插帧用法](../../docs/media.md#插帧与交付帧率)

### 用 FFmpeg 生成指定时间的样张

已有带字幕的成片时，直接从成片截帧。用原始画面和 Hook 出样张时，FFmpeg 的 `-ss` 负责定位画面，`setpts` 只改视频帧的时间戳。FFmpeg 的 libplacebo 滤镜不会把帧时间戳传给 Hook 的同名 `PTS` 参数。挂整曲 Hook 从中途开始渲染，字幕会从歌曲开头按帧计时。

用当前模板或采用快照构建 `scene`，把目标帧的原曲时间作为窗口起点，帧率设为进入滤镜的实际恒定帧率。以下示例从已对齐的 60 fps 画面抽取 12 秒的帧。

```python
from pathlib import Path

t, fps = 12.0, 60
with scene.prepare() as prepared:
    Path("sample.hook").write_bytes(prepared.export_hook(start=t, end=t + 1 / fps, fps=fps))
```

```sh
ffmpeg -n -init_hw_device vulkan=vk -filter_hw_device vk -ss 12 -i aligned.mp4 \
  -vf 'libplacebo=custom_shader_path=sample.hook:format=rgb24' -frames:v 1 sample.png
```

### 默认用 GPU 编码视频

合成新画面时默认用本机可用的 H.264 硬件编码器。复用歌曲脚本时也检查 `-c:v`。libplacebo 负责画字幕，视频编码器单独选择。已有成片只需更换音轨时继续用 `-c:v copy`。

下面均从歌曲目录运行，假设 `aligned.mp4` 已按目标画幅和帧率准备好，`original.flac` 为对齐的原唱，`lyrics.hook` 为整曲字幕。示例输出 SDR BT.709；沿用工程已确认的色彩设置。可先在输出文件名前加 `-t 3` 并另存短片，验证本机驱动和 FFmpeg 能完成合成及编码。

**Linux · Intel / AMD（VAAPI）**　按目标 GPU 选择 `/dev/dri/renderD*`。把 libplacebo 的 NV12 输出上传到选定的 VAAPI 设备。

```sh
ffmpeg -n -init_hw_device vaapi=enc:/dev/dri/renderD128 -filter_hw_device enc -i aligned.mp4 -i original.flac -map 0:v:0 -map 1:a:0 -vf "libplacebo=custom_shader_path=lyrics.hook:colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv:format=nv12,format=nv12,hwupload" -c:v h264_vaapi -qp 20 -c:a aac -b:a 320k -movflags +faststart output.mp4
```

**Windows / Linux · NVIDIA（NVENC）**

```sh
ffmpeg -n -init_hw_device vulkan=vk -filter_hw_device vk -i aligned.mp4 -i original.flac -map 0:v:0 -map 1:a:0 -vf "libplacebo=custom_shader_path=lyrics.hook:colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv:format=nv12" -c:v h264_nvenc -preset p5 -rc vbr -cq 19 -b:v 0 -c:a aac -b:a 320k -movflags +faststart output.mp4
```

**Windows · AMD / Intel**　使用上面同一条命令，按显卡替换从 `-c:v` 到 `-b:v 0` 的整段参数。AMD AMF 用 `-c:v h264_amf -quality quality -b:v 16M`，Intel Quick Sync 用 `-c:v h264_qsv -preset medium -global_quality 20`。

**macOS · VideoToolbox**　叠加 Hook 需要带 libplacebo 的 FFmpeg 和可用的 Vulkan 实现（如 MoltenVK）。

```sh
ffmpeg -n -init_hw_device vulkan=vk -filter_hw_device vk -i aligned.mp4 -i original.flac -map 0:v:0 -map 1:a:0 -vf "libplacebo=custom_shader_path=lyrics.hook:colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv:format=nv12" -c:v h264_videotoolbox -allow_sw 0 -b:v 16M -c:a aac -b:a 320k -movflags +faststart output.mp4
```

用 `ffmpeg -encoders` 查看当前构建提供的编码器。硬件编码不可用时，可在 Vulkan 合成命令里用 `format=yuv420p` 替换 `format=nv12`，编码参数改为 `-c:v libx264 -preset fast -crf 16`，并在交付记录中注明回退。 [FFmpeg 编码器](https://ffmpeg.org/ffmpeg-codecs.html) · [libplacebo 滤镜](https://ffmpeg.org/ffmpeg-filters.html#libplacebo)

伴奏版使用对齐后的同版官方伴奏。只有缺少同版官方伴奏时，才采用经素材阶段验收的分离伴奏。时钟一致时，复用原唱版的视频流并换入所选伴奏。

续作时逐项检查本次要求的产物。采用快照可以重建 Hook，成片仍需核验。只为缺失或失效的产物继续构建。用 `just verify`（或 `ffprobe`）核对视频实际帧率、分辨率、音画时长，抽查采用帧对应的原曲时间和结尾。生成的临时 Hook、样张和其他验收缓存写入 `build/cache/`。在 `dist/` 保存当前有效成片、`SHA256SUMS` 和需独立交付的 Hook，投稿素材与清单放 `publish/`。把验收后的文件、规格和构建命令写入 `production.md` 的交付段。

全部目标验收通过后，按[验收后清理](../../docs/project-layout.md#验收后清理)清除历史版本的中间产物和旧成片，包括缓存目录之外的旧试片和重复输出。保留仍在使用的各版及其重建输入。清理后重新生成并核对 `dist/SHA256SUMS`，记录清理范围和保留原因。不要用 `just clean-all` 收尾，它会连当前成片一起删除。

需要音高可视化时，见[音高轨](../../docs/media.md#音高轨)。
