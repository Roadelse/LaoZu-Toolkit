# 开发指南

## 代码入口

- 在仓库根目录运行 `python new_machine.py` 生成或定位 Git 忽略的 `.local/environment/<sys.platform>/<机器哈希>.yaml`。配置优先级为命令行、环境变量、本机 YAML、默认发现。修改字段时同步 `environment.example.yaml`、`app/dev_env.py` 和测试。模板只填 null，注释标明变量名、文件或目录及示例路径。
- Windows 和 Linux 各用本机工具链。Windows 静态背包使用 em++.bat 和 emcmake.py，CMake 缓存按平台隔离。两边共用 dist，不要并发重建。Windows EXE 通过 `app/windows/build.bat` 手动构建，发布整个目录的 7z 和校验文件。

- Windows 源码入口为各应用的 `start.bat`，与对应的 `start.sh` 同目录。`app/windows/` 仅用于 Windows EXE 打包与发布。依赖裁剪仅限该发布包，源码开发、标准 Web 和 WSL 保留官方依赖。
- `component/` 实现核心算法。用 `python -m component <命令> --help` 查看参数。`board`、`inside`、`outside` 分别对应 `board_recognition/`、`equipment_identify/`、`equipment_outside/`。`workflow/` 组织单图和批量识别及校核，`optimizer/` 求解和出图。
- `app/backpack/` 与 `app/qqbot/` 直接调用核心模块，`app/web/` 负责组合和事件同步。独立 Bot 和工作台共用账号、队列和进程锁。QQ 偏好按会话和发送者保存在 `.local/qqbot/web-jobs.sqlite3`，图片入队时保存配置快照。网页通过 `app/web/feed.py` 的任务事件同步快照。配置测试使用临时目录和模拟凭据。
- 服务版背包在 `app/backpack/static/`，静态版在 `app/backpack-static/src/`，修改共用界面时核对两端。两站共用 `app/acoppo-static/` 的机缘页和 `tool-shell.css`。
- `bash app/web-static/start.sh` 启动时检查背包构建输入，按需重建并组装发布目录。页面源码修改后重启预览，避免直接修改 `dist/`。静态背包有独立的 JS/WASM 实现。修改识别、评分或优化逻辑时检查两端差异，重建后再测。机缘页录屏依赖由 `vendor-build/` 生成。
- `app/android/` 是 Android 11+ 背包助手。`HelperService.kt` 管理窗口、截图和手势，`app/src/main/assets/` 下的 `planner.mjs` 规划动作，`verify.mjs` 复核落位。Gradle 从 `app/backpack-static/src/` 打包 JS，从 `dist/` 读取 WASM、加载器和数据。修改静态背包识别逻辑时同时检查 Android。
- 前辈清单的录屏导入会重建清单，截图按姓名和机缘追加。仅 `app/web/` 向页面注入截图归档地址。样本和录屏在 `Screenshot/houtian/`，静态站只在浏览器内处理。

## 容易引入回归的地方

- 棋盘只有不可用、可用未部署、已部署三态。风险单独记录。只有仍有不可用格时才走快速装入。优化和渲染必须使用同一份可用格集合。
- 用原分辨率判断格缝和觉醒火苗。光效会飘入空格，结合漩涡纹理判断。可觉醒提示覆盖的格子必须能确认是空格或锁格，否则中止并报告行列。
- 属性角标同时看字形与颜色。候选分差小就结合整件占格、品阶和共鸣继续排序，保留最低可信度检查。盘外沿用盘内格尺寸和角标偏移。盘内外仅同字段红装允许用单格原画消歧。
- Android 复核按装备、觉醒和占格核对，不能假定上方位置不变。扩格方案只预览。锁屏、窗口切换或显示配置变化后废弃旧方案，禁止沿用旧坐标。
- 优化超时只返回当前最佳解。只有完成最优性证明才能标为最优。
- 录屏追踪与裁片择优分开处理。跳过静止帧时保留周期复查，跨段去重需多行词条和头像共同确认。同名卡片可属于不同前辈。检查解码回退、局部复制和 OCR 复核，累计线程耗时会重叠。
- QQ 有锁格时按 `/ae` 设置扩格预算，无锁格时按 `/br` 选择快速或最优共鸣。两版网页的最优模式默认优先满格。

## 数据与验证

- 正式素材为 `assets/catalog.json` 和 `assets/images.zip`。解包目录 `assets/images/` 和应用内生成的副本可重建。更新素材走 `assets/script/`。原始启动图标由清单的 `launcher_icon` 引用，网页合成图标为 `assets/icon-laozu-toolbox.png`，服务端直接读取，静态站构建时复制。运行时禁止依赖 `reference/`、`component-prior/`。保护 `.local/environment/`、`.local/qqbot/` 及旧版备份。QQ 凭据直接从 YAML 读取，禁止导出到构建子进程、日志、发布包或提交内容。旧 JSON 仅用于迁移。源码版通过 `python new_machine.py --import-qq` 显式导入，勿把旧版凭据自动复制到所有机器。EXE 使用 `%LOCALAPPDATA%\LaoZu-Toolkit\config\environment.yaml`，测试时隔离 LOCALAPPDATA。
- `Screenshot/example/` 保留 10 张原样复制的截图，每张最多 500,000 字节。更换默认示例时同步网页和 README。完整语料在本地 `Screenshot/`，非法样本在 `Screenshot/illegal/`。
- 识别回归优先跑下面的示例集，再用本地全量语料复测。每次指定新的输出目录。对照装备 ID、占格和觉醒等级，结合爆炸图检查误拆和漏识别。

```bash
python -m component batch --input-dir Screenshot/example --output-dir component/.local/check --explosion
python -m unittest discover -s component/tests
```

静态背包的识别、计分对照和浏览器测试见 [静态背包说明](app/backpack-static/README.md)。常规截图和 `Screenshot/illegal/` 分开导出基准并分别对照。Windows 包发布前用隔离目录验证启动、QQ 保存与重启读取、识别和求解，并核对 7z 校验值。机缘回归需要 Playwright 和对应本地录屏。默认使用 `Screenshot/houtian/后天机缘继承列表-1213.mp4`，核对 80 位前辈、320 个槽位和跨帧去重。

```bash
node --test app/android/tests/planner.test.mjs
node app/acoppo-static/tests/ancestor-video.cjs
node app/acoppo-static/tests/ancestor-video.cjs --screenshots
python -m unittest app.test_local_env app.qqbot.tests.test_config app.windows.test_migration
python -m unittest app.qqbot.tests.test_qqbot app.web.tests.test_integration app.backpack.tests.test_board_modes
```

Android 构建、回放及签名见 `app/android/README.md`。构建后运行 `python app/android/tests/replay.py` 对照示例，追加 `--video` 验证摆放录屏。勿提交明文签名库、密码或本地 APK。
