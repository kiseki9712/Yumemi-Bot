# 梦美机器人 · Yumemi Bot

梦美是一个基于 MaiBot 1.4.10 的自托管聊天机器人，以星野梦美的身份在 QQ 群和私聊中交流。她会聊星星，也会聊晚饭。群聊里，她会结合真实 @ 和上下文判断何时接话。星图插件还可以每日发一张天体卡片，并帮助核对星名。

[功能与示例](#功能与示例) · [部署](#部署) · [隐私与局限](#隐私与局限) · [项目结构](#项目结构) · [致谢与许可证](#致谢与许可证) · [原 MaiBot README](README_MaiBot.md)

## 功能与示例

以下对话和指令用于说明交互方式。实际回复由角色配置、会话上下文、模型和已启用的工具决定。示例里的 `@梦美` 和 `@小满` 指在 QQ 客户端选择对应成员产生的真实 @。

### 聊天与会话记忆

梦美的[角色配置](yumemi/persona/persona.toml)让她优先回应明确的呼叫和连贯的对话。遇到同名成员或指代不清时，她可以请对方补一个 @。群聊通常只接当前话题，私聊可以沿着同一个话题聊得更细。

> 群友 · @梦美，北落师门是秋天的星吗？
>
> 梦美 · 在北半球，秋天常能在南方低空找到它。你在哪座城市？我可以按你那里的情况再说具体一点。

应用梦美配置并启用记忆后，共享聊天记忆默认留在原本的群聊或私聊。显式设置的跨会话个人称呼和偏好绑定到发送者的平台身份。可以试试：

- `在本会话中更正我的称呼：小满`
- `在所有会话中记住我的偏好（饮品）：乌龙茶`
- `在本会话中忘记我的称呼`

### 每日星图与星名查证

- **抽取今日星图**。在 QQ 群发送 `@梦美 抽取今日星图`。以北京时间计，同一实例下每个 QQ 账号每天抽一次，各群共享收集进度。同日重看是同一张，跨日可能重复。卡池共 106 张，包含 100 张常规卡和 6 张隐藏卡，单张抽取概率相同。
- **查看图鉴**。发送 `@梦美 我的星图`，查看已有卡片和收集进度，不消耗当天的抽取机会。
- **核对星名**。可以问「北落师门对应什么星表编号？」或「开阳星是哪一颗？」插件优先查本地卡池、别名和星名索引，遇到一名多义会保留候选。需要进一步查证时依赖宿主已配置的联网搜索。

**106 张卡都有中文讲解。** 抽取图上的常规卡附「星图故事」和「怎样观测」，介绍画面里的天体、观测史或明确标注的传说，并提供找星与观测建议。隐藏卡附「相关看点」和「观星活动」，可能涉及原作剧情。下方预览只展示常规卡。

观测建议以**中国中纬度的晚间**为基准。出发前用所在地和日期查星图，确认目标在地平线上方，并避开月光、灯光和遮挡。每张常规卡会说明大致季节、找星路径、器材和目镜中的实际效果。偏南目标在较高纬度可能贴近地平线或根本不升起，可以按卡上的提示换看其他目标，或欣赏图录影像。

**如何核对来源。** 记下抽卡图上的卡片编号，在插件顶层的 `guide.json` 中查同一 ID。讲解与观测建议的参考链接仅保存在该条的 `sources` 字段中。要核查配图出处或署名，用同一 ID 在 `assets/catalog.json` 查看 `source` 和 `credit`。两份文件均包含隐藏卡条目。 [讲解与核查链接](yumemi/plugins/yumemi_star_atlas/guide.json) · [卡池与图片署名](yumemi/plugins/yumemi_star_atlas/assets/catalog.json)

<img src="yumemi/plugins/yumemi_star_atlas/assets/M31.jpg" alt="梦美星图常规卡 M31 仙女座星系的配图" width="360">

**M31 · 仙女座星系**

图像署名：NASA, ESA, Benjamin F. Williams (UWashington), Zhuo Chen (UWashington), L. Clifton Johnson (Northwestern)。图像处理：Joseph DePasquale (STScI)。 [图像来源](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/messier-31/)

<img src="yumemi/plugins/yumemi_star_atlas/assets/M78.jpg" alt="梦美星图常规卡 M78 猎户座反射星云的配图" width="360">

**M78 · 猎户座反射星云**

图像署名：NASA, ESA, J. Muzerolle (Space Telescope Science Institute) and S. Megeath (University of Toledo)。 [图像来源](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/messier-78/)

### QQ 群资料

启用群头衔插件后，可以问 `@梦美 我在这个群的专属头衔是什么？`，也可以用 `@梦美 帮我看看 @小满 在这个群的专属头衔` 查询被真实 @ 的成员。插件从适配器查询群名片、群角色、专属头衔和可用的群等级。当前接口无法核实 QQ 客户端的气泡标签和自定义等级头衔文字。 [群头衔插件说明](yumemi/plugins/yumemi_group_titles/README.md)

### 表情包与 WebUI

自动配图先按情绪或画面描述从已索引的表情库检索，再结合待发正文和目标消息让 `fast_model` 确认是否适合发送。模型可以弃选。一次回复成功发送表情后，同一会话暂停自动配图 90 秒。轻松的玩笑可以配图，安慰或解释时角色提示默认倾向省略。

MaiBot WebUI 用来管理 Bot、聊天资源、模型配置与插件。梦美包含 Windows 中文路径下的 FAISS 索引读写修复。加载索引会先校验并检查维度和条目 ID，失败时可用原始向量重建。索引读写会占用整份索引缓冲区，大型记忆库需预留足够内存。 [多 Bot 宿主说明](docs/multi-bot-host.md)

## 部署

部署脚本针对 Windows x64 和 MaiBot **1.4.10**。准备 Git、可访问下载源的网络，以及可写的本地项目目录。脚本使用 Windows 的 `curl.exe`、`tar.exe` 和 `icacls.exe`。`Install` 开始前要求项目所在盘至少有 **6 GiB** 可用空间，另行执行 `InstallNapCat` 时要求运行目录所在盘至少有 **4 GiB** 可用空间。使用 QQ 时还需准备与所选 NapCat 版本相兼容的本机 QQ 客户端和可扫码的账号。

### 1. 安装环境并初始化工作区

首次部署时，在 PowerShell 中克隆项目并进入仓库。后续命令均从仓库根目录执行。

```powershell
git clone https://github.com/kiseki9712/Yumemi-Bot.git
Set-Location Yumemi-Bot
```

```powershell
.\yumemi\ops\deploy.ps1 Install
.\yumemi\ops\deploy.ps1 Init -Workspace workspace -Port 18001
```

`Install` 在 `.yumemi-runtime/` 下设置目录访问权限，安装固定版本的 uv 和 Python **3.13.18**，用 `uv sync` 根据 [pyproject.toml](pyproject.toml) 解析依赖并同步虚拟环境，另装 `silk-python==0.2.9`。仓库未跟踪 `uv.lock`。`Init` 创建只拥有一个 Bot 的工作区，设置梦美人设和严格会话记忆范围，并安装固定修订的 SnowLuma **1.3.3**。命令结束时输出 `Initialized:` 和实例的实际目录，后续编辑与插件安装都使用这个目录。

| 参数 | 用法 |
| --- | --- |
| `-Workspace` | 默认 `workspace`，对应 `.yumemi-runtime/<工作区>/`。名称以字母或数字开头，后续可用字母、数字、下划线和连字符。 |
| `-Port` | 默认 `18001`，范围 `1024–65535`。首次初始化用它设置宿主 WebUI 端口。`Init` 保留已初始化工作区的现有宿主配置，给 `Start` 传新端口也不会修改监听地址。 |
| `-ApplyModels` | 随 `Init` 使用，将 Yumemi 模型配置写入运行目录并选中对应的模型任务。需要停机。 |
| `-Snapshot` | 随 `Restore` 使用，填写 `Backup` 输出的快照名称。 |

工作区的宿主配置在 `host/config.toml`，Bot 配置、第三方插件和数据在 `bots/<实例 ID>/`。首次初始化的宿主地址是 `http://127.0.0.1:18001/`，有自定义端口时以实际配置为准。若需调整已有工作区的端口，先停机，再修改该工作区宿主配置的 `[webui].port`。

### 2. 配置模型密钥

默认配置用 `DEEPSEEK_API_KEY` 提供 DeepSeek 对话、规划等任务与独立联网搜索。模型目录里的快速档 `yumemi-flash-quick` 和思考档 `yumemi-flash-think` 都使用实际模型 ID `deepseek-flash`，通过请求参数区分思考模式。向量任务使用 DashScope 的实际模型 ID `text-embedding-v4`，密钥来自 `DASHSCOPE_API_KEY`。以下命令在部署用的 PowerShell 会话中交互录入密钥并应用配置。

```powershell
$env:DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'DeepSeek API Key' -AsSecureString)).Password
$env:DASHSCOPE_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'DashScope API Key' -AsSecureString)).Password
.\yumemi\ops\deploy.ps1 Init -Workspace workspace -Port 18001 -ApplyModels
Remove-Item Env:DEEPSEEK_API_KEY, Env:DASHSCOPE_API_KEY
```

首次部署可在录入密钥后直接执行带 `-ApplyModels` 的初始化。省略开关时，脚本仍初始化工作区，只报告模型密钥环境变量是否存在。应用后，密钥会保存在私有的 `host/model_catalog.toml`，实例的 `config/model_config.toml` 保存模型任务选择。已有有效密钥会保留，重新设置环境变量并执行 `Init -ApplyModels` 不会轮换现有密钥。轮换时需在宿主配置中更新对应凭据，DeepSeek 模型提供方和独立搜索服务都要检查。配置文件、密钥和完整快照应留在本机私有目录。默认模型映射见 [模型目录模板](yumemi/config/model_catalog.overlay.toml) 和 [实例任务模板](yumemi/config/model_config.overlay.toml)。

### 3. 连接 QQ 与 NapCat

```powershell
.\yumemi\ops\deploy.ps1 InstallNapCat -Workspace workspace -Port 18001
.\.yumemi-runtime\napcat-4.18.42\napcat.bat
```

1. `InstallNapCat` 下载、校验并解包固定的 NapCat **4.18.42 Windows Node** 包。第二条命令启动它。按 NapCat 的首启流程完成本机 QQ 扫码登录，并保持 NapCat 运行。
2. 在 NapCat 中启用 **OneBot V11 正向 WebSocket 服务端**，监听 `127.0.0.1:3001`。保持 NapCat WebUI 也仅监听回环地址，给 WebUI 配置独立的非默认凭据。若为 OneBot 设置访问令牌，在 Bot 实例的 `plugins/MaiBot-SnowLuma-Adapter/config.toml` 的 `[client].token` 中填入同一值。`[client].server`、`port` 应分别匹配 OneBot 的地址与端口。默认适配器配置为 `client_type = "auto"`、`server = "127.0.0.1"`、`port = 3001`。
3. 在 Bot 实例的 `config/adapter_policy.toml` 中保留群聊、私聊的 `default_action = "block"`。仅在需要的类型下添加经授权的测试目标。群聊填写群号，私聊填写对方账号，不填通配符。以下为新工作区的结构示例，须将示例字符串换成自己的测试目标，并与现有表合并。

```toml
[defaults.group]
default_action = "block"
allow_ids = ["填写测试群号"]

[defaults.private]
default_action = "block"
allow_ids = ["填写测试账号"]
```

MaiBot WebUI、NapCat WebUI 和 OneBot 使用各自的端口与凭据。部署脚本要求 MaiBot 仅监听回环且未设置公开基址。不要给这些端口做公网映射。扫码凭据、OneBot 令牌、群号、账号和含登录信息的日志仅用于本机部署。

### 4. 安装群头衔和星图插件

这两个是可选插件，清单均要求插件 SDK **2.24.0**。首次部署时在启动前放入源码。更新已有插件时先停止目标工作区并备份。安装位置是初始化输出的 **Bot 实例**下的 `plugins/`。可用以下命令确认虚拟环境中的 SDK 版本。

```powershell
.\.yumemi-runtime\venv\Scripts\python.exe -B -c "from importlib.metadata import version; print(version('maibot-plugin-sdk'))"
```

如果显示的版本不是 `2.24.0`，为当前运行环境安装清单要求的版本后再启动插件。

```powershell
uv pip install --python .\.yumemi-runtime\venv\Scripts\python.exe "maibot-plugin-sdk==2.24.0"
```

| 插件 | 安装内容及验证 |
| --- | --- |
| 群头衔 | 把 [群头衔插件](yumemi/plugins/yumemi_group_titles/README.md) 的 `_manifest.json` 和顶层 Python 文件放入实例的 `plugins/yumemi_group_titles/`。确保 SnowLuma 已加载。使用允许名单内的 QQ 群测试普通聊天中的发言人或真实 @ 成员群资料。专属头衔取自成员详情，客户端气泡上的显示文案取决于对端能否提供。 |
| 星图与查星名 | 把 [星图插件](yumemi/plugins/yumemi_star_atlas/README.md) 的 `_manifest.json`、运行所需的顶层 Python 文件（含 `guide.py`）、`guide.json`、`star_names.json`、`fonts/` 和完整的 `assets/` 放入实例的 `plugins/yumemi_star_atlas/`。保留目录结构。星图要求 Pillow **12.3.0** 或更新版本，以及支持结构化 @ 和发图的 QQ 适配器。 |

完整的 `assets/` 内含 **106 张图**（100 张常规卡、6 张隐藏卡）和 `catalog.json`，可直接随插件复制。逐卡讲解的 `guide.json` 与 `plugin.py` 放在同一级；省略该文件仍可抽卡，但抽卡图不会显示逐卡讲解。

启动后，在 MaiBot WebUI 检查两个插件的加载状态。用 QQ 客户端真实 @ 机器人，再发送「抽取今日星图」或「我的星图」。查星名由星图插件提供。卡池之外符合索引或星表编号的查询还需要启用宿主联网搜索，可用「北落师门」验证。

### 5. 启动、验证与重连

```powershell
.\.yumemi-runtime\venv\Scripts\python.exe -B yumemi\config\probe.py --smoke
.\yumemi\ops\deploy.ps1 Smoke -Workspace workspace -Port 18001
.\yumemi\ops\deploy.ps1 Start -Workspace workspace -Port 18001
.\yumemi\ops\deploy.ps1 Status -Workspace workspace -Port 18001
```

`probe.py --smoke` 使用固定测试载荷。`deploy.ps1 Smoke` 校验 MaiBot CLI 版本、运行离线回放，并在工作区已初始化时检查严格会话范围及适配器配置。离线证据在 `.yumemi-runtime/evidence/`。`Status` 的 `running` 表示 Bot 已启动。首次打开本机 WebUI 时，若提示临时登录密码，从当前工作区的 `host/console.log` 本地读取并按页面提示设置自定义密码。

实际连通后，在白名单里的测试群或私聊验证收发。测试星图时使用真实 @。需要验证模型供应商连通性时，先在当前 PowerShell 会话重新录入要验证的密钥，再执行 `.\.yumemi-runtime\venv\Scripts\python.exe -B yumemi\config\probe.py --live`。该模式会发出真实 API 请求，可能产生费用。

断线时先确认 QQ 仍在线、NapCat 正向 WebSocket 仍在监听、SnowLuma 已连接。普通部署可以重启或重新登录 NapCat，然后检查适配器是否重新连接。需要重启 MaiBot 时执行 `deploy.ps1 Restart -Workspace workspace -Port 18001`，它只管理 MaiBot 宿主和 Bot 进程。

如果已经准备了独立的 NapCat Node 目录，可使用 [快捷启动与重连入口](yumemi/ops/README.md)。该目录应使用 ASCII 路径，包含 `node.exe`、`index.js`、`profile/Documents/` 和配置好的 `napcat/config/webui.json`。`InstallNapCat` 解包后仍需准备隔离目录与配置。命令中的两个变量分别填写实际的隔离目录和 NapCat WebUI 端口。

```powershell
.\yumemi\ops\connect.ps1 -NapCatDirectory $NapCatDirectory -NapCatWebUIPort $NapCatWebUIPort -VerifyOnly
```

`-VerifyOnly` 仅检查 OneBot 在线状态以及适配器和 NapCat 的双向 TCP 连接。去掉该开关可在需要时启动隔离 NapCat、打开扫码图、启动 MaiBot 或等待现有适配器重连。自定义工作区或端口时，另外传入对应的 `-Workspace`、`-BotPort` 和 `-OneBotPort`。快捷脚本使用 IPv4 回环端点，鉴权前验证实际监听地址与进程归属，并拒绝 HTTP 重定向。

### 6. 更新、备份与恢复

```powershell
.\yumemi\ops\deploy.ps1 Stop -Workspace workspace -Port 18001
.\yumemi\ops\deploy.ps1 Backup -Workspace workspace -Port 18001
```

`Stop` 请求正常关闭，超时不会强杀进程。`Backup` 要求宿主和 Bot 已停止，将工作区复制到 `.yumemi-runtime/snapshots/`，排除日志、临时目录、缓存与运行锁。快照包含工作区内的宿主配置、实例配置、插件及数据，可能含模型密钥、OneBot 令牌和会话记录。独立 NapCat 的配置和 QQ 登录资料在工作区之外，如需保留，应按本机策略单独备份。

备份后再切换到准备好的发布版本，依赖有变化时重新执行 `Install`。更新插件时保留实例数据。星图要保留卡 ID、仍被历史记录引用的图片和实例数据下的 `plugins/yumemi.star-atlas/star_atlas.sqlite3`。更新后先运行 `Smoke`，再启动并检查 WebUI、QQ 收发及插件。部署脚本没有自动覆盖未知插件目录的升级动作，已占用的适配器包目录应按报错检查版本及包标记后再处理。

恢复时先停机，将 `Backup` 输出的快照名称存入 `$SnapshotName`，必要时配套切回兼容的源码和依赖。

```powershell
.\yumemi\ops\deploy.ps1 Restore -Workspace workspace -Port 18001 -Snapshot $SnapshotName
.\yumemi\ops\deploy.ps1 Smoke -Workspace workspace -Port 18001
.\yumemi\ops\deploy.ps1 Start -Workspace workspace -Port 18001
```

若目标工作区已存在，`Restore` 会把原目录保留为 `<工作区>-before-<后缀>`。恢复使用快照中的宿主端口和运行配置。

### 常见故障

| 现象 | 检查和处理 |
| --- | --- |
| 安装中断或出现 SHA-256 校验失败 | 检查 Windows 架构、磁盘空间、下载网络和运行目录权限。按脚本错误确认失败的包，保留完整工作区。继续使用脚本校验固定包。 |
| `Run Init first` 或工作区不匹配 | 核对 `-Workspace` 与初始化输出，确认该工作区只有一个由它管理的 Bot。检查是否误把实例目录或仓库根目录当作工作区。 |
| 提示缺少环境变量或模型调用失败 | 在执行 `Init -ApplyModels` 的同一 PowerShell 会话确认变量已设置。应用失败时查看缺少的变量名或同名配置冲突。遇到 API 拒绝或限流时，再检查供应商密钥、对应服务开通情况和额度。 |
| `Start` 报错、WebUI 打不开或端口被占用 | 先读工作区的 `host/console.log`，Bot 启动失败再读实例的 `temp/worker-console.log`。确认宿主的实际端口、回环绑定及占用进程。已初始化后以宿主配置为准。 |
| QQ 已登录，Bot 收不到消息 | 确认 NapCat 使用正向 WebSocket，SnowLuma 已启用，端口、令牌两端一致。核对目标群号或私聊账号进入允许名单，并检查适配器级规则是否拦截。 |
| 快捷脚本拒绝连接或一直等不到适配器 | 确认可用的 IPv4 回环监听属于指定的 NapCat 进程，且该端口没有额外的非回环监听。核对 WebUI 端口和 OneBot 端口是否填反、是否指向另一份 NapCat。出现 HTTP 重定向时检查本机原始 WebUI 地址与端口配置。 |
| 星图插件未加载或发命令后无图 | 核对目标实例目录、插件依赖、`assets/catalog.json` 与图像文件名，以及字体目录。群里使用真实 @，检查群名单和 `disabled_commands`。 |
| 抽卡图缺少讲解 | 检查实例插件顶层是否有 `guide.json`，其中的键是否与 `assets/catalog.json` 的卡片 ID 一致。 |
| `Stop` 超时或备份提示运行租约被占用 | 等待实际宿主与 Worker 退出，核对 `Status` 和当前进程归属后再备份。备份遇到符号链接或目录联接会拒绝执行，先检查工作区中的对应路径。 |

## 隐私与局限

自托管实例的配置、聊天数据、记忆、日志和星图收集记录可能保存在本机。星图插件以 QQ 账号在当前实例的 SQLite 数据库中保存抽取进度。群头衔插件会向 OneBot 适配器查询成员资料，查到的字段可能进入聊天模型上下文。分享日志或测试记录前，应移除聊天内容、账号标识和访问凭据。

- **模型与搜索服务。** 启用远程模型后，聊天内容会按功能发送给配置的模型服务。表情终选的请求包含待发正文、最多 500 字符的同会话目标消息片段、配图意图和候选标签。该步骤关闭了程序自身的请求快照，服务商仍会收到请求。图像识别、嵌入与联网搜索也取决于实际服务配置。
- **遥测与插件。** 上游遥测在启用时会发送聚合运行统计，可通过 `[telemetry]` 下的 `enable = false` 关闭。第三方插件有各自的数据处理行为，应按实际安装情况评估。 [MaiBot 隐私说明](PRIVACY.md)
- **生成内容与事实。** 梦美的回复可能失准，身份、指代、上下文和配图也可能判断错误。星名索引有覆盖范围，图鉴距离是卡池记录的估计值。实时观星应结合所在地、日期和可靠天文资料核查。
- **平台和运行条件。** QQ 登录、群消息收发和实际可见字段受适配器、账号与平台状态影响。远程模型可能收费、限流或不可用。离线测试覆盖模拟交互，实际账号连接、账单和长时间运行表现取决于部署环境。

## 项目结构

| 路径 | 内容 |
| --- | --- |
| [`yumemi/persona/`](yumemi/persona/) | 星野梦美角色、会话范围设置和应用脚本 |
| [`yumemi/plugins/`](yumemi/plugins/) | 星图与群头衔插件、卡池清单、星名索引和插件测试 |
| [`yumemi/config/`](yumemi/config/) | 模型配置方案与验证脚本 |
| [`yumemi/ops/`](yumemi/ops/) | Windows 环境准备、实例操作与 OneBot 重连 |
| [`yumemi/qa/`](yumemi/qa/) | 对话与表情回放、验证场景及证据记录工具 |
| [`src/`](src/) · [`prompts/`](prompts/) | MaiBot 宿主、聊天与记忆实现，以及中英日提示词 |
| [`dashboard/`](dashboard/) · [`pytests/`](pytests/) | WebUI 前端和 Python 测试 |

## 致谢与许可证

感谢 MaiBot 与 MaiBot Plugin SDK 的作者和贡献者提供聊天宿主与扩展机制，感谢 A_Memorix、SnowLuma 和 NapCat 项目提供记忆与 QQ 接入相关能力。 [MaiBot](https://github.com/Mai-with-u/MaiBot) · [MaiBot Plugin SDK](https://github.com/Mai-with-u/maibot-plugin-sdk) · [A_Memorix](https://github.com/A-Dawn/A_memorix)

星名资料参考 IAU 恒星名称工作组和香港太空馆。感谢提供星图图像与资料的机构、观测团队和图像处理者。逐卡署名与来源保留在卡池清单，清单含隐藏卡条目。 [星名来源](yumemi/plugins/yumemi_star_atlas/README.md#查星名)

- **宿主代码**沿用仓库的 [GNU GPL v3 许可证](LICENSE)。星图和群头衔插件的发布清单当前均标为 `UNLICENSED`，请按各自的授权声明使用。 [星图清单](yumemi/plugins/yumemi_star_atlas/_manifest.json) · [群头衔清单](yumemi/plugins/yumemi_group_titles/_manifest.json)
- **第三方素材**保留各自权利与使用条件。星野梦美与《planetarian》的角色和原作相关权利归各权利人。本项目是同人角色演绎，与原作官方无隶属关系。第三方原图可能保留原始元数据，包括署名和联系信息。星图图像及首页预览应遵循原图来源的使用条件，代码许可证不扩展到这些素材。随插件提供的字体有单独许可。 [字体许可](yumemi/plugins/yumemi_star_atlas/fonts/OFL.txt)

原上游首页保存在同层的 [README_MaiBot.md](README_MaiBot.md)。
