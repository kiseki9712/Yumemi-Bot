from functools import lru_cache
from io import BytesIO
from math import cos, radians, sin
from pathlib import Path
from threading import local
from typing import Any, Dict, List, Optional, Tuple, Union
import re

from PIL import Image, ImageDraw, ImageFont, ImageOps


_ASSETS = Path(__file__).resolve().parent / "assets"
_FONTS = Path(__file__).resolve().parent / "fonts"
_THREAD = local()

_WIDTH = 960
_LEFT = 54
_RIGHT = _WIDTH - _LEFT
_INK = "#f1f0e9"
_BODY = "#d7deeb"
_MUTED = "#a9b8cf"
_GOLD = "#ebcd91"
_VIOLET = "#d8c3fe"
_EDGE = "#3b4863"
_PANEL = "#151f36"
_MAT = "#080d1a"

_WORD = re.compile(r"[A-Za-z0-9]+(?:[’'_-][A-Za-z0-9]+)*|[^\S\n]+|.")
_NO_LINE_START = "，。！？、：；）》】〕〉」』…,.!?;:%)]}"
_NO_LINE_END = "（《【〔〈「『([{"

Card = Dict[str, Any]
State = Dict[str, Any]
Box = Tuple[int, int, int, int]


@lru_cache(maxsize=2)
def _font_data(display: bool) -> bytes:
    name = "YumemiAtlasDisplay.ttf" if display else "NotoSansSC-Medium.otf"
    return (_FONTS / name).read_bytes()


def _font(size: int, display: bool = False) -> ImageFont.FreeTypeFont:
    # FreeType faces are mutable. Share the font data across workers and keep a face cache per thread.
    fonts = _THREAD.__dict__.setdefault("fonts", {})
    key = (size, display)
    if key not in fonts:
        fonts[key] = ImageFont.truetype(BytesIO(_font_data(display)), size)
    return fonts[key]


def _ellipsize(text: str, font: ImageFont.FreeTypeFont, width: int, force: bool = False) -> str:
    text = " ".join(text.split())
    if not force and font.getlength(text) <= width:
        return text
    while text and font.getlength(text + "…") > width:
        text = text[:-1].rstrip()
    return text + "…"


def _wrap(text: str, font: ImageFont.FreeTypeFont, width: int) -> List[str]:
    lines = []
    for paragraph in text.expandtabs(2).splitlines():
        units: List[str] = []
        for match in _WORD.finditer(paragraph.strip()):
            token = match.group()
            if units and (token[0] in _NO_LINE_START or units[-1][-1] in _NO_LINE_END):
                units[-1] += token
            else:
                units.append(token)

        line = ""
        for unit in units:
            if font.getlength(line + unit) <= width:
                line += unit.lstrip() if not line else unit
                continue
            if line.strip():
                lines.append(line.rstrip())
            line = unit.lstrip()
            # A single unbroken Latin name or catalogue number can exceed a line.
            if font.getlength(line) > width:
                segment = ""
                for char in line:
                    if segment and font.getlength(segment + char) > width:
                        lines.append(segment)
                        segment = ""
                    segment += char
                line = segment
        lines.append(line.rstrip())
    return lines


def _write_lines(
    draw: ImageDraw.ImageDraw,
    xy: Tuple[int, int],
    lines: List[str],
    font: ImageFont.FreeTypeFont,
    leading: int,
    fill: str,
) -> None:
    x, y = xy
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill, anchor="lt")
        y += leading


