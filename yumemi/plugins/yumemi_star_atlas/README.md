# 梦美星图

在 QQ 群中用客户端的 @ 功能选中机器人，发送「抽取今日星图」或「我的星图」。以北京时间计，每个账号每天抽一次，同一实例的各群共享进度。同日重看不增加次数，跨日可重复抽到同一卡。常规卡和隐藏卡等概率，查看图鉴不消耗抽取次数。

## 安装和导入卡池

1. 使用 MaiBot 1.4.10、插件 SDK 2.24.0 和 Pillow 12.3.0 或更新版本。QQ 适配器须支持结构化 @ 和发图。
2. 将本目录的 `_manifest.json`、`__init__.py`、`plugin.py`、`guide.py`、`lookup.py`、`render.py`、`storage.py`、`star_names.json`、`fonts/` 和 `assets/` 复制到目标实例的第三方插件目录 `plugins/yumemi_star_atlas/`。有讲解时一并复制顶层的 `guide.json`。同一实例安装一份 `yumemi.star-atlas`。
3. 在目标宿主加载或重载插件，用真实 @ 试一次抽卡和图鉴。随附卡池和 106 张图像可以直接使用。插件遵守宿主的 `disabled_commands`（`yumemi.star-atlas.draw`、`yumemi.star-atlas.album`）和使用权限，以及适配器的群收发策略。

### 随附卡池与图像权利

[随附卡池](assets/catalog.json) 包含 100 张常规卡和 6 张隐藏卡。每张卡的图像署名和来源页面分别记录在 `credit`、`source` 字段中。常规卡来源见对应天文机构页面，隐藏卡涉及 VISUAL ARTS / Key。第三方图片仍受各自的权利和使用条款约束，随附图片也不授予将图片另行转载、改作或商用的权限。进行这些操作前请逐图核对来源的条款及所需授权。字体许可见 [SIL OFL 1.1](fonts/OFL.txt)。

### 从原素材包恢复或替换卡池

随附的 106 张图像与原素材 ZIP 的对应条目逐字节一致，保留了原始嵌入元数据。若你持有可在目标实例使用的原 ZIP，也可用导入器恢复同一套原图和公开卡池目录。请在首次加载前操作，或在升级时先停止目标 worker 并备份、移开目标插件已有的 `assets/`。

```sh
python import_assets.py "/path/to/original-atlas.zip" "/path/to/instance/plugins/yumemi_star_atlas"
```

导入器从本目录的 [恢复用卡池目录](catalog.json) 读取卡号和文件名，检查 ZIP 中的 `sky/` 与 `planetarian/`，将图像平铺到目标 `assets/` 并写入目录文件。也可按 `image` 字段为自备图片命名，或从 [示例卡池](examples/catalog.json) 开始自定义卡池。

卡池是 JSON 对象数组。每项必填 `id`、`title`、`image`、`description`（非空字符串）及 `hidden`（布尔值）。`image` 是 `assets/` 中的单个文件名，例如 JPEG 或 PNG。可选字段包括文字型 `type`、`constellation`、`credit`、`source` 和数值型 `distance_ly`。自定义卡建议使用 `my-card-001` 一类的 ID。插件对部分真实梅西耶、考德威尔编号附带查证别名，使用这些编号时应对应正确的天体。

优先使用自己的图片，或从天文机构页面获取逐张确认允许使用的图像。可从 [NASA 哈勃梅西耶图录](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/) 和 [NASA 哈勃考德威尔图录](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-caldwell-catalog/) 查找候选。查看单张图像的权利说明及第三方署名，把署名和原页面分别填入 `credit`、`source`。随附的两款字体及其许可见 [SIL OFL 1.1](fonts/OFL.txt)。

升级时保留卡片 ID 和实例数据目录内的 `plugins/yumemi.star-atlas/star_atlas.sqlite3`。停机后复制数据库或使用 SQLite 一致性备份。当日历史记录可能仍引用旧图片文件名，调整素材时保留仍在使用的文件。

## 卡片讲解

可在插件顶层放置 UTF-8 的 `guide.json`。顶层对象以卡片 ID 为键，每项包含 `story`（建议 80–140 字）、`observe`（建议 55–110 字）和 `sources`（HTTP(S) 来源 URL 数组）。普通卡显示「星图故事」和「怎样观测」，隐藏卡显示「相关看点」和「观星活动」。观测建议的地域或半球限制应写在正文。卡面不渲染讲解来源链接。需要核对某条讲解时，按卡片 ID 查看 `guide.json` 对应条目的 `sources`。图片署名仍显示在卡面，并可按同一 ID 在 `assets/catalog.json` 查看来源页面。

抽卡和当天重看都会读取当前讲解文件。发布新讲解时，先写好完整文件再替换旧文件。可只维护部分卡片；如果讲解文件或对应条目缺失，卡片会显示目录中的 `description`。讲解渲染在本地完成，无需模型调用。发送成功后，当前群的对话上下文会记录当前卡池中对应讲解的限长摘录，供后续追问使用。

## 查星名

模型可通过 `tool_search` 查找「星名」或 `yumemi_lookup_celestial_object`。工具优先匹配卡号、卡名和内置别名，能提示一名多义。其他目标通过宿主的 `web.search` 查证，需在实例配置联网搜索。可试「北落师门」「开阳星」或 `HIP 113368`。发送给搜索服务的参数由已知公开天体名称或标准星表编号与固定关键词组成。

随附的 [完整星名索引](star_names.json) 沿用 2026-12-15 快照。顶层 `iau` 有 675 个官方专名，来源为 [IAU WGSN 恒星专名目录](https://exopla.net/star-names/modern-iau-star-names/)。`chinese` 有 516 种中文写法，来源为香港太空馆的[简体亮星对照](https://hk.space.museum/sc/web/spm/resources/teachers-corner/constellations-and-myths/glossary-of-bright-stars.html)和[繁体亮星对照](https://hk.space.museum/tc/web/spm/resources/teachers-corner/constellations-and-myths/glossary-of-bright-stars.html)。中文名映射到拜耳、佛氏或变星编号，一名多义时保留多个编号。

## 离线测试

在已安装宿主、SDK、Pillow、pytest 和 pytest-asyncio 的 Yumemi-Bot 仓库根目录运行：

```sh
python -m pytest -q yumemi/plugins/yumemi_star_atlas/tests
```

如需运行 QQ 适配器端到端测试，把环境变量 `STAR_ATLAS_SNOWLUMA_DIR` 指向兼容的 SnowLuma 源码目录。测试使用合成消息和图片，模拟发图和联网。
