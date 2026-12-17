"""从本地素材包导入完整星图卡池。"""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import List
from zipfile import ZipFile

import json
import shutil


CATALOG = Path(__file__).with_name("catalog.json")


def import_assets(archive_path: Path, plugin_dir: Path) -> None:
    """将清单列出的图像和公开卡池写入尚未安装卡池的插件目录。"""
    if not (plugin_dir / "_manifest.json").is_file():
        raise ValueError("目标必须是已安装星图插件的目录")

    assets = plugin_dir / "assets"
    if assets.exists() or assets.is_symlink():
        raise FileExistsError("目标 assets 已存在，请先备份并移出该目录")

    catalog = CATALOG.read_bytes()
    cards = json.loads(catalog)
    members: List[str] = [
        f"{'planetarian' if card['hidden'] else 'sky'}/{card['image']}" for card in cards
    ]
    with ZipFile(archive_path) as archive:
        entries = archive.namelist()
        invalid = [member for member in members if entries.count(member) != 1]
        if invalid:
            raise ValueError("素材包缺少或重复以下文件：" + "、".join(invalid))
        with TemporaryDirectory(prefix=".star-atlas-", dir=plugin_dir) as temporary:
            staging = Path(temporary) / "assets"
            staging.mkdir()
            for card, member in zip(cards, members, strict=True):
                with archive.open(member) as source, (staging / card["image"]).open("xb") as target:
                    shutil.copyfileobj(source, target)
            (staging / "catalog.json").write_bytes(catalog)
            staging.rename(assets)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="本地原素材 ZIP")
    parser.add_argument("plugin_dir", type=Path, help="已安装的 yumemi_star_atlas 目录")
    args = parser.parse_args()
    import_assets(args.archive, args.plugin_dir)


if __name__ == "__main__":
    main()
