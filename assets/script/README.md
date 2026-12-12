# APK 装备资料提取

使用 Python 3.10 或以上。从仓库根目录运行以下命令。

```bash
python -m pip install -r assets/script/requirements.txt
python assets/script/extract_apk.py /path/to/unpacked-apk --download-missing
```

用新的解包目录重新运行同一条命令即可更新。默认输出 `assets/catalog.json` 和 `assets/images.zip`，并生成供本地使用的 `assets/images/`。清单内的图片路径相对于 `catalog.json`，其中 `acoppo.images` 保存机缘页底图和角标的发布文件名与存储路径。重新导出背包素材时会保留这些图片。可用 `--output` 将清单和图片包一起生成到其他目录。图片按内容寻址，相同内容只存一份。每次导出按固定顺序生成 ZIP，完整导出后，脚本原子更新清单，再清理旧清单遗留的生成图。如果本地背包服务或 QQ Bot 正在运行，导出完成后重启进程以载入新清单。

`assets/.local/` 存放可重建的模板缓存、下载的资源包、实验结果和资料报告。图片缓存可从同目录的 ZIP 自动还原。Git 跟踪清单和 ZIP，解包目录 `assets/images/` 作为本地缓存。

## 补齐官方按需图像

APK 的资源索引也记录运行时才下载的精灵。使用 `--download-missing` 时，脚本读取该 APK 的 `assets/data/webinfocfg.bin` 和 `assets/updateconfig.xml`，从声明的 HTTPS 地址获取对应版本的装备主图、缩略图和依赖包。下载按清单核对文件大小、UnityFS 包头以及服务器提供的 Content-MD5，并记录 SHA-256。包缓存位于 `assets/.local/web-bundles/`，再次执行会按版本复用已校验的包。

```bash
python assets/script/extract_apk.py reference/app-directory --download-missing
```

从同版本客户端取到补充资源包后，将所在目录传给 `--extra-bundles`。可多次传入这个参数。启用 `--require-complete` 时，脚本有缺项仍会保存清单并返回 2，便于自动检查。返回 1 表示本次提取失败。

```bash
python assets/script/extract_apk.py /path/to/unpacked-apk \
  --extra-bundles /path/to/downloaded-bundles --require-complete
```

## 2611241500 验收

已从该 APK 声明的 `web_2611241500` 目录取得 9 个补充包，其中 8 个含红装主图，另一个含缩略图。正式目录已排除水系历史剑装「冰魄华盖」和「万载玄冰」。当前本地导出覆盖 370 条阶级记录、740 个主图及缩略图引用。82 件红装中，26 件与其他红装共用识别字段，为这 26 件保留 114 张逐格裁片。

`--require-complete` 检查 APK 配置及其引用的图像。正式目录中的 82 件红装均有 0～5 星结构化配置与 1～5 档觉醒原文。定位、身份识别和基础属性计算所需的素材与配置齐全。详细字段见 `catalog.json` 中的 `summary.missing`。

按属性和品级的长老数量、觉醒覆盖和星级配置来源见 [红装与长老对账](../.local/RED-EQUIPMENT-2611241500.md)。

## 目录字段

- `equipment` 按装备分组，`grades` 每阶保存游戏 ID、攻防血、共鸣、主描述、术语引用和主图／缩略图。每件装备记录属性、类型和从左上开始的零基占格坐标。
- 主图和缩略图使用保留透明度的 WebP，最长边分别限制为 320 和 96 像素，色彩质量为 86，透明度质量为 100。装备主图渲染和新增目录都读取这套展示素材。
- `grades[].images.main.cells` 仅为形状、属性、类型、品阶及共鸣存在歧义的红装记录逐格裁片，筛选与识别模块共用同一规则。裁片从 APK 原画切出，以 PNG 保存，默认每格 128 像素，可用 `--cell-size` 调整。棋盘模板和角标也继续使用 PNG。
- `terms` 以游戏的 `tips_N` 数字 ID 索引，包含效果原文、纯文本和从原文抽出的数值。保留原文可核对数值的作用对象、单位和条件。
- 各阶装备的 `equipment_skills` 保存 `WanderingEquipSkill` 的被动类型、描述和参数。红装的 `awakening` 保存逐档原文及 `effects`，由 `TeacherAwakening` 关联 `TeacherAwakenEffect`。类型 2 的效果进一步展开引用的装备被动。
- `teacher_star_config` 保存通过觉醒表关联的长老及其品级、六个星级门槛、属性和合成数量参数，以及 `TeacherStarAffect` 的帮助效果原文。`attribute_bonus_raw` 保存变化档位的原值，`attribute_bonus_percent` 保存各档当前适用的百分比，取最近一个已达到的门槛值除以 100。`stats` 保存装备基础攻防血。出处见各字段的 `source` 或 `level_source`。[界面文案与换算依据](../.local/RED-EQUIPMENT-2611241500.md)
- `board.background` 保存游历底板精灵的不透明中心色和采样位置，供棋盘定位、格缝连通检查及模板合成使用。`board.empty_cells` 包含三种空格状态。扩展状态使用预制体里的底图、九宫格按钮及加号组合。`board.markers` 包含属性、类型、共鸣底图和觉醒火苗。共鸣与觉醒数字由 TextMeshPro 动态绘制，导出的是各自字体图集内的距离场字形和排版参数。
- `summary.missing` 汇总缺失资源包与待补字段。`excluded_rows` 保留排除的配置条目，便于检查游戏更新是否改变了装备分类。
