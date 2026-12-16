# 老祖背包静态版

静态版的识别、计分、搜索和出图都在浏览器内运行。打开页面后，可上传、拖放或用 Ctrl+V 粘贴 JPEG 或 PNG 截图。截图需为默认方向，体积不超过 24 MiB，像素总数不超过 2400 万。截图载入后先识别，核对清单后再手动开始装入或优化。原截图和摆放结果保留在当前页面会话。

## 本地预览

Windows 使用 `app\backpack-static\start.bat` 预览。追加 `--build` 时先用本机 Emscripten 编译 WASM，再预览。`--build-only` 仅执行构建。

已有构建产物时，可用 Python 3 预览。Linux 和 WSL 从仓库根目录运行以下命令，在浏览器打开 `http://127.0.0.1:8784`。

```bash
bash app/backpack-static/start.sh
```

想同时重新构建并预览时，运行以下命令。最后的端口可以省略，默认取 8784。

```bash
bash app/backpack-static/start.sh --build 8784
```

## 构建与静态托管

离线构建需要 Python 3.12 或更新版本、`requirements-build.txt` 中的构建依赖、CMake、Ninja 和 Emscripten C++20 工具链，实测使用 Emscripten 4.0.15。Python 用于打包素材及选取红装判别格。先按 Emscripten 的安装说明安装 SDK，在 Windows 命令提示符中加载 `emsdk_env.bat`，Linux / WSL 使用 `emsdk_env.sh`。已有工具链也可以通过 `EMCC` 或 `--emcc` 指定 `em++`。构建读取 `assets/catalog.json` 和 `assets/images.zip`，缺少本地图片时会自动解包。可通过 `--catalog` 指定其他清单。

Windows 也可运行 `python new_machine.py`，在生成的配置中将 `emcc` 指向 `upstream/emscripten/em++.bat`，`em_config` 指向 SDK 根目录下的 `.emscripten` 文件。若未加入 PATH，将 CMake 和 Ninja 所在目录填入 `tool_path`。使用 `app\backpack-static\start.bat --build-only` 验证。Windows 和 Linux 分开缓存 OpenCV 的 CMake 构建目录，共用最终 `dist/`，请避免两边同时构建。

[Emscripten 安装说明](https://emscripten.org/docs/getting_started/downloads.html)

```bash
python3 -m pip install -r app/backpack-static/requirements-build.txt
python3 app/backpack-static/scripts/build.py
```

生成的 `app/backpack-static/dist/` 可部署到任意静态 HTTP 服务，页面和资源均使用相对地址。需要将背包优化和前辈机缘发布到同一个站点时，使用 `app/web-static/` 的站点组装入口。

第一次构建会下载固定版本的 OpenCV 4.11.0 源码。源码及编译缓存保存在 `app/backpack-static/.local/`。浏览器首次识别加载像素 WASM、位板 WASM、APK 格图和目录。后续在同一页面复用 Worker 和已计算的模板。目录缩略图及新增装备出图使用带透明通道的 WebP，长边分别最多 40 和 164 像素，按需加载。识别角标使用 APK 原始素材。`cells.zip` 只收录形状、属性、类型、品阶和共鸣都相同的红装，每个候选保留同一位置的一格原画。构建时按候选原画的差异选择判别格，浏览器用这一格裁决装备 ID。上方装备使用棋盘格距，并从盘内装备校准角标偏移。

## 行为

- 界面支持点选装备、空格隐藏或恢复、复制和新增装备。在新增装备行点击品阶按钮，再点选新档位即可更新该件装备。可查看耗时、装备描述、未装入清单和摆放图。
- 原棋盘有不可用格时使用快速装入，可勾选「允许扩格」。优先全部装入并使用最少的扩格。部分摆放依次比较红、橙、紫、蓝装的保留件数，再比较占格数。前述条件相同时，按实际共鸣加上每装入一件装备 6 分比较。所有格均可用时可选择快速共鸣或最优模式，最优模式支持共鸣、攻击、生命和防御。
- 右栏求解前预览可用格，求解后显示沿用截图裁片与格缝的摆放图，实际扩格位置以「扩」标记。识别与优化预览由 Worker 推送。
- 检测到「可觉醒」时，原图下方列出受影响格的识别状态。遮挡下无法确认所有受影响格都为空格或锁格时，页面顶部显示非法截图提示并停止识别。
- 服务版负责 QQ 监听和截图库归档。静态版的任务和结果均在当前浏览器会话中。

`src/recognition/` 用浏览器原生接口解码截图，用 JavaScript 识别棋盘、内外装备及觉醒，并从原图重算自洽性。APK 素材解压、格图缩放、模板匹配和 Lab 转换由独立的像素 WASM 执行。运行环境只需支持 Web Worker、OffscreenCanvas 和 WebAssembly SIMD 的浏览器。`src/optimizer/` 生成合法占格和整数计分矩阵，调用由 `component/` 同一份位板源码编译的 WASM，再用 Canvas 拼接原图。静态版识别和服务版通过下面的回归命令核对。

## 浏览器回归

先构建产物，再使用 Playwright Chromium。装有 Playwright 的环境可以直接运行；`PLAYWRIGHT_MODULE` 和 `LAOZU_CHROMIUM` 可分别指定 Playwright 模块与浏览器路径。

```bash
node app/backpack-static/tests/smoke.mjs /path/to/locked.jpg /path/to/unlocked.jpg
```

第一张截图应有不可用格，并能通过零扩格放下全部装备。第二张截图的所有格均须可用，可保留未部署格。第三个参数可选填服务版对第一张截图生成的识别摘要 JSON。测试运行在静态子路径中，检查截图识别、快速装入、四项目标、进度图像和网络请求。测试图片从本地读入。

安装核心组件依赖后，可以让原生实现生成占格、编辑、觉醒及四项计分的测试基准，再交给 Node.js 逐整数对照。

```bash
set -o pipefail
python3 app/backpack-static/tests/score-reference.py /path/to/first.jpg /path/to/second.jpg |
    node app/backpack-static/tests/scoring-parity.mjs
```

全量识别回归会比较每格状态、棋盘内外装备 ID、觉醒、占格和校核结果。坐标允许 1 像素的取整差。

```bash
python3 app/backpack-static/tests/recognition-reference.py Screenshot > /tmp/laozu-recognition.jsonl
node app/backpack-static/tests/recognition-parity.mjs Screenshot /tmp/laozu-recognition.jsonl
```
