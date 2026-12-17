from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import asyncio
import json

import pytest

from src.common.data_models.llm_service_data_models import LLMResponseResult
from src.common.data_models.message_component_data_model import EmojiComponent, MessageSequence, TextComponent
from src.emoji_system.semantic_match import EmojiCandidate
from src.llm_models.payload_content.context_item import RoleType, get_item_text
from src.llm_models.request_privacy import request_snapshots_suppressed
from src.maisaka import emoji_selection
from src.maisaka.builtin_tool.context import BuiltinToolRuntimeContext, PostProcessedReplyMessage
from src.maisaka.reply_supplement import ReplySupplementPlan, SupplementResources, resolve_supplement


@pytest.fixture
def selection(monkeypatch):
    candidate = EmojiCandidate(
        emoji_hash="private-hash", score=0.9, description="Cat waves its paw",
        content_tags=["cat", "waving"], emotion_tags=["friendly"], image_text="Hi!",
    )
    retrieve = AsyncMock(return_value=[candidate] * 6)
    generate = AsyncMock(return_value=LLMResponseResult.from_portable_output(response="1"))
    client = Mock(return_value=SimpleNamespace(generate_response_with_context=generate))
    cooldown = Mock(return_value=False)
    monkeypatch.setattr(emoji_selection, "match_emoji_candidates", retrieve)
    monkeypatch.setattr(emoji_selection, "LLMServiceClient", client)
    monkeypatch.setattr(emoji_selection, "is_auto_emoji_cooling_down", cooldown)
    return retrieve, generate, client, cooldown


@pytest.mark.asyncio
@pytest.mark.parametrize("target_session, is_notify, expected_target", [
    ("session", False, "Good morning"),
    ("other-session", False, ""),
    ("session", True, ""),
])
async def test_selection_calls_fast_model_once_with_minimal_context(
    selection, target_session, is_notify, expected_target,
):
    retrieve, generate, client, cooldown = selection
    target = SimpleNamespace(
        session_id=target_session, is_notify=is_notify,
        raw_message=MessageSequence([TextComponent("Good morning"), EmojiComponent(binary_hash="private-context")]),
    )

    async def choose(context_factory, options):
        assert request_snapshots_suppressed()
        assert options.max_tokens == 8
        system, user = context_factory(None)
        assert (system.role, user.role) == (RoleType.System, RoleType.User)
        payload = json.loads(get_item_text(user))
        assert payload["reply"] == "Good morning!"
        assert payload["target"] == expected_target
        assert payload["intent"] == {"emotion": "friendly", "content": "waving"}
        assert [candidate["number"] for candidate in payload["candidates"]] == [1, 2, 3, 4, 5]
        assert payload["candidates"][0] == {
            "number": 1, "description": "Cat waves its paw", "content_tags": ["cat", "waving"],
            "emotion_tags": ["friendly"], "image_text": "Hi!",
        }
        assert "private-" not in get_item_text(user)
        return LLMResponseResult.from_portable_output(response=" 5\n")

    generate.side_effect = choose
    assert await emoji_selection.select_emoji_hash(
        "friendly", "session", content="waving", reply_text="Good morning!", target_message=target,
    ) == "private-hash"
    cooldown.assert_called_once_with("session")
    retrieve.assert_awaited_once_with("friendly", "session", content="waving")
    client.assert_called_once_with("fast_model", request_type="maisaka.emoji_selection", session_id="session")
    generate.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["", "6", "01", "-1", "１", "1.", "1\n2", '{"number":1}', "```1```"])
async def test_selection_rejects_malformed_or_out_of_range_answers(selection, answer):
    _, generate, _, _ = selection
    generate.return_value = LLMResponseResult.from_portable_output(response=answer)
    with pytest.raises(ValueError, match="单个编号"):
        await emoji_selection.select_emoji_hash("happy", "session", content="", reply_text="Thanks")
    generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_selection_accepts_zero_without_sending(selection):
    _, generate, _, _ = selection
    generate.return_value = LLMResponseResult.from_portable_output(response="0")
    assert await emoji_selection.select_emoji_hash("happy", "session", content="", reply_text="Thanks") is None
    generate.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("cooling_down", [True, False])
async def test_selection_skips_model_during_cooldown_or_without_candidates(selection, cooling_down):
    retrieve, generate, _, cooldown = selection
    cooldown.return_value = cooling_down
    retrieve.return_value = []
    assert await emoji_selection.select_emoji_hash("happy", "session", content="", reply_text="Thanks") is None
    assert retrieve.await_count == (0 if cooling_down else 1)
    generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_selection_timeout_cancels_request(selection, monkeypatch):
    _, generate, _, _ = selection
    cancelled = asyncio.Event()

    async def hang(**kwargs):
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    generate.side_effect = hang
    monkeypatch.setattr(emoji_selection, "SELECTION_TIMEOUT_SECONDS", 0.1)
    with pytest.raises(TimeoutError):
        await emoji_selection.select_emoji_hash("happy", "session", content="", reply_text="Thanks")
    generate.assert_awaited_once()
    assert cancelled.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [TimeoutError, ConnectionError])
async def test_both_attachment_paths_keep_text_on_selection_failure(selection, failure, monkeypatch):
    _, generate, _, _ = selection
    generate.side_effect = failure
    load = AsyncMock()
    monkeypatch.setattr(BuiltinToolRuntimeContext, "load_emoji_attachment", load)
    runtime = SimpleNamespace(session_id="session")
    context = object.__new__(BuiltinToolRuntimeContext)
    context.runtime = runtime
    direct = await context.post_process_reply_message_items_async(
        "Thanks", {"attach_emoji": "happy"}, skip_post_process=True,
    )
    assert len(direct) == 1
    assert direct[0].sequence.components[0].text == "Thanks"
    assert generate.await_count == 1

    plan = ReplySupplementPlan.model_validate({"parts": [
        {"type": "reply"}, {"type": "emoji", "emotion": "happy"}, {"type": "emoji", "content": "cat"},
    ]})
    resources = SupplementResources({}, {}, False, False, {}, "session")
    supplement = resolve_supplement(plan, resources, {})
    body = [PostProcessedReplyMessage(MessageSequence([TextComponent("Thanks")]))]
    assert await supplement.compose(body) == body
    assert supplement.attachment_failures == ["表情包"]
    assert generate.await_count == 2
    load.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("reference_available", [True, False])
async def test_supplement_explicit_reference_prevents_automatic_selection(selection, reference_available):
    retrieve, generate, _, _ = selection
    plan = ReplySupplementPlan.model_validate({"parts": [
        {"type": "emoji", "content": "cat"}, {"type": "reply"}, {"type": "emoji", "source": "source"},
    ]})
    emoji = EmojiComponent(binary_hash="example", binary_data=b"emoji")
    context_emojis = {"source": [emoji]} if reference_available else {}
    resources = SupplementResources({}, {}, False, False, context_emojis, "session")
    supplement = resolve_supplement(plan, resources, {})
    body = [PostProcessedReplyMessage(MessageSequence([TextComponent("Thanks")]))]

    items = await supplement.compose(body)

    assert items[0] is body[0]
    if reference_available:
        assert len(items) == 2
        selected = items[1].sequence.components[0]
        assert isinstance(selected, EmojiComponent)
        assert selected.binary_data == b"emoji"
        assert supplement.attachment_failures == []
    else:
        assert items == body
        assert supplement.attachment_failures == ["表情包"]
    retrieve.assert_not_awaited()
    generate.assert_not_awaited()
