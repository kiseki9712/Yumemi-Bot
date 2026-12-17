"""Offline integration tests from OneBot ingress through command dispatch and SDK sends."""

from contextlib import nullcontext
from importlib import import_module
from io import BytesIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock, Mock

import base64
import json
import os
import sys

from PIL import Image
from maibot_sdk.context import PluginContext, PluginPaths
import pytest

from src.chat.message_receive import bot as bot_module
from src.chat.message_receive.chat_manager import ChatManager
from src.chat.message_receive.message import SessionMessage
from src.config.official_configs import PluginConfig, PluginUsagePermissionConfig
from src.desktop_pet.service import desktop_pet_service
from src.files import service as file_service
from src.maisaka.chat_loop_service import register_maisaka_hook_specs
from src.plugin_runtime import component_query
from src.plugin_runtime.capabilities import core as core_capabilities
from src.plugin_runtime.capabilities.core import RuntimeCoreCapabilityMixin
from src.plugin_runtime.capabilities.data import RuntimeDataCapabilityMixin
from src.plugin_runtime.hook_payloads import deserialize_session_message
from src.plugin_runtime.host.authorization import AuthorizationManager
from src.plugin_runtime.host.capability_service import CapabilityService
from src.plugin_runtime.host.component_registry import ComponentRegistry
from src.plugin_runtime.host.hook_dispatcher import HookDispatcher
from src.plugin_runtime.host.hook_spec_registry import HookSpecRegistry
from src.plugin_runtime.protocol.codec import MsgPackCodec
from src.plugin_runtime.protocol.envelope import Envelope, MessageType
from src.plugin_runtime.protocol.errors import ErrorCode
from src.services import send_service

from yumemi.plugins.yumemi_star_atlas import plugin as atlas_plugin
from yumemi.plugins.yumemi_star_atlas import render as atlas_render


PLUGIN_DIR = Path(__file__).resolve().parents[1]
BOT_ID = "900000001"
OTHER_ID = "900000002"
USER_ID = "900000003"
GROUP_ID = "900000004"
BOT_CARD = "梦美 星图"
SCOPE = "star-atlas-test"
PLUGIN_ID = "yumemi.star-atlas"


