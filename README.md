# 老祖工具箱

在浏览器里上传背包截图获取摆放方案，或导入前辈录屏和弟子截图查找后天机缘。Android 背包助手还可以在游戏内按方案自动摆放。

**[在线使用 · GitHub Pages](https://roadelse.github.io/LaoZu-Toolkit/)**　·　[背包优化](#从截图到摆放方案)　·　[前辈机缘](#查找后天机缘)　·　[Android 背包助手](#android-背包助手)

在线版直接在浏览器内处理截图和录屏。需要 QQ Bot 联动时，可按下方步骤启动本地工作台。

## 快速开始

### Windows 成品

完整解压 `LaoZu-Toolkit-windows-x64.7z`，保留 `_internal` 目录，双击 `LaoZu-Toolkit.exe`，在浏览器打开控制台显示的地址。默认端口为 8780，端口被占用或受系统限制时自动改用可用端口。关闭控制台即可退出。无需安装 Python、Node.js、C++ 编译器或 WSL。

程序将账号、任务队列和归档图片保存在 `%LOCALAPPDATA%\LaoZu-Toolkit\`。升级时退出旧版，再将新版解压到新目录。旧试包导入、备份和手动打包见 [Windows 说明](app/windows/README.md)。

### 从源码运行

**本机配置（可选）**　需要自定义工具路径时，在仓库根目录运行 [`python new_machine.py`](new_machine.py)（Linux / WSL 用 `python3 new_machine.py`），编辑它打印的相对路径。首次运行从 [完整模板](environment.example.yaml) 创建配置，再次运行只显示路径。Windows 和 WSL 共用仓库时，请在各自终端分别运行。

在仓库根目录启动工作台，浏览器打开 http://127.0.0.1:8780/ 。去掉 `--no-qq` 可启用 QQ 联动，按 Ctrl+C 停止服务。

**Windows** 在命令提示符或 PowerShell 中运行

```bat
app\web\start.bat --no-qq
```

<details>
<summary>Windows 首次配置</summary>

安装 Node.js 24、curl、uv 和 Visual Studio Build Tools。选择「使用 C++ 的桌面开发」，包含 MSVC x64 工具和 Windows SDK。用 uv 准备独立的 Python 环境。

```bat
uv venv --python 3.13 .local\windows\venv
uv pip install --python .local\windows\venv\Scripts\python.exe -r component\requirements.txt -r app\qqbot\requirements.txt
```

也可将 `LAOZU_PYTHON` 指向已有这些依赖的 Python 3.13 解释器。工作台、背包服务和 QQ Bot 的 BAT 脚本自动查找 MSVC 并加载 x64 编译环境。首次优化会把求解器编译到 `component/.local/optimizer/win32-amd64/`。这些服务无需 WSL。Windows 和 WSL 请勿同时操作同一份 QQ 队列或截图归档。

</details>

<details>
<summary>换开发机和自定义工具路径</summary>

[生成脚本](new_machine.py) 只需 Python 标准库，支持原生 Windows 和 Linux（含 WSL）。每台机器的配置都由 Git 忽略。Windows 使用 `.local/environment/win32/<哈希>.yaml`，Linux 和 WSL 使用 `.local/environment/linux/<哈希>.yaml`。哈希取 SHA-256 小写十六进制摘要前 6 位。Windows 使用 64 位注册表视图中 MachineGuid 的 UTF-8 字节，Linux 使用 /etc/machine-id 的全部字节，保留结尾换行。用户名和主机名仅写入文件头注释。

只加载当前平台、当前哈希的文件。未创建时沿用默认发现。旧版 `.local/environment.yaml` 不再读取，升级时将对应平台下的字段复制到新文件顶层即可。字段为 `null` 时忽略。相对路径从仓库根目录算，支持 `~/`。以下是 Windows 配置片段。

```yaml
python: .local/windows/venv/Scripts/python.exe
tool_path: ['D:\Tools\nodejs', 'D:\Tools\CMake\bin']
```

各应用的 `start.bat`、`start.sh` 和 Windows 的 `build.bat` 自动加载配置。**命令行参数 > 当前进程环境变量 > YAML > 默认发现**。变量名在模板注释中。比如 WSL 临时运行 `CXX=clang++ bash app/web/start.sh`。已有求解器缓存时不重复编译。

| 用途 | YAML 字段和默认行为 |
| --- | --- |
| 工作台、背包、QQ Bot | `python` 指向装好项目依赖的解释器。Windows 默认用上例路径，Linux/WSL 自动找虚拟环境或 uv。 |
| C++20 | Windows 默认由 vswhere 查找 MSVC x64。特殊安装用 `vcvars` 指向 vcvars64.bat。指定 `cxx` 时自行保证编译环境完整，cl.exe 还需 INCLUDE、LIB 和 PATH。Linux/WSL 默认 g++。 |
| 静态站、工具链 | `tool_path` 列出 Node、npm、curl、CMake、Ninja 等工具的目录，依次加在子进程 PATH 前面。临时覆盖用 `LAOZU_TOOL_PATH`，Windows 以分号分隔，Linux 以冒号分隔。浏览器测试用 `chromium`。 |
| 静态背包 WASM | 各平台使用各自的 Emscripten。`emcc` 指向 Windows 的 em++.bat 或 Linux 的 em++，`em_config` 指向 .emscripten 文件。 |
| Android | `java_home`、`android_home`。Gradle 也支持在被忽略的 `app/android/local.properties` 中设置 sdk.dir。 |
| Windows 手动打包 | `pack_python` 指向独立打包环境，`opencv_src` 指向对应源码，`sevenzip` 指向 7z.exe。见 [Windows 说明](app/windows/README.md)。 |

直接运行 Gradle、Node 或 Python 命令时，用 `.\app\with-env.bat app\android\gradlew.bat -p app\android tasks` 或 `bash app/with-env.sh node app/backpack-static/tests/smoke.mjs` 这样的形式加载配置。包装器保留原命令指定的程序，只有应用启动脚本负责选择解释器和初始化 MSVC。

配置可省略。存在 YAML 时，启动器需要先找到带 PyYAML 的 Python 来读取它。项目默认环境已包含此依赖。自定义安装可用 PATH 中带 PyYAML 的 Python 或临时指定 `LAOZU_PYTHON`，WSL 还可使用 uv。本机 YAML 可以包含 QQ 明文凭据，请勿分享或提交。仓库的示例模板始终只保留空值。发布的 EXE 使用独立的用户目录。

</details>

**Linux 和 WSL** 在 Bash 中运行

```bash
bash app/web/start.sh --no-qq
```

本地工作台需要 Python 3.13、支持 C++20 的编译器和 Node.js。Bash 脚本会查找已装好依赖的 Python 环境，也可通过 `uv` 自动准备。两种环境首次启动均需联网，机缘页会用 npm 和 curl 下载录屏解析组件。首次优化会编译求解器。

想先看效果，可以在背包页点击「载入示例」。顶部导航可切换到前辈机缘页。

## 从截图到摆放方案

![背包优化页面，展示截图识别、装备清单和优化后的摆放方案](material/backpack-demo.webp)

1. 截取完整棋盘和棋盘上方的待摆放装备。上传、拖入或按 Ctrl+V 粘贴 JPEG 或 PNG，页面会自动识别。
2. 在原图或装备清单中点选装备，核对占格和属性。按空格可切换装备是否参与优化，也可以手动添加装备、调整新增装备的品阶。
3. 选择优化方式和时间预算，点击开始优化。按右侧示意图摆放，结果下方会列出未装入的装备。

| 棋盘情况 | 如何选择 |
| --- | --- |
| 仍有不可用格 | 使用「快速装入」。勾选「允许扩格」后，会尝试用尽量少的额外格子装下全部装备，结果图会标出需要扩展的格子。 |
| 所有格子都可用，包括有空位时 | 「快速」优先填格，再提高共鸣。「最优」可选择共鸣、生命、攻击或防御。「最优」默认勾选「优先满格」，取消后优先提高所选指标。 |

识别完成后默认显示总耗时，展开「识别耗时」可查看各阶段用时。

已经在游戏里扩格时，点选左侧原图中的锁格，按空格或点「设为可用」即可重新计算。原图上会标记手动修改的格子。

「最优」结果会显示是否已证明最优。达到时间上限时，显示搜索期间找到的最佳方案。长老星级由装备情况估算，属性分数适合用来比较方案。

如果「可觉醒」提示挡住了装备，或识别校核失败，请根据页面提示的行列检查对应格子，等遮挡消失、动画结束后重新截图。源码服务和命令行将识别的截图归档到 `Screenshot/`，Windows 成品归档到用户数据目录下的 `Screenshot/`。

## 查找后天机缘

![前辈机缘页面，展示后天机缘图谱和筛选条件](material/acoppo-demo.webp)

- 输入机缘名或点击树卡片，查看完整的升降档关系和各节点效果。按属性、形态或词条筛选，按住 Shift 依次点击两个形态可精确匹配双形态。按 Esc 清空筛选。
- 在继承界面缓慢滚动前辈列表并录屏，让每张卡片都完整出现。打开「前辈清单」，选择或粘贴录屏即可自动解析。清单会合并跨帧重复的前辈，显示头像、昵称、属性和四个机缘槽位。
- 游历结束后，在「前辈清单」中多选或粘贴弟子详情截图即可追加，姓名和后天机缘相同的弟子只保留一次。导入录屏会重建清单，混选时先处理录屏。清单显示最近解析时间。如果提示可能漏掉前辈，可回看标出的录屏时间点核对名单。仅本地工作台归档识别成功的截图。源码版保存到仓库的 `Screenshot/houtian/`，Windows 成品保存到用户数据目录中的同名子目录。
- 解析前可选择 1～8 个帧识别线程，默认 4 个。完成后展开「解析总耗时」，可查看解码方式、像素格式、跳过帧数和各阶段耗时。
- 鼠标悬停在机缘词条上可查看属性效果。开启「高亮前辈已有机缘」后，效果下方会列出拥有该机缘的前辈。录屏在浏览器中解析，清单保存在当前浏览器的站点数据里。更换浏览器、域名或端口后需要重新导入。

## Android 背包助手

在 Android 11 及以上设备上启用无障碍服务，打开游戏背包，确保上方装备全部完整可见。点击悬浮球「包」开始优化，核对装备数量与目标图后，建议先用「摆放一步」验证落点，再用「连续摆放」。

助手只处理已识别的装备。若目标装备被挤到屏外，手动滑动上方列表后点「重新查看上方装备」。扩格仅供预览。锁屏、切换应用或手动修改棋盘后，请重新优化。

[观看 2 倍速演示（720p，无声，约 13 秒）](https://roadelse.github.io/LaoZu-Toolkit/material/android-app-demo.mp4) · [仓库内的 MP4](material/android-app-demo.mp4) · [查看 Android 发布版本](https://github.com/Roadelse/LaoZu-Toolkit/releases) · [安装及构建说明](app/android/README.md)

[![Android 背包助手演示，依次展示优化设置、方案预览和自动摆放](material/android-preview.webp)](https://roadelse.github.io/LaoZu-Toolkit/material/android-app-demo.mp4)

## 接入 QQ Bot

运行 `app\web\start.bat` 或 `bash app/web/start.sh` 启动带 QQ 联动的工作台。首次使用时，点击本机背包页的「配置 QQ Bot」，填写 AppID 和 AppSecret，保存后自动连接。也可以运行 `app\qqbot\start.bat` 或 `bash app/qqbot/start.sh` 单独启动，在终端按提示输入凭据。

源码工作台和独立 Bot 共用当前机器的 YAML。运行 `python new_machine.py` 可查看路径。网页或终端保存时只更新 `qq_bot_app_id` 和 `qq_bot_app_secret`，可选的 `qq_bot_data_dir` 指向队列和进程锁目录。Windows 成品将相同字段保存在 `%LOCALAPPDATA%\LaoZu-Toolkit\config\environment.yaml`。

从旧源码版升级时，用已安装项目依赖的 Python 运行一次 `python new_machine.py --import-qq`，可将 `.local/qq-bot.json` 导入当前机器，原件保留，已有凭据不会覆盖。仅在需要使用该账号的系统上导入。凭据以明文保存，请勿分享 YAML 或旧版备份，也不要同时登录同一账号。

私聊发送截图，或在群里 @ 机器人并附图，机器人会根据当前设置优化并回复摆放图。识别失败时会提示需要检查的位置。[QQ 配置说明](app/qqbot/README.md)

私聊直接发送命令，群聊中先 @ 机器人。设置按会话和发送者分别保存，重启后继续生效。工作台收到 QQ 截图时，自动同步该截图入队时的设置。

| 命令 | 作用 |
| --- | --- |
| `/ae`、`/noae` | 有锁格时使用快速装入，分别允许或禁止扩格。默认禁止。单发 `/ae` 静默保存，随图发送直接回图，需扩格的位置标有金框和「扩」。 |
| `/br`、`/nobr` | 无锁格时选择最优共鸣（优先满格，60 秒）或恢复默认快速模式（10 秒）。 |
| `/config` | 查看当前两项设置和切换指令。 |

## 其他使用方式

| 入口 | Windows | Linux 和 WSL | 默认端口 |
| --- | --- | --- | --- |
| 仅使用本地背包服务 | `app\backpack\start.bat` | `bash app/backpack/start.sh` | 8781 |
| 仅使用前辈机缘页 | `app\acoppo-static\start.bat` | `bash app/acoppo-static/start.sh` | 8783 |
| 构建并预览静态背包页 | `app\backpack-static\start.bat --build` | `bash app/backpack-static/start.sh --build` | 8784 |
| 预览两个页面组成的静态站 | `app\web-static\start.bat` | `bash app/web-static/start.sh` | 8782 |

Windows 全部入口均可原生运行。重建静态背包 WASM 需要 Windows 版 Emscripten、CMake 和 Ninja，见[静态背包构建说明](app/backpack-static/README.md#构建与静态托管)。已有构建产物时可直接运行 `app\backpack-static\start.bat` 预览。

静态站在浏览器内完成截图识别、优化和录屏解析。整站启动脚本会检查素材和编译输入，首次构建或需要重建背包时需准备 Emscripten。修改页面源码后，重新运行启动脚本并刷新浏览器即可。也可以使用 GitHub Actions 构建并发布到 GitHub Pages。[静态站说明](app/web-static/README.md)

## 命令行生成摆放图

在 Python 3.13 环境中安装依赖，然后将 `--input` 换成自己的截图路径。

```bash
python -m pip install -r component/requirements.txt
python -m component optimize --input Screenshot/example/20260917a.jpg \
  --image-output component/.local/demo/layout.png \
  --output component/.local/demo/optimization.json
```

一条命令完成识别、快速优化和出图。`layout.png` 使用原截图裁片，`optimization.json` 包含分数、从 1 开始的格坐标、未装入装备和搜索状态。要优化攻击，可追加 `--mode deep --objective attack --time-limit 5`。其他目标为 `resonance`、`health` 和 `defense`。

要核对识别结果或反复尝试不同目标，可以先把识别结果写入新目录。

```bash
python -m component recognize --input Screenshot/example/20260917a.jpg \
  --output-dir component/.local/demo/recognition --overlay --explosion
```

查看 `overlay.png` 和按件展开的 `explosion.png`。再次优化时将 `--input` 指向该目录的 `recognition.json`。如果原截图已移动，出图时用 `--source-image` 指定新路径。[版本记录](CHANGELOG.md)
