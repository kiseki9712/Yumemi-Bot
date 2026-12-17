"""梦美星图的 QQ 群命令和天体查证入口。"""

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Any, Dict, List, Literal, Optional, Set, Tuple
from uuid import uuid4

import asyncio
import base64
import json
import re
import unicodedata

from maibot_sdk import HookHandler, HookResult, MaiBotPlugin, Tool
from maibot_sdk.types import ToolParameterInfo, ToolParamType
from PIL import Image

from .guide import CardGuide, guide_text, load_guides
from .lookup import MAX_OBJECT_LENGTH, StarNameIndex, load_star_names, lookup_result, prepare_lookup, search_evidence


_ASSETS = Path(__file__).parent / "assets"
_GUIDE = Path(__file__).with_name("guide.json")
_DB_FILENAME = "star_atlas.sqlite3"
_PLUGIN_ID = "yumemi.star-atlas"
_RESULT_CONTEXT_TTL_SECONDS = 180
_MAX_RECENT_RESULTS = 128
_STAR_ATLAS_GUIDANCE = (
    "梦美星图插件已启用，支持在 QQ 群中发送今日抽取图和个人图鉴。"
    "只有消息通过 QQ 的真实结构化 @ 指向当前机器人时，插件才会自动抽取或展示图鉴。"
    "纯文本 @、引用命令和普通天文讨论不会触发抽卡。"
    "用户询问星图功能时，说明需要用 QQ 的真实 @ 选择机器人，再发送“抽取今日星图”或“我的星图”。"
    "不要声称没有星图工具，也不要把未执行的抽取说成已完成。"
    "确有天体名称、编号或别名需要查证时，使用 yumemi_lookup_celestial_object；可先通过 tool_search 发现。"
    "每次仅传一个公开天体名称或编号。依据来源核对，无法确认时请用户补充编号或星座。"
)
_COMMAND = re.compile(
    r"/?(?:请|麻烦)?(?:"
    r"(?P<draw>(?:帮我|给我)?(?:抽取|抽)(?:一张)?(?:今日|今天的?)?星图|今日星图)"
    r"|(?P<album>(?:(?:查看|看看|查|看)(?:一下)?)?我的星图(?:图鉴)?|(?:查看|看看)星图图鉴)"
    r")(?:一下|吧|呀|啊|嘛|啦|呢|哦|呗|哈|好吗|可以吗)*[!?.。~…]*"
)


@dataclass(frozen=True)
class StarAtlasCommand:
    kind: Literal["draw", "album"]
    user_id: str
    nickname: str
    group_id: str
    account_id: str
    scope: str


@dataclass(frozen=True)
class RecentAtlasResult:
    created_at: float
    context: str


def parse_command(message: Dict[str, Any]) -> Optional[StarAtlasCommand]:
    """只用当前 QQ 群消息的原始结构化消息段识别命令。"""
    if message.get("platform") != "qq" or message.get("is_notify"):
        return None

    account_id = message.get("account_id")
    if not isinstance(account_id, str) or not re.fullmatch(r"[1-9][0-9]*", account_id):
        return None
    info = message["message_info"]
    group = info.get("group_info")
    if group is None or not group.get("group_id"):
        return None

    text_parts: List[str] = []
    mentioned = False
    for segment in message["raw_message"]:
        kind = segment["type"]
        if kind == "at" and segment["data"].get("target_user_id") == account_id:
            mentioned = True
        elif kind == "text":
            text_parts.append(segment["data"])
        elif kind != "reply":
            return None

    if not mentioned:
        return None
    text = unicodedata.normalize("NFKC", "".join(text_parts))
    match = _COMMAND.fullmatch("".join(text.split()))
    if match is None:
        return None

    sender = info["user_info"]
    user_id = sender["user_id"]
    if not re.fullmatch(r"[1-9][0-9]*", user_id) or user_id == account_id:
        return None
    nickname = (sender.get("user_cardname") or "").strip() or sender["user_nickname"].strip() or user_id
    return StarAtlasCommand(
        kind="draw" if match["draw"] else "album",
        user_id=user_id,
        nickname=nickname,
        group_id=group["group_id"],
        account_id=account_id,
        scope=message.get("scope") or "",
    )


