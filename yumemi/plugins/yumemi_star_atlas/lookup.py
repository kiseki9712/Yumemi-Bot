"""核对天体目录，并限制发往联网服务的查找参数。"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

import json
import re
import unicodedata


# 卡片引用的 NASA 图录使用这些英文俗名及星表编号。编号和卡号分别保留。
_ATLAS_ALIASES = {
    "M1": ("NGC 1952", "Crab Nebula"),
    "M31": ("NGC 224", "Andromeda Galaxy"),
    "M42": ("NGC 1976", "Orion Nebula", "猎户座星云", "猎户大星云"),
    "M45": ("Pleiades", "Seven Sisters"),
    "M51": ("NGC 5194", "Whirlpool Galaxy", "漩涡星系"),
    "M101": ("NGC 5457", "Pinwheel Galaxy"),
    "M102": ("NGC 5866", "Spindle Galaxy"),
    "M104": ("NGC 4594", "Sombrero Galaxy"),
    "C6": ("NGC 6543", "Cat's Eye Nebula"),
    "C11": ("NGC 7635", "Bubble Nebula"),
    "C20": ("NGC 7000", "North America Nebula", "北美星云"),
    "C55": ("NGC 7009", "Saturn Nebula"),
    "C69": ("NGC 6302", "Butterfly Nebula", "Bug Nebula"),
    "C74": ("NGC 3132", "Southern Ring Nebula"),
}

# 同一名称在本地图录和其他天文资料中可指不同的天体。
_SHARED_NAMES = {
    "纺锤星系": {
        "title": "纺锤星系", "designation": "NGC 3115（C53）", "constellation": "六分仪座",
        "source": "https://simbad.u-strasbg.fr/simbad/sim-id?Ident=NGC+3115",
    },
    "蝴蝶星云": {
        "title": "双喷流星云", "designation": "PN M2-9",
        "source": "https://esahubble.org/projects/fits_liberator/fitsimages/danny_lacrue_11/",
    },
}
_SHARED_NAMES["spindle galaxy"] = _SHARED_NAMES["纺锤星系"]
_SHARED_NAMES["butterfly nebula"] = _SHARED_NAMES["蝴蝶星云"]

# 图录之外的常用写法和太阳系名称。传统星名和 IAU 名称另见 star_names.json。
_PUBLIC_NAMES = {
    name.casefold(): canonical
    for canonical, names in (
        ("Vega", ("织女星", "織女星", "Alpha Lyrae")),
        ("Altair", ("牛郎星", "Alpha Aquilae")),
        ("Proxima Centauri", ("比邻星",)),
        ("Alpha Centauri", ("南门二", "半人马座α", "α Cen")),
        ("Mercury", ("水星",)), ("Venus", ("金星",)), ("Mars", ("火星",)),
        ("Jupiter", ("木星",)), ("Saturn", ("土星",)), ("Uranus", ("天王星",)),
        ("Neptune", ("海王星",)), ("Pluto", ("冥王星",)),
        ("Ceres", ("谷神星",)), ("Halley's Comet", ("哈雷彗星", "1P/Halley")),
        ("PN M2-9", ("M2-9", "双喷流星云", "Twin Jet Nebula")),
    )
    for name in (canonical, *names)
}
_TRUSTED_DOMAINS = (
    "nasa.gov", "esa.int", "eso.org", "esahubble.org", "esawebb.org", "iau.org", "stsci.edu",
    "cds.unistra.fr", "astro.unistra.fr", "u-strasbg.fr", "simbad.harvard.edu", "simbad.cfa.harvard.edu",
    "exopla.net",  # IAU Working Group on Star Names 的星名目录。
)
_ATLAS_NUMBER = re.compile(r"(m|messier|梅西耶|c|caldwell|考德威尔)\s*([0-9]{1,3})")
_OTHER_NUMBER = re.compile(r"(ngc|ic|hd|hip|hr|gj)\s*([0-9]{1,6})")
_NUMBERED_TITLE = re.compile(r"\s*\(m[0-9]{1,3}\)$")
_IAU_NAMES_SOURCE = "https://exopla.net/star-names/modern-iau-star-names/"
_CHINESE_NAMES_SOURCE = (
    "https://hk.space.museum/sc/web/spm/resources/teachers-corner/constellations-and-myths/glossary-of-bright-stars.html"
)
MAX_OBJECT_LENGTH = 64


@dataclass(frozen=True)
class StarNameIndex:
    iau: Dict[str, str]
    chinese: Dict[str, List[str]]


@dataclass(frozen=True)
class SearchTarget:
    designation: str
    alias_source: str = ""


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().replace("’", "'").split())


def load_star_names() -> StarNameIndex:
    with Path(__file__).with_name("star_names.json").open(encoding="utf-8") as source:
        names = json.load(source)
    return StarNameIndex(
        iau={_normalize(name): name for name in names["iau"]},
        chinese={_normalize(name): designations for name, designations in names["chinese"].items()},
    )


def _public_designation(key: str) -> Optional[str]:
    if match := _ATLAS_NUMBER.fullmatch(key):
        prefix, digits = match.groups()
        is_messier = prefix in {"m", "messier", "梅西耶"}
        if 0 < (number := int(digits)) <= (110 if is_messier else 109):
            return f"{'M' if is_messier else 'C'}{number}"
    if match := _OTHER_NUMBER.fullmatch(key):
        prefix, digits = match.groups()
        if number := int(digits):
            return f"{prefix.upper()} {number}"
    return _PUBLIC_NAMES.get(key)


def lookup_result(status: str, message: str, **details: Any) -> Dict[str, Any]:
    content = f"{message}\n{json.dumps(details, ensure_ascii=False)}" if details else message
    return {"status": status, "content": content, **details}


def local_lookup(cards: List[Dict[str, Any]], key: str, designation: Optional[str]) -> Optional[Dict[str, Any]]:
    matches = []
    keys = {key, _normalize(designation)} if designation else {key}
    for card in cards:
        card_id, title = card["id"], _normalize(card["title"])
        aliases = _ATLAS_ALIASES.get(card_id, ())
        card_keys = {_normalize(card_id), title, _NUMBERED_TITLE.sub("", title), *map(_normalize, aliases)}
        if keys.isdisjoint(card_keys):
            continue
        if card["hidden"]:
            return lookup_result("not_astronomical", "这是本地剧情卡，卡号属于插件内部编号。")
        match = {field: card[field] for field in ("id", "title", "type", "constellation", "source") if field in card}
        match["aliases"] = list(aliases)
        matches.append(match)

    if key in _SHARED_NAMES:
        matches.append(dict(_SHARED_NAMES[key]))
    if len(matches) > 1 or key in _SHARED_NAMES:
        return lookup_result("ambiguous", "有多个对象可能符合这个称呼，请用星表编号或星座确认。", matches=matches)
    if matches:
        message = "本地星图目录有一条对应记录。"
        if matches[0].get("id") == "M102":
            message += "本卡沿用 NASA 哈勃图录对 M102 的标注，所展示的对象是 NGC 5866。"
        return lookup_result("local_match", message, matches=matches)
    return None


def prepare_lookup(
    cards: List[Dict[str, Any]], names: StarNameIndex, object_name: str,
) -> Dict[str, Any] | SearchTarget:
    """返回本地结果，或由插件构造的唯一联网查询值。"""
    if not isinstance(object_name, str) or len(object_name) > MAX_OBJECT_LENGTH or not object_name.strip():
        return lookup_result("needs_identifier", "请提供单个天体名称或星表编号，最多 64 字符。")
    key = _normalize(object_name)
    designation = _public_designation(key)
    local = local_lookup(cards, key, designation)
    if local is not None:
        return local
    if designation:
        if designation.startswith("C") and _ATLAS_NUMBER.fullmatch(key):
            designation = f"Caldwell {designation[1:]}"
        elif designation.startswith("M") and _ATLAS_NUMBER.fullmatch(key):
            designation = f"Messier {designation[1:]}"
        return SearchTarget(designation)
    if official_name := names.iau.get(key):
        return SearchTarget(official_name, _IAU_NAMES_SOURCE)

    chinese = names.chinese.get(key)
    if chinese is None and key.endswith("星"):
        chinese = names.chinese.get(key[:-1])
    if chinese:
        if len(chinese) == 1:
            return SearchTarget(chinese[0], _CHINESE_NAMES_SOURCE)
        return lookup_result(
            "ambiguous", "这个中文星名有多条对照，请先确认星座或编号。",
            candidates=chinese, alias_source=_CHINESE_NAMES_SOURCE,
        )
    return lookup_result(
        "needs_identifier", "当前目录未收录这个写法。请补充可核对的公开星名或星表编号；目前无法判定对象。",
    )


def search_evidence(hits: List[Dict[str, Any]], target: SearchTarget) -> Dict[str, Any]:
    """把可信机构的命中作为线索，避免从排名或摘要自动合并对象。"""
    sources = []
    seen = set()
    for hit in hits:
        url = hit["url"]
        parts = urlsplit(url)
        domain = parts.hostname or ""
        if parts.scheme != "https" or parts.username or parts.password or url in seen:
            continue
        if not any(domain == allowed or domain.endswith(f".{allowed}") for allowed in _TRUSTED_DOMAINS):
            continue
        seen.add(url)
        sources.append({"url": url, "title": hit["title"][:200], "snippet": hit["snippet"][:500]})

    details = {"designation": target.designation}
    if target.alias_source:
        details["alias_source"] = target.alias_source
    if not sources:
        return lookup_result("unverified", "未找到可信机构的候选资料，请核对名称或星表编号。", **details)
    return lookup_result(
        "evidence", "以下是候选资料。请核对原文的编号、分量或天体类型；资料不足或冲突时说明不确定。",
        sources=sources, **details,
    )
