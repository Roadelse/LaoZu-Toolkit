# QQ 背包机器人

从仓库根目录运行 `bash app/qqbot/start.sh`。私聊机器人发送背包截图，或在群聊中 @ 机器人并附图。机器人识别截图，自动运行快速优化，然后在原会话回图。识别无法通过校核时，回复原因和可疑格坐标。

配置读取顺序为 `QQ_BOT_APP_ID` 和 `QQ_BOT_APP_SECRET` 环境变量，`QQ_BOT_CONFIG` 指定的文件，仓库下的 `.local/qq-bot.json`。配置文件使用 `app_id` 和 `app_secret` 两个字段。缺少可用配置时，终端会提示输入 AppID 和 AppSecret，保存到 `.local/qq-bot.json` 后启动。

使用 `bash app/web/start.sh` 组合启动时，本机背包页还会同步显示 QQ 截图和优化进度。两种启动方式共用 `.local/qqbot/` 下的队列和进程锁。
