# 飞书群机器人通知

Stella 默认不向飞书群发送消息。两种通知分别配置，可只启用其中一种。

| 用途 | 脚本 | 运行时所需的环境变量 |
| --- | --- | --- |
| 发送知识库访问卡片 | `feishu_bot.py` | `FEISHU_WEBHOOK_URL` 和 `KB_ACCESS_URL`，缺一不发送 |
| 通知法答网检查结果 | `fada-wang/check_update.py` | `FADA_FEISHU_WEBHOOK`，留空时只检查和更新本地内容 |

## 准备机器人

在目标飞书群的设置中打开「群机器人」，添加自定义机器人。确认群成员和用途后，复制该机器人的 Webhook 地址。建议为两种用途分别创建机器人。

**如果地址曾出现在公开代码、提交历史或日志中，请先在飞书群中停用或移除原机器人。** 需要继续发送时，重新创建机器人并使用新地址。删除源码里的地址无法使旧地址失效。

以下命令在项目根目录执行，适用于装有 Bash 的交互式终端。按提示粘贴地址，输入时不回显。命令只给当前任务设置环境变量，无须修改源码。不要把真实地址写入命令、脚本、文档或截图，也不要打印环境变量排查问题。

## 发送知识库访问卡片

1. 在项目根目录运行 `python3 start.py`，或使用已经启动的 Stella 服务。
2. 选择群成员有权访问的知识库 HTTPS 地址。可以使用[私有部署](PRIVATE_MAC_DEPLOY.md)的访问入口。使用 ngrok 等临时入口时，先确认访问控制已生效。群成员会看到卡片中的链接，请勿在链接里附带密码或令牌。
3. 在另一个终端的项目根目录运行以下命令。输入知识库机器人的 Webhook 和知识库访问地址后，脚本会发送卡片。

```bash
bash -c '
set +x
set -e
read -r -s -p "知识库机器人 Webhook： " FEISHU_WEBHOOK_URL
printf "\n"
read -r -s -p "知识库 HTTPS 访问地址： " KB_ACCESS_URL
printf "\n"
export FEISHU_WEBHOOK_URL KB_ACCESS_URL
exec python3 feishu_bot.py
'
```

临时入口地址变化后，使用新访问地址重新发送卡片。访问失败时，先核对服务是否运行、入口是否有效，以及接收人是否有访问权限。

## 检查法答网更新

只需本地检查时，在未设置 `FADA_FEISHU_WEBHOOK` 的环境中执行以下命令。

```bash
(cd fada-wang && python3 check_update.py)
```

如需把检查结果发送到群，在项目根目录执行以下命令，输入法答网机器人的 Webhook。即使没有新增答问，脚本也会尝试发送检查结果。

```bash
bash -c '
set +x
set -e
read -r -s -p "法答网机器人 Webhook： " FADA_FEISHU_WEBHOOK
printf "\n"
export FADA_FEISHU_WEBHOOK
cd fada-wang
exec python3 check_update.py
'
```

定时任务请通过本机的凭据管理工具为对应任务单独提供变量。法答网脚本不会沿用知识库机器人的地址。