@pytest.fixture
def snowluma(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    adapter_dir = os.environ.get("STAR_ATLAS_SNOWLUMA_DIR")
    if not adapter_dir:
        pytest.skip("设置 STAR_ATLAS_SNOWLUMA_DIR 后运行 SnowLuma 离线集成测试")
    adapter_path = Path(adapter_dir).resolve(strict=True)
    assert (adapter_path / "codecs" / "inbound" / "message_codec.py").is_file()
    package = ModuleType("_star_atlas_test_snowluma")
    package.__path__ = [str(adapter_path)]
    monkeypatch.setitem(sys.modules, package.__name__, package)
    inbound = import_module(f"{package.__name__}.codecs.inbound.message_codec")
    profiles = import_module(f"{package.__name__}.profile")
    settings = import_module(f"{package.__name__}.config")
    queries = SimpleNamespace(
        get_group_info=AsyncMock(return_value={"group_name": "观星群"}),
        get_group_member_info=AsyncMock(return_value={"nickname": "梦美", "card": BOT_CARD}),
        get_stranger_info=AsyncMock(return_value={"nickname": "梦美"}),
    )
    # 让他人和机器人拥有相同的显示名，确保匹配依赖结构化账号。
    profile = profiles.ProfileState(profiles.SNOWLUMA_PROFILE)
    return SimpleNamespace(
        inbound=inbound.QQInboundCodec(Mock(), queries, profile, settings.QQPluginSettings),
        outbound=import_module(f"{package.__name__}.codecs.outbound.message_codec").QQOutboundCodec(profile),
    )


async def qq_message(
    snowluma: SimpleNamespace,
    text: str,
    *,
    mention: Optional[str] = None,
    group: bool = True,
    message_id: int = 1,
) -> SessionMessage:
    segments = [{"type": "text", "data": {"text": text}}]
    if mention is not None:
        segments.insert(0, {"type": "at", "data": {"qq": mention}})
    sender = {"user_id": int(USER_ID), "nickname": "观星者"}
    payload = {
        "post_type": "message",
        "message_type": "group" if group else "private",
        "self_id": int(BOT_ID),
        "user_id": int(USER_ID),
        "message_id": message_id,
        "time": 1760000000,
        "message": segments,
        "sender": sender,
    }
    if group:
        payload["group_id"] = int(GROUP_ID)
    message = await snowluma.inbound.build_message_dict(payload, BOT_ID, USER_ID, sender)
    message["scope"] = SCOPE
    assert message["is_at"] is (mention == BOT_ID)
    assert message["is_mentioned"] is (mention == BOT_ID)
    return deserialize_session_message(message)


@pytest.fixture
def plugin_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    assets = tmp_path / "assets"
    assets.mkdir()
    cards = [
        {"id": "vega-blue", "title": "织女一", "hidden": False, "image": "vega.jpg", "description": "天琴座亮星"},
    ]
    (assets / "catalog.json").write_text(json.dumps(cards, ensure_ascii=False), encoding="utf-8")
    Image.new("RGB", (64, 64), "navy").save(assets / "vega.jpg")
    monkeypatch.setattr(atlas_plugin, "_ASSETS", assets)
    monkeypatch.setattr(atlas_render, "_ASSETS", assets)
    return atlas_plugin


@pytest.mark.asyncio
async def test_snowluma_self_mention_uses_card_name_and_preserves_target(snowluma: SimpleNamespace) -> None:
    message = await qq_message(snowluma, " 抽取", mention=BOT_ID)
    await message.process(enable_heavy_media_analysis=False, enable_voice_transcription=False)
    assert message.processed_plain_text == f"@{BOT_CARD}  抽取"
    assert message.raw_message.components[0].target_user_id == BOT_ID
    assert bot_module.get_command_text(message) == "抽取"


@pytest.fixture
def harness(
    snowluma: SimpleNamespace,
    plugin_package: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> SimpleNamespace:
    manager = ChatManager()
    # 保留真实会话注册和创建逻辑，数据库查询只返回「从未见过这个会话」。
    no_saved_session = Mock()
    no_saved_session.exec.return_value.first.return_value = None
    no_saved_session.exec.return_value.all.return_value = []
    chat_manager_module = import_module("src.chat.message_receive.chat_manager")
    monkeypatch.setattr(chat_manager_module, "get_db_session", lambda: nullcontext(no_saved_session))
    monkeypatch.setattr(manager, "_save_session_snapshots", Mock())
    monkeypatch.setattr(chat_manager_module, "chat_manager", manager)
    monkeypatch.setattr(bot_module, "chat_manager", manager)
    monkeypatch.setattr(desktop_pet_service, "notify_user_message", Mock())
    monkeypatch.setattr(file_service, "get_file_service", lambda: SimpleNamespace(ingest=AsyncMock()))
    monkeypatch.setattr(bot_module, "match_pm_command", AsyncMock(return_value=None))
    monkeypatch.setattr(bot_module, "is_command_disabled", lambda _name: False)
    monkeypatch.setattr(bot_module, "can_use_plugin", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(component_query, "can_use_plugin", lambda *_args, **_kwargs: True)
    policy = PluginConfig(command_require_self_mention=True)
    monkeypatch.setattr(core_capabilities, "global_config", SimpleNamespace(plugin=policy))
    monkeypatch.setattr(bot_module.global_config.plugin, "command_require_self_mention", True)
    monkeypatch.setattr(bot_module.global_announcement_manager, "get_disabled_chat_commands", lambda _id: [])
    monkeypatch.setattr(bot_module.MessageUtils, "check_ban_words", lambda _text: (False, None))
    monkeypatch.setattr(bot_module.MessageUtils, "check_ban_regex", lambda _text: (False, None))

    bot = bot_module.ChatBot()

    monkeypatch.setattr(bot, "_process_adapter_lifecycle_command", AsyncMock(return_value=False))
    monkeypatch.setattr(bot, "_store_intercepted_command_message", AsyncMock())
    ordinary_message = AsyncMock()
    monkeypatch.setattr(bot.heartflow_message_receiver, "process_message", ordinary_message)
    actions: List[Tuple[str, Dict[str, Any]]] = []
    failures: List[Exception] = []

    async def send_segment(stream_id: str, segment: Dict[str, Any]) -> SimpleNamespace:
        try:
            session = manager.get_session_by_session_id(stream_id)
            assert session is not None, "发送时首条消息所属会话必须已经注册"
            assert (session.platform, session.account_id, session.scope) == ("qq", BOT_ID, SCOPE)
            route = {"group_id": session.group_id} if session.group_id else {"user_id": session.user_id}
            actions.extend(snowluma.outbound.build_outbound_actions({"raw_message": [segment]}, route))
        except Exception as exc:
            failures.append(exc)
            raise
        return SimpleNamespace(platform_message_id="123456")

    async def send_image(image_base64: str, stream_id: str, **_kwargs: Any) -> SimpleNamespace:
        return await send_segment(stream_id, {"type": "image", "binary_data_base64": image_base64})

    async def send_text(text: str, stream_id: str, **_kwargs: Any) -> SimpleNamespace:
        return await send_segment(stream_id, {"type": "text", "data": text})

    monkeypatch.setattr(send_service, "image_to_stream_with_message", send_image)
    monkeypatch.setattr(send_service, "text_to_stream_with_message", send_text)
    data_capability = RuntimeDataCapabilityMixin()
    core_capability = RuntimeCoreCapabilityMixin()
    capability_handlers = {
        "chat.open_session": data_capability._cap_chat_open_session,
        "config.get": core_capability._cap_config_get,
        "send.image": core_capability._cap_send_image,
        "send.text": core_capability._cap_send_text,
    }
    manifest = json.loads((PLUGIN_DIR / "_manifest.json").read_text(encoding="utf-8"))
    authorization = AuthorizationManager()
    authorization.register_plugin(manifest["id"], manifest["capabilities"])
    capability_service = CapabilityService(authorization)
    for name, handler in capability_handlers.items():
        capability_service.register_capability(name, handler)
    codec = MsgPackCodec()
    config_responses = []
    receipts = []
    context_appends = []

    async def rpc(method: str, plugin_id: str, payload: Dict[str, Any], **_kwargs: Any) -> Dict[str, Any]:
        try:
            assert (method, plugin_id) == ("cap.call", PLUGIN_ID)
            capability, args = payload["capability"], payload["args"]
            if capability == "maisaka.context.append":
                context_appends.append(args)
                return {"success": True, "stream_id": args["stream_id"]}
            request = Envelope(request_id=1, message_type=MessageType.REQUEST, method=method,
                               plugin_id=plugin_id, payload=payload)
            response = await capability_service.handle_capability_request(request)
            response = codec.decode_envelope(codec.encode_envelope(response))
            if capability == "config.get":
                assert args == {"key": "plugin"}
                config_responses.append(response)
            if response.error:
                raise RuntimeError(response.error["message"])
            result = response.payload["result"]
            if capability.startswith("send."):
                receipts.append(result)
            return result
        except RuntimeError:
            raise
        except Exception as exc:
            failures.append(exc)
            raise

    plugin = plugin_package.create_plugin()
    config = plugin.get_default_config()
    config.setdefault("plugin", {})["enabled"] = True
    plugin.set_plugin_config(config)
    plugin._set_context(PluginContext(PLUGIN_ID, rpc, PluginPaths(tmp_path / "data", tmp_path / "runtime")))

    specs = HookSpecRegistry()
    bot_module.register_chat_hook_specs(specs)
    register_maisaka_hook_specs(specs)
    registry = ComponentRegistry(specs)
    declarations = plugin.get_components()
    registry.register_plugin_components(
        PLUGIN_ID, [{**entry, "component_type": entry["type"]} for entry in declarations]
    )
    handlers = {entry["name"]: entry["metadata"]["handler_name"] for entry in declarations}

    results = []

    async def invoke_plugin(
        method: str, plugin_id: str, component_name: str, args: Dict[str, Any], **_kwargs: Any
    ) -> SimpleNamespace:
        try:
            assert method in {"plugin.invoke_command", "plugin.invoke_hook"}
            assert plugin_id == PLUGIN_ID
            message = args["message"]
            assert isinstance(message, dict)
            assert (message["platform"], message["account_id"], message["scope"]) == ("qq", BOT_ID, SCOPE)
            raw = message["raw_message"]
            assert isinstance(raw, list)
            assert all(isinstance(segment, dict) for segment in raw)
            assert all(
                isinstance(segment["data"]["target_user_id"], str)
                for segment in raw if segment["type"] == "at"
            )
            assert message["is_at"] == any(
                segment["type"] == "at" and segment["data"]["target_user_id"] == message["account_id"]
                for segment in raw
            )
            handler = getattr(plugin, handlers[component_name])
            result = await handler(**args)
            results.append(result)
        except Exception as exc:
            failures.append(exc)
            raise
        payload = {"success": True, **result} if method == "plugin.invoke_hook" else {"success": True, "result": result}
        return SimpleNamespace(error=None, payload=payload)

    supervisor = SimpleNamespace(group_name="third_party", component_registry=registry, invoke_plugin=invoke_plugin)
    dispatcher = HookDispatcher(lambda: [supervisor], specs)
    monkeypatch.setattr(bot, "_get_runtime_manager", lambda: dispatcher)
    query = bot_module.component_query_service
    monkeypatch.setattr(query, "_iter_supervisors", lambda: [supervisor])
    monkeypatch.setattr(query, "get_plugin_config", lambda _name: config)

    async def deliver(message: SessionMessage) -> None:
        await bot._receive_message(message)
        await plugin.on_unload()
        assert not failures, failures

    return SimpleNamespace(
        plugin=plugin, plugin_package=plugin_package, manager=manager, deliver=deliver, actions=actions,
        results=results, receipts=receipts, ordinary_message=ordinary_message,
        policy=policy, authorization=authorization, config_responses=config_responses,
        context_appends=context_appends,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "mention", "group"),
    [
        ("抽取星图", None, True),
        ("我的星图", None, True),
        (" 抽取星图", OTHER_ID, True),
        (" 我的星图", OTHER_ID, True),
        (f"@{BOT_CARD} 抽取星图", None, True),
        ("抽取星图", None, False),
        ("我的星图", None, False),
        (" 抽取星图", BOT_ID, False),
        (" /抽取星图后聊聊天吧", BOT_ID, True),
        (" /我的星图是个什么功能", BOT_ID, True),
        ("开阳星是哪一颗？", BOT_ID, True),
    ],
)
async def test_non_command_messages_do_not_send(
    harness: SimpleNamespace, snowluma: SimpleNamespace, text: str, mention: Optional[str], group: bool
) -> None:
    await harness.plugin.on_load()
    await harness.deliver(await qq_message(snowluma, text, mention=mention, group=group))
    assert harness.actions == []
    harness.ordinary_message.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command",
    ["抽取星图", "我的星图", "/请抽取一张星图吧！", "／请查看一下我的星图呀。"],
)
async def test_group_mention_commands_send_to_new_session(
    harness: SimpleNamespace, snowluma: SimpleNamespace, command: str
) -> None:
    await harness.plugin.on_load()
    assert harness.manager.sessions == {}
    first = await qq_message(snowluma, f" {command}", mention=BOT_ID)
    assert not first.session_id
    await harness.deliver(first)
    assert first.session_id
    assert set(harness.manager.sessions) == {first.session_id}
    (result,) = harness.results
    if isinstance(result, dict):
        assert result["action"] == "abort"
    else:
        assert result == (True, None, 1)
    assert harness.receipts == [{"success": True, "sent": True, "message_id": "123456"}]
    harness.ordinary_message.assert_not_awaited()
    assert len(harness.actions) == 1
    action, params = harness.actions[0]
    assert action == "send_msg"
    assert params["group_id"] == GROUP_ID
    assert not params.get("user_id")
    (segment,) = params["message"]
    assert segment["type"] == "image"
    prefix, image_data = segment["data"]["file"].split("://", 1)
    assert prefix == "base64"
    jpeg = base64.b64decode(image_data, validate=True)
    assert jpeg.startswith(b"\xff\xd8\xff")
    assert jpeg.endswith(b"\xff\xd9")
    assert 1_000 <= len(jpeg) <= 2_000_000
    with Image.open(BytesIO(jpeg)) as image:
        assert image.format == "JPEG"
        image.load()
        if "我的星图" in command:
            assert 1600 <= image.width <= 1900
            assert 0.15 <= image.height / image.width <= 2.0
    assert len(harness.context_appends) == 1
    assert harness.context_appends[0]["source_kind"] == f"plugin:{PLUGIN_ID}"
    if "我的星图" in command:
        assert "个人星图图鉴图片已发送" in harness.context_appends[0]["visible_text"]
    else:
        assert "今日星图图片已发送" in harness.context_appends[0]["visible_text"]

@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("policy_case", "allowed"),
    [("allowed-user", True), ("wrong-platform", False), ("disabled-command", False), ("capability-denied", False)],
)
async def test_config_get_enforces_host_policy(
    harness: SimpleNamespace, snowluma: SimpleNamespace, policy_case: str, allowed: bool
) -> None:
    identity_platform = "matrix" if policy_case == "wrong-platform" else "qq"
    harness.policy.usage_permissions[PLUGIN_ID] = PluginUsagePermissionConfig(
        enabled=True, allow_users=[f"{identity_platform}:{USER_ID}"]
    )
    if policy_case == "disabled-command":
        harness.policy.disabled_commands = [f"{PLUGIN_ID}.draw"]
    if policy_case == "capability-denied":
        harness.authorization.register_plugin(PLUGIN_ID, ["chat.open_session", "send.image", "send.text"])

    await harness.plugin.on_load()
    await harness.deliver(await qq_message(snowluma, " 抽取星图", mention=BOT_ID))
    (response,) = harness.config_responses
    if policy_case == "capability-denied":
        assert response.error["code"] == ErrorCode.E_CAPABILITY_DENIED.value
    else:
        assert response.error is None
        result = response.payload["result"]
        assert result["success"] is True
        assert result["value"]["disabled_commands"] == harness.policy.disabled_commands
        rule = result["value"]["usage_permissions"][PLUGIN_ID]
        assert rule["enabled"] is True
        assert rule["allow_users"] == [f"{identity_platform}:{USER_ID}"]
        assert rule["allow_chats"] == []

    if allowed:
        harness.ordinary_message.assert_not_awaited()
        assert harness.receipts == [{"success": True, "sent": True, "message_id": "123456"}]
        assert len(harness.actions) == 1
    else:
        harness.ordinary_message.assert_awaited_once()
        assert harness.actions == harness.receipts == []


