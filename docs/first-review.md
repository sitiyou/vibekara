# 制作第一版卡拉 OK 评审

首轮默认把最适合本曲的一个方向做成完整的主方案。风格开放时，可以附上几条备选方向供讨论。用户指定风格或参考作品时，按该方向制作主方案，并留下关键调参项。

## 从曲目出发

按[特效设计指南](effect-design.md)构思。新做画风时，在制作记录里留一张同帧对照并简记取舍。整曲预览从代表性段落起势前开始，标出方便对照字样和动画的时间点。

字幕沿用默认的双行左右交替布局。用户主动要求时再改布局。字幕需要在明暗画面和快速歌词上都好读。音符时长、词边界和注音读法沿用核对过的打轴。入场与离场优先发生在可读的预留时间内，段首导唱符以该处的节奏为准。

## 确定字号比例

横向 16:9 双行卡拉 OK 的正文可从**可见字高约为画布高度的 6%** 起调。用同一句含汉字和假名的正文比较字体，取几个代表字的填充字形高度作为参考。在 1920×1080 画布上，可见字高约为 65 像素。试编时可先用 76 px/em，注音从正文字号的 45% 起调，再按实际字形大小调整。

字面高度、字重和描边都会影响观感。用实际画面检查最长一行的左右余量、密集注音和两行间距，再按选用字体和画面调字号与字幕区。

## 打磨主方案，简述备选方向

形成构想后，查实际渲染版本支持的能力，按构想组合基本效果，或为这首歌定制动作、形状和 WGSL 材质。让字形、排版、扫色和动作在整曲里连贯配合，作为首屏默认预览。

备选方向各用一两句话，结合本曲的具体唱句或画面说明文字会怎样变化、会带来怎样的观感。同一机制下的换色、换字体或强度变化留作调参。文字足以传达构想时随评审链接一并说明。需要看动作时，用同一段音画粗做一个有代表性的短片段。用户选中备选方向后，再将它做成完整方案。

用户要求比较多套完整方案时，候选共用同一份打轴、录音、画面和起始位置。可共用构建逻辑的组合放在 `presets`。需要不同构建逻辑时，用 `alternatives`。

## 选择导唱符

按[本曲的意象](effect-design.md#特殊动画)提炼导唱符的形状，确定观众从哪种变化读出剩余拍数、如何预判首字起音。单个提示优先试首字前的行内位置，按实际轮廓留出间距。空间不足或镜头另有引导方向时，再选独立位置。

行内、行首上方和行首下方的逐句导唱，用 `Track.line_cues` 按唱句 ID 绑定 `LyricCue`；章首自动倒数用 `Track.chapter_cue`。上方和下方用 `placement="independent"` 配预设的 `line_edge`。导唱符与正文字号的比例由 `size_ratio` 控制。需要明确指定同字号时用 `1.0`。只有单独绘制装饰时，才需要自行处理装饰与正文、注音之间的间距。

有明确的段首引导需求时，为正文配一套导唱符，延续正文的笔形、配色和材质。优先让人凭图形变化读出剩余时间。只有作品本身有报数、画面以数字为叙事元素或用户明确需要计数等理由时，再考虑数字或文字。仍要让观众能预判最后一个提示持续到何时。

备选可以改变读拍方式，例如依次扫过一组可见的拍点，或让两个轮廓在起唱时重合。逐拍亮灭、整拍换色和连续扫色要用各自准确的名称。承诺扫色时，检查一拍中途能同时看到扫前和扫后两侧。按实际观看尺寸把导唱和正文放在一起，从中途试跟唱，检查最后一次变化与首字的衔接。

## 组织评审控件

在模板的 `register` 中为需要调整的设置声明具名参数。用 `body_size` 和 `font_family` 开放字号滑杆和字体选择，用 `Field` 声明高亮、入离场、导唱和其他可编辑项。`ReviewField.visible_when` 可以按另一个参数的选值控制显示，例如只在启用导唱时显示步数。各候选保留自己的模板选值。模板的 `build` 在测量字形和摆放自绘效果前应用选值。
用 `PaintInput` 绑定支持实时更新的材质参数。检查字体是否安装且覆盖本曲字形。
[方案字段](../kara-previwer/README.md#候选与差量修订)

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
```

正文和注音以每 em 的画布像素指定。换字体后检查最长行、注音与导唱的位置，滑杆范围只用于调参。

整曲写文件用 `scene.export(path)`。只查一个时间段时，先用 `with scene.prepare() as prepared:`，再调用 `prepared.export_hook(start=..., end=...)` 取得该段的 Hook 字节。查询对象和参数时，采用与 `compiler.python` 所加载版本对应的参考或示例，遇到签名差异可用该解释器的 `inspect.signature` 核对具体类或方法。[场景方法](../deps/kara-templater/docs/reference/scenes.md) · [分段导出示例](../deps/kara-templater/examples/prepared_preview.py) · [扫色与 Scanline 示例](../deps/kara-templater/examples/basic_wipe.py)
