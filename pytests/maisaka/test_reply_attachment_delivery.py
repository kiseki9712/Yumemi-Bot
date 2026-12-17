from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.chat.message_receive.message import SessionMessage
from src.common.data_models.message_component_data_model import EmojiComponent, ImageComponent, MessageSequence, TextComponent
from src.common.data_models.reply_generation_data_models import LLMCompletionResult, ReplyGenerationResult
from src.maisaka.builtin_tool import reply
from src.maisaka.builtin_tool.context import BuiltinToolRuntimeContext, PostProcessedReplyMessage


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["body_failed", "body_replaced", "emoji_only", "picture_failed"])
async def test_ordinary_reply_still_reports_required_segment_failure(monkeypatch, scenario):
    monkeypatch.setattr(reply, "get_bot_account", lambda *_: "bot")
    monkeypatch.setattr(reply, "get_reply_extensions", lambda _: {})
    monkeypatch.setattr(reply, "_invoke_before_post_process_hook", AsyncMock(return_value=("正文", {
        "skip_post_process": True, "enable_splitter": False, "enable_chinese_typo": False,
    })))
    monkeypatch.setattr(reply, "_resolve_reply_quote", AsyncMock(return_value=(False, None)))
    generation = ReplyGenerationResult(success=True, completion=LLMCompletionResult(response_text="正文"))
    generator = SimpleNamespace(generate_reply_with_context=AsyncMock(return_value=(True, generation)))
    monkeypatch.setattr(reply.replyer_manager, "get_replyer", lambda **_: generator)
    runtime = SimpleNamespace(
        chat_stream=SimpleNamespace(platform="qq", account_id="bot", group_id="group", user_id="",
                                    is_group_session=True),
        session_id="session", log_prefix="[test]", _chat_history=[],
        _update_stage_status=Mock(), build_reply_history=Mock(), record_planner_reply=Mock(),
    )
    tool_ctx = BuiltinToolRuntimeContext(Mock(), runtime)
    image = ImageComponent(binary_hash="image", binary_data=b"image")
    emoji = EmojiComponent(binary_hash="emoji", binary_data=b"emoji")
    body = MessageSequence([TextComponent("正文")])
    attachment = MessageSequence([image if scenario == "picture_failed" else emoji])
    sequences = [attachment] if scenario == "emoji_only" else [body, attachment]
    monkeypatch.setattr(tool_ctx, "post_process_reply_message_items_async", AsyncMock(
        return_value=[PostProcessedReplyMessage(sequence) for sequence in sequences],
    ))

    async def send(*, message_sequence, raise_on_hook_abort, **kwargs):
        assert raise_on_hook_abort is True
        if message_sequence is not body or scenario == "body_failed":
            return None
        message = SessionMessage(message_id="first", timestamp=datetime.now(), platform="qq")
        message.raw_message = MessageSequence([image]) if scenario == "body_replaced" else body
        return message

    sender = AsyncMock(side_effect=send)
    monkeypatch.setattr(reply.send_service, "_send_to_target_with_message", sender)

    result = await reply.execute_reply(tool_ctx, {"chat_anlyze": "发言指导"}, call_id="reply")

    assert not result.success
    prior_delivery = scenario in {"body_replaced", "picture_failed"}
    assert sender.await_count == (2 if prior_delivery else 1)
    assert result.metadata["sent_message_ids"] == (["first"] if prior_delivery else [])
    assert [receipt["success"] for receipt in result.metadata["send_results"]] == (
        [True, False] if prior_delivery else [False]
    )
    runtime.record_planner_reply.assert_not_called()