def _star(draw: ImageDraw.ImageDraw, x: int, y: int, radius: int, fill: str) -> None:
    inner = max(1, radius // 4)
    draw.polygon(
        [
            (x, y - radius),
            (x + inner, y - inner),
            (x + radius, y),
            (x + inner, y + inner),
            (x, y + radius),
            (x - inner, y + inner),
            (x - radius, y),
            (x - inner, y - inner),
        ],
        fill=fill,
    )


def _sky_chart(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    for radius in (47, 72, 91):
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline="#35435b")
    draw.line((x - 90, y, x + 90, y), fill="#35435b")
    draw.line((x, y - 90, x, y + 90), fill="#35435b")
    for angle in range(0, 360, 10):
        dx, dy = cos(radians(angle)), sin(radians(angle))
        inner = 81 if angle % 30 == 0 else 87
        draw.line((x + inner * dx, y + inner * dy, x + 91 * dx, y + 91 * dy), fill="#667186")
    points = [(x + dx, y + dy) for dx, dy in ((-64, 20), (-36, -25), (-9, -13), (20, 34), (57, 15), (55, -36))]
    draw.line(points, fill="#9b845d", width=2)
    for index, (px, py) in enumerate(points):
        _star(draw, px, py, 9 if index in (1, 4) else 5, _GOLD)
    for dx, dy in ((-45, -50), (-53, 43), (-1, 54), (28, -56), (45, 47), (11, -36)):
        draw.ellipse((x + dx - 1, y + dy - 1, x + dx + 1, y + dy + 1), fill="#8595ad")


def _canvas(height: int, width: int = _WIDTH) -> Tuple[Image.Image, ImageDraw.ImageDraw]:
    gradient = ImageOps.colorize(Image.linear_gradient("L").resize((1, 256)), "#111d36", "#0b1225")
    canvas = gradient.resize((width, height), Image.Resampling.BILINEAR)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((21, 20, width - 22, height - 21), radius=22, outline=_EDGE)
    for x, direction in ((22, 1), (width - 23, -1)):
        for y, vertical in ((21, 1), (height - 22, -1)):
            draw.line((x, y + vertical * 57, x, y + vertical * 31), fill="#9a805a", width=2)
            draw.line((x + direction * 31, y, x + direction * 64, y), fill="#9a805a", width=2)
    return canvas, draw


def _masthead(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    heading: str,
    nickname: str,
    record: str,
    margin: int = _LEFT,
    scale: float = 1,
) -> None:
    def scaled(value: int) -> int:
        return round(value * scale)

    draw.ellipse((margin, scaled(51), margin + scaled(30), scaled(81)), outline="#967d55", width=2)
    _star(draw, margin + scaled(15), scaled(66), scaled(9), _GOLD)
    draw.text((margin + scaled(43), scaled(52)), "星野梦美 · 天文馆", font=_font(scaled(25)), fill=_GOLD, anchor="lt")
    draw.text((margin, scaled(96)), heading, font=_font(scaled(68), True), fill=_INK, anchor="lt")
    owner_font = _font(scaled(30))
    suffix = f" 的{record}"
    chart_x = canvas.width - margin - scaled(94)
    owner_edge = chart_x - scaled(120)
    owner_width = owner_edge - margin - round(owner_font.getlength(suffix))
    owner = _ellipsize(nickname, owner_font, owner_width) or "观测者"
    draw.text((margin, scaled(182)), owner + suffix, font=owner_font, fill=_BODY, anchor="lt")
    if scale == 1:
        _sky_chart(draw, chart_x, 126)
    else:
        chart = Image.new("RGBA", (188, 188))
        _sky_chart(ImageDraw.Draw(chart), 94, 94)
        chart = chart.resize((scaled(188), scaled(188)), Image.Resampling.LANCZOS)
        _place(canvas, chart, chart_x - chart.width // 2, scaled(126) - chart.height // 2)
    edge_y = scaled(223)
    draw.line((margin, edge_y, owner_edge, edge_y), fill=_EDGE)
    draw.line((margin, edge_y, margin + scaled(90), edge_y), fill="#a68b61", width=2)


def _footer(draw: ImageDraw.ImageDraw, y: int, width: int = _WIDTH) -> None:
    center = width // 2
    draw.line((center - 106, y, center - 16, y), fill=_EDGE)
    draw.line((center + 16, y, center + 106, y), fill=_EDGE)
    _star(draw, center, y, 7, _GOLD)


def _chip(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, ink: str, fill: str) -> int:
    font = _font(25)
    w = round(font.getlength(text)) + 32
    draw.rounded_rectangle((x, y, x + w, y + 44), radius=12, fill=fill)
    draw.text((x + w // 2, y + 22), text, font=font, fill=ink, anchor="mm")
    return x + w + 10


def _open_art(path: Path, decode_side: int) -> Tuple[Image.Image, bool]:
    with Image.open(path) as source:
        is_icon = max(source.size) <= 384
        # JPEG draft decoding skips full-resolution work before orientation and resampling.
        source.draft("RGB", (decode_side, decode_side))
        art = ImageOps.exif_transpose(source)
        has_alpha = "A" in art.getbands() or "transparency" in art.info
        return art.convert("RGBA" if has_alpha else "RGB"), is_icon


def _contain(art: Image.Image, width: int, height: int, upscale: float) -> Image.Image:
    scale = min(width / art.width, height / art.height, upscale)
    size = (max(1, round(art.width * scale)), max(1, round(art.height * scale)))
    return art.resize(size, Image.Resampling.LANCZOS) if art.size != size else art


def _place(canvas: Image.Image, art: Image.Image, x: int, y: int) -> None:
    canvas.paste(art, (x, y), art if art.mode == "RGBA" else None)


def _icon_mat(draw: ImageDraw.ImageDraw, box: Box, accent: str) -> None:
    left, top, right, bottom = box
    x, y = (left + right) // 2, (top + bottom) // 2
    radius = round((bottom - top) * 0.44)
    ring = "#423b57" if accent == _VIOLET else "#3d465e"
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill="#171e34", outline=ring)
    draw.ellipse((x - radius - 7, y - radius + 9, x + radius + 7, y + radius - 9), outline=ring)
    reach = min((right - left) // 2 - 10, round(radius * 1.43))
    for direction in (-1, 1):
        sx = x + direction * reach
        draw.line((sx, y, x + direction * (radius + 9), y), fill=ring)
        _star(draw, sx, y, 5 if radius < 70 else 9, accent)


def _plate_corners(draw: ImageDraw.ImageDraw, box: Box, ink: str) -> None:
    left, top, right, bottom = box
    for x, dx in ((left, 1), (right, -1)):
        for y, dy in ((top, 1), (bottom, -1)):
            draw.line((x + dx * 23, y, x, y, x, y + dy * 23), fill=ink, width=2)


def _metadata(card: Card) -> str:
    parts = []
    if card.get("type"):
        parts.append(f"类型 {card['type']}")
    if card.get("constellation"):
        parts.append(f"星座 {card['constellation']}")
    distance: Optional[Union[int, float]] = card.get("distance_ly")
    if distance is not None:
        formatted = f"{distance:,}"
        if formatted.endswith(".0"):
            formatted = formatted[:-2]
        parts.append(f"约 {formatted} 光年")
    return "  ·  ".join(parts)


def _display_title(card: Card) -> str:
    title = card["title"].strip()
    code = re.escape(card["id"])
    suffix = rf"\s*(?:\(\s*{code}\s*\)|（\s*{code}\s*）)$"
    return re.sub(suffix, "", title, flags=re.IGNORECASE) or title


def _stats(draw: ImageDraw.ImageDraw, y: int, state: State) -> None:
    width = (_RIGHT - _LEFT - 14) // 2
    for index, (key, label) in enumerate((("days", "累计观测"), ("streak", "连续观测"))):
        x = _LEFT + index * (width + 14)
        draw.rounded_rectangle((x, y, x + width, y + 81), radius=14, fill=_PANEL, outline=_EDGE)
        _star(draw, x + 27, y + 40, 7, _GOLD)
        draw.text((x + 44, y + 40), label, font=_font(26), fill=_BODY, anchor="lm")
        draw.text((x + width - 21, y + 42), "天", font=_font(23), fill=_MUTED, anchor="rm")
        days_font = _font(44, True)
        days = _ellipsize(str(state.get(key, 0)), days_font, width - 187)
        draw.text((x + width - 54, y + 39), days, font=days_font, fill=_GOLD, anchor="rm")


def _jpeg(canvas: Image.Image, quality: int) -> bytes:
    with BytesIO() as output:
        canvas.save(output, "JPEG", quality=quality, optimize=True, subsampling=0)
        return output.getvalue()


def _empty_draw(cards: List[Card], state: State, nickname: str) -> bytes:
    canvas, draw = _canvas(625)
    _masthead(canvas, draw, "星图观测", nickname, "观测记录")
    draw.rounded_rectangle((_LEFT, 245, _RIGHT, 469), radius=19, fill=_PANEL, outline=_EDGE)
    x = _WIDTH // 2
    _icon_mat(draw, (x - 96, 268, x + 96, 380), _GOLD)
    _star(draw, x, 324, 19, _GOLD)
    message = "暂无观测记录" if cards else "星图暂无卡片"
    draw.text((x, 421), message, font=_font(34), fill=_INK, anchor="mm")
    _stats(draw, 484, state)
    _footer(draw, 591)
    return _jpeg(canvas, 92)


def render_draw(cards: List[Card], state: State, nickname: str) -> bytes:
    """Render the selected card and the viewer's observing streak as a single JPEG."""
    card: Optional[Card] = state.get("card")
    if card is None:
        return _empty_draw(cards, state, nickname)

    art, icon = _open_art(_ASSETS / card["image"], 790)
    art = _contain(art, 344 if icon else 788, 216 if icon else 778, 2.25)
    plate_left, plate_right, plate_top = 73, 887, 314
    plate_height = max(298 if icon else 209, art.height + 28)
    plate_bottom = plate_top + plate_height

    inset = 94
    width = _WIDTH - 2 * inset
    title_font, body_font, meta_font, credit_font = _font(54), _font(33), _font(26), _font(25)
    title = _wrap(_display_title(card), title_font, width)
    metadata = _wrap(_metadata(card), meta_font, width)
    description = _wrap(card["description"], body_font, width)
    credit = _wrap(card.get("credit", ""), credit_font, width)

    title_y = plate_bottom + 30
    metadata_y = title_y + 65 * len(title) + 1
    cursor = metadata_y + 35 * len(metadata)
    description_y = cursor + 22
    if description:
        cursor = description_y + 46 + 47 * len(description)
    credit_y = cursor + 19
    if credit:
        cursor = credit_y + 39 + 35 * len(credit)
    panel_bottom = cursor + 25
    stats_y = panel_bottom + 17

    canvas, draw = _canvas(stats_y + 144)
    _masthead(canvas, draw, "星图观测", nickname, "观测记录")
    draw.rounded_rectangle((_LEFT, 245, _RIGHT, panel_bottom), radius=19, fill=_PANEL, outline=_EDGE)
    hidden = card["hidden"]
    accent = _VIOLET if hidden else _GOLD
    chip_x = _chip(
        draw, plate_left, 256, "隐藏星图" if hidden else "常规星图", accent, "#302448" if hidden else "#322b28"
    )
    if state.get("replay", False):
        chip_x = _chip(draw, chip_x, 256, "今日已抽", _BODY, "#25314c")
    elif state.get("new", False):
        chip_x = _chip(draw, chip_x, 256, "首次点亮", "#bee8dd", "#173a3c")
    else:
        chip_x = _chip(draw, chip_x, 256, "重复观测", _BODY, "#25314c")
    code_font = _font(27)
    code = _ellipsize(f"编号 {card['id']}", code_font, plate_right - chip_x - 6)
    draw.text((plate_right, 278), code, font=code_font, fill=accent, anchor="rm")

    box = (plate_left, plate_top, plate_right, plate_bottom)
    draw.rounded_rectangle(box, radius=10, fill=_MAT, outline=_EDGE)
    if icon:
        _icon_mat(draw, box, accent)
    _place(canvas, art, (_WIDTH - art.width) // 2, plate_top + (plate_height - art.height) // 2)
    _plate_corners(
        draw, (plate_left + 7, plate_top + 7, plate_right - 7, plate_bottom - 7), "#846ca8" if hidden else "#9a815a"
    )

    _write_lines(draw, (inset, title_y), title, title_font, 65, _INK)
    _write_lines(draw, (inset, metadata_y), metadata, meta_font, 35, _MUTED)
    if description:
        draw.line((inset, description_y - 9, _WIDTH - inset, description_y - 9), fill=_EDGE)
        _star(draw, inset + 7, description_y + 13, 7, accent)
        draw.text((inset + 25, description_y), "专属讲解", font=_font(26), fill=accent, anchor="lt")
        _write_lines(draw, (inset, description_y + 46), description, body_font, 47, _INK)
    if credit:
        draw.line((inset, credit_y - 8, _WIDTH - inset, credit_y - 8), fill=_EDGE)
        draw.text((inset, credit_y), "图像署名", font=_font(23), fill=accent, anchor="lt")
        _write_lines(draw, (inset, credit_y + 39), credit, credit_font, 35, _MUTED)
    _stats(draw, stats_y, state)
    _footer(draw, stats_y + 110)
    return _jpeg(canvas, 92)


_ALBUM_WIDTH = 1800
_ALBUM_MARGIN = 60
_ALBUM_RIGHT = _ALBUM_WIDTH - _ALBUM_MARGIN
_COLS = 10
_CELL_GAP = 10
_CELL_WIDTH = (_ALBUM_RIGHT - _ALBUM_MARGIN - (_COLS - 1) * _CELL_GAP) // _COLS
_CELL_HEIGHT = 170
_ART_WIDTH = _CELL_WIDTH - 12
_ART_HEIGHT = 99


def _thumbnail(path: Path, hidden: bool) -> Image.Image:
    info = path.stat()
    return _cached_thumbnail(path, hidden, info.st_mtime_ns, info.st_size)


@lru_cache(maxsize=160)
def _cached_thumbnail(path: Path, hidden: bool, mtime_ns: int, size: int) -> Image.Image:
    art, icon = _open_art(path, _ART_WIDTH)
    thumbnail = Image.new("RGB", (_ART_WIDTH, _ART_HEIGHT), _MAT)
    if icon:
        _icon_mat(ImageDraw.Draw(thumbnail), (0, 0, _ART_WIDTH - 1, _ART_HEIGHT - 1), _VIOLET if hidden else _GOLD)
        art = _contain(art, _ART_WIDTH - 42, _ART_HEIGHT - 26, 1.35)
    elif hidden:
        art = _contain(art, _ART_WIDTH, _ART_HEIGHT, 1)
    else:
        art = ImageOps.fit(art, thumbnail.size, Image.Resampling.LANCZOS)
    _place(thumbnail, art, (_ART_WIDTH - art.width) // 2, (_ART_HEIGHT - art.height) // 2)
    return thumbnail


def _lock(draw: ImageDraw.ImageDraw, x: int, y: int, hidden: bool) -> None:
    rim = "#55476e" if hidden else "#394967"
    ink = "#b39bcc" if hidden else "#879dbb"
    draw.ellipse((x - 31, y - 31, x + 31, y + 31), fill="#151d32", outline=rim)
    for dx in (-48, 48):
        _star(draw, x + dx, y, 5, rim)
    draw.arc((x - 9, y - 15, x + 9, y + 4), 180, 360, fill=ink, width=2)
    draw.line((x - 9, y - 6, x - 9, y - 1), fill=ink, width=2)
    draw.line((x + 9, y - 6, x + 9, y - 1), fill=ink, width=2)
    draw.rounded_rectangle((x - 14, y - 2, x + 14, y + 15), radius=4, fill="#151d32", outline=ink, width=2)
    draw.line((x, y + 4, x, y + 9), fill=ink, width=2)


def _tile(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    card: Card,
    unlocked: bool,
) -> None:
    hidden = card["hidden"]
    accent = _VIOLET if hidden else _GOLD
    frame = (x, y, x + _CELL_WIDTH - 1, y + _CELL_HEIGHT - 1)
    center = x + _CELL_WIDTH // 2
    edge = ("#64537c" if hidden else "#5a5260") if unlocked else _EDGE
    draw.rounded_rectangle(frame, radius=12, fill=_PANEL, outline=edge)
    art_x, art_y = x + 6, y + 6
    if unlocked:
        canvas.paste(_thumbnail(_ASSETS / card["image"], hidden), (art_x, art_y))
        font = _font(23)
        available = _CELL_WIDTH - 16
        title = _display_title(card)
        lines = _wrap(title, font, available)
        smaller = _font(20)
        if len(lines) > 2 or (len(lines) == 2 and smaller.getlength(title) <= available):
            font = smaller
            lines = _wrap(title, font, available)
        if len(lines) == 2:
            half_width = round(font.getlength(title) / 2) + font.size // 2
            balanced = _wrap(title, font, min(available, half_width))
            if len(balanced) == 2:
                lines = balanced
        elif len(lines) > 2:
            lines = [lines[0], _ellipsize(lines[1], font, available, force=True)]
        label_y = y + 136 - (len(lines) - 1) * 13
        for index, line in enumerate(lines):
            draw.text((center, label_y + index * 26), line, font=font, fill=_INK, anchor="mm")
    else:
        draw.rounded_rectangle(
            (art_x, art_y, art_x + _ART_WIDTH - 1, art_y + _ART_HEIGHT - 1), radius=8, fill="#0e172c"
        )
        _lock(draw, center, art_y + _ART_HEIGHT // 2, hidden)
        draw.text((center, y + 136), "未解锁", font=_font(23), fill=_MUTED, anchor="mm")
    code_font = _font(17)
    code = _ellipsize(card["id"], code_font, _ART_WIDTH - 24)
    code_width = round(code_font.getlength(code)) + 13
    tag_x, tag_y = art_x + 4, art_y + 4
    draw.rounded_rectangle((tag_x, tag_y, tag_x + code_width, tag_y + 23), radius=5, fill="#171c2d", outline=edge)
    draw.text(
        (tag_x + code_width // 2, tag_y + 11), code, font=code_font, fill=accent if unlocked else _MUTED, anchor="mm"
    )


def _progress(draw: ImageDraw.ImageDraw, lit: int, total: int) -> None:
    y = 326
    panel_x = _ALBUM_MARGIN + 26
    draw.rounded_rectangle((_ALBUM_MARGIN, y, _ALBUM_RIGHT, y + 117), radius=17, fill=_PANEL, outline=_EDGE)
    draw.text((panel_x, y + 49), "累计点亮", font=_font(34), fill=_MUTED, anchor="lm")
    draw.text((panel_x + 177, y + 49), f"{lit} / {total} 张星图", font=_font(41), fill=_INK, anchor="lm")
    ratio = lit / total if total else 0
    percent = f"{ratio * 100:.1f}".removesuffix(".0") + "%"
    draw.text((_ALBUM_RIGHT - 25, y + 47), percent, font=_font(64, True), fill=_GOLD, anchor="rm")
    rail = (panel_x, y + 86, _ALBUM_RIGHT - 26, y + 99)
    draw.rounded_rectangle(rail, radius=6, fill="#34405a")
    if lit:
        right = rail[0] + max(1, round((rail[2] - rail[0]) * ratio))
        draw.rounded_rectangle((rail[0], rail[1], right, rail[3]), radius=6, fill=_GOLD)


def _section_height(total: int) -> int:
    if not total:
        return 117
    rows = (total + _COLS - 1) // _COLS
    return 61 + rows * (_CELL_HEIGHT + _CELL_GAP) - _CELL_GAP


def _section(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    y: int,
    label: str,
    accent: str,
    cards: List[Card],
    counts: Dict[str, int],
    centered: bool = False,
) -> None:
    _star(draw, _ALBUM_MARGIN + 11, y + 21, 11, accent)
    draw.text((_ALBUM_MARGIN + 34, y + 1), label, font=_font(43, True), fill=_INK, anchor="lt")
    count = sum(counts.get(card["id"], 0) > 0 for card in cards)
    draw.text((_ALBUM_RIGHT, y + 23), f"已点亮 {count} / {len(cards)}", font=_font(32), fill=accent, anchor="rm")
    draw.line((_ALBUM_MARGIN, y + 49, _ALBUM_RIGHT, y + 49), fill=_EDGE)
    if not cards:
        draw.rounded_rectangle((_ALBUM_MARGIN, y + 61, _ALBUM_RIGHT, y + 116), radius=11, fill=_PANEL, outline=_EDGE)
        draw.text((_ALBUM_WIDTH // 2, y + 88), "暂无卡片", font=_font(28), fill=_MUTED, anchor="mm")
    columns = min(len(cards), _COLS)
    first_x = _ALBUM_MARGIN + ((_COLS - columns) * (_CELL_WIDTH + _CELL_GAP) // 2 if centered else 0)
    for index, card in enumerate(cards):
        row, column = divmod(index, _COLS)
        x = first_x + column * (_CELL_WIDTH + _CELL_GAP)
        tile_y = y + 61 + row * (_CELL_HEIGHT + _CELL_GAP)
        _tile(canvas, draw, x, tile_y, card, counts.get(card["id"], 0) > 0)


def render_album(cards: List[Card], state: State, nickname: str) -> bytes:
    """Render all catalogue slots with their discovery state as a single JPEG."""
    counts: Dict[str, int] = state.get("counts", {})
    regular = [card for card in cards if not card["hidden"]]
    hidden = [card for card in cards if card["hidden"]]
    lit = sum(counts.get(card["id"], 0) > 0 for card in cards)
    regular_y = 469
    hidden_y = regular_y + _section_height(len(regular)) + 27
    footer_y = hidden_y + _section_height(len(hidden)) + 27
    canvas, draw = _canvas(footer_y + 35, _ALBUM_WIDTH)
    _masthead(canvas, draw, "星图图鉴", nickname, "收藏图鉴", margin=_ALBUM_MARGIN, scale=1.42)
    _progress(draw, lit, len(cards))
    _section(canvas, draw, regular_y, "常规星图", _GOLD, regular, counts)
    _section(canvas, draw, hidden_y, "隐藏星图", _VIOLET, hidden, counts, centered=True)
    _footer(draw, footer_y, _ALBUM_WIDTH)
    return _jpeg(canvas, 88)
