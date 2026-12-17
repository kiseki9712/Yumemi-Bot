"""按回复正文和表情检索结果判断是否适合自动附图。"""

from typing import List, Optional

import asyncio
import json

from src.chat.message_receive.message import SessionMessage
from src.common.data_models.llm_service_data_models import LLMGenerationOptions
from src.common.data_models.message_component_data_model import TextComponent
from src.common.logger import get_logger
from src.common.prompt_i18n import load_prompt
from src.emoji_system.semantic_match import match_emoji_candidates
from src.llm_models.payload_content.context_item import ContextItemBuilder, RoleType
from src.llm_models.request_privacy import suppress_request_snapshots
from src.services.llm_service import LLMServiceClient

from .auto_emoji_cooldown import is_auto_emoji_cooling_down

logger = get_logger("emoji_selection")

MAX_CANDIDATES = 5
SELECTION_TIMEOUT_SECONDS = 5


def _target_text(target: Optional[SessionMessage], session_id: str) -> str:
    """只提供同一会话明确回复对象的正文，排除通知和引用、转发等嵌套内容。"""
    if target is None or target.session_id != session_id or target.is_notify:
        return ""
    parts: List[str] = [
        component.text for component in target.raw_message.components if isinstance(component, TextComponent)
    ]
    return "\n".join(parts).strip()[:500]


async def select_emoji_hash(
    emotion: str,
    session_id: str,
    *,
    content: str,
    reply_text: str,
    target_message: Optional[SessionMessage] = None,
) -> Optional[str]:
    """返回模型选择的哈希，主动弃选返回 None，异常由附件调用方记录。"""
    if not reply_text.strip() or is_auto_emoji_cooling_down(session_id):
        return None

    async with asyncio.timeout(SELECTION_TIMEOUT_SECONDS):
        with suppress_request_snapshots():
            candidates = (await match_emoji_candidates(emotion, session_id, content=content))[:MAX_CANDIDATES]
        if not candidates:
            logger.info("attach_emoji selection=no_candidates")
            return None
        payload = {
            "reply": reply_text,
            "target": _target_text(target_message, session_id),
            "intent": {"emotion": emotion, "content": content},
            "candidates": [
                {
                    "number": number,
                    "description": candidate.description,
                    "emotion_tags": candidate.emotion_tags,
                    "content_tags": candidate.content_tags,
                    "image_text": candidate.image_text,
                }
                for number, candidate in enumerate(candidates, start=1)
            ],
        }
        prompt = await asyncio.to_thread(load_prompt, "emoji_selection")
        messages = [
            ContextItemBuilder().set_role(RoleType.System).add_text_content(prompt).build(),
            ContextItemBuilder().set_role(RoleType.User).add_text_content(json.dumps(payload, ensure_ascii=False)).build(),
        ]
        with suppress_request_snapshots():
            client = LLMServiceClient("fast_model", request_type="maisaka.emoji_selection", session_id=session_id)
            result = await client.generate_response_with_context(
                context_factory=lambda _: messages,
                options=LLMGenerationOptions(temperature=0, max_tokens=8),
            )

        answer = result.response.strip()
        if result.tool_calls or answer not in {str(number) for number in range(len(candidates) + 1)}:
            raise ValueError("表情终选响应必须是范围内的单个编号")
        if answer == "0":
            logger.info("attach_emoji selection=rejected")
            return None
        return candidates[int(answer) - 1].emoji_hash
