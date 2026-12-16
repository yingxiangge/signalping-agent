"""Tests for core.query: ranking, cold fallback, detail, stats, formatting."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

import pytest

from core import db as db_module
from core import query as query_module
from core import scheduler as scheduler_module

NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)


def test_brief_ranks_by_score_and_respects_limit(add_signal):
    add_signal(keyword="ethereum", title="weak", source_tier=3, corroboration_count=1,
               published_at=(NOW - timedelta(hours=40)).isoformat())
    add_signal(keyword="ethereum", title="strong", source_tier=1, corroboration_count=3,
               published_at=NOW.isoformat())
    add_signal(keyword="ethereum", title="medium", source_tier=2, corroboration_count=2,
               published_at=(NOW - timedelta(hours=6)).isoformat())

    brief = query_module.get_brief("Ethereum", limit=2, allow_cold_fallback=False, now=NOW)
    assert brief["keyword"] == "ethereum"
    assert brief["count"] == 2
    assert brief["total_matched"] == 3
    assert [s["title"] for s in brief["signals"]] == ["strong", "medium"]
    top = brief["signals"][0]
    assert top["score"] == 100.0
    assert top["detail_path"] == f"/b/{top['id']}"
    assert set(top["score_dimensions"]) == {"source_quality", "corroboration", "timeliness"}


def test_brief_empty_keyword_raises():
    with pytest.raises(ValueError):
        query_module.get_brief("   ", allow_cold_fallback=False)


def test_brief_excludes_stale_rows(add_signal):
    add_signal(keyword="ethereum", title="old", published_at=(NOW - timedelta(hours=50)).isoformat())
    add_signal(keyword="ethereum", title="fresh", published_at=(NOW - timedelta(hours=5)).isoformat())
    brief = query_module.get_brief("ethereum", allow_cold_fallback=False, now=NOW)
    assert [s["title"] for s in brief["signals"]] == ["fresh"]


def test_cold_fallback_collects_once_then_cooldown(monkeypatch, add_signal):
    calls = []

    def fake_collect(keyword):
        calls.append(keyword)
        if keyword == "arbitrum":
            add_signal(keyword="arbitrum", title="Arbitrum upgrade", published_at=NOW.isoformat())

    monkeypatch.setattr(scheduler_module, "collect_keyword", fake_collect)

    # 1) cold keyword gets collected on demand and returned
    brief = query_module.get_brief("Arbitrum", allow_cold_fallback=True, now=NOW)
    assert brief["cold_fallback"] is True
    assert [s["title"] for s in brief["signals"]] == ["Arbitrum upgrade"]
    assert calls == ["arbitrum"]

    # 2) unknown keyword: attempt once, then cooldown blocks immediate retry
    b1 = query_module.get_brief("nokw", allow_cold_fallback=True, now=NOW)
    b2 = query_module.get_brief("nokw", allow_cold_fallback=True, now=NOW)
    assert b1["cold_fallback"] is True and b1["count"] == 0
    assert b2["cold_fallback"] is False
    assert calls == ["arbitrum", "nokw"]

    # 3) after cooldown expires, a new attempt is allowed
    query_module._cold_attempts["nokw"] = time.monotonic() - (query_module.COLD_QUERY_COOLDOWN_SECONDS + 1)
    b3 = query_module.get_brief("nokw", allow_cold_fallback=True, now=NOW)
    assert b3["cold_fallback"] is True
    assert calls == ["arbitrum", "nokw", "nokw"]


def test_cold_fallback_disabled_never_collects(monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler_module, "collect_keyword", lambda kw: calls.append(kw))
    brief = query_module.get_brief("arbitrum", allow_cold_fallback=False, now=NOW)
    assert brief["count"] == 0
    assert brief["cold_fallback"] is False
    assert calls == []


def test_cold_fallback_logs_and_survives_collector_failure(monkeypatch, caplog):
    def boom(keyword):
        raise RuntimeError("network down")

    monkeypatch.setattr(scheduler_module, "collect_keyword", boom)
    with caplog.at_level(logging.WARNING, logger="signalping.query"):
        brief = query_module.get_brief("arbitrum", allow_cold_fallback=True, now=NOW)
    assert brief["count"] == 0
    assert brief["cold_fallback"] is True
    assert any("cold collection failed" in rec.message for rec in caplog.records)


def test_get_signal_detail_and_missing(add_signal):
    row = add_signal(keyword="ethereum", title="Detail me", raw_text="full body")
    got = query_module.get_signal(row["id"], now=NOW)
    assert got is not None
    assert got["title"] == "Detail me"
    assert got["raw_text"] == "full body"
    assert "score_dimensions" in got
    assert query_module.get_signal("does-not-exist") is None


def test_stats_are_anonymized(add_signal):
    add_signal(keyword="ethereum", source_tier=1, signal_type="ecosystem")
    add_signal(keyword="ethereum", source_tier=2, signal_type="security")
    add_signal(keyword="solana", source_tier=3, signal_type="general")
    with db_module.get_db() as conn:
        db_module.insert_feedback(conn, session_id="secret-session-id", rating=5, note="private note")

    stats = query_module.get_stats()
    assert stats["total_signals"] == 3
    assert stats["by_keyword"] == {"ethereum": 2, "solana": 1}
    assert stats["by_source_tier"] == {"1": 1, "2": 1, "3": 1}
    assert stats["by_signal_type"] == {"ecosystem": 1, "security": 1, "general": 1}
    assert stats["feedback_count"] == 1
    flat = str(stats)
    assert "secret-session-id" not in flat
    assert "private note" not in flat


def test_format_brief_text():
    brief = {
        "keyword": "ethereum",
        "window_hours": 48,
        "signals": [
            {
                "title": "Ethereum upgrade live",
                "url": "https://a.example/eth",
                "domain": "a.example",
                "source_tier": 1,
                "signal_type": "ecosystem",
                "corroboration_count": 2,
                "score": 91.3,
                "age_hours": 0.5,
            }
        ],
    }
    text = query_module.format_brief(brief)
    assert "SignalPing · ethereum — 1 signal(s)" in text
    assert "[91.3] Ethereum upgrade live" in text
    assert "2 sources" in text
    assert "https://a.example/eth" in text
    assert "<1h ago" in text


def test_get_frontpage_ranks_across_keywords_and_reports_counts(add_signal):
    add_signal(keyword="ethereum", title="Eth strong", source_tier=1, corroboration_count=3,
               published_at=NOW.isoformat())
    add_signal(keyword="solana", title="Sol strong", source_tier=2, corroboration_count=2,
               published_at=(NOW - timedelta(hours=2)).isoformat())
    add_signal(keyword="ethereum", title="Eth weak", source_tier=3, corroboration_count=1,
               published_at=(NOW - timedelta(hours=30)).isoformat())
    add_signal(keyword="ethereum", title="Eth stale", source_tier=1, corroboration_count=3,
               published_at=(NOW - timedelta(hours=60)).isoformat())

    front = query_module.get_frontpage(limit=2, now=NOW)
    assert [s["title"] for s in front["signals"]] == ["Eth strong", "Sol strong"]
    assert front["count"] == 2
    assert front["total_in_window"] == 3
    assert front["total_signals"] == 4
    assert front["keywords"] == {"ethereum": 3, "solana": 1}
    assert front["window_hours"] == 48
    assert front["latest_collected_at"]


def test_get_frontpage_empty_pool():
    front = query_module.get_frontpage(now=NOW)
    assert front["signals"] == []
    assert front["count"] == 0
    assert front["total_signals"] == 0
    assert front["keywords"] == {}


def test_format_brief_empty():
    text = query_module.format_brief({"keyword": "nokw", "window_hours": 48, "signals": []})
    assert "No signals found for 'nokw'" in text
