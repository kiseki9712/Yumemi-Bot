"""根据本会话 reply 最近成功发送的表情节制自动配图。"""

from collections import OrderedDict
from time import monotonic
from typing import OrderedDict as OrderedDictType


_COOLDOWN_SECONDS = 90.0
_MAX_SESSIONS = 4096
_expires_at: OrderedDictType[str, float] = OrderedDict()


def is_auto_emoji_cooling_down(session_id: str) -> bool:
    """当前会话是否仍在自动配图冷却期内。"""
    expires_at = _expires_at.get(session_id)
    return expires_at is not None and monotonic() < expires_at


def record_reply_emoji_sent(session_id: str) -> None:
    """从最近一次成功发送的 reply 表情开始计算冷却。"""
    if not session_id:
        return

    now = monotonic()
    while _expires_at and next(iter(_expires_at.values())) <= now:
        _expires_at.popitem(last=False)

    _expires_at[session_id] = now + _COOLDOWN_SECONDS
    _expires_at.move_to_end(session_id)
    if len(_expires_at) > _MAX_SESSIONS:
        _expires_at.popitem(last=False)
