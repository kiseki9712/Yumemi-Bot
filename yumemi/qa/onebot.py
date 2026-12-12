from hmac import compare_digest
from tempfile import TemporaryDirectory
from time import monotonic, time
from types import SimpleNamespace

import asyncio
import hashlib
import importlib
import json
import logging
import random
import sys

from aiohttp import WSMsgType, web

BOT = 99010001
GROUP = 99020001
USERS = {1: 99030001, 2: 99030002, 3: GROUP}
TOKEN = "yumemi-qa-synthetic-onebot-v11"


def action_text(message):
    if isinstance(message, str):
        return message.strip()
    if not isinstance(message, list):
        return ""
    return "".join(
        str(seg["data"].get("text", ""))
        for seg in message if seg.get("type") == "text" and isinstance(seg.get("data"), dict)
    ).strip()


def target_of(case):
    return GROUP if case["target"] == "group" else USERS[case.get("user", 1)]


class Peer:
    def __init__(self, journal, port, image):
        self.journal = journal
        self.port = port
        self.image = image
        self.ws = None
        self.ready = asyncio.Event()
        self.generation = 0
        self.actions = asyncio.Queue()
        self.serial = random.SystemRandom().randrange(10000000, 90000000)
        app = web.Application()
        app.router.add_get("/", self.endpoint)
        app.router.add_get("/red.png", self.red)
        self.runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)

    async def __aenter__(self):
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", self.port)
        try:
            await site.start()
        except OSError:
            await self.runner.cleanup()
            raise
        self.port = site.server.sockets[0].getsockname()[1]
        self.journal.emit("peer_listening", port=self.port, synthetic_ids={"bot": BOT, "group": GROUP, "users": USERS})
        print(f"OneBot 本机假对端 ws://127.0.0.1:{self.port}", flush=True)
        return self

    async def __aexit__(self, *_exc):
        if self.ws is not None:
            await self.ws.close()
        await self.runner.cleanup()

    async def red(self, _request):
        return web.Response(body=self.image, content_type="image/png")

    async def endpoint(self, request):
        auth = request.headers.get("Authorization", "")
        token = request.query.get("access_token", "")
        if not (compare_digest(auth, "Bearer " + TOKEN) or compare_digest(token, TOKEN)):
            raise web.HTTPUnauthorized()
        if self.ws is not None:
            raise web.HTTPConflict()
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.ws = ws
        self.generation += 1
        self.journal.emit("onebot_connected", generation=self.generation)
        try:
            async for frame in ws:
                if frame.type != WSMsgType.TEXT:
                    continue
                payload = frame.json()
                action = payload.get("action")
                params = payload.get("params") or {}
                data = self.query_data(action, params)
                supported = data is not None
                sends = isinstance(action, str) and action.startswith("send_")
                sent = monotonic()
                result = {"status": "ok" if supported else "failed", "retcode": 0 if supported else 10002,
                          "data": data, "echo": payload.get("echo")}
                await ws.send_json(result)
                self.journal.emit("onebot_action", action=action, retcode=result["retcode"],
                                  **({"params": params, "receipt": data} if sends else {}))
                if sends:
                    self.actions.put_nowait((sent, action, params, result["retcode"], data))
                if action == "get_login_info" and supported:
                    self.ready.set()
        finally:
            self.ws = None
            self.ready.clear()
            self.journal.emit("onebot_disconnected", generation=self.generation)
        return ws

    def query_data(self, action, params):
        if action == "get_version_info":
            return {"app_name": "Yumemi QA", "app_version": "1", "protocol_version": "v11"}
        if action == "get_login_info":
            return {"user_id": BOT, "nickname": "星野梦美"}
        if action == "get_status":
            return {"online": True, "good": True}
        if action == "get_group_list":
            return [{"group_id": GROUP, "group_name": "小满"}]
        if action == "get_friend_list":
            return [{"user_id": value, "nickname": "小满"} for value in USERS.values()]
        if action == "get_group_info" and params.get("group_id") == GROUP:
            return {"group_id": GROUP, "group_name": "小满"}
        if action in {"get_stranger_info", "get_group_member_info"}:
            uid = params.get("user_id")
            if uid == BOT or uid in USERS.values():
                return {"user_id": uid, "group_id": GROUP, "nickname": "小满", "card": "小满", "role": "member"}
        if action == "get_group_member_list" and params.get("group_id") == GROUP:
            return [{"user_id": value, "group_id": GROUP, "nickname": "小满"} for value in USERS.values()]
        if action in {"send_msg", "send_group_msg", "send_private_msg"}:
            kind = params.get("message_type") if action == "send_msg" else ("group" if action == "send_group_msg" else "private")
            valid = kind == "group" and params.get("group_id") == GROUP
            valid |= kind == "private" and params.get("user_id") in USERS.values()
            if valid and params.get("message"):
                self.serial += 1
                return {"message_id": self.serial}
        return None

    async def send(self, case):
        ws = self.ws
        if ws is None or ws.closed or not self.ready.is_set():
            raise ConnectionError("OneBot 尚未完成握手")
        uid = USERS[case.get("user", 1)]
        self.serial += 1
        inbound_id = self.serial
        segments = [{"type": "text", "data": {"text": case["text"]}}]
        if case.get("at") or case.get("at_other"):
            segments.insert(0, {"type": "at", "data": {"qq": str(BOT if case.get("at") else USERS[2])}})
        if case.get("media") in {"red", "broken"}:
            name = "red.png" if case["media"] == "red" else "missing.png"
            segments.append({"type": "image", "data": {"file": name, "url": f"http://127.0.0.1:{self.port}/{name}"}})
        if case.get("media") == "face":
            segments.append({"type": "face", "data": {"id": "66"}})
        target = case["target"]
        payload = {"time": int(time()), "self_id": BOT, "post_type": "message", "message_type": target,
                   "sub_type": "normal" if target == "group" else "friend", "message_id": inbound_id,
                   "user_id": uid, "message": segments, "raw_message": case["text"], "font": 0,
                   "sender": {"user_id": uid, "nickname": "小满", "card": "小满", "role": "member"}}
        if target == "group":
            payload["group_id"] = GROUP
        started = monotonic()
        await ws.send_json(payload)
        return str(inbound_id), payload, started, self.generation

    async def disrupt(self, timeout):
        ws = self.ws
        if ws is None:
            raise ConnectionError("无法注入断线，未建立 WebSocket")
        self.ready.clear()
        started = monotonic()
        generation = self.generation
        self.journal.emit("fault_injected", fault="onebot_ws_close", generation=generation)
        await ws.close(code=1012, message=b"QA replay disconnect")
        await asyncio.wait_for(self.ready.wait(), timeout)
        if self.generation <= generation:
            raise RuntimeError("重连复用了旧连接")
        elapsed = round((monotonic() - started) * 1000, 3)
        self.journal.emit("reconnected", generation=self.generation, elapsed_ms=elapsed)
        return elapsed

    async def take(self, window):
        limit = monotonic() + window
        seen = []
        while monotonic() < limit:
            try:
                seen.append(await asyncio.wait_for(self.actions.get(), limit - monotonic()))
            except TimeoutError:
                break
        return seen


