# Yumemi Bot

[中文部署指南（仓库首页）](../README.md#部署)

## 本次同步

- [星图与核对星名](plugins/yumemi_star_atlas/README.md) · 106 张卡均附中文讲解。常规卡的「怎样观测」以中国中纬度晚间为基准，隐藏卡提供「观星活动」。讲解来源链接仅保存在 `guide.json` 的 `sources` 字段中，按卡片 ID 查询。配图署名与出处见 `assets/catalog.json`。 [观测条件与来源核对](../README.md#每日星图与星名查证)
- [群头衔](plugins/yumemi_group_titles/README.md) · 查询 QQ 群成员的专属头衔和群等级。
- **表情选择与冷却** · 表情终选时，`fast_model` 会收到回复正文、目标消息片段和候选表情标签。回复成功发送表情后，同一会话暂停自动配图 90 秒。
- **FAISS 中文路径** · 修复 Windows 下中文路径中的索引读写问题。
- [Windows 快捷启动与重连](ops/README.md)

Yumemi Bot uses the MaiBot v1.4.10 host and its existing chat, memory, image, and tool systems. The deployment scripts keep the runtime workspace and host model catalog under `.yumemi-runtime`. The model installer reads credentials from the process environment and writes them to that Git-ignored catalog.

## Install and initialize

On Windows x64, open PowerShell at the repository root with Git on PATH. `Install` requires at least 6 GiB of free space and installs uv 0.13.14 and Python 3.13.18. Set `DEEPSEEK_API_KEY` and `DASHSCOPE_API_KEY` in the same PowerShell session before the second command.

```powershell
.\yumemi\ops\deploy.ps1 Install
.\yumemi\ops\deploy.ps1 Init -Workspace workspace -Port 18001 -ApplyModels
```

The model overlay uses `deepseek-flash` for both chat aliases and DashScope's `text-embedding-v4` for embeddings. DeepSeek chat and web search share `DEEPSEEK_API_KEY`. On an already configured instance, `Init -ApplyModels` selects the overlay model lists and fills in missing task settings. Existing task settings such as `max_tokens` and `hard_timeout` are retained.

Omitting `-ApplyModels` still initializes the instance, applies the persona, and installs SnowLuma. It prints whether the credentials are present and skips the model overlay. To preview the model changes after initialization, run the model installer with `--select` and omit `--apply`. Replace `INSTANCE_ID` with the directory name under `.yumemi-runtime/workspace/bots/`.

```powershell
.\.yumemi-runtime\venv\Scripts\python.exe -B yumemi\config\install.py --host-dir .yumemi-runtime\workspace\host --instance-dir .yumemi-runtime\workspace\bots\INSTANCE_ID --select
```

The instance plugin directory is `.yumemi-runtime/<workspace>/bots/<instance-id>/plugins/`. `Init` installs SnowLuma there. Install the [star atlas](plugins/yumemi_star_atlas/README.md) and [group titles](plugins/yumemi_group_titles/README.md) separately. For the star atlas, copy `_manifest.json`, the runtime Python files (including `guide.py`), `guide.json`, `star_names.json`, `fonts/`, and the entire `assets/` directory into the instance's `plugins/yumemi_star_atlas/`. Keep `guide.json` beside `plugin.py` so drawn cards include their guides. [Full installation checklist](../README.md#4-安装群头衔和星图插件)

## Connect QQ through OneBot

`InstallNapCat` stages the pinned NapCat 4.18.42 Windows Node package and requires at least 4 GiB of free space. With a supported local QQ installation, launch it from the repository root.

```powershell
.\yumemi\ops\deploy.ps1 InstallNapCat -Workspace workspace
.\.yumemi-runtime\napcat-4.18.42\napcat.bat
```

Complete first-run setup and QR login in NapCat. Create a OneBot V11 forward WebSocket server on `127.0.0.1:3001` and leave NapCat running. The adapter's `config.toml` is in the instance's `plugins/MaiBot-SnowLuma-Adapter/` directory. Keep its client endpoint on loopback and match the OneBot port and any token configured in NapCat. NapCat's own WebUI uses a separate port.

After NapCat has connected, start and inspect MaiBot.

```powershell
.\yumemi\ops\deploy.ps1 Start -Workspace workspace
.\yumemi\ops\deploy.ps1 Status -Workspace workspace
```

The MaiBot WebUI port is saved during the first `Init` and defaults to `18001`. `Start` uses the saved port. Keep both default actions in the instance's `config/adapter_policy.toml` set to `block` and add allow rules for the intended test group and private accounts. A `running` status confirms the bot process is running. Use the [reconnection guide](ops/README.md) to check the OneBot connection.

## Memory scope

The persona installer enables strict session scope. Shared chat memories stay in their originating group or private chat. Users can explicitly keep a personal name or preference across their own sessions with messages such as `在所有会话中记住我的称呼：北斗小满` or `在所有会话中记住我的偏好（饮品）：乌龙茶`. Use `在本会话中更正我的称呼：...` to change a session value, and `在本会话中忘记我的称呼` to withdraw it. A portable preference remains tied to that sender's platform identity.

## Validate and operate

Run offline configuration checks before connecting an account.

```powershell
.\.yumemi-runtime\venv\Scripts\python.exe -B yumemi\config\probe.py --smoke
.\.yumemi-runtime\venv\Scripts\python.exe -B -m yumemi.persona.smoke --instance-dir .yumemi-runtime\workspace\bots\INSTANCE_ID --host-dir .yumemi-runtime\workspace\host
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