def load_catalog(assets_dir: Path) -> List[Dict[str, Any]]:
    """在插件进入消息处理前验证卡片目录及卡图。"""
    root = assets_dir.resolve()
    with (root / "catalog.json").open(encoding="utf-8") as catalog:
        cards = json.load(catalog)
    if not isinstance(cards, list) or not cards:
        raise ValueError("星图 catalog.json 必须是非空卡片数组")

    seen_ids: Set[str] = set()
    for index, card in enumerate(cards, start=1):
        if not isinstance(card, dict):
            raise ValueError(f"catalog.json 第 {index} 项必须是对象")
        for field in ("id", "title", "image", "description"):
            if not isinstance(card.get(field), str) or not card[field].strip():
                raise ValueError(f"catalog.json 第 {index} 项的 {field} 必须是非空字符串")
        card_id = card["id"]
        if card_id != card_id.strip() or card_id in seen_ids:
            raise ValueError(f"catalog.json 第 {index} 项的 id 重复或含首尾空白：{card_id!r}")
        seen_ids.add(card_id)
        if not isinstance(card.get("hidden"), bool):
            raise ValueError(f"星图 {card_id!r} 的 hidden 必须是布尔值")

        filename = Path(card["image"])
        path = (root / filename).resolve()
        if filename.drive or filename.name != card["image"] or path.parent != root:
            raise ValueError(f"星图 {card_id!r} 的 image 必须是 assets/ 中的文件名")
        try:
            with Image.open(path) as image:
                image.load()
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError(f"星图 {card_id!r} 的图片 {filename} 无法读取：{exc}") from exc
    return cards


def _is_allowed(command: StarAtlasCommand, session_id: str, policy: Dict[str, Any]) -> bool:
    if f"{_PLUGIN_ID}.{command.kind}" in policy["disabled_commands"]:
        return False
    rule = policy["usage_permissions"].get(_PLUGIN_ID)
    if rule is None or not rule["enabled"]:
        return True
    if session_id and session_id in rule["allow_chats"]:
        return True
    for identity in rule["allow_users"]:
        platform, separator, user_id = identity.strip().partition(":")
        if separator and platform.strip().lower() == "qq" and user_id.strip() == command.user_id:
            return True
    return False


def _latest_user_text(items: List[Dict[str, Any]]) -> str:
    for item in reversed(items):
        if item.get("item_type") != "UserMessageItem":
            continue
        return "".join(
            part["text"]
            for part in item["parts"]
            if part.get("type") == "text"
        )
    return ""


def _is_star_atlas_topic(text: str) -> bool:
    return "星图" in unicodedata.normalize("NFKC", text)


def _sent_guide_excerpt(guide: CardGuide) -> str:
    excerpts = []
    for part, label, limit in ((guide["story"], "讲解", 160), (guide["observe"], "观测建议", 120)):
        text = " ".join(guide_text(part).split())
        if text:
            excerpt = text if len(text) <= limit else text[:limit - 1].rstrip() + "…"
            excerpts.append(f"{label}「{excerpt}」")
    return f" 已发送卡面摘录：{'；'.join(excerpts)}。" if excerpts else ""


