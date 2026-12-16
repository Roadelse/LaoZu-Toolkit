# QQ 背包机器人

在仓库根目录运行 `app\qqbot\start.bat`（Windows）或 `bash app/qqbot/start.sh`（Linux 和 WSL）。私聊机器人发送背包截图，或在群聊中 @ 机器人并附图。机器人识别截图，按当前配置优化，然后在原会话回图。识别无法通过校核时，回复原因和可疑格坐标。

私聊直接发送命令，群聊中先 @ 机器人。设置按会话和发送者保存，重启后继续生效。每张截图使用入队时的设置，工作台载入 QQ 截图时同步显示。

| 命令 | 作用 |
| --- | --- |
| `/ae`、`/noae` | 有锁格时快速装入，分别允许或禁止扩格。默认禁止扩格。单独发送 `/ae` 时静默保存，随图发送时直接回图。实际需要扩充的格子用金框和「扩」标记。 |
| `/br`、`/nobr` | 无锁格时切换到最优共鸣（优先满格，60 秒）或默认快速模式（10 秒）。 |
| `/config` | 查看当前设置及两组切换指令。 |

## 账号与数据

在仓库根目录运行 `python new_machine.py` 查看当前系统的配置文件。可以在首次启动时按终端提示输入，也可以在该 YAML 中直接填写以下字段。凭据以明文保存，请保护本机文件，勿粘贴到日志或提交到 Git。

```yaml
qq_bot_app_id: null      # 填写带引号的数字字符串
qq_bot_app_secret: null  # 填写带引号的 AppSecret
qq_bot_data_dir: null    # 默认 .local/qqbot
```

`QQ_BOT_APP_ID`、`QQ_BOT_APP_SECRET`、`QQ_BOT_DATA_DIR` 可分别覆盖对应字段。`QQ_BOT_CONFIG` 可指定其他 YAML 路径，也兼容读取旧版 JSON。临时覆盖不会写回文件。用项目 Python 运行 `python new_machine.py --import-qq` 可导入旧 `.local/qq-bot.json`，保留原件并拒绝覆盖已有凭据。

使用 `app\web\start.bat` 或 `bash app/web/start.sh` 组合启动时，本机背包页还会同步显示 QQ 截图和优化进度。两种启动方式默认共用 `.local/qqbot/` 下的队列和进程锁。
