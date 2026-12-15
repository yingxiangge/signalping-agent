"""Shared pytest fixtures: isolated temp SQLite DB + signal factory."""
from __future__ import annotations

import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import db as db_module  # noqa: E402
from core import query as query_module  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Point core.db.DB_PATH at a fresh temp database for every test."""
    db_file = tmp_path / "signals_test.db"
    monkeypatch.setattr(db_module, "DB_PATH", db_file)
    query_module._cold_attempts.clear()
    db_module.init_db()
    yield db_file
    query_module._cold_attempts.clear()


@pytest.fixture
def add_signal(isolated_db):
    """Insert a signal row into the temp DB; returns the row dict."""
    counter = {"n": 0}

    def _add(**overrides):
        counter["n"] += 1
        now = datetime.now(timezone.utc)
        row = {
            "id": f"sig{counter['n']:04d}",
            "keyword": "ethereum",
            "title": f"Signal {counter['n']}",
            "url": f"https://example{counter['n']}.com/item-{counter['n']}",
            "domain": f"example{counter['n']}.com",
            "source_tier": 2,
            "published_at": (now - timedelta(hours=2)).isoformat(),
            "collected_at": now.isoformat(),
            "raw_text": f"raw summary {counter['n']}",
            "signal_type": "general",
            "corroboration_count": 1,
        }
        row.update(overrides)
        with db_module.get_db() as conn:
            db_module.upsert_signal(conn, row)
            conn.commit()
        return row

    return _add


def make_signal(**overrides) -> dict:
    """Build a signal dict without touching the DB (for pure unit tests)."""
    now = datetime.now(timezone.utc)
    row = {
        "id": "sig-" + uuid.uuid4().hex[:8],
        "keyword": "ethereum",
        "title": "Test signal",
        "url": "https://example.com/" + uuid.uuid4().hex[:8],
        "domain": "example.com",
        "source_tier": 2,
        "published_at": (now - timedelta(hours=2)).isoformat(),
        "collected_at": now.isoformat(),
        "raw_text": "summary",
        "signal_type": "general",
        "corroboration_count": 1,
    }
    row.update(overrides)
    return row
