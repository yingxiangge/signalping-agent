"""Query service: brief building, detail lookup, anonymized stats.

Sits between the SQLite pool / on-demand collectors and both surfaces
(FastAPI + uAgent chat handler). All functions are synchronous and safe to
call from FastAPI sync endpoints or the uAgent event loop (short DB reads).
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from core.db import get_db, init_db, query_signals
from core.score import parse_dt, score_signal
from core.urls import clean_url

logger = logging.getLogger("signalping.query")

DEFAULT_LIMIT = 5
MAX_LIMIT = 10
DEFAULT_MAX_AGE_HOURS = 48
COLD_QUERY_COOLDOWN_SECONDS = 300

# keyword -> monotonic timestamp of last on-demand collection attempt
_cold_attempts: dict[str, float] = {}


def normalize_keyword(keyword: str) -> str:
    return " ".join((keyword or "").strip().lower().split())


def _cold_collect(keyword: str, *, now_monotonic: float | None = None) -> bool:
    """Attempt an on-demand collection for a cold keyword (cooldown-guarded)."""
    now_monotonic = time.monotonic() if now_monotonic is None else now_monotonic
    last = _cold_attempts.get(keyword)
    if last is not None and now_monotonic - last < COLD_QUERY_COOLDOWN_SECONDS:
        logger.info("cold query cooldown active for %r", keyword)
        return False
    _cold_attempts[keyword] = now_monotonic
    from core.scheduler import collect_keyword  # local import avoids cycle

    try:
        collect_keyword(keyword)
    except Exception as e:  # collectors are supposed to swallow their own errors
        logger.warning("cold collection failed for %r: %s", keyword, e)
        return True
    logger.info("cold collection attempted for %r", keyword)
    return True


def _build_item(row: Any, *, now: datetime | None = None) -> dict:
    d = dict(row)
    sc = score_signal(d, now=now)
    return {
        "id": d["id"],
        "keyword": d["keyword"],
        "title": d["title"],
        "url": clean_url(d["url"]),
        "domain": d["domain"],
        "source_tier": d["source_tier"],
        "published_at": d["published_at"],
        "signal_type": d.get("signal_type", "general"),
        "corroboration_count": d.get("corroboration_count", 1),
        "score": sc["total"],
        "score_dimensions": sc["dimensions"],
        "age_hours": sc["age_hours"],
        "detail_path": f"/b/{d['id']}",
    }


def get_brief(
    keyword: str,
    *,
    limit: int = DEFAULT_LIMIT,
    max_age_hours: int = DEFAULT_MAX_AGE_HOURS,
    allow_cold_fallback: bool = True,
    now: datetime | None = None,
) -> dict:
    """Return a ranked brief (top signals with 3-dimension scores) for a keyword."""
    kw = normalize_keyword(keyword)
    if not kw:
        raise ValueError("keyword is required")
    limit = max(1, min(int(limit), MAX_LIMIT))
    now = now or datetime.now(timezone.utc)
    init_db()

    def _fetch() -> list[Any]:
        with get_db() as conn:
            return query_signals(conn, kw, max_age_hours=max_age_hours, limit=100, now=now)

    rows = _fetch()
    cold_fallback = False
    if not rows and allow_cold_fallback:
        cold_fallback = _cold_collect(kw)
        if cold_fallback:
            rows = _fetch()

    items = [_build_item(r, now=now) for r in rows]
    items.sort(
        key=lambda x: (x["score"], parse_dt(x["published_at"]).timestamp()),
        reverse=True,
    )
    top = items[:limit]
    return {
        "keyword": kw,
        "count": len(top),
        "total_matched": len(items),
        "window_hours": max_age_hours,
        "cold_fallback": cold_fallback,
        "generated_at": now.isoformat(),
        "signals": top,
    }


def get_signal(signal_id_value: str, *, now: datetime | None = None) -> dict | None:
    """Return full detail for one signal (with score breakdown), or None."""
    init_db()
    with get_db() as conn:
        row = conn.execute("SELECT * FROM signals WHERE id = ?", (signal_id_value,)).fetchone()
    if row is None:
        return None
    item = _build_item(row, now=now)
    d = dict(row)
    item["raw_text"] = d.get("raw_text") or ""
    item["collected_at"] = d.get("collected_at")
    return item


def list_keywords() -> list[str]:
    """Return distinct keywords currently present in the pool."""
    init_db()
    with get_db() as conn:
        return [r[0] for r in conn.execute("SELECT DISTINCT keyword FROM signals ORDER BY keyword")]


def get_stats() -> dict:
    """Anonymized aggregate stats (no session ids, notes or raw payloads)."""
    init_db()
    with get_db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
        by_keyword = {
            r["keyword"]: r["c"]
            for r in conn.execute(
                "SELECT keyword, COUNT(*) AS c FROM signals GROUP BY keyword ORDER BY c DESC, keyword ASC"
            )
        }
        by_tier = {
            str(r["source_tier"]): r["c"]
            for r in conn.execute(
                "SELECT source_tier, COUNT(*) AS c FROM signals GROUP BY source_tier ORDER BY source_tier ASC"
            )
        }
        by_type = {
            r["signal_type"]: r["c"]
            for r in conn.execute(
                "SELECT signal_type, COUNT(*) AS c FROM signals GROUP BY signal_type ORDER BY c DESC"
            )
        }
        latest_collected = conn.execute("SELECT MAX(collected_at) FROM signals").fetchone()[0]
        latest_published = conn.execute("SELECT MAX(published_at) FROM signals").fetchone()[0]
        feedback_count = conn.execute("SELECT COUNT(*) FROM user_feedback").fetchone()[0]
    return {
        "total_signals": total,
        "by_keyword": by_keyword,
        "by_source_tier": by_tier,
        "by_signal_type": by_type,
        "latest_collected_at": latest_collected,
        "latest_published_at": latest_published,
        "feedback_count": feedback_count,
    }


def get_frontpage(
    *,
    limit: int = 8,
    max_age_hours: int = DEFAULT_MAX_AGE_HOURS,
    now: datetime | None = None,
) -> dict:
    """Top scored signals across all keywords in the window (for the landing page)."""
    init_db()
    now = now or datetime.now(timezone.utc)
    limit = max(1, min(int(limit), 20))
    cutoff = (now - timedelta(hours=max_age_hours)).isoformat()
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM signals
            WHERE datetime(published_at) >= datetime(?)
            ORDER BY published_at DESC
            LIMIT 300
            """,
            (cutoff,),
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
        keyword_rows = conn.execute(
            "SELECT keyword, COUNT(*) AS c FROM signals GROUP BY keyword ORDER BY c DESC, keyword ASC"
        ).fetchall()
        last_collected = conn.execute("SELECT MAX(collected_at) FROM signals").fetchone()[0]
    items = [_build_item(r, now=now) for r in rows]
    items.sort(key=lambda x: (x["score"], parse_dt(x["published_at"]).timestamp()), reverse=True)
    top = items[:limit]
    return {
        "window_hours": max_age_hours,
        "total_in_window": len(items),
        "count": len(top),
        "signals": top,
        "keywords": {r["keyword"]: r["c"] for r in keyword_rows},
        "total_signals": total,
        "latest_collected_at": last_collected,
        "generated_at": now.isoformat(),
    }


