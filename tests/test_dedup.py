"""Tests for dedup corroboration + scheduler persistence (Day 2 leftover fix)."""
from __future__ import annotations

from datetime import datetime, timezone

from core import db as db_module
from core import scheduler as scheduler_module
from core.dedup import dedup_items


def _item(url: str, title: str, **extra) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "title": title,
        "url": url,
        "domain": url.split("/")[2],
        "source_tier": 2,
        "published_at": now,
        "collected_at": now,
        "raw_text": "raw",
        "signal_type": "general",
        **extra,
    }


def test_dedup_counts_cross_domain_corroboration_and_drops_same_domain():
    items = [
        _item("https://a.example/story", "Ethereum Pectra upgrade activates on mainnet"),
        _item("https://a.example/story-copy", "Ethereum Pectra upgrade activates on mainnet"),  # same domain
        _item("https://b.example/post", "Ethereum Pectra upgrade activates on mainnet"),
        _item("https://c.example/news", "Ethereum Pectra upgrade activates on mainnet"),
        _item("https://d.example/unrelated", "Completely different topic about Solana fees"),
    ]
    deduped, removed = dedup_items(items)
    assert removed == 1
    titles = {d["url"]: d["corroboration_count"] for d in deduped}
    assert titles["https://a.example/story"] == 3
    assert titles["https://d.example/unrelated"] == 1
    assert len(deduped) == 4


def test_collect_keyword_persists_corroboration_count(monkeypatch):
    now = datetime.now(timezone.utc).isoformat()
    fake_items = [
        _item("https://a.example/eth", "Ethereum network upgrade live", source_tier=1,
              published_at=now, collected_at=now, signal_type="ecosystem"),
        _item("https://b.example/eth", "Ethereum network upgrade live", source_tier=2,
              published_at=now, collected_at=now, signal_type="general"),
    ]
    monkeypatch.setattr(scheduler_module, "collect_github", lambda kw: list(fake_items))
    monkeypatch.setattr(scheduler_module, "collect_rss", lambda kw: [])
    monkeypatch.setattr(scheduler_module, "collect_nvd", lambda kw: [])

    scheduler_module.collect_keyword("Ethereum")

    with db_module.get_db() as conn:
        rows = conn.execute("SELECT * FROM signals WHERE keyword='ethereum'").fetchall()
    # cross-domain near-duplicates are both kept; the first one carries the
    # corroboration count, and that count must survive persistence.
    assert len(rows) == 2
    by_domain = {r["domain"]: r for r in rows}
    assert by_domain["a.example"]["corroboration_count"] == 2
    assert by_domain["a.example"]["source_tier"] == 1
    assert by_domain["a.example"]["signal_type"] == "ecosystem"
    assert by_domain["b.example"]["corroboration_count"] == 1


def test_collect_keyword_survives_collector_exception(monkeypatch):
    def boom(kw):
        raise RuntimeError("collector exploded")

    monkeypatch.setattr(scheduler_module, "collect_github", boom)
    monkeypatch.setattr(scheduler_module, "collect_rss", lambda kw: [])
    monkeypatch.setattr(scheduler_module, "collect_nvd", lambda kw: [])
    # must not raise; returns without inserting anything
    scheduler_module.collect_keyword("Ethereum")
    with db_module.get_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == 0