def judge(case, received, pending, started, inbound_id, stable):
    kind = case["target"]
    target = target_of(case)
    replies = []
    correlation = True
    for ts, action, params, retcode, _receipt in received:
        declared = action == f"send_{kind}_msg" or (action == "send_msg" and params.get("message_type") == kind)
        segments = params.get("message")
        for seg in segments if isinstance(segments, list) else []:
            if seg.get("type") == "reply" and str(seg.get("data", {}).get("id")) != inbound_id:
                correlation = False
        text = action_text(segments)
        if ts >= started and retcode == 0 and declared and params.get(f"{'group' if kind == 'group' else 'user'}_id") == target and text:
            replies.append((ts, text))
    observed = "\n".join(line for _, line in replies)
    reply_seen = bool(replies)
    clean = stable and not pending
    silence_seen = clean and not received
    checks = {
        "reply_seen": reply_seen, "silence_seen": silence_seen, "phase_clean": clean,
        "correlation": correlation,
        "timeout": case["expect"] == "reply" and not received,
        "content": (not case.get("contains") or any(word in observed for word in case["contains"]))
                    and all(word not in observed for word in case.get("forbid", [])),
        "route": len(replies) == len(received),
    }
    passed = clean and correlation and checks["content"] and (
        silence_seen if case["expect"] == "silence" else len(replies) == len(received) == 1
    )
    latency = round((replies[0][0] - started) * 1000, 3) if replies else None
    return ("pass" if passed else "fail"), checks, latency, observed


