from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, TypedDict
import json
import random
import sqlite3


_BEIJING = timezone(timedelta(hours=8))


class State(TypedDict):
    counts: Dict[str, int]
    days: int
    streak: int


class DrawResult(State):
    card: Dict[str, Any]
    new: bool
    replay: bool


@contextmanager
def _connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path, timeout=15)) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS draws (
                user_id TEXT NOT NULL,
                draw_date TEXT NOT NULL,
                card_id TEXT NOT NULL,
                card_json TEXT NOT NULL,
                days INTEGER NOT NULL,
                streak INTEGER NOT NULL,
                PRIMARY KEY (user_id, draw_date)
            );
            CREATE TABLE IF NOT EXISTS card_counts (
                user_id TEXT NOT NULL,
                card_id TEXT NOT NULL,
                count INTEGER NOT NULL,
                PRIMARY KEY (user_id, card_id)
            );
            """
        )
        yield connection


def _read_state(connection: sqlite3.Connection, user_id: str, today: date) -> State:
    latest_draw = connection.execute(
        """
        SELECT draw_date, days, streak FROM draws
        WHERE user_id = ?
        ORDER BY draw_date DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()
    if latest_draw is None:
        return {"counts": {}, "days": 0, "streak": 0}

    last_date, days, streak = latest_draw
    counts = dict(
        connection.execute(
            "SELECT card_id, count FROM card_counts WHERE user_id = ?",
            (user_id,),
        )
    )
    if date.fromisoformat(last_date) < today - timedelta(days=1):
        streak = 0
    return {"counts": counts, "days": days, "streak": streak}


def draw(db_path: Path, user_id: str, cards: List[Dict[str, Any]]) -> DrawResult:
    """Record one draw per QQ account per Beijing date, or replay that date's card."""
    with _connect(db_path) as connection, connection:
        # Acquire the write lock before deciding whether this account can draw.
        connection.execute("BEGIN IMMEDIATE")
        today = datetime.now(_BEIJING).date()
        draw_date = today.isoformat()
        existing_draw = connection.execute(
            "SELECT card_json FROM draws WHERE user_id = ? AND draw_date = ?",
            (user_id, draw_date),
        ).fetchone()
        state = _read_state(connection, user_id, today)
        if existing_draw is not None:
            return {**state, "card": json.loads(existing_draw[0]), "new": False, "replay": True}

        if not cards:
            raise ValueError("Cannot draw from an empty card catalog.")
        card = random.choice(cards)
        card_id = card["id"]
        count = state["counts"].get(card_id, 0) + 1
        state["counts"][card_id] = count
        state["days"] += 1
        state["streak"] += 1

        connection.execute(
            """
            INSERT INTO card_counts (user_id, card_id, count) VALUES (?, ?, ?)
            ON CONFLICT (user_id, card_id) DO UPDATE SET count = excluded.count
            """,
            (user_id, card_id, count),
        )
        connection.execute(
            """
            INSERT INTO draws (user_id, draw_date, card_id, card_json, days, streak)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, draw_date, card_id, json.dumps(card, ensure_ascii=False), state["days"], state["streak"]),
        )
        return {**state, "card": card, "new": count == 1, "replay": False}


def progress(db_path: Path, user_id: str) -> State:
    """Read a consistent snapshot of a QQ account's collection and active streak."""
    with _connect(db_path) as connection, connection:
        connection.execute("BEGIN")
        return _read_state(connection, user_id, datetime.now(_BEIJING).date())
