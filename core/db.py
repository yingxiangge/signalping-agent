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
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data" / "signals.db"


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
                signal_type  TEXT NOT NULL DEFAULT 'general'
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
        conn.commit()


def signal_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def upsert_signal(conn: sqlite3.Connection, row: dict) -> bool:
    """Insert a signal; skip if already exists. Returns True if inserted."""
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO signals
            (id, keyword, title, url, domain, source_tier,
             published_at, collected_at, raw_text, signal_type)
        VALUES
            (:id, :keyword, :title, :url, :domain, :source_tier,
             :published_at, :collected_at, :raw_text, :signal_type)
        """,
        row,
    )
    return cur.rowcount > 0


def query_signals(
    conn: sqlite3.Connection,
    keyword: str,
    *,
    max_age_hours: int = 48,
    limit: int = 20,
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT * FROM signals
        WHERE keyword = ?
          AND datetime(published_at) >= datetime('now', ? || ' hours')
        ORDER BY source_tier ASC, published_at DESC
        LIMIT ?
        """,
        (keyword.lower(), f"-{max_age_hours}", limit),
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
