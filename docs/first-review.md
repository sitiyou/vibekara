# 制作第一版卡拉 OK 评审

首轮默认交付一套打磨完整的推荐主案，标出最值得看的时点。用户指定风格或参考作品时，按该方向制作，保留关键调参项。

## 从曲目出发

先完成[作品解构](song-analysis.md)，从 `records/analysis.md` 的视听映射简表选出值得表现的变化。按[特效设计指南](effect-design.md)写下设计锚点，实片对照后再定具体机制与变奏。

**字样用同帧盲比。** 隐去候选名，用同一唱句、同一底画帧看字形和层级。新做画风时，在制作记录里留一张对照图并简记取舍。

**动态机制用同一唱句原速连看。** 固定打轴、偏移、录音和画面，每版都从预读播到扫过、换句。整曲预览从代表性段落起势前开始。

字幕沿用默认的双行左右交替布局。用户主动要求时再改布局。字幕需要在明暗画面和快速歌词上都好读。音符时长、词边界和注音读法沿用核对过的打轴。入场与离场优先发生在可读的预留时间内，段首导唱符以该处的节奏为准。

## 确定字号比例

横向 16:9 双行卡拉 OK 的正文可从**可见字高约为画布高度的 7.5%** 起调。按[字体选型指南](typography.md)用同一句含汉字和假名的正文比较候选字体，取几个代表字的填充字形高度作为参考。在 1920×1080 画布上，可见字高约为 81 像素。试编时可先用 88 px/em，注音从正文字号的 45% 起调，再按实际字形大小调整。

字面高度、字重和描边都会影响观感。用实际画面检查最长一行的左右余量、密集注音和两行间距，再按选用字体和画面调字号与字幕区。

## 打磨主方案

先核对实际渲染版本支持的能力。自由设计时，选一句最能看出差异的歌词，保持表达目的不变，替换一次实现或触发时机。比如同样要让观众看清长音的推进，可比较轮廓顺次显影与扫色前沿带出笔粉。换色或调亮度留作调参。

