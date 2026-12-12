# 背包装备优化 CLI

在仓库根目录运行。输入可以是游戏截图，也可以是识别模块导出的 `recognition.json`。使用截图时需要安装 `component/requirements.txt`，识别前会把原图去重归档到 `Screenshot/`。首次优化用 C++20 编译器生成可复用的位板求解器，默认调用 `g++`，也可用环境变量 `CXX` 指定。

```bash
python -m component.optimizer --input Screenshot/20260914c.jpg \
  --mode quick --output component/.local/optimizer/quick.json \
  --image-output component/.local/optimizer/quick-layout.png

python -m component.optimizer --input Screenshot/douqiang-261116.jpg \
  --mode deep --objective attack --time-limit 5 \
  --output component/.local/optimizer/deep-attack.json

python -m component.optimizer \
  --input component/.local/corpus-1129-native-awakening/20260914c.jpg/recognition.json \
  --mode deep --objective health --time-limit 10
```

## 模式

| 模式 | 比较顺序 | 搜索 |
| --- | --- | --- |
| `quick` | 占用格数、共鸣评分 | 从原布局出发，交替贪心重建和局部移除重插。仍有可填空间时，用有限宽度的逐格搜索补齐。默认预算 0.4 秒。 |
| `deep` | 所选指标、占用格数 | 以启发式解热启动，使用 64 位位板分支定界。默认预算 5 秒。 |

深度模式的 `--objective` 支持 `resonance`、`health`、`attack`、`defense`。同一份截图里的已部署和待摆放装备共同进入候选池。每件装备保持固定朝向，只允许平移，并带回原实例编号。求解器可以留空和不装入装备。锁定或待开格不可用。

## 评分

- 共鸣评分是装入装备的 APK 基础共鸣和相邻增益之和。把相邻被动文案规定的比例折算到受益装备的基础共鸣，含伤害、护盾、治疗等相邻被动。同一条攻防血被动的比例只折算一次。四邻接的同一对装备只检查一次，即使接触多条格边。两件装备各自的被动可以同时生效。共鸣评分用于摆放比较。
- 攻防血按装备提供的静态属性估算。先用估算的长老星级修正红装基础值，再将该属性的自身觉醒、相邻、全背包光环加成按比例相加。计算中保留小数。伤害、护盾、治疗和按回合触发的战斗效果不计入面板属性。
- 觉醒按红装实例的等级读数取用。阶段升级替换同一觉醒被动时采用最新档位。非红装火苗按显示异常处理。长老星级按棋盘内外同一红装的件数一次性估算，1 件按 1 星，2 件橙长老红装按 3 星，2 件紫长老红装按 5 星。超出规则的组合会提示并使用 0% 星级加成。红装觉醒等级无法读出时会提示并按 0 觉醒计。
- 当前攻防血属于装备估算模型。游戏内角色的最终面板、动态状态与结算取整有待用换装前后的数值继续核对。

## 输出

省略 `--output` 时将 JSON 写到标准输出。`before` 和 `after` 各含四项数值、装入和未装入装备清单、从 1 开始的格坐标及棋盘数组。棋盘里的 `#` 表示不可用，`.` 表示空格，其余为装备实例 ID。

使用 `--image-output PATH.png` 同时导出最终摆放示意图。装备的占格、内部格缝及交点均从原截图裁剪，保留截图的角标和特效。棋盘使用原图的格距，锁格保留原位的截图裁片。PNG 标明优化指标的前后数值、占格数和未装入件数。导出需要 `component/requirements.txt` 中的图像依赖。

输入 `recognition.json` 时，PNG 会读取 JSON 中记录的原截图。如果原图已移动，可以加 `--source-image 原截图路径`。如果识别文件包含截图哈希，会用它核对原图。

深度结果的 `search.status` 为 `optimal` 时，所选目标及其同分占格已在当前模型下证明最优。预算用完时返回 `time_limit`、当前最佳合法摆放和评分上界。快速结果为 `heuristic`，按占格数、共鸣评分排序，连续未能改善时提前返回。首次编译及截图识别单独花费时间，`--time-limit` 针对搜索。

## 截图回归

322 张原图均通过识别校核。默认快速预算 0.4 秒下，全部达到该图可摆入的最大格数。达到容量或装备总占格上限即可确认最大格数，其余用只比较格数的位板搜索独立核对。四种深度目标各跑 322 张，统一以 0.12 秒检验限时行为。共鸣 91 张、攻击 178 张、防御 210 张、生命 196 张在该预算内证明最优，其余返回合法的当前最好解。[逐图结果](../.local/optimizer/corpus-1129.json)
