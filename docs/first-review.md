# 制作第一版卡拉 OK 评审

首轮默认把最适合本曲的一个方向做成完整的主方案。风格开放时，可以附上几条备选方向供讨论。用户指定风格或参考作品时，按该方向制作主方案，并留下关键调参项。

## 从曲目出发

先确定歌词的语气和断句、节奏或编曲的变化、画面构图和剪辑。选能看出这些差异的实际片段，包含首次或分段入唱、长音、换行和密集注音。整曲评审默认把起播点放在代表性入场之前。

构思意象特效时，可以回看已有成片，留意创作者为什么选中某句歌词、怎样借用当时的画面，以及动作的起落怎样呼应演唱和节拍。把这些问题带回本曲，选出值得强调的字词或唱句，再用这里的歌词意象、重音、尾音或镜头变化设计独有的动作。复用已有实现时，也可以为这句重新设计动作的形态、节奏或与画面的衔接。

如果为某个字词或唱句定制了局部特效，把该句出现的时间列入推荐预览点，方便评审时对照歌词和节拍。

字幕沿用默认的双行左右交替布局。用户主动要求时再改布局。字幕需要在明暗画面和快速歌词上都好读。音符时长、词边界和注音读法沿用核对过的打轴。入场与离场优先发生在可读的预留时间内，段首导唱符以该处的节奏为准。

## 打磨主方案，简述备选方向

形成构想后，查实际渲染版本支持的能力，按构想组合基本效果，或为这首歌定制动作、形状和 WGSL 材质。把字体、排版、高亮、入离场和选定的局部特效做到可以连贯观看整曲的程度，作为首屏默认预览。

备选方向各用一两句话，结合本曲的具体唱句或画面说明文字会怎样变化、会带来怎样的观感。同一机制下的换色、换字体或强度变化留作调参。文字足以传达构想时随评审链接一并说明。需要看动作时，用同一段音画粗做一个有代表性的短片段。用户选中备选方向后，再将它做成完整方案。

用户要求比较多套完整方案时，候选共用同一份打轴、录音、画面和起始位置。可共用构建逻辑的组合放在 `presets`。需要不同构建逻辑时，用 `alternatives`。

## 选择导唱符

行内、行首上方和行首下方的导唱优先用 `LyricCue` 交给轨道排版。上方和下方用 `placement="independent"` 配预设的 `lineEdge`。每盏指示灯与正文字号的比例由 `sizeRatio` 控制。需要明确指定同字号时用 `1.0`。只有单独绘制装饰时，才需要自行处理装饰与正文、注音之间的间距。

有明确的段首引导需求时，为正文配一套导唱符。默认让导唱符沿用正文的描边、阴影、辉光和渐变；自绘导唱符时也按正文的笔形和装饰配色。选一帧导唱符和正文同时出现的画面，核对缩小后的轮廓是否清楚、待唱和已唱是否容易区分。备选要改变用户读拍的方式，例如连续扫过一组拍点，或逐拍读出数字。逐拍亮灭、整拍换色和连续扫色用各自准确的名称。承诺扫色时，检查一拍中途能同时看到扫前和扫后两侧。核对最后一拍与入唱的衔接。

## 组织评审控件

发布可编译方案时，评审器从歌词轨读取当前高亮、入离场和导唱预设，自动提供对应控件。结构化导唱标记可调行内、行首上方或下方的位置。各候选保留自己的模板选值。模板中用字段暴露本曲专属的描边、配色、装饰和 WGSL 材质强度。
用 `PaintInput` 绑定支持实时更新的材质参数。检查字体是否安装且覆盖本曲字形。
[方案字段](../kara-previwer/README.md#候选与差量修订)

## 发布前验证

用实际画面检查主方案的入唱、换行、长音和退场，从曲中再抽查最长一句和颜色最难读的画面，确认可重建整曲。另有完整方案时，按同样标准验证。把浏览器链接、推荐时间点和备选方向一并交给用户。收到采用后按快照导出。[评审操作](../skills/kara-previwer/SKILL.md)

### 试编与布局检查

从 vibekara 仓库根目录运行，用方案的 `compiler.python` 替换下面的 `python`，填入工程、模板和已注册的候选 ID。试编非默认选值时，每项传一个 `--set KEY=VALUE`；时间偏移与和声渠道沿用方案设置。

```sh
python skills/vibekara-export/assets/render_hook.py song.nto candidate.hook --script template.py --template basic
```

需要读布局数据时，把仓库的 `kara-previwer/` 加入当前脚本的模块搜索路径。下面沿用试编时的加载方式。`recipe.resolve({})` 使用注册时的默认值，检查调参后的候选时传入该候选的 `values`。

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path("kara-previwer").resolve()))
from kara_previwer.templates import load_templates
from kara_previwer.timing import load_project_song

song = load_project_song("song.nto", offset_ms=-100, harmony_tracks="")
recipe = load_templates([Path("template.py")]).get("basic")
scene = recipe.build(song, recipe.resolve({}))
print(scene.layout()["conflicts"])
```

正文和注音以每 em 的画布像素指定。换字体后检查最长行、注音与导唱的位置，滑杆范围只用于调参。

整曲写文件用 `scene.export(path)`。只查一个时间段时，先用 `with scene.prepare() as prepared:`，再调用 `prepared.export_hook(start=..., end=...)` 取得该段的 Hook 字节。查询对象和参数时，采用与 `compiler.python` 所加载版本对应的参考或示例，遇到签名差异可用该解释器的 `inspect.signature` 核对具体类或方法。[场景方法](../deps/kara-templater/docs/reference/scenes.md) · [分段导出示例](../deps/kara-templater/examples/prepared_preview.py) · [扫色与 Scanline 示例](../deps/kara-templater/examples/basic_wipe.py)