def _fmt_age(age_hours: float) -> str:
    if age_hours < 1:
        return "<1h ago"
    return f"{int(round(age_hours))}h ago"


def format_brief(brief: dict, *, max_items: int | None = None) -> str:
    """Render a brief dict as compact plain text for chat replies."""
    kw = brief.get("keyword", "")
    signals = brief.get("signals") or []
    if max_items is not None:
        signals = signals[:max_items]
    if not signals:
        return (
            f"No signals found for '{kw}' in the last {brief.get('window_hours', DEFAULT_MAX_AGE_HOURS)}h. "
            "Try a hot keyword such as Ethereum, Bitcoin, Solana, OpenAI or Binance."
        )
    lines = [
        f"SignalPing · {kw} — {len(signals)} signal(s) "
        f"(last {brief.get('window_hours', DEFAULT_MAX_AGE_HOURS)}h)"
    ]
    for i, s in enumerate(signals, 1):
        corroboration = int(s.get("corroboration_count", 1))
        corroboration_txt = f"{corroboration} sources" if corroboration > 1 else "1 source"
        lines.append(
            f"{i}. [{s['score']}] {s['title']}\n"
            f"   {s['domain']} · tier {s['source_tier']} · {_fmt_age(s.get('age_hours', 0))} · "
            f"{s.get('signal_type', 'general')} · {corroboration_txt}\n"
            f"   {s['url']}"
        )
    return "\n".join(lines)
