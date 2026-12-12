"""CLI replay and evidence capture for an isolated Yumemi instance."""

from contextlib import AsyncExitStack
from pathlib import Path
from time import monotonic
from urllib.parse import quote, urlsplit
from uuid import uuid4

import argparse
import asyncio
import base64
import hashlib
import json
import os
import struct
import sys
import zlib

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from yumemi.qa.evidence import Journal, ROOT, cost_per_hundred, load_cases, read_jsonl, summarize
else:
    from .evidence import Journal, ROOT, cost_per_hundred, load_cases, read_jsonl, summarize


DEFAULT_PROVIDER_ENV = ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY")


def red_png():
    def chunk(name, payload):
        return struct.pack(">I", len(payload)) + name + payload + struct.pack(">I", zlib.crc32(name + payload))

    raw = (b"\x00" + b"\xff\x00\x00" * 64) * 64
    return b"\x89PNG\r\n\x1a\n" + b"".join((
        chunk(b"IHDR", struct.pack(">2I5B", 64, 64, 8, 2, 0, 0, 0)),
        chunk(b"IDAT", zlib.compress(raw)), chunk(b"IEND", b""),
    ))


def loopback(value, *, path=False):
    url = urlsplit(value)
    if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "::1"} or url.port is None
            or url.username or url.password or url.fragment or url.query or (not path and url.path not in {"", "/"})):
        raise ValueError("只接受指定端口的本机 HTTP 地址，不接受查询或内嵌凭据")
    return value.rstrip("/")


def blocked(journal, mode, cases, reason):
    for case in cases:
        journal.emit("result", mode=mode, channel=case["channel"], id=case["id"], status="blocked", reason=reason)


def result(journal, case, args, mode, status, phase, **details):
    journal.emit("result", id=case["id"], channel=case["channel"], mode=mode, phase=phase,
                 status=status, expect=case["expect"], target=case.get("target"), **details)


def missing_provider(args):
    return [name for name in args.provider_env or DEFAULT_PROVIDER_ENV if not os.environ.get(name, "").strip()]


async def run_onebot(args, cases, journal):
    if __package__ in {None, ""}:
        from yumemi.qa.onebot import AdapterFixture, Peer, judge
    else:
        from .onebot import AdapterFixture, Peer, judge

    mode = "fixed" if args.adapter_dir else "real"
    if mode == "real":
        missing = missing_provider(args)
        if missing:
            blocked(journal, mode, cases, "模型凭据缺失 " + "、".join(missing))
            return 2
    async with AsyncExitStack() as stack:
        peer = await stack.enter_async_context(Peer(journal, args.port, red_png()))
        fixture = await stack.enter_async_context(AdapterFixture(args.adapter_dir, peer)) if args.adapter_dir else None
        try:
            await asyncio.wait_for(peer.ready.wait(), args.ready_timeout)
            if fixture:
                await asyncio.wait_for(fixture.ready.wait(), args.ready_timeout)
        except TimeoutError:
            blocked(journal, mode, cases, "等待 OneBot 登录握手超时")
            return 2
        await asyncio.sleep(args.quiet)
        failed = False
        for _ in range(args.repeats):
            for case in cases:
                failed |= await onebot_case(case, args, mode, args.phase, peer, fixture, journal, judge)
        if args.recover:
            recovery_cases = [case for case in cases if case["id"] in {"G01", "P01"}]
            try:
                latency = await peer.disrupt(args.ready_timeout)
                if fixture:
                    await asyncio.wait_for(fixture.ready.wait(), args.ready_timeout)
                await asyncio.sleep(args.quiet)
                recovery_failed = False
                for case in recovery_cases:
                    recovery_failed |= await onebot_case(case, args, mode, "recovery", peer, fixture, journal, judge)
                journal.emit("recovery_result", mode=mode, status="fail" if recovery_failed else "pass",
                             reconnected_ms=latency, replay_ids=[case["id"] for case in recovery_cases])
                failed |= recovery_failed
            except (TimeoutError, ConnectionError, RuntimeError) as exc:
                journal.emit("recovery_result", mode=mode, status="fail", error=type(exc).__name__)
                failed = True
        unexpected = await peer.take(args.quiet)
        if unexpected:
            journal.emit("unattributed_actions", count=len(unexpected))
            failed = True
        return int(failed)