class StarAtlasPlugin(MaiBotPlugin):
    def __init__(self) -> None:
        super().__init__()
        self._work_lock = asyncio.Lock()
        self._pending: Set[asyncio.Task[None]] = set()
        self._recent_results: OrderedDict[str, RecentAtlasResult] = OrderedDict()
        self._accepting = False
        self._cards: List[Dict[str, Any]]
        self._star_names: StarNameIndex
        self._db_path: Path

    async def on_load(self) -> None:
        self._cards = await asyncio.to_thread(load_catalog, _ASSETS)
        self._star_names = await asyncio.to_thread(load_star_names)
        self._db_path = self.ctx.paths.data_dir / _DB_FILENAME
        self._accepting = True
        self.ctx.logger.info("星图目录已验证，共 %d 张卡；存档位于 %s", len(self._cards), self._db_path)

    async def on_unload(self) -> None:
        self._accepting = False
        await asyncio.gather(*self._pending)

    async def on_config_update(self, scope: str, config_data: Dict[str, Any], version: str) -> None:
        """实现 SDK 生命周期接口，星图的运行参数由素材目录和 SDK 路径提供。"""

    @Tool(
        "yumemi_lookup_celestial_object",
        description=(
            "查证星名、天体别名、编号和星图对象。名称拿不准或有歧义时可主动调用。"
            "先核对本地星图；星图之外的公开中英文星名和星表编号也可联网查证。"
            "结果附候选来源，资料不足时请用户补充编号或星座。"
        ),
        parameters=[ToolParameterInfo(
            name="object_name", param_type=ToolParamType.STRING, required=True,
            description=f"单个公开天体名称、别名或星表编号，最多 {MAX_OBJECT_LENGTH} 字符，请剔除聊天原文和成员信息。",
        )],
        timeout_ms=35000,
    )
    async def lookup_celestial_object(self, object_name: str, **kwargs: Any) -> Dict[str, Any]:
        if not self._accepting:
            return lookup_result("unavailable", "梦美星图当前未加载。")
        prepared = prepare_lookup(self._cards, self._star_names, object_name)
        if isinstance(prepared, dict):
            return prepared

        try:
            async with asyncio.timeout(30):
                query = f"{prepared.designation} astronomy SIMBAD IAU NASA ESA"
                response = await self.ctx.web.search(query, max_results=8)
        except Exception as exc:
            # 能力异常可能含上游地址或响应，记录类型供诊断即可。
            self.ctx.logger.warning("天体资料联网查询失败（%s）", type(exc).__name__)
            return lookup_result("unavailable", "宿主联网搜索暂不可用，当前无法核实。")

        try:
            return search_evidence(response["results"], prepared)
        except (AttributeError, KeyError, TypeError, ValueError):
            self.ctx.logger.warning("天体资料联网查询返回了无效的结果格式")
            return lookup_result("unavailable", "联网服务返回格式异常，当前无法核实。")

    @HookHandler("chat.receive.after_process", description="消费真实 @ 当前 QQ 机器人的星图命令", timeout_ms=3000)
    async def handle_message(self, message: Dict[str, Any], **kwargs: Any) -> HookResult:
        if not self._accepting or (command := parse_command(message)) is None:
            return {"action": "continue"}

        try:
            policy = await self.ctx.call_capability("config.get", key="plugin", timeout_ms=2000)
            if not _is_allowed(command, message["session_id"], policy):
                return {"action": "continue"}
        except (KeyError, TypeError, RuntimeError, TimeoutError):
            self.ctx.logger.exception("无法检查星图命令的宿主权限")
            return {"action": "continue"}

        if not self._accepting:
            return {"action": "continue"}
        # 先消费入站消息，SDK 回执、SQLite 和渲染在 Runner 的独立任务中完成。
        task = asyncio.create_task(self._reply(command))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)
        return {"action": "abort", "custom_result": {"reason": "星图插件已接收命令"}}

    @HookHandler("maisaka.planner.before_request", description="为星图相关规划补充插件事实", timeout_ms=3000)
    async def add_planner_context(
        self,
        items: List[Dict[str, Any]],
        item_schema_version: int,
        session_id: str,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        current_text = _latest_user_text(items)
        recent = self._recent_result(session_id)
        if not _is_star_atlas_topic(current_text) and recent is None:
            return {"action": "continue"}

        prompt = _STAR_ATLAS_GUIDANCE
        if recent is not None:
            prompt += (
                f"\n本会话最近的插件处理结果：{recent.context} "
                "只在当前用户消息与该结果有关时提及。该图片已经发送，不要为同一请求再次回复或发送。"
            )

        updated_items = [dict(item) for item in items]
        system_item = next((item for item in updated_items if item.get("item_type") == "SystemMessageItem"), None)
        if system_item is None:
            updated_items.insert(0, {
                "item_type": "SystemMessageItem",
                "meta": {
                    "item_id": uuid4().hex,
                    "logical_turn_id": None,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
                "parts": [{"type": "text", "text": prompt}],
            })
        else:
            system_item["parts"] = [*system_item["parts"], {"type": "text", "text": prompt}]

        return {
            "action": "continue",
            "modified_kwargs": {
                **kwargs,
                "items": updated_items,
                "item_schema_version": item_schema_version,
            },
        }

    @HookHandler("maisaka.replyer.before_request", description="为星图相关回复补充插件事实", timeout_ms=3000)
    async def add_replyer_context(
        self,
        session_id: str,
        match_text: str,
        extra_prompt: str,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        recent = self._recent_result(session_id)
        if not _is_star_atlas_topic(match_text) and recent is None:
            return {"action": "continue"}

        prompt = _STAR_ATLAS_GUIDANCE
        if recent is not None:
            prompt += (
                f"\n本会话最近的插件处理结果：{recent.context} "
                "只在当前用户消息与该结果有关时提及。该图片已经发送，不要再次发送或重复告知用户。"
            )
        merged_prompt = f"{extra_prompt}\n{prompt}" if extra_prompt.strip() else prompt
        return {
            "action": "continue",
            "modified_kwargs": {**kwargs, "extra_prompt": merged_prompt},
        }

    def _recent_result(self, session_id: str) -> Optional[RecentAtlasResult]:
        result = self._recent_results.get(session_id)
        if result is None:
            return None
        if monotonic() - result.created_at > _RESULT_CONTEXT_TTL_SECONDS:
            self._recent_results.pop(session_id)
            return None
        self._recent_results.move_to_end(session_id)
        return result

    def _remember_result(self, session_id: str, context: str) -> None:
        now = monotonic()
        for cached_session_id, result in tuple(self._recent_results.items()):
            if now - result.created_at > _RESULT_CONTEXT_TTL_SECONDS:
                self._recent_results.pop(cached_session_id)
        self._recent_results.pop(session_id, None)
        self._recent_results[session_id] = RecentAtlasResult(now, context)
        while len(self._recent_results) > _MAX_RECENT_RESULTS:
            self._recent_results.popitem(last=False)

    def _render_reply(self, command: StarAtlasCommand) -> Tuple[str, str]:
        from . import render, storage

        if command.kind == "draw":
            guides = load_guides(_GUIDE)
            state = storage.draw(self._db_path, command.user_id, self._cards)
            card = state["card"]
            guide = guides.get(card["id"])
            image = render.render_draw(self._cards, state, command.nickname, guide)
            result_context = f"今日星图图片已发送，编号为 {card['id']}，名称为《{card['title']}》。"
            if state["replay"]:
                result_context += "这是今日已抽结果的重看。"
            if guide is not None and any(
                current["id"] == card["id"] and current["image"] == card["image"] for current in self._cards
            ):
                result_context += _sent_guide_excerpt(guide)
        else:
            state = storage.progress(self._db_path, command.user_id)
            image = render.render_album(self._cards, state, command.nickname)
            result_context = "个人星图图鉴图片已发送。"

        if not (
            (image.startswith(b"\xff\xd8\xff") and image.endswith(b"\xff\xd9"))
            or (image.startswith(b"\x89PNG\r\n\x1a\n") and image.endswith(b"IEND\xae\x42\x60\x82"))
        ):
            raise ValueError("星图渲染未生成完整的图片")
        return base64.b64encode(image).decode("ascii"), result_context

    async def _append_result_context(self, stream_id: str, result_context: str) -> None:
        appended = await self.ctx.call_capability(
            "maisaka.context.append",
            stream_id=stream_id,
            segments=[{"type": "text", "data": result_context}],
            visible_text=result_context,
            source_kind=f"plugin:{_PLUGIN_ID}",
        )
        if not appended or not appended.get("success"):
            self.ctx.logger.error("星图图片已发送，但处理结果未能加入 Maisaka 上下文：%s", appended)

    async def _reply(self, command: StarAtlasCommand) -> None:
        logger = self.ctx.logger
        try:
            # 入站 Hook 早于宿主注册会话，需让 SDK 确认或创建发送目标。
            opened = await self.ctx.chat.open_session(
                platform="qq",
                chat_type="group",
                group_id=command.group_id,
                account_id=command.account_id,
                scope=command.scope,
                rpc_timeout_ms=5000,
            )
            if not opened or not opened.get("success") or not (stream_id := opened.get("stream_id")):
                logger.error("星图无法打开 QQ 群会话 %s：%s", command.group_id, opened)
                return
            if (
                opened["platform"] != "qq"
                or opened["group_id"] != command.group_id
                or opened["account_id"] != command.account_id
                or (opened["scope"] or "") != command.scope
            ):
                logger.error("星图收到不匹配的 QQ 群会话 %s，取消发送", stream_id)
                return

            try:
                async with self._work_lock:
                    image, result_context = await asyncio.to_thread(self._render_reply, command)
            except Exception:
                logger.exception("星图 %s 处理失败", command.kind)
                error_reply = await self.ctx.send.text(
                    "星图暂时无法生成，请稍后再试。",
                    stream_id,
                    storage_message=False,
                    return_details=True,
                    rpc_timeout_ms=12000,
                )
                if not error_reply or not error_reply.get("sent"):
                    logger.error("星图错误提示未确认送达：%s", error_reply)
                return

            sent = await self.ctx.send.image(image, stream_id, return_details=True, rpc_timeout_ms=12000)
            if not sent or not sent.get("sent"):
                logger.error("星图图片未确认送达：%s", sent)
                return

            self._remember_result(stream_id, result_context)
            try:
                await self._append_result_context(stream_id, result_context)
            except Exception:
                logger.exception("星图图片已发送，但记录 Maisaka 上下文失败")
        except Exception:
            logger.exception("星图 %s 会话或发送调用失败", command.kind)


def create_plugin() -> StarAtlasPlugin:
    """创建 MaiBot Runner 使用的插件实例。"""
    return StarAtlasPlugin()
