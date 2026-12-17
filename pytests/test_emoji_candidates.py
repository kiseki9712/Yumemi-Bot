from collections import deque
from datetime import datetime
from math import sqrt
from types import SimpleNamespace

import pytest

from src.emoji_system import semantic_match
from src.emoji_system.semantic_match import EmojiTags


@pytest.mark.asyncio
async def test_candidates_use_existing_index_and_return_complete_metadata(monkeypatch, tmp_path):
    monkeypatch.setattr(semantic_match, "_index_path", tmp_path / "emoji.sqlite3")
    monkeypatch.setattr(semantic_match, "_config_key", lambda: "test")
    monkeypatch.setattr(semantic_match, "_model_key", lambda _: "space")
    emojis = []
    queries = []

    async def embed_text(text):
        queries.append(text)
        return SimpleNamespace(embedding=[1.0, 0.0])

    monkeypatch.setattr(semantic_match, "EmbeddingServiceClient", lambda **_: SimpleNamespace(embed_text=embed_text))
    monkeypatch.setattr(semantic_match, "emoji_manager", SimpleNamespace(emojis=emojis, recent_emoji_hashes=deque()))
    try:
        assert await semantic_match.match_emoji_candidates("反讽", "chat") == []
        with pytest.raises(ValueError, match="没有完成所需维度向量索引"):
            await semantic_match.match_emoji_description("反讽", "chat")

        for key, content_score in (("a", 0.95), ("b", 0.85), ("missing-content", None)):
            emojis.append(SimpleNamespace(file_hash=key, description=f"描述 {key}", last_used_time=None))
            tags = EmojiTags(emotion_tags=["反讽", "质疑"], content_tags=[key, "图中文字“又来”", "捂脸"])
            semantic_match.save_emoji_tags(key, tags)
            labels = tags.embedding_texts()
            semantic_match._save_vector(semantic_match._axis_key("test", "emotion"), labels["emotion"], "space", [1, 0])
            if content_score is not None:
                semantic_match._save_vector(
                    semantic_match._axis_key("test", "content"), labels["content"], "space",
                    [content_score, sqrt(1 - content_score**2)],
                )

        results = await semantic_match.match_emoji_candidates("反讽", "chat", content="猫捂脸")

        assert queries == ["反讽", "猫捂脸"]
        assert [item.emoji_hash for item in results] == ["a", "b"]
        assert results[0].model_dump() == {
            "emoji_hash": "a",
            "score": pytest.approx(0.975),
            "description": "描述 a",
            "emotion_tags": ["反讽", "质疑"],
            "content_tags": ["a", "图中文字“又来”", "捂脸"],
            "image_text": "又来",
        }
        assert await semantic_match.match_emoji_description("反讽", "chat", content="猫捂脸") in {"a", "b"}
    finally:
        with semantic_match._db_lock:
            semantic_match._reset_connection_locked()


@pytest.fixture
def stub_scores(monkeypatch):
    def setup(scores, recent):
        emojis = {
            key: SimpleNamespace(description=key, last_used_time=datetime.now() if key in recent else None)
            for key in scores
        }
        tags = {key: EmojiTags(emotion_tags=["情绪"], content_tags=["猫"]) for key in scores}

        async def match_scores(*args, **kwargs):
            return scores, emojis, tags

        def unexpected_sampling(*args, **kwargs):
            pytest.fail("候选检索不应随机抽样")

        monkeypatch.setattr(semantic_match, "_match_emoji_scores", match_scores)
        monkeypatch.setattr(semantic_match, "emoji_manager", SimpleNamespace(recent_emoji_hashes=deque(recent)))
        monkeypatch.setattr(semantic_match.random, "choices", unexpected_sampling)

    return setup


@pytest.mark.asyncio
async def test_candidates_keep_best_apply_cooldown_and_limit_to_five(stub_scores):
    stub_scores(
        {"best": 0.91, "recent": 0.90, "a": 0.89, "b": 0.88, "c": 0.87, "d": 0.86, "e": 0.85},
        ["best", "recent"],
    )

    results = await semantic_match.match_emoji_candidates("情绪", "chat")

    assert [item.emoji_hash for item in results] == ["best", "a", "b", "c", "d"]
    assert results[0].image_text is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scores", "recent", "expected"),
    [
        ({"best": 0.60, "close": 0.45, "low": 0.449}, ["best"], ["best", "close"]),
        ({"best": 0.468, "edge": 0.45, "low": 0.449}, [], ["best", "edge"]),
        ({"best": 0.60, "close": 0.47}, [], ["best"]),
        ({"low": 0.286, "nan": float("nan"), "inf": float("inf"), "invalid": 1.1}, [], []),
    ],
)
async def test_candidates_filter_by_score_and_only_expand_for_recent_best(stub_scores, scores, recent, expected):
    stub_scores(scores, recent)
    results = await semantic_match.match_emoji_candidates("情绪", "chat")
    assert [item.emoji_hash for item in results] == expected


@pytest.mark.asyncio
async def test_legacy_match_can_still_select_below_candidate_threshold(stub_scores, monkeypatch):
    stub_scores({"recent": 0.43, "alternative": 0.31}, ["recent"])
    monkeypatch.setattr(semantic_match.random, "choices", lambda candidates, **_: candidates[-1:])

    assert await semantic_match.match_emoji_candidates("情绪", "chat") == []
    assert await semantic_match.match_emoji_description("情绪", "chat") == "alternative"