async def onebot_case(case, args, mode, phase, peer, fixture, journal, judge):
    pending = await peer.take(args.quiet)
    try:
        inbound_id, packet, started, generation = await peer.send(case)
    except ConnectionError:
        result(journal, case, args, mode, "fail", phase, reason="开始该条测试时 OneBot 已断开")
        return True
    journal.emit("inbound", id=case["id"], inbound_id=inbound_id, mode=mode, phase=phase, packet=packet)
    window = args.silence_window if case["expect"] == "silence" else args.timeout
    if case["expect"] == "reply":
        try:
            received = [await asyncio.wait_for(peer.actions.get(), window)]
        except TimeoutError:
            received = []
        if received:
            received.extend(await peer.take(args.quiet))
    else:
        received = await peer.take(window)
    stable = peer.ws is not None and not peer.ws.closed and peer.generation == generation
    status, checks, latency, observed = judge(case, received, pending, started, inbound_id, stable)
    if fixture and inbound_id in fixture.errors:
        status = "fail"
    result(journal, case, args, mode, status, phase, inbound_id=inbound_id, window_s=window,
           assertions=checks, latency_ms=latency, observed=observed, outbound_n=len(received),
           prior_unattributed_n=len(pending))
    print(f"{case['id']} {phase} {status}", flush=True)
    return status == "fail"


async def get_frame(ws, timeout):
    from aiohttp import WSMsgType

    message = await asyncio.wait_for(ws.receive(), timeout)
    if message.type != WSMsgType.TEXT:
        raise ConnectionError(f"WebSocket 结束 {message.type.name}")
    data = message.json()
    if not isinstance(data, dict):
        raise ValueError("WebSocket 数据应为对象")
    return data


def chat_frame(session, request_id, method, data):
    return {"op": "call", "id": request_id, "domain": "chat", "method": method, "session": session, "data": data}


async def until_response(ws, request_id, timeout):
    deadline = monotonic() + timeout
    while deadline > monotonic():
        frame = await get_frame(ws, deadline - monotonic())
        if frame.get("op") == "response" and frame.get("id") == request_id:
            return frame
    raise TimeoutError("没有对应的调用确认")


async def internal_case(case, args, ws, session, journal):
    inbound_id = uuid4().hex
    body = {"content": case["text"]}
    if case.get("media"):
        image = {"base64": base64.b64encode(red_png()).decode("ascii"), "mime_type": "image/png", "name": "red.png"}
        key = "emojis" if case["media"] == "emoji" else "images"
        body[key] = [image]
    started = monotonic()
    await ws.send_json(chat_frame(session, inbound_id, "message.send", body))
    ack = await until_response(ws, inbound_id, min(10, args.timeout))
    if ack.get("ok") is not True or ack.get("data", {}).get("accepted") is not True:
        result(journal, case, args, "real", "fail", args.phase, reason="WebSocket 拒绝消息")
        return True
    journal.emit("inbound", mode="real", phase=args.phase, id=case["id"], inbound_id=inbound_id,
                 ack=True, content=case["text"], media=case.get("media"))
    deadline = started + args.timeout
    observed = []
    latency = None
    server_error = False
    while deadline > monotonic():
        try:
            frame = await get_frame(ws, deadline - monotonic())
        except TimeoutError:
            break
        if frame.get("op") != "event" or frame.get("domain") != "chat" or frame.get("session") != session:
            continue
        if frame.get("event") == "error":
            server_error = True
            journal.emit("chat_error", case_id=case["id"], inbound_id=inbound_id)
            break
        if frame.get("event") == "bot_message":
            data = frame.get("data", {})
            text = str(data.get("content") or "").strip()
            if data.get("sender", {}).get("is_bot") is True and text:
                if latency is None:
                    latency = round((monotonic() - started) * 1000, 3)
                    deadline = monotonic() + args.quiet
                observed.append(text)
                journal.emit("chat_bot_message", case_id=case["id"], inbound_id=inbound_id, text=text)
    text = "\n".join(observed)
    matches = (not case.get("contains") or any(word in text for word in case["contains"])) and all(
        word not in text for word in case.get("forbid", [])
    )
    ok = bool(observed) and matches and not server_error
    status = ("observed" if case.get("review") else "pass") if ok else "fail"
    result(journal, case, args, "real", status, args.phase, inbound_id=inbound_id, observed=text,
           assertions={"reply_seen": bool(observed), "timeout": not observed and not server_error, "content": matches},
           latency_ms=latency)
    print(f"{case['id']} {status}", flush=True)
    return not ok


