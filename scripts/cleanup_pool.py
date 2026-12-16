"""Pool maintenance: prune stale signals and backfill legacy signal_type values.

Usage (dry-run by default; pass --apply to commit):
    python scripts/cleanup_pool.py
    python scripts/cleanup_pool.py --apply --max-age-hours 48
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.db import get_db, init_db  # noqa: E402

# Domains whose legacy rows may still carry the default 'general' signal_type
# (collected before the Day 3 RSS feed tagging fix).
SECURITY_DOMAINS = ("thehackernews.com", "darkreading.com", "nvd.nist.gov")
ECOSYSTEM_DOMAINS = (
    "blog.ethereum.org",
    "ethereum.org",
    "solana.com",
    "openai.com",
    "binance.com",
    "github.com",
)


def prune_stale(conn, *, max_age_hours: int = 48, now: datetime | None = None) -> int:
    """Delete signals published more than max_age_hours ago. Returns rows removed."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=max_age_hours)).isoformat()
    cur = conn.execute(
        "DELETE FROM signals WHERE datetime(published_at) < datetime(?)",
        (cutoff,),
    )
    return cur.rowcount


def retag_legacy(conn) -> int:
    """Backfill signal_type for legacy rows still marked 'general'. Returns rows updated."""
    changed = 0
    for domain in SECURITY_DOMAINS:
        cur = conn.execute(
            "UPDATE signals SET signal_type = 'security' "
            "WHERE signal_type = 'general' AND domain = ?",
            (domain,),
        )
        changed += cur.rowcount
    for domain in ECOSYSTEM_DOMAINS:
        cur = conn.execute(
            "UPDATE signals SET signal_type = 'ecosystem' "
            "WHERE signal_type = 'general' AND domain = ?",
            (domain,),
        )
        changed += cur.rowcount
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Prune stale signals and backfill legacy signal_type values"
    )
    parser.add_argument("--apply", action="store_true", help="commit changes (default: dry-run)")
    parser.add_argument("--max-age-hours", type=int, default=48)
    args = parser.parse_args(argv)

    init_db()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=args.max_age_hours)).isoformat()
    with get_db() as conn:
        stale = conn.execute(
            "SELECT COUNT(*) FROM signals WHERE datetime(published_at) < datetime(?)",
            (cutoff,),
        ).fetchone()[0]
        retag_candidates = sum(
            conn.execute(
                "SELECT COUNT(*) FROM signals WHERE signal_type = 'general' AND domain = ?",
                (domain,),
            ).fetchone()[0]
            for domain in SECURITY_DOMAINS + ECOSYSTEM_DOMAINS
        )
        print(f"stale rows (published > {args.max_age_hours}h ago): {stale}")
        print(f"legacy 'general' rows matching known domains: {retag_candidates}")
        if not args.apply:
            print("dry-run: no changes committed (pass --apply to commit)")
            return 0
        removed = prune_stale(conn, max_age_hours=args.max_age_hours)
        retagged = retag_legacy(conn)
        conn.commit()
        remaining = conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
        print(f"applied: pruned={removed} retagged={retagged} remaining={remaining}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
