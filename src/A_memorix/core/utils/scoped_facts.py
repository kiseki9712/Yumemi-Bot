"""Current effective, self-declared facts backed by the existing fact ledger."""

from typing import Any, Dict, List
import time

from ..storage.metadata_store import MetadataStore


WITHDRAWN = "（已撤回）"
SELF_FACT_PREFIX = "self_memory:"


def write_self_fact(
    store: MetadataStore,
    *,
    chat_id: str,
    person_id: str,
    slot: str,
    value: str,
    portable: bool,
    message_id: str,
    source_row_id: int,
    observed_at: float,
) -> None:
    """Apply a source message once, even if older messages are replayed out of order."""
    scope_type, scope_id = ("person", person_id) if portable else ("chat", chat_id)
    fact_key = f"{SELF_FACT_PREFIX}{person_id}:{slot}"
    evidence_id = f"{chat_id}:{message_id}"
    with store.transaction(immediate=True):
        rows = store.query(
            "SELECT c.claim_id, c.status, e.evidence_id, e.metadata_json FROM fact_claims c "
            "LEFT JOIN fact_evidence e ON c.claim_id=e.claim_id AND e.evidence_type='message' "
            "WHERE c.scope_type=? AND c.scope_id=? AND c.fact_key=?",
            (scope_type, scope_id, fact_key),
        )
        latest = max(
            (int(store._json_loads(row.get("metadata_json"), {}).get("source_row_id", 0)) for row in rows),
            default=0,
        )
        if source_row_id <= latest or any(row["evidence_id"] == evidence_id for row in rows):
            return
        current = list(dict.fromkeys(row["claim_id"] for row in rows if row["status"] == "active"))
        store.upsert_fact_claim(
            scope_type=scope_type,
            scope_id=scope_id,
            fact_key=fact_key,
            value_text=value or WITHDRAWN,
            cardinality="single",
            profile_section="interaction_preferences",
            evidence_type="message",
            evidence_id=evidence_id,
            evidence_metadata={"chat_id": chat_id, "message_id": message_id, "source_row_id": source_row_id},
            supersedes_claim_ids=current,
            observed_at=observed_at,
            reason="self_memory_set" if value else "self_memory_withdraw",
        )


def read_self_facts(
    store: MetadataStore, chat_id: str, person_id: str = "", portable_person_id: str = ""
) -> List[Dict[str, Any]]:
    now = time.time()
    claims = store.query(
        "SELECT * FROM fact_claims WHERE status='active' AND fact_key LIKE 'self_memory:%' "
        "AND ((scope_type='chat' AND scope_id=?) OR (scope_type='person' AND scope_id=? AND ? != '')) "
        "AND (valid_from IS NULL OR valid_from<=?) AND (valid_to IS NULL OR valid_to>?) "
        "ORDER BY CASE scope_type WHEN 'chat' THEN 0 ELSE 1 END, last_confirmed_at DESC",
        (chat_id, portable_person_id, portable_person_id, now, now),
    )
    result = []
    seen = set()
    for row in claims:
        owner, slot = row["fact_key"].removeprefix(SELF_FACT_PREFIX).split(":", 1)
        slot = slot.replace("(", "（").replace(")", "）")
        if person_id and owner != person_id:
            continue
        if (owner, slot) in seen:
            continue
        seen.add((owner, slot))
        if row["value_text"] != WITHDRAWN:
            result.append({**row, "person_id": owner, "slot": slot})
    return result


def self_fact_text(row: Dict[str, Any]) -> str:
    return f'{row["slot"]}：{row["value_text"]}'
