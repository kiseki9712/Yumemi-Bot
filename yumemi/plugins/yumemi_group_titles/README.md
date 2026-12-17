# 梦美群头衔

为普通 Maisaka QQ 群聊提供当前发言人和真实 @ 成员的群资料。依赖 MaiBot 1.4.10、SDK 2.24.0 和 SnowLuma 适配器 1.3.3，已验证的 OneBot 对端为 NapCat.Onebot 4.18.41。

## 能识别的内容

| 普通聊天中的含义 | 字段 | 当前来源与处理 |
| --- | --- | --- |
| 专属头衔 | `special_title` | 成员详情的 `title`。保留原文，包括首尾空白和表情。 |
| 群角色 | `role` | 成员详情的 `role`，取 `owner`、`admin` 或 `member`。 |
| 群内等级 | `group_level` | 成员详情的 `level`。NapCat 将缺失的成员等级投影为 `"0"`，该值无法确认实际等级。 |
| 群名片 | `group_card` | 成员详情的 `card`。保留原文。 |
| 等级头衔文字 | `group_level_title` | 当前接口未提供可验证的文字，例如 `LV64` 后的自定义等级名。 |
| 气泡实际显示的标签 | `bubble_label` | 当前接口未提供客户端最终显示值。 |

空字符串表示接口返回空字符串。对空的专属头衔只能说接口未返回文字，因为 NapCat 也会把上游空值投影为 `""`。字段缺失用 `null`，查询超时、返回身份不符、账号未核实时各有状态。超过 128 字符的显示值用 `omitted_fields` 标记。用户问气泡上具体写了什么时，普通聊天应说明现有接口无法确认该文字，同时可按需报告已核实的专属头衔。

## 接入方式

- 规划器使用当前会话的真实消息锚点。回复器使用本次请求传入的回复目标消息 ID。没有明确回复目标时，规划器仍可凭消息锚点查证。回复器此时跳过直接查人，避免并发入站时把新一条消息误当作回复对象。
- 通过 SDK `message.get_by_id` 限定真实会话，再核对平台、适配器来源、群和入站账号。用登录账号核实查询对端，每次成员查询同时传群号和 QQ 号，并校验响应中的两项身份。
- 只认消息顶层的结构化 @。每条消息查询发言人和前四个不同的被 @ 成员，每个成员记录第一次出现的结构化 @ 序号。重复 @ 共用查询，纯文本、@全体、引用或转发中的 @ 不参与成员查询。成功结果仅按同一会话和同一条消息在内存复用 20 秒。
- 系统部分只追加固定的字段说明。成员资料作为 JSON 追加到用户上下文，转义标签、控制字符和角色标记，JSON 解码可恢复原文。成员资料不附加群号和 QQ 号。插件保留传入 Hook 的其他字段、提示片段和附件。
- 规划器 Hook 使用 SDK 的 `early` 排序，与使用普通顺序的梦美星图共用规划器提示。回复器在模型请求构建后追加资料，保留先前插件生成的回复要求。

## 自测

将本目录的 `_manifest.json` 和顶层 Python 文件复制到**目标实例**的第三方插件目录 `plugins/yumemi_group_titles/`。在 MaiBot WebUI 先启用兼容的 SnowLuma 适配器，再加载群头衔插件。离线自测可从项目根目录执行。

```powershell
& .yumemi-runtime/uv/bin/uv.exe run --no-project --python .yumemi-runtime/venv/Scripts/python.exe python -B -m pytest -q -p no:cacheprovider -p no:asyncio yumemi/plugins/yumemi_group_titles/tests
```

独立 checkout 可在具备 SDK 2.24.0 和 pytest 的环境中运行 `python -m pytest tests`。