开发期先用 [`PreparedScene.export_hook(start=..., end=...)`](#试编与布局检查) 抽取同一时间窗试编，再配上对应音画原速比较。将选定的做法扩到整曲，作为首屏默认预览。需要让用户判断时，优先在主案里留一处可逆切换。

## 选择导唱符

按[本曲的意象](effect-design.md#特殊动画)提炼导唱符的形状，确定观众从哪种变化读出剩余拍数、如何预判首字起音。单个提示优先试首字前的行内位置，按实际轮廓留出间距。空间不足或镜头另有引导方向时，再选独立位置。

- **步数与步长：** 优先匹配拍号与体感预备窗（整组总时长通常在 **1.6–3.2 秒**）。4/4 拍常用 4 步（或经典 3-2-1 倒数 3 步），3/4 与 6/8 拍用 3 步；慢歌（如 60–85 BPM）用 3 步更干脆，高速曲（如 160+ BPM）可每步取 2 拍以免过急；弱起或短间奏空间不足时缩减步数或省略。
- **最后一步与起唱衔接：** 整组导唱覆盖 `[t_start - steps × step_dur, t_start]`，严格结束于首字起音 `t_start`：
  - **连续扫色型（推荐，如 `StepWipeCue` / 连续 `WipeCue`）：** 最后一枚在 `t_start - step_dur` 开始扫，**扫满 100% 的瞬间（`t_start`）立刻开唱**，无缝接力给首字扫色，不再多等一拍。
  - **离散跳变/熄灭型（如 `SignalCue` / `BarsCue` / `TextCue`）：** 最后一次状态切换发生在开唱前整整 1 步（`t_start - step_dur`），**持续满这一步后在归零/熄灭瞬间（`t_start`）开唱**。离散型优先用逐拍熄灭或递减而非逐拍常亮点亮，确保中途看屏也能读出剩余拍数。

行内、行首上方和行首下方的逐句导唱，用 `Track.line_cues` 按唱句 ID 绑定 `LyricCue`；章首自动倒数用 `Track.chapter_cue`。上方和下方用 `placement="independent"` 配预设的 `line_edge`。导唱符与正文字号的比例由 `size_ratio` 控制。需要明确指定同字号时用 `1.0`。只有单独绘制装饰时，才需要自行处理装饰与正文、注音之间的间距。

有明确的段首引导需求时，为正文配一套导唱符，延续正文的笔形、配色和材质。优先让人凭图形变化读出剩余时间。只有作品本身有报数、画面以数字为叙事元素或用户明确需要计数等理由时，再考虑数字或文字。仍要让观众能预判最后一个提示持续到何时。

备选可以改变读拍方式，例如依次扫过一组可见的拍点，或让两个轮廓在起唱时重合。逐拍亮灭、整拍换色和连续扫色要用各自准确的名称。承诺扫色时，检查一拍中途能同时看到扫前和扫后两侧。按实际观看尺寸把导唱和正文放在一起，从中途试跟唱，检查最后一次变化与首字的衔接。

## 组织评审控件

同一模板内的机制切换优先用 `choice`。`visible_when` 只控制参数显隐，`build` 负责切换实际效果。下例可保存为 `template.py`，用本机已安装且覆盖歌词的字体试编。

```python
from kara_previwer.templates import Field, ReviewField
from kara_templater import Color, ContourHighlight, Scene, StippleWake, Track, WipeHighlight

def build(song, values):
    ink = Color.hex("#4488FF")
    if values["front"] == "dust":
        wake = StippleWake(density=values["density"], seed=7, include_ruby=False)
        effect = WipeHighlight(color=ink, wake=wake)
    else:
        effect = ContourHighlight(color=ink)
    return Scene(width=song.width, height=song.height).add(
        Track(song, font="Noto Sans CJK JP", highlight=effect))

def register(registry):
    registry.add(id="basic", title="走字对照", build=build, parameters=(
        Field("front", "choice", "contour", "走字方式",
              choices=("contour", "dust"), labels=("轮廓显影", "扫出笔粉")),
        ReviewField("density", "float", 0.65, "笔粉密度", low=0.1, high=1.5, step=0.05,
                    visible_when={"front": ("dust",)}),
    ))
```

方案中把机制切换与相关参数放进 `focus`，避免首屏只有颜色和亮度。只切机制时直接用选择框，能保留其他手调。需要一键恢复推荐值或切换一组联动参数时再加 `presets`。

```json
{
  "focus": ["front", "density"],
  "presets": [
    {"title": "恢复推荐", "values": {}},
    {"title": "稀疏笔粉", "values": {"front": "dust", "density": 0.3}}
  ]
}
```

**预设会重置未提交的手调。** 每次都以发布值为基础覆盖指定字段，`"values": {}` 即恢复发布时的推荐值。只有构建逻辑不同或方案互斥时才用 `alternatives`，优先用同一时间窗的短片对比。各候选共用打轴、偏移与媒体，短片和整曲分开评审。[方案字段](../kara-previwer/README.md#候选与差量修订)

字号与字体用 `body_size` 和 `font_family`，检查字体安装与字形覆盖。`build` 先应用选值再测量字形、摆放自绘效果。支持实时更新的材质参数用 `PaintInput` 绑定。

## 发布前验证

按[试片与修订](effect-design.md#试片与修订)验证每套完整方案。抽查最长句、密集注音与明暗背景，确认能重建整曲。附上浏览器链接、推荐时间点和设计亮点。收到采用后按快照导出。[评审操作](../skills/kara-previwer/SKILL.md)

### 试编与布局检查

从 vibekara 仓库根目录运行，用方案的 `compiler.python` 替换下面的 `python`，填入工程、模板和已注册的候选 ID。试编非默认选值时，每项传一个 `--set KEY=VALUE`。时间偏移沿用方案设置。声部分轨由模板的 MIDI 通道选择器决定。

```sh
python skills/vibekara-export/assets/render_hook.py song.nto candidate.hook --script template.py --template basic
```

需要读布局数据时，把仓库的 `kara-previwer/` 加入当前脚本的模块搜索路径。下面沿用试编时的加载方式。`recipe.resolve({})` 使用注册时的默认值，检查调参后的候选时传入该候选的 `values`。

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path("kara-previwer").resolve()))
from kara_previwer.templates import load_templates
from kara_previwer.timing import load_nto

song = load_nto("song.nto", offset_ms=-100)
recipe = load_templates([Path("template.py")]).get("basic")
scene = recipe.build(song, recipe.resolve({}))
print(scene.layout().conflicts)
with scene.prepare() as prepared:
    hook = prepared.export_hook(start=6, end=11)
```

正文和注音以每 em 的画布像素指定。换字体后检查最长行、注音与导唱的位置，滑杆范围只用于调参。

示例截取歌曲第 6 至 11 秒，返回 Hook 字节。按本曲预读与换句位置改起止秒数。同一场景可在 `with` 内试编多个窗口，切换机制后用新选值重建场景。整曲写文件用 `scene.export(path)`。[场景方法](../deps/kara-templater/docs/reference/scenes.md) · [分段导出](../deps/kara-templater/examples/prepared_preview.py)

以下链接指向随仓版本。开发时用 `compiler.python` 核对 `kara_templater.__file__`，查对应源码的 `docs/examples/README.md`，有签名差异时用 `inspect.signature` 确认。

[视觉索引](../deps/kara-templater/docs/examples/README.md) · [轮廓显影](../deps/kara-templater/docs/guides/effects.md#highlight-and-paint) · [前沿点彩](../deps/kara-templater/docs/guides/effects.md#emit-particles-from-a-wipe-or-a-silhouette) · [扫后逐字消散](../deps/kara-templater/examples/timed_dissolve.py) · [换句字形交接](../deps/kara-templater/examples/text_morph.py)
