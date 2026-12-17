"""验证公开卡池可从结构相同的合成素材包恢复。"""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import json

from PIL import Image
import pytest

from yumemi.plugins.yumemi_star_atlas.import_assets import CATALOG, import_assets
from yumemi.plugins.yumemi_star_atlas.plugin import load_catalog
from yumemi.plugins.yumemi_star_atlas import render


def test_import_full_catalog_and_render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cards = json.loads(CATALOG.read_text(encoding="utf-8"))
    (tmp_path / "_manifest.json").touch()
    archive_path = tmp_path / "synthetic.zip"
    with ZipFile(archive_path, "w") as archive:
        for card in cards:
            folder = "planetarian" if card["hidden"] else "sky"
            with BytesIO() as image:
                format_name = "PNG" if card["image"].endswith(".png") else "JPEG"
                Image.new("RGB", (32, 32), "navy").save(image, format=format_name)
                archive.writestr(f"{folder}/{card['image']}", image.getvalue())
        archive.writestr("index.json", "irrelevant bundle metadata")

    import_assets(archive_path, tmp_path)
    assets = tmp_path / "assets"
    imported = load_catalog(assets)
    assert imported == cards
    assert len(imported) == 106
    assert sum(card["hidden"] for card in imported) == 6
    assert len(list(assets.iterdir())) == 107

    monkeypatch.setattr(render, "_ASSETS", assets)
    state = {"card": imported[0], "counts": {imported[0]["id"]: 1}}
    images = (
        render.render_draw(imported, state, "观测者"),
        render.render_album(imported, state, "观测者"),
    )
    for payload in images:
        with Image.open(BytesIO(payload)) as image:
            assert image.format == "JPEG"
            image.verify()

    with pytest.raises(FileExistsError, match="assets 已存在"):
        import_assets(archive_path, tmp_path)
    assert load_catalog(assets) == cards


def test_incomplete_archive_does_not_install_assets(tmp_path: Path) -> None:
    (tmp_path / "_manifest.json").touch()
    archive_path = tmp_path / "incomplete.zip"
    with ZipFile(archive_path, "w") as archive:
        archive.writestr("index.json", "[]")

    with pytest.raises(ValueError, match="缺少或重复"):
        import_assets(archive_path, tmp_path)
    assert not (tmp_path / "assets").exists()
