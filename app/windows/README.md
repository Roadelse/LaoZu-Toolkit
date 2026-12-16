# Windows 目录版

完整解压后双击 `LaoZu-Toolkit.exe`。浏览器打开控制台显示的网址，关闭控制台退出。端口默认 8780，被占用时自动选择可用端口。加 `--no-qq` 可仅使用本地网页。程序需要同目录的 `_internal/`，无需另装 Python、Node.js 或编译器。

## 数据和升级

EXE 按 Windows 用户共享 `%LOCALAPPDATA%\LaoZu-Toolkit\`，与源码版的数据目录独立。

| 位置 | 内容 |
| --- | --- |
| `config\environment.yaml` | 网页保存的账号凭据，含明文密钥，请勿随包分发 |
| `qqbot\` | 任务与偏好数据库、运行时进程锁 |
| `Screenshot\` | 背包截图和去重索引，含 `illegal\`、`houtian\` |
| `cache\` | 可以重建的识别模板 |

旧版用户目录中的 `config\qq-bot.json` 在启用 QQ 且尚无 YAML 时自动导入，保留原件。网页保存的字段为 `qq_bot_app_id` 和 `qq_bot_app_secret`。可用 `qq_bot_data_dir` 指定队列和锁目录，相对路径从用户数据目录计算。

正常升级只需退出旧版，解压新版到新目录。换机时在程序退出后自行备份并安全转移用户目录。现有 `QQ_BOT_CONFIG`、`QQ_BOT_APP_ID`、`QQ_BOT_APP_SECRET` 和 `QQ_BOT_DATA_DIR` 覆盖逻辑继续有效。浏览器端机缘清单仍属于浏览器本地存储，与访问地址和端口相关。

**从早期试包迁移**。尚未创建新版用户目录时，在首次启动前先退出旧版。在新版 EXE 所在目录用 PowerShell 运行一次：

```powershell
.\LaoZu-Toolkit.exe --migrate-from 'D:\旧版目录\LaoZu-Toolkit'
```

参数指向旧版 EXE 所在目录。命令只导入配置、SQLite 队列与偏好和归档图片，保留原件，跳过示例、锁与缓存。已有目标用户目录时拒绝覆盖。若旧版仍持有 QQ 锁，命令在 `%LOCALAPPDATA%\LaoZu-Toolkit.pending-import` 记录来源路径，正常退出旧版后再启动新版会完成导入。完成前不要删除或移动旧目录。原位置升级且旧数据还在 `_internal` 时也能自动识别。迁移后请勿同时使用新旧两套队列登录同一账号。

## 本机手动构建

这里维护 Windows 入口、迁移、端口回退和打包工具。业务代码仍由 `app/web`、`app/backpack`、`app/qqbot` 和 `component` 维护。PyInstaller 将 Python 模块收进 EXE，其余资源按清单随包复制。构建产物与本机路径都留在 Git 忽略的 `.local/` 中。

准备 Windows x64、Visual Studio C++ Build Tools 和 Windows SDK、uv、CMake、Node.js 24、7-Zip。进入 MSVC x64 开发者终端，在仓库根目录用 PowerShell 操作。先下载 [NumPy 2.5.3 源码](https://files.pythonhosted.org/packages/13/01/11703282db468b85f6f7b8c7f22d058de5970d5c7e60a3a8aaa313c3de36/numpy-2.5.3.tar.gz) 和 [OpenCV 5.0.0.93 源码](https://files.pythonhosted.org/packages/1d/99/76b7c80252aa83c1af16393454aafd125a0287101afe8deb0a6821af0e30/opencv_python_headless-5.0.0.93.tar.gz) 到 `.local/`。两份构建脚本会核对 SHA256。

```powershell
uv venv --python 3.13 .local/windows/pack
$py = (Resolve-Path .local/windows/pack/Scripts/python.exe).Path
$env:PATH = "$(Split-Path $py);$env:PATH"
uv pip install --python $py -r app/windows/requirements-build.txt
& $py -I -X utf8 app/windows/build_numpy.py .local/numpy-2.5.3.tar.gz .local/windows/wheels
uv pip install --python $py (Get-Item .local/windows/wheels/numpy-*.whl).FullName
& $py -I -X utf8 app/windows/build_opencv.py .local/opencv_python_headless-5.0.0.93.tar.gz .local/windows/cv-build
Copy-Item .local/windows/cv-build/build/lib/python3/cv2*.pyd .local/windows/pack/Lib/site-packages/
```

以上依赖通常只需准备一次。在仓库根目录运行 `& $py new_machine.py`，编辑输出的 Windows 配置文件。按上述目录准备时，将 `pack_python` 设为 `.local/windows/pack/Scripts/python.exe`，将 `opencv_src` 设为 `.local/windows/cv-build/opencv_python_headless-5.0.0.93/opencv`。[模板](../../environment.example.yaml) 中的 null 表示不设置。可选填 `vcvars`、`sevenzip` 和 `tool_path`。以后在仓库根目录的普通 PowerShell 中运行以下命令即可。

```powershell
$out = ".local/windows/release-$(Get-Date -Format yyyyMMdd-HHmmss)"
.\app\with-env.bat node app/acoppo-static/vendor-build/prepare.mjs
if ($LASTEXITCODE -eq 0) { .\app\windows\build.bat $out }
```

临时可用 `LAOZU_PACK_PYTHON`、`LAOZU_OPENCV_SRC`、`LAOZU_SEVENZIP` 覆盖。命令行 `--opencv-src` 和 `--sevenzip` 优先级最高。直接运行 `build.py` 时使用当前解释器及进程环境，需自行准备编译环境并提供源码路径。

各输出目录必须是新目录。可加 `--sevenzip 'D:\Tools\7-Zip\7z.exe'`。默认使用 Windows 11 系统运行库和单格红装判别，另有 `--bundle-ucrt`、`--all-cells` 两个回退选项。原理及试验记录见 [PROPOSAL.md](PROPOSAL.md)。

发布前解压到独立目录做冒烟验证，核对许可、文件清单和版本说明。手动分发生成的 `.7z` 和 `.7z.sha256`，不要分发个人数据或构建环境。构建脚本不上传文件，也不创建发布记录。
