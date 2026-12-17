"""星图讲解的本地文件格式。"""

from pathlib import Path
from typing import Dict, List, TypedDict
from urllib.parse import urlsplit

import json
import re


_GUIDE_LINK = re.compile(r"(?:https?://|ftp://|www\.)[^\s<>，。；、！？「」]+", re.IGNORECASE)


def guide_text(text: str) -> str:
    """Remove inline links from displayed guide copy."""
    return _GUIDE_LINK.sub("", text).strip()


class CardGuide(TypedDict):
    story: str
    observe: str
    sources: List[str]


def load_guides(path: Path) -> Dict[str, CardGuide]:
    """允许自定义安装省略讲解文件，并在存在时校验完整结构。"""
    try:
        with path.open(encoding="utf-8") as source:
            entries = json.load(source)
    except FileNotFoundError:
        return {}

    if not isinstance(entries, dict):
        raise ValueError("guide.json 必须是按卡片 ID 索引的对象")

    guides: Dict[str, CardGuide] = {}
    for card_id, entry in entries.items():
        if not card_id or card_id != card_id.strip() or not isinstance(entry, dict):
            raise ValueError(f"guide.json 的卡片条目无效：{card_id!r}")
        story, observe, sources = entry.get("story"), entry.get("observe"), entry.get("sources")
        if not isinstance(story, str) or not story.strip() or not isinstance(observe, str) or not observe.strip():
            raise ValueError(f"guide.json 的 {card_id!r} 必须提供非空的 story 和 observe")
        if not isinstance(sources, list):
            raise ValueError(f"guide.json 的 {card_id!r} 的 sources 必须是 URL 数组")

        urls: List[str] = []
        for source in sources:
            if not isinstance(source, str) or any(character.isspace() for character in source):
                raise ValueError(f"guide.json 的 {card_id!r} 含无效来源 URL")
            url = urlsplit(source)
            if url.scheme not in ("https", "http") or not url.hostname or url.username is not None:
                raise ValueError(f"guide.json 的 {card_id!r} 含无效来源 URL")
            urls.append(source)
        guides[card_id] = {"story": story.strip(), "observe": observe.strip(), "sources": list(dict.fromkeys(urls))}
    return guides
