from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import json
import math

ROOT = Path(__file__).resolve().parent
TERMINAL = frozenset({"pass", "fail", "observed", "blocked", "pending"})


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class Journal:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("x", encoding="utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.file.close()

    def emit(self, event, **fields):
        self.file.write(json.dumps({"utc": utc(), "event": event, **fields}, ensure_ascii=False) + "\n")
        self.file.flush()


def load_cases(path=ROOT / "cases.jsonl"):
    cases = read_jsonl(path)
    required = {"id", "scene", "channel", "text", "expected", "rule"}
    if any(not required <= case.keys() or any(not case[key].strip() for key in required) for case in cases):
        raise ValueError("题集缺少场景、输入、预期或判分规则")
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("题集 ID 重复")
    for case in cases:
        if case["channel"] not in {"onebot", "internal", "manual"}:
            raise ValueError(f"不支持的场景通道 {case['id']}")
        if case["channel"] != "manual" and case.get("expect") not in {"reply", "silence"}:
            raise ValueError(f"缺少回复预期 {case['id']}")
        if case["channel"] == "onebot" and case.get("target") not in {"group", "private"}:
            raise ValueError(f"缺少 OneBot 目标类型 {case['id']}")
    return cases


def nearest_rank(samples, quantile):
    return sorted(samples)[math.ceil(quantile * len(samples)) - 1] if samples else None


def _flag(row):
    return row.get("assertions", {})


def _rate(rows, field):
    if not rows:
        return {"n": 0, "correct": 0, "rate": None}
    correct = sum(_flag(row).get(field) is True for row in rows)
    return {"n": len(rows), "correct": correct, "rate": correct / len(rows)}


def summarize(events):
    modes = {}
    traffic = {}
    for row in events:
        if row["event"] != "result":
            continue
        status = row["status"]
        if status not in TERMINAL:
            raise ValueError("未知判分状态")
        mode = row["mode"]
        statuses = modes.setdefault(mode, dict.fromkeys(sorted(TERMINAL), 0))
        statuses[status] += 1
        if status in {"pending", "blocked"}:
            continue
        key = "/".join((mode, row.get("channel", "-"), row.get("phase", "steady")))
        traffic.setdefault(key, []).append(row)
    results = {}
    for key, rows in traffic.items():
        reply = [row for row in rows if row.get("expect") == "reply"]
        silence = [row for row in rows if row.get("expect") == "silence"]
        delays = [row["latency_ms"] for row in rows if row.get("latency_ms") is not None]
        reply_rate = _rate(reply, "reply_seen")
        silence_rate = _rate(silence, "silence_seen")
        results[key] = {
            "reply": reply_rate,
            "silence": silence_rate,
            "response_deadline_misses": sum(_flag(row).get("timeout") is True for row in reply),
            "latency_n": len(delays),
            "p50_ms": nearest_rank(delays, 0.5),
            "p95_ms": nearest_rank(delays, 0.95),
        }
    # A threshold result is only computable over the complete released group decision suite.
    expected = {case["id"]: case["expect"] for case in load_cases() if case.get("target") == "group"}
    group_rows = traffic.get("real/onebot/steady", [])
    decisions = [row for row in group_rows if row.get("id") in expected]
    complete = (
        len(decisions) == len(expected)
        and {row["id"]: row.get("expect") for row in decisions} == expected
        and all(
            all(_flag(row).get(field) is True for field in ("correlation", "phase_clean"))
            and row.get("target") == "group"
            for row in decisions
        )
    )
    reply = _rate([row for row in decisions if row["expect"] == "reply"], "reply_seen")
    silence = _rate([row for row in decisions if row["expect"] == "silence"], "silence_seen")
    coverage = {"expected": len(expected), "observed": len(decisions), "complete": complete}
    covers = complete and all(value["rate"] >= 0.9 for value in (reply, silence))
    return {"by_mode": modes, "traffic": results, "group_90_percent": {
        "coverage": coverage, "reply": reply, "silence": silence, "met": covers if complete else None,
    }}


def cost_per_hundred(events, manifest):
    """Consume a reconciled, whole-run single-currency ledger, including tool calls."""
    if manifest.get("schema") != "yumemi-qa-cost-v1":
        raise ValueError("费用清单 schema 无效")
    starts = [row for row in events if row["event"] == "run_start"]
    ends = [row for row in events if row["event"] == "run_end"]
    inbound = {row["inbound_id"] for row in events if row["event"] == "inbound" and row["mode"] == "real"}
    if len(starts) != 1 or len(ends) != 1 or ends[0].get("complete") is not True or not inbound:
        return {"status": "blocked", "reason": "需要完整单次真实回放及已投递入站"}
    if (
        not starts[0].get("run_id")
        or starts[0]["run_id"] != ends[0].get("run_id")
        or manifest.get("run_id") != starts[0]["run_id"]
        or set(manifest.get("inbound_ids", [])) != inbound
        or manifest.get("complete") is not True
        or not str(manifest.get("evidence", "")).strip()
    ):
        return {"status": "blocked", "reason": "账单范围、证据或完整性未核实"}
    currency = str(manifest.get("currency", ""))
    if len(currency) != 3 or not currency.isascii() or not currency.isalpha() or currency != currency.upper():
        raise ValueError("currency 必须为大写三字母代码")
    total = Decimal(0)
    seen = set()
    for charge in manifest["charges"]:
        call_id = charge["call_id"]
        if not call_id or call_id in seen or charge["inbound_id"] not in inbound:
            raise ValueError("账单调用重复、无 ID 或不归属本轮入站")
        seen.add(call_id)
        amount = Decimal(str(charge["amount"]))
        if not amount.is_finite() or amount < 0:
            raise ValueError("账单金额非法")
        total += amount
    return {
        "status": "observed", "currency": currency, "inbound_n": len(inbound), "charge_n": len(seen),
        "total": str(total), "per_100_inbound": str(total * 100 / len(inbound)),
    }
