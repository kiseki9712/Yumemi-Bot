from collections import OrderedDict
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.chat.message_receive.message import SessionMessage
from src.common.data_models.message_component_data_model import EmojiComponent, MessageSequence, TextComponent
from src.common.data_models.reply_generation_data_models import LLMCompletionResult, ReplyGenerationResult
from src.maisaka import auto_emoji_cooldown as cooldown
from src.maisaka.builtin_tool import reply
from src.maisaka.builtin_tool.context import BuiltinToolRuntimeContext, ResolvedReplyAttachments


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.setattr(cooldown, "_expires_at", OrderedDict())
    clock = Mock(return_value=0.0)
    monkeypatch.setattr(cooldown, "monotonic", clock)
    return clock


def test_cooldown_is_per_session_and_restarts_on_success(clock: Mock) -> None:
    cooldown.record_reply_emoji_sent("group-session")
    assert cooldown.is_auto_emoji_cooling_down("group-session")
    assert not cooldown.is_auto_emoji_cooling_down("private-session")

    clock.return_value = 80.0
    cooldown.record_reply_emoji_sent("group-session")
    clock.return_value = 169.99
    assert cooldown.is_auto_emoji_cooling_down("group-session")
    clock.return_value = 170.0
    assert not cooldown.is_auto_emoji_cooling_down("group-session")


def test_cooldown_evicts_oldest_and_prunes_expired(clock: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cooldown, "_MAX_SESSIONS", 2)
    cooldown.record_reply_emoji_sent("first")
    cooldown.record_reply_emoji_sent("second")
    clock.return_value = 1.0
    cooldown.record_reply_emoji_sent("first")
    cooldown.record_reply_emoji_sent("third")
    assert not cooldown.is_auto_emoji_cooling_down("second")
    assert cooldown.is_auto_emoji_cooling_down("first")
    assert cooldown.is_auto_emoji_cooling_down("third")

    clock.return_value = 91.0
    cooldown.record_reply_emoji_sent("fourth")
    assert list(cooldown._expires_at) == ["fourth"]


@pytest.mark.asyncio
@pytest.mark.parametrize("delivery", ["emoji", "failed", "replaced", "text_only"])
async def test_reply_records_only_delivered_emoji(clock: Mock, monkeypatch: pytest.MonkeyPatch, delivery: str) -> None:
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
        session_id="registered-session", log_prefix="[test]", _chat_history=[],
        _update_stage_status=Mock(), build_reply_history=Mock(), record_planner_reply=Mock(),
    )
    tool_ctx = BuiltinToolRuntimeContext(Mock(), runtime)
    emoji = EmojiComponent(binary_hash="emoji", binary_data=b"emoji")
    monkeypatch.setattr(tool_ctx, "resolve_reply_attachments", AsyncMock(
        return_value=ResolvedReplyAttachments([], [], emoji if delivery != "text_only" else None),
    ))

    async def send(**kwargs):
        assert not cooldown.is_auto_emoji_cooling_down(runtime.session_id)
        sequence = kwargs["message_sequence"]
        if emoji in sequence.components:
            if delivery == "failed":
                assert kwargs["raise_on_hook_abort"] is False
                return None
            if delivery == "replaced":
                sequence = MessageSequence([TextComponent("替换正文")])
        message = SessionMessage(message_id="sent", timestamp=datetime.now(), platform="qq")
        message.raw_message = sequence
        return message

    monkeypatch.setattr(reply.send_service, "_send_to_target_with_message", send)
    arguments = {"chat_anlyze": "发言指导"}
    if delivery != "text_only":
        arguments["attach_emoji"] = {"msg_id": "source", "index": 0}
    result = await reply.execute_reply(tool_ctx, arguments, call_id="reply")

    assert result.success
    if delivery == "failed":
        assert result.structured_content["reply_text"] == "正文"
        assert [receipt["success"] for receipt in result.structured_content["send_results"]] == [True, False]
        assert result.metadata["sent_message_ids"] == ["sent"]
    assert cooldown.is_auto_emoji_cooling_down(runtime.session_id) == (delivery == "emoji")
    assert not cooldown.is_auto_emoji_cooling_down(runtime.chat_stream.group_id)
