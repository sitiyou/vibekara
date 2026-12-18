# 本地模板工作台

用浏览器打开静态站点，载入歌词、字体和可信 Python 模板，编译 WebGL 预览或下载独立 Hook。静态资源包含 Pyodide、kara-templater、Namioto 工程读取模块及依赖。工作台没有服务端编译接口，也不上传用户选择的文件。

## 构建

把 vibekara、kara-templater 和 namioto 源码仓库放在同一级目录。使用能导入相邻源码的 vibekara 开发环境和已安装 Rust Wasm 目标的 kara-templater 开发环境。在 vibekara 根目录运行以下命令。

```sh
(cd ../kara-templater && uv run --no-sync python -m tools.build_wasm)
npm --prefix kara-previwer/standalone ci
.venv/bin/python kara-previwer/standalone/build.py
python -m http.server 18763 --bind 127.0.0.1 --directory kara-previwer/standalone/dist
```

打开 <http://127.0.0.1:18763/>。也可以把整个 `dist/` 放到独立的 HTTPS 静态站点。需要支持 ES 模块、WebGL 2 和 Wasm。修改 kara-templater 的 Python、Rust 或 wrapper 后重跑 Wasm 构建和静态页构建，整批替换资源。

**只执行可信脚本。** Worker 可访问同源资源和网络。不要与携带评审凭据的服务共用站点。界面里的重置会终止 Worker，清除已注册字体和 Python 运行状态。刷新页面前请另存自己的模板和参数。

## 使用

1. 选择歌词文件。可以先用 [example.nto](example.nto) 验证，1 秒处会出现字母 A。Namioto 工程按默认提前 100 ms 读取，偏移只应用于 NTO。视频或音频另行选择。
2. 导入 TTF、OTF、TTC，或在支持本机字体访问的 Chromium 中授权并选中一个字体。浏览器仅读取所选文件。首次导入会把字体名写入 `font` 参数。使用其他参数名时修改“字体参数名”。固定字体的模板可清空该输入框。需要补字时先注册额外文件，再按预期顺序填入字体名。遇到重名或多字重请使用 PostScript 名。
3. 默认模板为 `basic`。外部脚本须定义 `register(registry)`，填入其模板 ID 与参数 JSON。Python 仅提供已打包的依赖。模板使用的字体需要提前注册，缺失时补齐并手动编译。直接使用明确的家族名，浏览器没有桌面系统的通用字体映射。
4. 点击“编译预览”，用时间轴定位或播放。只修改可实时绑定的材质参数时直接更新画面，其他参数需重新编译。长曲可填写起点和终点缩短编译范围，时间轴保留原始秒数。“下载 Hook”总是根据当前输入重新编译。
5. 当前编辑状态仅在页面内保存。工作台独立于评审会话，不会发布方案、提交反馈或改写原工程。

结构化歌词使用 `Document.from_lyrics` 的参数名，时间以秒为单位。最小示例如下。

```json
{"lines":[{"id":"line","start":1,"end":3,"text":"A","units":[{"start":0,"end":1,"segments":[{"start":1,"end":3}]}]}]}
```

## 浏览器检查

构建后在本目录执行 `node test.mjs`。默认使用 `/usr/bin/chromium`，可通过 `CHROMIUM` 指定可执行文件。测试启动临时静态站点，阻止外部请求，验证字体导入、三种歌词输入、同步测量、回调、WebGL 预览、错误处理和 Hook 下载。输出保存在 `build/preview.hook`。

默认使用无头模式，无需桌面或 Xvfb。设置 `HEADED=1` 可在桌面上观察测试过程。GPU 性能和帧间隔需在目标显示环境中单独测量。

安装 DejaVu Sans 后运行 `LOCAL_FONTS=1 STRESS=1 node test.mjs` 可测试 Chromium 的本机授权与 20 次字体、字号切换。测试仅在临时浏览器上下文中授权给本机测试站点。
