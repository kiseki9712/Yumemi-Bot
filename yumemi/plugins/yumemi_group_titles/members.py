"""从真实群消息和对应的 NapCat 成员详情提取资料。"""

from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

import re


_QQ_ID = re.compile(r"[1-9][0-9]{0,18}")
MESSAGE_ID = re.compile(r"-?(?:0|[1-9][0-9]{0,10})")
_MAX_MENTIONS = 4


def qq_id(value: Any) -> Optional[str]:
    if type(value) is int:
        value = str(value)
    return value if isinstance(value, str) and _QQ_ID.fullmatch(value) else None


@dataclass(frozen=True)
class Mention:
    user_id: str
    at_index: int


@dataclass(frozen=True)
class GroupMessage:
    account_id: str
    group_id: str
    sender_id: str
    mentions: Tuple[Mention, ...]
    omitted_mentions: int


def parse_message(message: Any, session_id: str, message_id: str) -> Optional[GroupMessage]:
    """使用宿主按会话查得的消息，读取顶层结构化 @。"""
    if not isinstance(message, dict) or message.get("platform") != "qq" or message.get("is_notify"):
        return None
    if message.get("session_id") != session_id or message.get("message_id") != message_id:
        return None

    info = message["message_info"]
    group = info.get("group_info")
    config = info["additional_config"]
    if not group or not isinstance(config, dict):
        return None
    if config.get("client_type") != "napcat" or config.get("napcat_message_type") != "group":
        return None
    group_id = qq_id(group["group_id"])
    account_id = qq_id(message.get("account_id"))
    sender_id = qq_id(info["user_info"]["user_id"])
    if not group_id or qq_id(config.get("platform_io_target_group_id")) != group_id:
        return None
    if not account_id or not sender_id or sender_id == account_id:
        return None

    mentions: List[Mention] = []
    seen = set()
    at_index = 0
    for segment in message["raw_message"]:
        if segment["type"] != "at":
            continue
        at_index += 1
        data = segment["data"]
        user_id = qq_id(data.get("target_user_id")) if isinstance(data, dict) else None
        if user_id is None or user_id in seen:
            continue
        seen.add(user_id)
        if len(mentions) < _MAX_MENTIONS:
            mentions.append(Mention(user_id, at_index))
    return GroupMessage(account_id, group_id, sender_id, tuple(mentions), len(seen) - len(mentions))


@dataclass(frozen=True)
class MemberProfile:
    status: str
    special_title: Optional[str] = None
    role: Optional[str] = None
    group_level: Optional[str | int] = None
    group_card: Optional[str] = None


def parse_member(response: Any, group_id: str, user_id: str) -> MemberProfile:
    """严格校验群号和 QQ 号，原样保留协议中的文本。"""
    if not isinstance(response, dict) or response.get("success") is False:
        return MemberProfile("unavailable")
    if qq_id(response.get("group_id")) != group_id or qq_id(response.get("user_id")) != user_id:
        return MemberProfile("identity_mismatch")

    level = response.get("level")
    if not (
        (type(level) is int and 0 <= level <= 2**31 - 1)
        or (isinstance(level, str) and re.fullmatch(r"[0-9]{1,10}", level))
    ):
        level = None
    role = response.get("role")
    title = response.get("title")
    card = response.get("card")
    return MemberProfile(
        status="ok",
        special_title=title if isinstance(title, str) else None,
        role=role if role in ("owner", "admin", "member") else None,
        group_level=level,
        group_card=card if isinstance(card, str) else None,
    )
