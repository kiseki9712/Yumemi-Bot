from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from threading import Barrier
import sqlite3

import pytest


spec = spec_from_file_location("star_atlas_storage", Path(__file__).resolve().parents[1] / "storage.py")
assert spec is not None and spec.loader is not None
storage = module_from_spec(spec)
spec.loader.exec_module(storage)

VISIBLE = {"id": "001", "title": "织女星", "hidden": False, "image": "001.jpg", "description": "天琴座"}
HIDDEN = {"id": "sky-α", "title": "隐藏星", "hidden": True, "image": "hidden.jpg", "description": "星图"}
CARDS = [VISIBLE, HIDDEN]
EMPTY = {"counts": {}, "days": 0, "streak": 0}


@pytest.fixture
def set_utc_time(monkeypatch):
    class TestClock(datetime):
        @classmethod
        def now(cls, tz):
            return cls.current.astimezone(tz)

    def set_time(year, month, day, hour, minute):
        TestClock.current = datetime(year, month, day, hour, minute, tzinfo=timezone.utc)

    set_time(2026, 12, 14, 12, 0)
    monkeypatch.setattr(storage, "datetime", TestClock)
    return set_time


def test_draw_and_replay_for_same_qq(tmp_path, monkeypatch, set_utc_time):
    db_path = tmp_path / "data" / "star_atlas.db"
    assert storage.progress(db_path, "10001") == EMPTY

    def choose_hidden(candidates):
        assert candidates is CARDS
        return HIDDEN

    monkeypatch.setattr(storage.random, "choice", choose_hidden)
    state = {"counts": {"sky-α": 1}, "days": 1, "streak": 1}
    assert storage.draw(db_path, "10001", CARDS) == {
        **state,
        "card": HIDDEN,
        "new": True,
        "replay": False,
    }
    assert storage.draw(db_path, "10001", [VISIBLE]) == {
        **state,
        "card": HIDDEN,
        "new": False,
        "replay": True,
    }
    assert storage.progress(db_path, "10001") == state
    assert storage.progress(db_path, "10002") == EMPTY
    assert storage.draw(db_path, "10002", CARDS) == {
        **state,
        "card": HIDDEN,
        "new": True,
        "replay": False,
    }


def test_beijing_midnight_repeats_and_streak(tmp_path, set_utc_time):
    db_path = tmp_path / "star_atlas.db"
    set_utc_time(2026, 12, 14, 15, 59)
    assert storage.draw(db_path, "10001", [VISIBLE])["new"] is True

    set_utc_time(2026, 12, 14, 16, 0)
    assert storage.progress(db_path, "10001") == {"counts": {"001": 1}, "days": 1, "streak": 1}
    assert storage.draw(db_path, "10001", [VISIBLE]) == {
        "counts": {"001": 2},
        "days": 2,
        "streak": 2,
        "card": VISIBLE,
        "new": False,
        "replay": False,
    }

    set_utc_time(2026, 12, 16, 16, 0)
    assert storage.progress(db_path, "10001") == {"counts": {"001": 2}, "days": 2, "streak": 0}
    assert storage.draw(db_path, "10001", [HIDDEN]) == {
        "counts": {"001": 2, "sky-α": 1},
        "days": 3,
        "streak": 1,
        "card": HIDDEN,
        "new": True,
        "replay": False,
    }


def test_concurrent_draws_award_one_card(tmp_path, set_utc_time):
    db_path = tmp_path / "star_atlas.db"
    workers = 8
    start = Barrier(workers, timeout=10)

    def draw_for_qq():
        start.wait()
        return storage.draw(db_path, "10001", CARDS)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(draw_for_qq) for _ in range(workers)]
        results = [future.result() for future in futures]

    (awarded,) = [result for result in results if not result["replay"]]
    assert awarded["new"] is True
    state = {"counts": {awarded["card"]["id"]: 1}, "days": 1, "streak": 1}
    for result in results:
        assert result == {
            **state,
            "card": awarded["card"],
            "new": result is awarded,
            "replay": result is not awarded,
        }

    assert storage.progress(db_path, "10001") == state


def test_failed_draw_rolls_back_card_count(tmp_path, set_utc_time):
    db_path = tmp_path / "star_atlas.db"
    with pytest.raises(ValueError, match="empty card catalog"):
        storage.draw(db_path, "10001", [])
    assert storage.progress(db_path, "10001") == EMPTY

    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            """
            CREATE TRIGGER reject_draw BEFORE INSERT ON draws
            BEGIN
                SELECT RAISE(ABORT, 'draw rejected');
            END
            """
        )

    with pytest.raises(sqlite3.IntegrityError, match="draw rejected"):
        storage.draw(db_path, "10001", [VISIBLE])

    with closing(sqlite3.connect(db_path)) as connection, connection:
        assert connection.execute("SELECT COUNT(*) FROM card_counts").fetchone() == (0,)
        connection.execute("DROP TRIGGER reject_draw")

    assert storage.progress(db_path, "10001") == EMPTY
    assert storage.draw(db_path, "10001", [VISIBLE]) == {
        "counts": {"001": 1},
        "days": 1,
        "streak": 1,
        "card": VISIBLE,
        "new": True,
        "replay": False,
    }
