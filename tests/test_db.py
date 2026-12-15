"""Tests for SQLite pool: schema, legacy migration, upsert corroboration, queries."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from core import db as db_module


def test_fresh_schema_has_corroboration_column(isolated_db):
    with db_module.get_db() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(signals)")}
    assert "corroboration_count" in cols


def test_legacy_db_migration_adds_column_and_preserves_rows(tmp_path, monkeypatch):
    legacy_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(legacy_file))
    conn.executescript(
        """
        CREATE TABLE signals (
            id TEXT PRIMARY KEY,
            keyword TEXT NOT NULL,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            domain TEXT NOT NULL,
            source_tier INTEGER NOT NULL DEFAULT 3,
            published_at TEXT NOT NULL,
            collected_at TEXT NOT NULL,
            raw_text TEXT,
            signal_type TEXT NOT NULL DEFAULT 'general'
        );
        INSERT INTO signals (id, keyword, title, url, domain, source_tier, published_at, collected_at)
        VALUES ('legacy1', 'ethereum', 'Old row', 'https://old.example/x', 'old.example', 1,
                '2026-12-15T00:00:00+00:00', '2026-12-15T00:00:00+00:00');
        """
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(db_module, "DB_PATH", legacy_file)
    db_module.init_db()
    db_module.init_db()  # idempotent

    with db_module.get_db() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(signals)")}
        row = conn.execute("SELECT * FROM signals WHERE id = 'legacy1'").fetchone()
    assert "corroboration_count" in cols
    assert row is not None
    assert row["title"] == "Old row"
    assert row["corroboration_count"] == 1


def test_upsert_inserts_then_keeps_higher_corroboration():
    row = {
        "id": "sigA",
        "keyword": "ethereum",
        "title": "Ethereum upgrade",
        "url": "https://a.example/eth",
        "domain": "a.example",
        "source_tier": 1,
        "published_at": "2026-12-15T08:00:00+00:00",
        "collected_at": "2026-12-15T09:00:00+00:00",
        "raw_text": "raw",
        "signal_type": "ecosystem",
        "corroboration_count": 2,
    }
    with db_module.get_db() as conn:
        assert db_module.upsert_signal(conn, row) is True
        # duplicate with lower count must not downgrade
        assert db_module.upsert_signal(conn, {**row, "corroboration_count": 1}) is False
        got = conn.execute("SELECT corroboration_count FROM signals WHERE id='sigA'").fetchone()
        assert got["corroboration_count"] == 2
        # duplicate with higher count upgrades
        assert db_module.upsert_signal(conn, {**row, "corroboration_count": 4}) is False
        got = conn.execute("SELECT corroboration_count FROM signals WHERE id='sigA'").fetchone()
        assert got["corroboration_count"] == 4
        # missing count defaults to 1
        row2 = {**row, "id": "sigB", "url": "https://b.example/eth"}
        row2.pop("corroboration_count")
        assert db_module.upsert_signal(conn, row2) is True
        got2 = conn.execute("SELECT corroboration_count FROM signals WHERE id='sigB'").fetchone()
        assert got2["corroboration_count"] == 1
        conn.commit()


def test_query_signals_filters_keyword_and_window(add_signal):
    now = datetime.now(timezone.utc)
    add_signal(keyword="ethereum", title="fresh", published_at=(now - timedelta(hours=3)).isoformat())
    add_signal(keyword="ethereum", title="stale", published_at=(now - timedelta(hours=72)).isoformat())
    add_signal(keyword="solana", title="other", published_at=now.isoformat())

    with db_module.get_db() as conn:
        rows = db_module.query_signals(conn, "ethereum", max_age_hours=48, limit=20)
    titles = [r["title"] for r in rows]
    assert titles == ["fresh"]


def test_signal_id_is_deterministic():
    assert db_module.signal_id("https://x.example/a") == db_module.signal_id("https://x.example/a")
    assert len(db_module.signal_id("https://x.example/a")) == 16
