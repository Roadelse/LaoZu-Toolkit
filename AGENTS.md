# 开发指南

## 代码入口

- `component/` 实现核心算法。用 `python -m component <命令> --help` 查看参数。`board`、`inside`、`outside` 分别对应 `board_recognition/`、`equipment_identify/`、`equipment_outside/`。`workflow/` 组织单图和批量识别及校核，`optimizer/` 求解和出图。
- `app/backpack/` 与 `app/qqbot/` 直接调用核心模块，`app/web/` 负责组合和事件同步。独立 Bot 和工作台共用账号、队列和进程锁。配置测试使用临时目录和模拟凭据。
- `app/web-static/` 组装 `backpack-static/` 和 `acoppo-static/`。静态背包有独立的 JS/WASM 实现。修改识别、评分或优化逻辑时检查两端差异，重建后再测。机缘页录屏依赖由 `vendor-build/` 生成。

## 容易引入回归的地方

- 棋盘只有不可用、可用未部署、已部署三态。风险单独记录。只有仍有不可用格时才走快速装入。优化和渲染必须使用同一份可用格集合。
- 用原分辨率判断格缝和觉醒火苗。光效会飘入空格，结合漩涡纹理判断。可觉醒提示覆盖的格子必须能确认是空格或锁格，否则中止并报告行列。
- 属性角标同时看字形与颜色。候选分差小就结合整件占格、品阶和共鸣继续排序，保留最低可信度检查。盘外沿用盘内格尺寸和角标偏移。盘内外仅同字段红装允许用单格原画消歧。
- 优化超时只返回当前最佳解。只有完成最优性证明才能标为最优。

## 数据与验证

- 正式素材为 `assets/catalog.json` 和 `assets/images.zip`。解包目录 `assets/images/` 和应用内生成的副本可重建。更新素材走 `assets/script/`。运行时禁止依赖 `reference/`、`component-prior/`。保管好 `.local/qq-bot.json`，清理缓存时避开用户配置。
- `Screenshot/example/` 保留 10 张原样复制的截图，每张最多 500,000 字节。更换默认示例时同步网页和 README。完整语料在本地 `Screenshot/`，非法样本在 `Screenshot/illegal/`。
- 识别回归优先跑下面的示例集，再用本地全量语料复测。每次指定新的输出目录。对照装备 ID、占格和觉醒等级，结合爆炸图检查误拆和漏识别。

```bash
python -m component batch --input-dir Screenshot/example --output-dir component/.local/check --explosion
python -m unittest discover -s component/tests
```

静态背包的识别、计分对照和浏览器测试见 `app/backpack-static/tests/`。机缘录屏回归入口为 `app/acoppo-static/tests/ancestor-video.cjs`，需要 Playwright 和本地录屏。
