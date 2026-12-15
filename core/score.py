"""3-dimension Signal Quality Score.

Every signal is scored on three independent 0-100 dimensions:

1. Source quality (weight 0.40)
   - tier 1 (official first-party release notes / advisories) -> 100
   - tier 2 (authoritative security / ecosystem sources)      -> 70
   - tier 3 (community / aggregators)                         -> 40

2. Independent corroboration (weight 0.35)
   - 1 domain reporting the event  -> 50
   - +25 for every additional independent cross-domain source, capped at 100
     (1 -> 50, 2 -> 75, 3+ -> 100)

3. Timeliness (weight 0.25)
   - linear decay across the 48h intelligence window:
     0h -> 100, 24h -> 60, 48h -> 20, >= 60h -> 0

total = round(0.40 * source + 0.35 * corroboration + 0.25 * timeliness, 1)
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

logger = logging.getLogger("signalping.score")

WEIGHTS = {
    "source_quality": 0.40,
    "corroboration": 0.35,
    "timeliness": 0.25,
}

SOURCE_TIER_SCORE = {1: 100.0, 2: 70.0, 3: 40.0}
DEFAULT_TIER_SCORE = 40.0

CORROBORATION_BASE = 50.0
CORROBORATION_STEP = 25.0

WINDOW_HOURS = 48.0
TIMELINESS_MAX_SCORE = 100.0
TIMELINESS_DECAY = 80.0  # 48h -> 20, 60h -> 0


def _field(signal: Any, key: str, default: Any = None) -> Any:
    """Read a field from a dict or sqlite3.Row."""
    try:
        value = signal[key]
    except (KeyError, IndexError):
        return default
    return default if value is None else value


def parse_dt(value: Any) -> datetime:
    """Parse an ISO-8601 timestamp into an aware UTC datetime.

    Invalid values fall back to the Unix epoch (and log a warning) so corrupt
    rows never receive a fresh-timestamp boost.
    """
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            logger.warning("invalid timestamp %r; treating as epoch", value)
            return datetime.fromtimestamp(0, tz=timezone.utc)
    else:
        logger.warning("missing timestamp %r; treating as epoch", value)
        return datetime.fromtimestamp(0, tz=timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def score_source_quality(source_tier: Any) -> float:
    try:
        tier = int(source_tier)
    except (TypeError, ValueError):
        tier = 3
    return SOURCE_TIER_SCORE.get(tier, DEFAULT_TIER_SCORE)


def score_corroboration(corroboration_count: Any) -> float:
    try:
        count = int(corroboration_count)
    except (TypeError, ValueError):
        count = 1
    count = max(1, count)
    return min(100.0, CORROBORATION_BASE + CORROBORATION_STEP * (count - 1))


def score_timeliness(published_at: Any, *, now: datetime | None = None) -> tuple[float, float]:
    """Return (timeliness_score, age_hours)."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    age_hours = max(0.0, (now - parse_dt(published_at)).total_seconds() / 3600.0)
    score = TIMELINESS_MAX_SCORE - (age_hours / WINDOW_HOURS) * TIMELINESS_DECAY
    return max(0.0, min(100.0, score)), age_hours


def score_signal(signal: Any, *, now: datetime | None = None) -> dict:
    """Compute the 3-dimension score for a signal dict or sqlite3.Row."""
    source = score_source_quality(_field(signal, "source_tier", 3))
    corroboration = score_corroboration(_field(signal, "corroboration_count", 1))
    timeliness, age_hours = score_timeliness(_field(signal, "published_at"), now=now)

    total = (
        WEIGHTS["source_quality"] * source
        + WEIGHTS["corroboration"] * corroboration
        + WEIGHTS["timeliness"] * timeliness
    )
    total = float(Decimal(str(total)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    return {
        "total": total,
        "dimensions": {
            "source_quality": round(source, 1),
            "corroboration": round(corroboration, 1),
            "timeliness": round(timeliness, 1),
        },
        "age_hours": round(age_hours, 2),
    }
