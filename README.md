# 老祖工具箱

在浏览器里上传背包截图获取摆放方案，或导入前辈录屏和弟子截图查找后天机缘。Android 背包助手还可以在游戏内按方案自动摆放。

**[在线使用 · GitHub Pages](https://roadelse.github.io/LaoZu-Toolkit/)**　·　[背包优化](#从截图到摆放方案)　·　[前辈机缘](#查找后天机缘)　·　[Android 背包助手](#android-背包助手)

在线版直接在浏览器内处理截图和录屏。需要 QQ Bot 联动时，可按下方步骤启动本地工作台。

## 快速开始

在仓库根目录用 Bash 运行以下命令，打开 http://127.0.0.1:8780/ 。

```bash
bash app/web/start.sh --no-qq
```

本地工作台需要 Python 3.13、支持 C++20 的编译器和 Node.js。启动脚本会查找已装好依赖的 Python 环境，也可通过 `uv` 自动准备。首次启动需联网，机缘页会用 npm 和 curl 下载录屏解析组件。首次优化会编译求解器。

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

如果「可觉醒」提示挡住了装备，或识别校核失败，请根据页面提示的行列检查对应格子，等遮挡消失、动画结束后重新截图。本地服务和命令行会把识别的截图归档到 `Screenshot/`。

## 查找后天机缘

![前辈机缘页面，展示后天机缘图谱和筛选条件](material/acoppo-demo.webp)

- 输入机缘名或点击树卡片，查看完整的升降档关系和各节点效果。按属性、形态或词条筛选，按住 Shift 依次点击两个形态可精确匹配双形态。按 Esc 清空筛选。
- 在继承界面缓慢滚动前辈列表并录屏，让每张卡片都完整出现。打开「前辈清单」，选择或粘贴录屏即可自动解析。清单会合并跨帧重复的前辈，显示头像、昵称、属性和四个机缘槽位。
- 游历结束后，在「前辈清单」中多选或粘贴弟子详情截图即可追加，姓名和后天机缘相同的弟子只保留一次。导入录屏会重建清单，混选时先处理录屏。清单显示最近解析时间。如果提示可能漏掉前辈，可回看标出的录屏时间点核对名单。仅本地工作台会将识别成功的截图保存到 `Screenshot/houtian/`。
- 解析前可选择 1～8 个帧识别线程，默认 4 个。完成后展开「解析总耗时」，可查看解码方式、像素格式、跳过帧数和各阶段耗时。
- 鼠标悬停在机缘词条上可查看属性效果。开启「高亮前辈已有机缘」后，效果下方会列出拥有该机缘的前辈。录屏在浏览器中解析，清单保存在当前浏览器的站点数据里。更换浏览器、域名或端口后需要重新导入。

## Android 背包助手

在 Android 11 及以上设备上启用无障碍服务，打开游戏背包，确保上方装备全部完整可见。点击悬浮球「包」开始优化，核对装备数量与目标图后，建议先用「摆放一步」验证落点，再用「连续摆放」。

助手只处理已识别的装备。若目标装备被挤到屏外，手动滑动上方列表后点「重新查看上方装备」。扩格仅供预览。锁屏、切换应用或手动修改棋盘后，请重新优化。

[观看 2 倍速演示（720p，无声，约 13 秒）](https://roadelse.github.io/LaoZu-Toolkit/material/android-app-demo.mp4) · [仓库内的 MP4](material/android-app-demo.mp4) · [查看 Android 发布版本](https://github.com/Roadelse/LaoZu-Toolkit/releases) · [安装及构建说明](app/android/README.md)

[![Android 背包助手演示，依次展示优化设置、方案预览和自动摆放](material/android-preview.webp)](https://roadelse.github.io/LaoZu-Toolkit/material/android-app-demo.mp4)

## 接入 QQ Bot

运行 `bash app/web/start.sh` 启动带 QQ 联动的工作台。首次使用时，点击本机背包页的「配置 QQ Bot」，填写 AppID 和 AppSecret，保存后自动连接。也可以运行 `bash app/qqbot/start.sh` 单独启动，在终端按提示输入凭据。

两种方式共用 `.local/qq-bot.json`，同一账号选择一种方式启动即可。私聊发送截图，或在群里 @ 机器人并附图，机器人会根据当前设置优化并回复摆放图。识别失败时会提示需要检查的位置。[QQ 配置说明](app/qqbot/README.md)

私聊直接发送命令，群聊中先 @ 机器人。设置按会话和发送者分别保存，重启后继续生效。工作台收到 QQ 截图时，自动同步该截图入队时的设置。

| 命令 | 作用 |
| --- | --- |
| `/ae`、`/noae` | 有锁格时使用快速装入，分别允许或禁止扩格。默认禁止。单发 `/ae` 静默保存，随图发送直接回图，需扩格的位置标有金框和「扩」。 |
| `/br`、`/nobr` | 无锁格时选择最优共鸣（优先满格，60 秒）或恢复默认快速模式（10 秒）。 |
| `/config` | 查看当前两项设置和切换指令。 |

## 其他使用方式

| 入口 | 在仓库根目录运行 | 默认端口 |
| --- | --- | --- |
| 仅使用本地背包服务 | `bash app/backpack/start.sh` | 8781 |
| 仅使用前辈机缘页 | `bash app/acoppo-static/start.sh` | 8783 |
| 构建并预览静态背包页 | `bash app/backpack-static/start.sh --build` | 8784 |
| 预览两个页面组成的静态站 | `bash app/web-static/start.sh` | 8782 |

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
