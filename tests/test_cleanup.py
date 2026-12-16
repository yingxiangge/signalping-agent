"""Tests for scripts.cleanup_pool (prune stale rows + retag legacy signal_type)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from core import db as db_module
from scripts import cleanup_pool as cleanup

NOW = datetime.now(timezone.utc)


def _seed(add_signal):
    add_signal(keyword="ethereum", title="fresh",
               published_at=(NOW - timedelta(hours=2)).isoformat())
    add_signal(keyword="ethereum", title="edge",
               published_at=(NOW - timedelta(hours=47)).isoformat())
    add_signal(keyword="ethereum", title="stale",
               published_at=(NOW - timedelta(hours=72)).isoformat())
    add_signal(keyword="ethereum", title="hacknews", domain="thehackernews.com",
               signal_type="general", published_at=(NOW - timedelta(hours=3)).isoformat())
    add_signal(keyword="ethereum", title="ethblog", domain="blog.ethereum.org",
               signal_type="general", published_at=(NOW - timedelta(hours=3)).isoformat())
    add_signal(keyword="ethereum", title="unknown", domain="unknown.example",
               signal_type="general", published_at=(NOW - timedelta(hours=3)).isoformat())
    add_signal(keyword="ethereum", title="already-sec", domain="github.com",
               signal_type="security", published_at=(NOW - timedelta(hours=3)).isoformat())


def _titles():
    with db_module.get_db() as conn:
        return {r["title"]: dict(r) for r in conn.execute("SELECT * FROM signals")}


def test_prune_stale_with_fixed_now(add_signal):
    add_signal(title="row0", published_at=(NOW - timedelta(hours=2)).isoformat())
    add_signal(title="row1", published_at=(NOW - timedelta(hours=47)).isoformat())
    add_signal(title="row2", published_at=(NOW - timedelta(hours=72)).isoformat())

    with db_module.get_db() as conn:
        removed = cleanup.prune_stale(conn, max_age_hours=48, now=NOW)
        conn.commit()
        remaining = {r["title"] for r in conn.execute("SELECT title FROM signals")}
    assert removed == 1
    assert remaining == {"row0", "row1"}


def test_retag_legacy_only_touches_general_rows(add_signal):
    add_signal(title="hacknews", domain="thehackernews.com", signal_type="general")
    add_signal(title="ethblog", domain="blog.ethereum.org", signal_type="general")
    add_signal(title="unknown", domain="unknown.example", signal_type="general")
    add_signal(title="already-sec", domain="github.com", signal_type="security")
    add_signal(title="already-eco", domain="openai.com", signal_type="ecosystem")

    with db_module.get_db() as conn:
        changed = cleanup.retag_legacy(conn)
        conn.commit()
        got = {r["title"]: r["signal_type"] for r in conn.execute("SELECT title, signal_type FROM signals")}
    assert changed == 2
    assert got == {
        "hacknews": "security",
        "ethblog": "ecosystem",
        "unknown": "general",
        "already-sec": "security",
        "already-eco": "ecosystem",
    }


def test_main_dry_run_does_not_change_db(add_signal, capsys):
    _seed(add_signal)
    before = _titles()
    rc = cleanup.main(["--max-age-hours", "48"])
    assert rc == 0
    assert _titles() == before
    out = capsys.readouterr().out
    assert "dry-run" in out
    assert "stale rows" in out


def test_main_apply_prunes_and_retags(add_signal, capsys):
    _seed(add_signal)
    rc = cleanup.main(["--apply", "--max-age-hours", "48"])
    assert rc == 0
    rows = _titles()
    assert "stale" not in rows
    assert len(rows) == 6
    assert rows["hacknews"]["signal_type"] == "security"
    assert rows["ethblog"]["signal_type"] == "ecosystem"
    assert rows["unknown"]["signal_type"] == "general"
    assert rows["already-sec"]["signal_type"] == "security"
    assert "applied:" in capsys.readouterr().out


def test_main_custom_max_age(add_signal):
    _seed(add_signal)
    rc = cleanup.main(["--apply", "--max-age-hours", "24"])
    assert rc == 0
    rows = _titles()
    # 47h and 72h rows are older than 24h and removed; fresh (2h/3h) remain
    assert "edge" not in rows and "stale" not in rows
    assert "fresh" in rows
    assert len(rows) == 5
