"""SQLite WAL intelligence pool.

Schema
------
signals(
    id          TEXT PRIMARY KEY,  -- sha256(url)[:16]
    keyword     TEXT NOT NULL,
    title       TEXT NOT NULL,
    url         TEXT NOT NULL,
    domain      TEXT NOT NULL,
    source_tier INTEGER NOT NULL,  -- 1=official, 2=security/media, 3=community
    published_at TEXT NOT NULL,    -- ISO-8601 UTC
    collected_at TEXT NOT NULL,
    raw_text    TEXT,
    signal_type TEXT DEFAULT 'general',  -- general | security | ecosystem
    corroboration_count INTEGER NOT NULL DEFAULT 1  -- independent cross-domain sources
)

user_feedback(
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT NOT NULL,
    rating       INTEGER,          -- 1-5
    note         TEXT,
    created_at   TEXT NOT NULL,
)
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

_DEFAULT_DB_PATH = Path(__file__).parent.parent / "data" / "signals.db"
DB_PATH = Path(os.environ.get("SIGNALPING_DB_PATH") or _DEFAULT_DB_PATH)


def _ensure_dir() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def get_connection() -> sqlite3.Connection:
    _ensure_dir()
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def get_db():
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS signals (
                id           TEXT PRIMARY KEY,
                keyword      TEXT NOT NULL,
                title        TEXT NOT NULL,
                url          TEXT NOT NULL,
                domain       TEXT NOT NULL,
                source_tier  INTEGER NOT NULL DEFAULT 3,
                published_at TEXT NOT NULL,
                collected_at TEXT NOT NULL,
                raw_text     TEXT,
                signal_type  TEXT NOT NULL DEFAULT 'general',
                corroboration_count INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS idx_signals_keyword    ON signals(keyword);
            CREATE INDEX IF NOT EXISTS idx_signals_published  ON signals(published_at DESC);
            CREATE INDEX IF NOT EXISTS idx_signals_tier       ON signals(source_tier);

            CREATE TABLE IF NOT EXISTS user_feedback (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                rating     INTEGER,
                note       TEXT,
                created_at TEXT NOT NULL
            );
        """)
        _migrate_signals(conn)
        conn.commit()


def _migrate_signals(conn: sqlite3.Connection) -> None:
    """Idempotent schema migrations for databases created before Day 3."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(signals)")}
    if "corroboration_count" not in cols:
        conn.execute(
            "ALTER TABLE signals ADD COLUMN corroboration_count INTEGER NOT NULL DEFAULT 1"
        )


def signal_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def upsert_signal(conn: sqlite3.Connection, row: dict) -> bool:
    """Insert a signal; if it already exists, keep the higher corroboration count.

    Returns True if a new row was inserted, False if it was an existing signal.
    """
    row = dict(row)
    row["corroboration_count"] = max(1, int(row.get("corroboration_count") or 1))
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO signals
            (id, keyword, title, url, domain, source_tier,
             published_at, collected_at, raw_text, signal_type,
             corroboration_count)
        VALUES
            (:id, :keyword, :title, :url, :domain, :source_tier,
             :published_at, :collected_at, :raw_text, :signal_type,
             :corroboration_count)
        """,
        row,
    )
    if cur.rowcount > 0:
        return True
    conn.execute(
        """
        UPDATE signals
        SET corroboration_count = ?
        WHERE id = ? AND corroboration_count < ?
        """,
        (row["corroboration_count"], row["id"], row["corroboration_count"]),
    )
    return False


def query_signals(
    conn: sqlite3.Connection,
    keyword: str,
    *,
    max_age_hours: int = 48,
    limit: int = 20,
    now=None,
) -> list[sqlite3.Row]:
    from datetime import datetime, timedelta, timezone

    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=max_age_hours)).isoformat()
    return conn.execute(
        """
        SELECT * FROM signals
        WHERE keyword = ?
          AND datetime(published_at) >= datetime(?)
        ORDER BY source_tier ASC, published_at DESC
        LIMIT ?
        """,
        (keyword.lower(), cutoff, limit),
    ).fetchall()


def insert_feedback(
    conn: sqlite3.Connection,
    session_id: str,
    rating: int | None,
    note: str,
) -> None:
    from datetime import timezone, datetime
    conn.execute(
        "INSERT INTO user_feedback (session_id, rating, note, created_at) VALUES (?, ?, ?, ?)",
        (session_id, rating, note, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