async def run_internal(args, cases, journal):
    from aiohttp import ClientError, ClientSession, ClientTimeout, CookieJar

    endpoint = loopback(args.host)
    secret = os.environ.get("YUMEMI_QA_HOST_TICKET") or os.environ.get("YUMEMI_QA_WEBUI_TOKEN")
    uses_ticket = bool(os.environ.get("YUMEMI_QA_HOST_TICKET"))
    missing = missing_provider(args) if not args.auth_only else []
    if not secret or missing:
        reasons = (["缺少本机 WebUI 票据或口令"] if not secret else []) + missing
        blocked(journal, "transport" if args.auth_only else "real", cases, "、".join(reasons))
        journal.emit("internal_blocked", reason="、".join(reasons))
        return 2
    mode = "transport" if args.auth_only else "real"
    async with ClientSession(cookie_jar=CookieJar(unsafe=True), timeout=ClientTimeout(total=15), trust_env=False) as http:
        path = "/api/host/session" if uses_ticket else "/api/webui/auth/verify"
        key = "ticket" if uses_ticket else "token"
        try:
            async with http.post(endpoint + path, json={key: secret}, allow_redirects=False) as response:
                if response.status != 200 or (await response.json()).get("authenticated" if uses_ticket else "valid") is not True:
                    blocked(journal, mode, cases, "宿主拒绝评测凭据")
                    journal.emit("internal_blocked", reason="宿主拒绝评测凭据", http_status=response.status)
                    return 2
            ws_url = f"{endpoint}/api/host/bots/{quote(args.bot_id, safe='')}/proxy/api/webui/ws"
            async with http.ws_connect(ws_url, max_redirects=0) as ws:
                session = "sol-qa-" + uuid4().hex
                await ws.send_json(chat_frame(session, "open", "session.open", {"restore": True}))
                open_response = await until_response(ws, "open", args.timeout)
                if open_response.get("ok") is not True:
                    blocked(journal, mode, cases, "无法打开内部聊天会话")
                    return 2
                journal.emit("internal_session_open", mode=mode, identity="internal/owner/self")
                if args.auth_only:
                    journal.emit("result", mode=mode, channel="internal", id="AUTH", status="pass")
                    return 0
                failed = False
                for _ in range(args.repeats):
                    for case in cases:
                        failed |= await internal_case(case, args, ws, session, journal)
                return int(failed)
        except (ClientError, TimeoutError, ConnectionError, ValueError) as exc:
            journal.emit("internal_error", mode=mode, error=type(exc).__name__)
            return 1


async def run_watch(args, journal):
    from aiohttp import ClientError, ClientSession, ClientTimeout

    url = loopback(args.health_url, path=True)
    started = monotonic()
    target_end = started + args.duration
    due = started
    count = 0
    unhealthy = 0
    max_gap = 0
    previous = started
    async with ClientSession(timeout=ClientTimeout(total=args.http_timeout), trust_env=False) as http:
        while True:
            now = monotonic()
            max_gap = max(max_gap, now - previous)
            previous = now
            status = None
            healthy = False
            error = None
            try:
                async with http.get(url, allow_redirects=False) as response:
                    status = response.status
                    healthy = status == 200
                    if healthy and args.healthy_field:
                        field = await response.json()
                        for part in args.healthy_field.split("."):
                            field = field.get(part) if isinstance(field, dict) else None
                        healthy = field is True
            except (ClientError, TimeoutError, ValueError) as exc:
                error = type(exc).__name__
            count += 1
            unhealthy += int(not healthy)
            journal.emit("health_sample", elapsed_s=round(now - started, 3), http_status=status, healthy=healthy,
                         latency_ms=round((monotonic() - now) * 1000, 3), error=error)
            if now >= target_end:
                break
            due = min(target_end, due + args.interval)
            if due < monotonic():
                due = min(target_end, monotonic() + args.interval)
            await asyncio.sleep(max(0, due - monotonic()))
    journal.emit("health_observed", samples=count, unhealthy=unhealthy, duration_s=round(now - started, 3),
                 max_gap_s=round(max_gap, 3), duration_24h_observed=now - started >= 86400,
                 continuous=max_gap <= args.interval * 1.5)
    return int(bool(unhealthy) or max_gap > args.interval * 1.5)


