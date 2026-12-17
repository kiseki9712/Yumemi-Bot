"""用合成卡片和讲解验证动态排版及旧档重看。"""

from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import base64
import json
import sqlite3

from PIL import Image, ImageDraw
import pytest

from yumemi.plugins.yumemi_star_atlas import plugin, render, storage
from yumemi.plugins.yumemi_star_atlas.guide import CardGuide, load_guides


CARD = {
    "id": "mock-01",
    "title": "织女星模拟卡",
    "hidden": False,
    "image": "mock.png",
    "description": "自定义卡池的描述。",
    "credit": "Synthetic Observatory",
}
STORY = "从天琴座找到织女星，接着沿着银河寻找天鹅座。"
OBSERVE = "先让眼睛适应黑暗，再用双筒望远镜沿星链缓慢扫视。"
URL = "https://example.org/atlas/mock-01"


def write_guide(path: Path, story: str = STORY) -> None:
    payload = {CARD["id"]: {"story": story, "observe": OBSERVE, "sources": [URL, URL]}}
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_guide_file_is_optional_and_checks_entry_shape(tmp_path: Path) -> None:
    path = tmp_path / "guide.json"
    assert load_guides(path) == {}
    write_guide(path)
    assert load_guides(path)[CARD["id"]] == {"story": STORY, "observe": OBSERVE, "sources": [URL]}
    path.write_text('{"mock-01":{"story":"a","observe":"b","sources":["file:///private"]}}', encoding="utf-8")
    with pytest.raises(ValueError, match="mock-01"):
        load_guides(path)


def test_replay_reads_current_guide_without_changing_saved_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    atlas = plugin.create_plugin()
    atlas._cards = [CARD]
    atlas._db_path = tmp_path / "atlas.sqlite3"
    first = storage.draw(atlas._db_path, "900000003", atlas._cards)
    assert first["new"]
    guide_path = tmp_path / "guide.json"
    monkeypatch.setattr(plugin, "_GUIDE", guide_path)
    command = plugin.StarAtlasCommand("draw", "900000003", "观测者", "test-group", "test-bot", "test")
    render_log = []

    def capture(
        cards: List[Dict[str, Any]], state: storage.DrawResult, nickname: str, guide: Optional[CardGuide],
    ) -> bytes:
        render_log.append((cards, state, nickname, guide))
        with BytesIO() as buffer:
            Image.new("RGB", (10, 10)).save(buffer, "JPEG")
            return buffer.getvalue()

    monkeypatch.setattr(render, "render_draw", capture)
    for story in (STORY, "本日发布的新讲解"):
        write_guide(guide_path, story)
        encoded, context = atlas._render_reply(command)
        assert base64.b64decode(encoded).startswith(b"\xff\xd8")
        assert "重看" in context
        assert story in context and OBSERVE in context and URL not in context
        _, state, _, guide = render_log[-1]
        assert state["card"] == CARD and state["replay"]
        assert state["counts"] == {CARD["id"]: 1}
        assert guide["story"] == story

    atlas._cards = []
    _, context = atlas._render_reply(command)
    assert "已发送卡面摘录" not in context
    assert "重看" in context

    with sqlite3.connect(atlas._db_path) as connection:
        (saved,) = connection.execute("SELECT card_json FROM draws").fetchone()
        assert json.loads(saved) == CARD


@pytest.mark.parametrize(
    ("hidden", "expected"), [(False, ("星图故事", "怎样观测")), (True, ("相关看点", "观星活动"))],
)
def test_layout_keeps_complete_text_and_full_photo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hidden: bool, expected: Tuple[str, str],
) -> None:
    photo = Image.new("RGB", (1000, 480), "navy")
    photo.paste("gold", (0, 0, 20, 480))
    photo.paste("lime", (980, 0, 1000, 480))
    photo.save(tmp_path / CARD["image"])
    monkeypatch.setattr(render, "_ASSETS", tmp_path)
    card = dict(CARD, hidden=hidden)
    state = {"card": card, "counts": {card["id"]: 1}, "days": 1, "streak": 1, "new": True}
    recorded = []
    original_text = ImageDraw.ImageDraw.text

    def capture(draw: ImageDraw.ImageDraw, xy: Tuple[float, float], text: str, *args: Any, **kwargs: Any) -> None:
        recorded.append((xy, text))
        original_text(draw, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", capture)
    short = render.render_draw([card], state, "测试用户")
    assert CARD["description"] in [text for _, text in recorded]
    recorded.clear()
    long_story = STORY * 18 + "故事结尾"
    long_observe = OBSERVE * 12 + "观测结尾"
    image = render.render_draw(
        [card], state, "测试用户", {"story": long_story, "observe": f"{long_observe} {URL}", "sources": [URL]},
    )
    texts = [text for _, text in recorded]
    assert all(text in texts for text in expected)
    assert all(URL not in text and "讲解来源" not in text for text in texts)
    assert CARD["description"] not in texts
    credit_start = next(index for index, text in enumerate(texts) if text.startswith("图像署名"))
    story_start, observe_start = (texts.index(label) for label in expected)
    assert observe_start < credit_start < texts.index("累计观测")
    assert "".join(texts[story_start + 1:observe_start]) == long_story
    assert "".join(texts[observe_start + 1:credit_start]) == long_observe
    with Image.open(BytesIO(short)) as compact, Image.open(BytesIO(image)) as full:
        assert full.height > compact.height * 2
        assert all(0 <= y < full.height for (_, y), _ in recorded)
        # Opposite edges of the synthetic photograph both remain visible.
        assert any(r > 180 and g > 130 and b < 60 for r, g, b in full.crop((70, 270, 100, 740)).get_flattened_data())
        assert any(g > 190 and r < 60 and b < 60 for r, g, b in full.crop((865, 270, 890, 740)).get_flattened_data())


def test_tall_card_uses_png(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Image.new("RGB", (25, 25), "navy").save(tmp_path / CARD["image"])
    monkeypatch.setattr(render, "_ASSETS", tmp_path)
    monkeypatch.setattr(render, "_MAX_JPEG_HEIGHT", 500)
    monkeypatch.setattr(plugin, "_GUIDE", tmp_path / "guide.json")
    atlas = plugin.StarAtlasPlugin()
    atlas._cards = [CARD]
    atlas._db_path = tmp_path / "atlas.sqlite3"
    command = plugin.StarAtlasCommand("draw", "900000003", "测试用户", "test-group", "test-bot", "test")
    encoded, _ = atlas._render_reply(command)
    with Image.open(BytesIO(base64.b64decode(encoded))) as image:
        assert image.format == "PNG" and image.height > 500
        image.load()


def test_optional_font_lookup_handles_astronomy_symbols() -> None:
    font = render._ReadingFont(39)
    symbol = "♄"
    face = font._face(symbol)
    available = [extra for extra, missing in font._extra or [] if render._glyph_mask(extra, symbol) != missing]
    assert face is (available[0] if available else font.primary)
    assert render._wrap("观测 " + symbol, font, 250) == ["观测 " + symbol]


def test_guide_context_is_bounded_and_drops_links() -> None:
    summary = plugin._sent_guide_excerpt(
        {"story": f"{URL} " + "星" * 300, "observe": f"{URL} " + "看" * 300, "sources": [URL]},
    )
    assert len(summary) < 310
    assert URL not in summary and summary.count("…") == 2