def _prompt_item(item_type: str, text: str, item_id: str) -> Dict[str, Any]:
    return {
        "item_type": item_type,
        "meta": {
            "item_id": item_id,
            "logical_turn_id": None,
            "timestamp": "2026-12-14T00:00:00",
        },
        "parts": [{"type": "text", "text": text}],
    }


@pytest.mark.asyncio
async def test_plain_text_mention_gets_guidance_without_drawing(
    harness: SimpleNamespace, snowluma: SimpleNamespace
) -> None:
    await harness.plugin.on_load()
    message = await qq_message(snowluma, "@星野梦美 抽取今日星图")
    await harness.deliver(message)

    assert harness.actions == harness.receipts == []
    harness.ordinary_message.assert_awaited_once()
    result = await harness.plugin.add_planner_context(
        items=[
            _prompt_item("SystemMessageItem", "现有系统提示", "system"),
            _prompt_item("UserMessageItem", "@星野梦美 抽取今日星图", "user"),
        ],
        item_schema_version=1,
        session_id="star-atlas-test-session",
    )

    prompt = result["modified_kwargs"]["items"][0]["parts"][-1]["text"]
    assert "真实结构化 @" in prompt
    assert "不要声称没有星图工具" in prompt
    assert "我的星图" in prompt


@pytest.mark.asyncio
async def test_non_atlas_followup_receives_recent_result_in_both_prompt_stages(
    harness: SimpleNamespace, snowluma: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    guide = tmp_path / "guide.json"
    guide.write_text(json.dumps({"vega-blue": {
        "story": "织女星位于天琴座。", "observe": "先找夏季大三角。",
        "sources": ["https://example.org/reference"],
    }}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(atlas_plugin, "_GUIDE", guide)
    await harness.plugin.on_load()
    message = await qq_message(snowluma, "抽取今日星图", mention=BOT_ID)
    await harness.deliver(message)
    (action, params), = harness.actions
    assert action == "send_msg"
    (segment,) = params["message"]
    assert segment["type"] == "image"
    (appended,) = harness.context_appends
    assert appended["segments"] == [{"type": "text", "data": appended["visible_text"]}]

    planner = await harness.plugin.add_planner_context(
        items=[
            _prompt_item("SystemMessageItem", "现有系统提示", "system"),
            _prompt_item("UserMessageItem", "图里说该怎么看？", "user"),
        ],
        item_schema_version=1,
        session_id=message.session_id,
    )
    planner_prompt = planner["modified_kwargs"]["items"][0]["parts"][-1]["text"]
    assert "今日星图图片已发送" in planner_prompt

    replyer = await harness.plugin.add_replyer_context(
        session_id=message.session_id,
        match_text="图里说该怎么看？",
        extra_prompt="原有要求",
    )
    assert replyer["action"] == "continue"
    replyer_prompt = replyer["modified_kwargs"]["extra_prompt"]
    assert "原有要求" in replyer_prompt
    assert "今日星图图片已发送" in replyer_prompt
    assert "不要声称没有星图工具" in replyer_prompt

    for context in (appended["visible_text"], planner_prompt, replyer_prompt):
        assert "织女星位于天琴座。" in context
        assert "先找夏季大三角。" in context
        assert "https://" not in context
    assert "不要为同一请求再次回复或发送" in planner_prompt
    assert "不要再次发送或重复告知" in replyer_prompt
    other_group = await harness.plugin.add_replyer_context(
        session_id="other-group", match_text="图里说该怎么看？", extra_prompt="",
    )
    assert other_group == {"action": "continue"}

    exact_text = await harness.plugin.add_replyer_context(
        session_id=message.session_id,
        match_text="@星野梦美 抽取今日星图",
        extra_prompt="",
    )
    assert exact_text["action"] == "continue"
    assert "今日星图图片已发送" in exact_text["modified_kwargs"]["extra_prompt"]


@pytest.mark.asyncio
async def test_recent_result_cache_is_bounded(
    harness: SimpleNamespace,
) -> None:
    maximum = harness.plugin_package._MAX_RECENT_RESULTS
    for index in range(maximum + 1):
        harness.plugin._remember_result(str(index), "最近操作已完成。")

    assert len(harness.plugin._recent_results) == maximum
    assert harness.plugin._recent_result("0") is None