def offline(cases, journal):
    if __package__ in {None, ""}:
        from yumemi.qa.evidence import nearest_rank
    else:
        from .evidence import nearest_rank

    def check(label, ok):
        journal.emit("result", mode="offline", channel="harness", id=label, status="pass" if ok else "fail")
        return int(not ok)

    entries = [case for case in cases if case["channel"] != "manual"]
    results = [
        check("case_inventory", len(cases) >= 30 and bool(entries) and len({x["scene"] for x in cases}) >= 30),
        check("group_denominators", all(sum(row.get("target") == "group" and row.get("expect") == expect
                                          for row in entries) >= 8 for expect in ("reply", "silence"))),
        check("percentile", nearest_rank(list(range(1, 21)), 0.95) == 19 and nearest_rank([], 0.5) is None
              and nearest_rank([3, 1, 2], 0.5) == 2),
        check("cost_includes_silence",
              cost_per_hundred([
                  {"event": "run_start", "run_id": "run"}, {"event": "run_end", "complete": True, "run_id": "run"},
                  {"event": "inbound", "mode": "real", "inbound_id": "reply"},
                  {"event": "inbound", "mode": "real", "inbound_id": "quiet"},
                  {"event": "inbound", "mode": "real", "inbound_id": "quiet"},
              ], {
                  "schema": "yumemi-qa-cost-v1", "run_id": "run", "complete": True, "currency": "CNY",
                  "evidence": "固定测试账本", "inbound_ids": ["reply", "quiet"],
                  "charges": [{"inbound_id": "reply", "call_id": "model", "amount": "0.02"},
                              {"inbound_id": "reply", "call_id": "retry", "amount": "0.01"}],
              }).get("per_100_inbound") == "1.50"),
        check("image_signature", red_png().startswith(b"\x89PNG") and len(red_png()) > 100),
    ]
    for case in cases:
        if case["channel"] == "manual":
            journal.emit("result", mode="manual", channel="manual", id=case["id"], status="pending")
    return int(any(results))


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    offline_parser = commands.add_parser("offline")
    onebot = commands.add_parser("onebot")
    internal = commands.add_parser("internal")
    watch = commands.add_parser("watch")
    summary = commands.add_parser("summary")
    for command in (offline_parser, onebot, internal, watch):
        command.add_argument("--out", type=Path, required=True)
    for command in (onebot, internal):
        command.add_argument("--id", action="append", help="Repeat to select multiple cases")
        command.add_argument("--provider-env", action="append", help="Required provider env name, repeat as needed")
        command.add_argument("--isolated", action="store_true", help="Confirm this is an isolated synthetic instance")
        command.add_argument("--timeout", type=float, default=90)
        command.add_argument("--quiet", type=float, default=2)
        command.add_argument("--phase", choices=("cold", "steady"), default="steady")
        command.add_argument("--repeats", type=int, default=1)
    onebot.add_argument("--adapter-dir", type=Path, help="Run upstream adapter with a fixed gateway")
    onebot.add_argument("--port", type=int, default=0)
    onebot.add_argument("--ready-timeout", type=float, default=60)
    onebot.add_argument("--silence-window", type=float, default=20)
    onebot.add_argument("--recover", action="store_true")
    internal.add_argument("--host", required=True)
    internal.add_argument("--bot-id", required=True)
    internal.add_argument("--auth-only", action="store_true")
    watch.add_argument("--health-url", required=True)
    watch.add_argument("--healthy-field")
    watch.add_argument("--duration", type=float, default=86400)
    watch.add_argument("--interval", type=float, default=60)
    watch.add_argument("--http-timeout", type=float, default=10)
    summary.add_argument("journal", type=Path)
    summary.add_argument("--cost", type=Path)
    args = parser.parse_args()
    if args.command == "summary":
        events = read_jsonl(args.journal)
        data = summarize(events)
        if args.cost:
            data["cost"] = cost_per_hundred(events, json.loads(args.cost.read_text(encoding="utf-8")))
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    cases = load_cases()
    if args.command in {"onebot", "internal"}:
        fixed = args.command == "onebot" and args.adapter_dir
        if not fixed and not args.isolated:
            parser.error("请仅对隔离的合成测试实例使用 --isolated")
        if args.command == "onebot" and not fixed and not args.port:
            parser.error("完整实例需要给出固定的本机假对端 --port")
        cases = [case for case in cases if case["channel"] == args.command and (not fixed or case.get("fixture"))]
        if args.id:
            if set(args.id) - {case["id"] for case in cases}:
                parser.error("场景 ID 不适用于该通道或运行模式")
            cases = [case for case in cases if case["id"] in args.id]
        if args.command == "onebot" and args.recover and not {"G01", "P01"} <= {case["id"] for case in cases}:
            parser.error("断线恢复需要选择 G01 和 P01")
    for field in ("timeout", "quiet", "repeats", "duration", "interval", "http_timeout", "ready_timeout", "silence_window"):
        if hasattr(args, field) and not 0 < getattr(args, field) < float("inf"):
            parser.error(f"--{field.replace('_', '-')} 必须为有限正数")
    run_id = uuid4().hex
    with Journal(args.out) as journal:
        journal.emit("run_start", run_id=run_id, command=args.command,
                     suite_sha256=hashlib.sha256((ROOT / "cases.jsonl").read_bytes()).hexdigest())
        code = None
        try:
            if args.command == "offline":
                code = offline(cases, journal)
            elif args.command == "watch":
                code = asyncio.run(run_watch(args, journal))
            else:
                execute = run_onebot if args.command == "onebot" else run_internal
                code = asyncio.run(execute(args, cases, journal))
        finally:
            journal.emit("run_end", run_id=run_id, exit_code=code, complete=code in {0, 1})
    return code


if __name__ == "__main__":
    sys.exit(cli())
