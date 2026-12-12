from __future__ import annotations

import time

from src.A_memorix.core.storage.metadata_store import MetadataStore
from src.A_memorix.core.runtime.services.search_hit_processing_service import MemorySearchHitProcessingService
from src.A_memorix.core.utils.scoped_facts import read_self_facts, write_self_fact
from src.services.scoped_person_memory import parse_self_memory_directive


def test_self_declared_preferences_respect_session_and_portable_scopes(tmp_path) -> None:
    store = MetadataStore(data_dir=tmp_path)
    store.connect()
    try:
        now = time.time()
        write_self_fact(
            store,
            chat_id="group-a",
            person_id="person-one",
            slot="称呼",
            value="北斗小满",
            portable=True,
            message_id="m-1",
            source_row_id=1,
            observed_at=now,
        )
        write_self_fact(
            store,
            chat_id="group-a",
            person_id="person-one",
            slot="偏好（饮品）",
            value="乌龙茶",
            portable=False,
            message_id="m-2",
            source_row_id=2,
            observed_at=now + 1,
        )

        group_a = read_self_facts(store, "group-a", "person-one", "person-one")
        group_b = read_self_facts(store, "group-b", "person-one", "person-one")

        assert {(row["slot"], row["value_text"]) for row in group_a} == {
            ("称呼", "北斗小满"),
            ("偏好（饮品）", "乌龙茶"),
        }
        assert [(row["slot"], row["value_text"]) for row in group_b] == [("称呼", "北斗小满")]

        write_self_fact(
            store,
            chat_id="group-a",
            person_id="person-one",
            slot="称呼",
            value="旧称呼",
            portable=True,
            message_id="late-message",
            source_row_id=0,
            observed_at=now - 1,
        )
        assert read_self_facts(store, "group-b", "person-one", "person-one")[0]["value_text"] == "北斗小满"
    finally:
        store.close()


def test_self_memory_directive_requires_explicit_scope_and_slot() -> None:
    assert parse_self_memory_directive("在所有会话中记住我的称呼：北斗小满") == (
        True,
        "称呼",
        "北斗小满",
    )
    assert parse_self_memory_directive("在本会话中更正我的偏好（饮品）：乌龙茶") == (
        False,
        "偏好（饮品）",
        "乌龙茶",
    )
    assert parse_self_memory_directive("记住我叫北斗小满") is None


def test_strict_search_hides_other_people_facts_without_hiding_chat_memories() -> None:
    hits = [
        {"content": "共同聊天经历", "metadata": {}},
        {"content": "甲的偏好", "metadata": {"person_ids": ["person-a"]}},
        {"content": "乙的偏好", "metadata": {"person_id": "person-b"}},
    ]

    assert [hit["content"] for hit in MemorySearchHitProcessingService._strict_person_hits(hits, "person-a")] == [
        "共同聊天经历",
        "甲的偏好",
    ]
    assert [hit["content"] for hit in MemorySearchHitProcessingService._strict_person_hits(hits, "")] == [
        "共同聊天经历",
    ]
