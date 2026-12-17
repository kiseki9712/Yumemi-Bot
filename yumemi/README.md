# Yumemi Bot

## 本次同步

- [星图与核对星名](plugins/yumemi_star_atlas/README.md) · 查看星图，核对星体名称。
- [群头衔](plugins/yumemi_group_titles/README.md) · 查询 QQ 群成员的专属头衔和群等级。
- **表情选择与冷却** · 表情终选时，`fast_model` 会收到回复正文、目标消息片段和候选表情标签。回复成功发送表情后，同一会话暂停自动配图 90 秒。
- **FAISS 中文路径** · 修复 Windows 下中文路径中的索引读写问题。
- [Windows 快捷启动与重连](ops/README.md)

Yumemi Bot uses the MaiBot v1.4.10 host and its existing chat, memory, image, and tool systems. The deployment scripts keep the runtime workspace under `.yumemi-runtime` and the model credentials in environment variables.

## Install and initialize

Run these commands in PowerShell from the MaiBot repository root.

```powershell
.\yumemi\ops\deploy.ps1 Install
.\yumemi\ops\deploy.ps1 Init -Workspace workspace -Port 18001 -ApplyModels
```

Before `Init -ApplyModels`, set `DEEPSEEK_API_KEY` and `DASHSCOPE_API_KEY` in the process environment. MaiBot reads DeepSeek credentials for chat and web search, and DashScope credentials for `text-embedding-v4`. The installer does not copy credential values into the repository.

To inspect the model configuration plan without changing it, omit `-ApplyModels` and review the reported missing environment variable names. Set credentials before applying the model overlay.

## Connect QQ through OneBot

The initialized bot includes the pinned MaiBot SnowLuma OneBot adapter. In NapCat, create a OneBot V11 forward WebSocket server listening on `127.0.0.1:3001`. In the bot's `plugins/MaiBot-SnowLuma-Adapter/config.toml`, keep the client host and port aligned with NapCat. If you enable token authentication, set the same token in NapCat and the adapter's `[client].token` field. Keep the endpoint on loopback. Then sign in to the QQ account in NapCat using its normal QR login flow.

`InstallNapCat` stages the pinned Windows Node package. It does not launch NapCat or perform QQ login.

```powershell
.\yumemi\ops\deploy.ps1 InstallNapCat -Workspace workspace -Port 18001
```

After staging, launch `\.yumemi-runtime\napcat-4.18.42\napcat.bat` from PowerShell. NapCat needs a supported local QQ installation. Complete its first-run setup and QR login, then leave NapCat running while MaiBot is online.

After NapCat has connected, start and inspect MaiBot.

```powershell
.\yumemi\ops\deploy.ps1 Start -Workspace workspace -Port 18001
.\yumemi\ops\deploy.ps1 Status -Workspace workspace -Port 18001
```

The adapter policy starts with group and private messages blocked. Review the bot instance's `config/adapter_policy.toml` and allow only the test group and private accounts intended for validation before using it.

## Memory scope

The persona installer enables strict session scope. Shared chat memories stay in their originating group or private chat. Users can explicitly keep a personal name or preference across their own sessions with messages such as `在所有会话中记住我的称呼：北斗小满` or `在所有会话中记住我的偏好（饮品）：乌龙茶`. Use `在本会话中更正我的称呼：...` to change a session value, and `在本会话中忘记我的称呼` to withdraw it. A portable preference remains tied to that sender's platform identity.

## Validate and operate

Run offline configuration checks before connecting an account.

```powershell
.\.yumemi-runtime\venv\Scripts\python.exe -B yumemi\config\probe.py --smoke
.\.yumemi-runtime\venv\Scripts\python.exe -B -m yumemi.persona.smoke --instance-dir .yumemi-runtime\workspace\bots\<instance-id> --host-dir .yumemi-runtime\workspace\host
.\.yumemi-runtime\venv\Scripts\python.exe -B -m yumemi.qa.replay offline --out .yumemi-runtime\evidence\offline.jsonl
.\yumemi\ops\deploy.ps1 Smoke -Workspace workspace -Port 18001
```

`probe.py --live` sends small real API requests when credentials are available. The test journal records messages and tool outcomes, so use synthetic test accounts and do not put secrets in test messages. Manual QQ scenarios and a 24-hour run require an authorized test account and an uninterrupted local process.

Stop the bot cleanly and create a workspace snapshot before upgrades.

```powershell
.\yumemi\ops\deploy.ps1 Stop -Workspace workspace -Port 18001
.\yumemi\ops\deploy.ps1 Backup -Workspace workspace -Port 18001
```

The QQ login, real API billing, cross-session behavior on live accounts, and continuous uptime have to be verified in the local deployment. Offline checks do not establish those results.
