"""MaiBot session identity and direct user requests for scoped person memory."""

from typing import TYPE_CHECKING, Any, Dict
import asyncio
import re

from sqlmodel import col, func, or_, select

from src.A_memorix.core.utils.async_work import cancellation_safe_to_thread
from src.A_memorix.core.utils.scoped_facts import WITHDRAWN, read_self_facts, self_fact_text, write_self_fact
from src.chat.message_receive.chat_manager import chat_manager
from src.common.database.database import get_db_session
from src.common.database.database_model import Messages
from src.common.data_models.message_component_data_model import TextComponent
from src.services.bot_account_service import is_bot_self

if TYPE_CHECKING:
    from src.A_memorix.core.runtime.sdk_memory_kernel import SDKMemoryKernel
    from src.chat.message_receive.message import SessionMessage


_DIRECTIVE = re.compile(
    r"(?P<scope>在所有会话中|在本会话中)(?:"
    r"(?:请)?(?:记住|更正)我的(?P<slot>称呼|偏好[（(][\w\-]{1,30}[）)])\s*[：:]\s*(?P<value>[^\r\n]{1,120})"
    r"|(?:请)?(?:忘记|撤回)我的(?P<withdraw>称呼|偏好[（(][\w\-]{1,30}[）)]))[。]?"
)


def parse_self_memory_directive(text: str) -> tuple[bool, str, str] | None:
    match = _DIRECTIVE.fullmatch(text.strip())
    if match is None:
        return None
    slot = (match["slot"] or match["withdraw"]).replace("(", "（").replace(")", "）").casefold()
    value = (match["value"] or "").strip().rstrip("。").strip()
    if match["slot"] and (not value or value == WITHDRAWN):
        return None
    return match["scope"] == "在所有会话中", slot, value


def resolve_current_person(chat_id: str, identifier: str) -> str:
    """Match exact aliases observed in this chat and require a unique account."""
    from src.person_info.person_info import get_person_id

    token = identifier.strip()
    if not chat_id or not token:
        return ""
    with get_db_session(auto_commit=False) as db:
        rows = db.exec(
            select(Messages.platform, Messages.user_id).where(
                Messages.session_id == chat_id,
                or_(
                    Messages.user_id == token,
                    func.lower(func.trim(Messages.user_nickname)) == token.lower(),
                    func.lower(func.trim(Messages.user_cardname)) == token.lower(),
                ),
            ).distinct()
        ).all()
    people = {get_person_id(platform, user_id) for platform, user_id in rows if not is_bot_self(platform, user_id)}
    return next(iter(people)) if len(people) == 1 else ""


def private_session_person(chat_id: str) -> str:
    from src.person_info.person_info import get_person_id

    session = chat_manager.get_existing_session_by_session_id(chat_id) if chat_id else None
    if session is None or session.is_group_session or not session.user_id:
        return ""
    return get_person_id(session.platform, session.user_id)


def _read_scoped_profile(
    kernel: "SDKMemoryKernel", chat_id: str, person_id: str, portable_person_id: str, limit: int
) -> Dict[str, Any]:
    store = kernel.metadata_store
    assert store is not None
    text = [self_fact_text(row) for row in read_self_facts(store, chat_id, person_id, portable_person_id)]
    hit_service = kernel._get_search_hit_service()
    for row in store.get_paragraphs_by_source(f"person_fact:{person_id}"):
        if row.get("is_deleted") or not hit_service._strict_paragraph_allowed(row, chat_id):
            continue
        projected = store.project_fact_paragraph(row)
        if projected:
            text.extend(projected["content"].splitlines())
    traits = list(dict.fromkeys(line.strip() for line in text if line.strip()))[:limit]
    profile = "\n".join(f"- {line}" for line in traits)
    return {"success": True, "person_id": person_id, "profile_text": profile, "summary": profile,
            "traits": traits, "profile_source": "current_session"}


async def read_scoped_profile(
    kernel: "SDKMemoryKernel", *, chat_id: str, person_id: str, portable_person_id: str, limit: int
) -> Dict[str, Any]:
    if not chat_id or not person_id:
        return {"success": False, "error": "需要当前会话和明确的人物身份"}
    await kernel.initialize()
    if not portable_person_id:
        portable_person_id = await asyncio.to_thread(private_session_person, chat_id)
    return await cancellation_safe_to_thread(_read_scoped_profile, kernel, chat_id, person_id, portable_person_id, limit)


def apply_stored_self_memory(kernel: "SDKMemoryKernel", chat_id: str, message_id: str) -> None:
    from src.person_info.person_info import get_person_id

    session = chat_manager.get_existing_session_by_session_id(chat_id)
    if session is None:
        return
    with get_db_session(auto_commit=False) as db:
        rows = db.exec(select(Messages).where(
            Messages.session_id == chat_id, Messages.message_id == message_id,
        ).order_by(col(Messages.id)).limit(2)).all()
        if len(rows) != 1:
            return
        row = rows[0]
        command = parse_self_memory_directive(row.processed_plain_text or "")
        if not command or not row.id or row.platform != session.platform or is_bot_self(row.platform, row.user_id):
            return
        if row.reply_to or row.is_picture or row.is_command or row.is_notify:
            return
        portable, slot, value = command
        assert kernel.metadata_store is not None
        write_self_fact(
            kernel.metadata_store, chat_id=chat_id, person_id=get_person_id(row.platform, row.user_id),
            slot=slot, value=value, portable=portable, message_id=message_id, source_row_id=row.id,
            observed_at=(row.received_at or row.timestamp).timestamp(),
        )


async def handle_incoming_self_memory(message: "SessionMessage") -> None:
    from src.config.config import global_config
    from src.services.memory_service import memory_service

    config = global_config.a_memorix
    if not config.plugin.enabled or not config.integration.strict_session_scope:
        return
    components = message.raw_message.components
    if len(components) != 1 or not isinstance(components[0], TextComponent):
        return
    if not parse_self_memory_directive(components[0].text):
        return
    await memory_service.apply_self_memory(chat_id=message.session_id, message_id=message.message_id)