class AdapterFixture:
    """Run the pinned upstream transport, codecs and router with a fixed gateway."""
    def __init__(self, path, peer):
        self.path = path.resolve()
        self.peer = peer
        self.ready = asyncio.Event()
        self.errors = []

    async def __aenter__(self):
        raw = (self.path / "_manifest.json").read_bytes()
        manifest = json.loads(raw)
        if (manifest["id"], manifest["version"]) != ("maibot-team.snowluma-adapter", "1.3.3"):
            raise ValueError("固定响应模式要求上游适配器 v1.3.3")
        sys.path.insert(0, str(self.path.parent))
        pkg = self.path.name
        modules = {name: importlib.import_module(f"{pkg}.{name}") for name in (
            "config", "profile", "runtime.builder", "runtime.router", "services.ban_state_store",
        )}
        logger = logging.getLogger("qa-adapter")
        settings = modules["config"].QQPluginSettings.model_validate({
            "plugin": {"enabled": True}, "client": {
                "server": "127.0.0.1", "port": self.peer.port, "token": TOKEN,
                "client_type": "onebot_v11", "reconnect_delay_sec": 0.5,
            },
        })
        gateway = SimpleNamespace(update_state=self.update, route_message=self.route)
        name = "snowluma_gateway"
        router = modules["runtime.router"].QQEventRouter(gateway, logger, name, lambda: settings)
        self.bundle = modules["runtime.builder"].QQRuntimeBuilder(gateway, logger, name).build(
            on_connection_opened=router.bootstrap_adapter_runtime_state, on_connection_closed=router.handle_transport_disconnected,
            on_payload=router.handle_transport_payload, on_natural_lift=router.emit_natural_lift_notice,
            on_heartbeat_timeout=router.handle_heartbeat_timeout,
            profile_state=modules["profile"].ProfileState(modules["profile"].ONEBOT_V11_PROFILE), load_settings=lambda: settings,
        )
        self.temp = TemporaryDirectory(prefix="yumemi-qa-onebot-")
        self.bundle.ban_tracker._state_store = modules["services.ban_state_store"].QQBanStateStore(
            logger, self.path.__class__(self.temp.name) / "ban_state.json",
        )
        router.bind_runtime(self.bundle)
        self.bundle.transport.configure(settings.client, self.bundle.profile_state)
        self.peer.journal.emit("adapter_fixture", version=manifest["version"], manifest_sha256=hashlib.sha256(raw).hexdigest())
        try:
            await self.bundle.transport.start()
        except Exception:
            self.temp.cleanup()
            raise
        return self

    async def __aexit__(self, *_exc):
        try:
            await self.bundle.transport.stop()
        finally:
            self.temp.cleanup()

    async def update(self, **state):
        if state["ready"]:
            self.ready.set()
        else:
            self.ready.clear()
        return True

    async def route(self, **payload):
        message = payload["message"]
        info = message["message_info"]
        group_info = info.get("group_info") or {}
        sender = info["user_info"]["user_id"]
        group = group_info.get("group_id")
        inbound_id = payload["external_message_id"]
        segments = [item["type"] for item in message["raw_message"]]
        self.peer.journal.emit("adapter_routed", inbound_id=inbound_id, account_id=message["account_id"],
                               platform=message["platform"], sender=sender, group=group, at=message.get("is_at"),
                               segments=segments)
        if group and not message.get("is_at"):
            return True
        try:
            destination = {"group_id": group} if group else {"user_id": sender}
            fixed = {"raw_message": [{"type": "text", "data": "本机固定回复。"}]}
            actions = await self.bundle.outbound_codec.prepare_outbound_actions(fixed, destination)
            for action, params in actions:
                result = await self.bundle.action_service.call_action(action, params)
                if result.get("retcode") != 0:
                    self.errors.append(inbound_id)
        except Exception as exc:
            self.errors.append(inbound_id)
            self.peer.journal.emit("fixture_error", inbound_id=inbound_id, error=type(exc).__name__)
        return True
