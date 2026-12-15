"""APScheduler-based background intelligence collector.

Runs every 20 minutes, pre-fills the SQLite pool for the 5 hot keywords.
Failures are logged at WARNING level and never crash the main process.
"""
from __future__ import annotations

import logging
from datetime import timezone, datetime

from apscheduler.schedulers.background import BackgroundScheduler

from core.db import get_db, init_db, signal_id, upsert_signal
from core.dedup import canonical_url, dedup_items, registered_domain
from collectors import collect_github, collect_rss, collect_nvd

logger = logging.getLogger("signalping.scheduler")

HOT_KEYWORDS = ["Uniswap", "Binance", "OpenAI", "Ethereum", "Solana"]
COLLECT_INTERVAL_MINUTES = 20


def collect_keyword(keyword: str) -> None:
    """Collect from all sources for one keyword, dedup, and persist to the pool."""
    items: list[dict] = []
    for fn in (collect_github, collect_rss, collect_nvd):
        try:
            items.extend(fn(keyword))
        except Exception as e:
            logger.warning("collector %s failed for %r: %s", fn.__name__, keyword, e)

    if not items:
        return

    deduped, removed = dedup_items(items)
    logger.info("keyword=%r raw=%d dedup_removed=%d inserting=%d", keyword, len(items), removed, len(deduped))

    inserted = 0
    with get_db() as conn:
        for item in deduped:
            if not item.get("url"):
                continue
            row = {
                "id": signal_id(canonical_url(item["url"])),
                "keyword": keyword.lower(),
                "title": item.get("title", "")[:400],
                "url": item["url"][:800],
                "domain": item.get("domain") or registered_domain(item["url"]),
                "source_tier": item.get("source_tier", 3),
                "published_at": item.get("published_at", datetime.now(timezone.utc).isoformat()),
                "collected_at": item.get("collected_at", datetime.now(timezone.utc).isoformat()),
                "raw_text": (item.get("raw_text") or "")[:1000],
                "signal_type": item.get("signal_type", "general"),
                "corroboration_count": int(item.get("corroboration_count", 1) or 1),
            }
            if upsert_signal(conn, row):
                inserted += 1
        conn.commit()
    logger.info("keyword=%r inserted=%d", keyword, inserted)


def run_collection_cycle() -> None:
    """Collect all hot keywords in one cycle."""
    logger.info("collection cycle started")
    for kw in HOT_KEYWORDS:
        try:
            collect_keyword(kw)
        except Exception as e:
            logger.warning("unexpected error collecting %r: %s", kw, e)
    logger.info("collection cycle done")


_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> BackgroundScheduler:
    """Start the background scheduler once per process (idempotent)."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return _scheduler
    init_db()
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        run_collection_cycle,
        "interval",
        minutes=COLLECT_INTERVAL_MINUTES,
        id="collect_all",
        replace_existing=True,
    )
    # Fire immediately on startup too
    scheduler.add_job(run_collection_cycle, "date", id="collect_startup", replace_existing=True)
    scheduler.start()
    _scheduler = scheduler
    logger.info("scheduler started, interval=%dm", COLLECT_INTERVAL_MINUTES)
    return scheduler


def stop_scheduler() -> None:
    """Shut down the scheduler if it is running."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("scheduler stopped")
    _scheduler = None
