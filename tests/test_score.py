"""Tests for the 3-dimension Signal Quality Score."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.db import get_db
from core.score import (
    parse_dt,
    score_corroboration,
    score_signal,
    score_source_quality,
    score_timeliness,
)

NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)


def test_source_quality_tiers():
    assert score_source_quality(1) == 100.0
    assert score_source_quality(2) == 70.0
    assert score_source_quality(3) == 40.0
    assert score_source_quality(99) == 40.0
    assert score_source_quality(None) == 40.0
    assert score_source_quality("2") == 70.0


def test_corroboration_scaling():
    assert score_corroboration(1) == 50.0
    assert score_corroboration(2) == 75.0
    assert score_corroboration(3) == 100.0
    assert score_corroboration(7) == 100.0
    assert score_corroboration(None) == 50.0
    assert score_corroboration(0) == 50.0


def test_timeliness_decay_boundaries():
    def at(hours_ago: float) -> float:
        return score_timeliness((NOW - timedelta(hours=hours_ago)).isoformat(), now=NOW)[0]

    assert at(0) == 100.0
    assert at(24) == 60.0
    assert at(48) == 20.0
    assert at(60) == 0.0
    assert at(100) == 0.0


def test_timeliness_future_timestamp_clamped_to_100():
    score, age = score_timeliness((NOW + timedelta(hours=3)).isoformat(), now=NOW)
    assert score == 100.0
    assert age == 0.0


def test_total_is_weighted_half_up():
    # tier 1 -> 100, 2 sources -> 75, fresh (0h) -> 100
    # 0.40*100 + 0.35*75 + 0.25*100 = 91.25 -> half-up 91.3
    sig = {
        "source_tier": 1,
        "corroboration_count": 2,
        "published_at": NOW.isoformat(),
    }
    result = score_signal(sig, now=NOW)
    assert result["total"] == 91.3
    assert result["dimensions"] == {
        "source_quality": 100.0,
        "corroboration": 75.0,
        "timeliness": 100.0,
    }
    assert result["age_hours"] == 0.0


def test_total_low_end():
    sig = {
        "source_tier": 3,  # 40
        "corroboration_count": 1,  # 50
        "published_at": (NOW - timedelta(hours=48)).isoformat(),  # 20
    }
    # 16 + 17.5 + 5 = 38.5
    result = score_signal(sig, now=NOW)
    assert result["total"] == 38.5


def test_score_accepts_sqlite_row(add_signal):
    row = add_signal(
        source_tier=1,
        corroboration_count=3,
        published_at=NOW.isoformat(),
        signal_type="ecosystem",
    )
    with get_db() as conn:
        db_row = conn.execute("SELECT * FROM signals WHERE id = ?", (row["id"],)).fetchone()
    result = score_signal(db_row, now=NOW)
    assert result["total"] == 100.0


def test_parse_dt_variants():
    assert parse_dt("2026-12-15T12:00:00Z") == NOW
    assert parse_dt("2026-12-15T12:00:00+00:00") == NOW
    assert parse_dt("2026-12-15T20:00:00+08:00") == NOW
    # naive timestamps are treated as UTC
    assert parse_dt("2026-12-15T12:00:00") == NOW
    assert parse_dt(NOW) == NOW
    # corrupt values fall back to epoch instead of raising
    assert parse_dt("not-a-date").year == 1970
    assert parse_dt(None).year == 1970


@pytest.mark.parametrize("missing", [{}, {"source_tier": None, "corroboration_count": None}])
def test_missing_fields_have_defaults(missing):
    sig = {"published_at": NOW.isoformat(), **missing}
    result = score_signal(sig, now=NOW)
    assert 0 <= result["total"] <= 100
