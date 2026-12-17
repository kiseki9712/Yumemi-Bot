# 梦美星图

在 QQ 群中用客户端的 @ 功能选中机器人，发送「抽取今日星图」或「我的星图」。以北京时间计，每个账号每天抽一次，同一实例的各群共享进度。同日重看不增加次数，跨日可重复抽到同一卡。常规卡和隐藏卡等概率，查看图鉴不消耗抽取次数。

## 安装和导入卡池

1. 使用 MaiBot 1.4.10、插件 SDK 2.24.0 和 Pillow 12.3.0 或更新版本。QQ 适配器须支持结构化 @ 和发图。
2. 将本目录的 `_manifest.json`、顶层 Python 文件（import_assets.py 可留在发布目录）、`star_names.json` 和 `fonts/` 复制到**目标实例**的第三方插件目录 `plugins/yumemi_star_atlas/`。同一实例安装一份 `yumemi.star-atlas`。开发仓库可独立维护，本项目的 `yumemi/plugins/` 目录存放源码快照。
3. 按下文导入完整卡池。只想试装时，在安装目录建立 `assets/`，将 [示例卡池](examples/catalog.json) 复制为 `assets/catalog.json`，把一张自备图片保存为 `assets/my-image.jpg`。然后按需增添卡片和配图。插件加载时检查目录及图片，至少需要一张有效卡片。
4. 在目标宿主加载或重载插件，用真实 @ 试一次抽卡和图鉴。插件遵守宿主的 `disabled_commands`（`yumemi.star-atlas.draw`、`yumemi.star-atlas.album`）和使用权限，以及适配器的群收发策略。

### 用原素材包恢复 106 张卡

随附的 [完整卡池目录](catalog.json) 含 100 张常规卡和 6 张隐藏卡，沿用原卡号和图片文件名。讲解采用基于卡池事实重新撰写的简述，来源和图像署名保留在对应卡片中。

如已持有可在目标实例使用的原素材 ZIP，从本目录执行下列命令，将两个示例路径换成你自己的路径。请在首次加载插件前运行，或在升级时先停止目标 worker 并备份、移开该插件已有的 assets 目录。

```sh
python import_assets.py "/path/to/original-atlas.zip" "/path/to/instance/plugins/yumemi_star_atlas"
```

导入器读取 ZIP 中的 `sky/` 与 `planetarian/`，检查卡池要求的 106 个条目，将图像平铺到目标 `assets/`，并安装公开的 `assets/catalog.json`。原 ZIP 里的索引与网页无需导入。也可手动将这两个目录内的图像平铺，再将随附的 `catalog.json` 放入同一个 `assets/`，保留文件名。`catalog.json` 中的 `image` 字段可用来给自备替换图对照命名。

卡池是 JSON 对象数组。每项必填 `id`、`title`、`image`、`description`（非空字符串）及 `hidden`（布尔值）。`image` 是 `assets/` 中的单个文件名，例如 JPEG 或 PNG。可选字段包括文字型 `type`、`constellation`、`credit`、`source` 和数值型 `distance_ly`。自定义卡建议使用 `my-card-001` 一类的 ID。插件对部分真实梅西耶、考德威尔编号附带查证别名，使用这些编号时应对应正确的天体。

优先使用自己的图片，或从天文机构页面获取逐张确认允许使用的图像。可从 [NASA 哈勃梅西耶图录](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/) 和 [NASA 哈勃考德威尔图录](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-caldwell-catalog/) 查找候选。查看单张图像的权利说明及第三方署名，把署名和原页面分别填入 `credit`、`source`。随附的两款字体及其许可见 [SIL OFL 1.1](fonts/OFL.txt)。

升级时保留卡片 ID 和实例数据目录内的 `plugins/yumemi.star-atlas/star_atlas.sqlite3`。停机后复制数据库或使用 SQLite 一致性备份。当日历史记录可能仍引用旧图片文件名，调整素材时保留仍在使用的文件。

## 查星名

模型可通过 `tool_search` 查找「星名」或 `yumemi_lookup_celestial_object`。工具优先匹配卡号、卡名和内置别名，能提示一名多义。其他目标通过宿主的 `web.search` 查证，需在实例配置联网搜索。可试「北落师门」「开阳星」或 `HIP 113368`。发送给搜索服务的参数由已知公开天体名称或标准星表编号与固定关键词组成。

随附的 [完整星名索引](star_names.json) 沿用 2026-12-15 快照。顶层 `iau` 有 675 个官方专名，来源为 [IAU WGSN 恒星专名目录](https://exopla.net/star-names/modern-iau-star-names/)。`chinese` 有 516 种中文写法，来源为香港太空馆的[简体亮星对照](https://hk.space.museum/sc/web/spm/resources/teachers-corner/constellations-and-myths/glossary-of-bright-stars.html)和[繁体亮星对照](https://hk.space.museum/tc/web/spm/resources/teachers-corner/constellations-and-myths/glossary-of-bright-stars.html)。中文名映射到拜耳、佛氏或变星编号，一名多义时保留多个编号。

## 离线测试

在已安装宿主、SDK、Pillow、pytest 和 pytest-asyncio 的 Yumemi-Bot 仓库根目录运行：

```sh
python -m pytest -q yumemi/plugins/yumemi_star_atlas/tests
```

如需运行 QQ 适配器端到端测试，把环境变量 `STAR_ATLAS_SNOWLUMA_DIR` 指向兼容的 SnowLuma 源码目录。测试使用合成消息和图片，模拟发图和联网。
