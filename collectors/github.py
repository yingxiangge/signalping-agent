"""GitHub public releases and security advisories collector.

Uses only public, unauthenticated endpoints (rate limit: 60 req/hr).
No GITHUB_TOKEN required for releases; advisories use the public GraphQL
endpoint which allows unauthenticated queries at 60 req/hr.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from .base import registered_domain, safe_get, utcnow_iso

logger = logging.getLogger("signalping.collector.github")

# Repos to watch for releases (Tier 1 official)
RELEASE_REPOS = [
    "ethereum/go-ethereum",
    "solana-labs/solana",
    "Uniswap/v3-core",
    "bitcoin/bitcoin",
    "OpenAI/openai-python",
]

ADVISORY_ECOSYSTEMS = ["npm", "pip", "rust-crate"]


def _parse_iso(s: str | None) -> str:
    if not s:
        return utcnow_iso()
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).isoformat()
    except Exception:
        return utcnow_iso()


def collect_github(keyword: str) -> list[dict]:
    """Collect GitHub releases and advisories relevant to keyword."""
    items: list[dict] = []
    kw = keyword.lower()

    # 1. Releases for matched repos
    for repo in RELEASE_REPOS:
        if not any(part in kw for part in repo.lower().split("/")):
            continue
        url = f"https://api.github.com/repos/{repo}/releases?per_page=5"
        resp = safe_get(url, headers={"Accept": "application/vnd.github+json"})
        if resp is None:
            continue
        try:
            for rel in resp.json():
                if not isinstance(rel, dict):
                    continue
                items.append({
                    "title": f"[{repo}] {rel.get('name') or rel.get('tag_name', '')}",
                    "url": rel.get("html_url", ""),
                    "domain": "github.com",
                    "source_tier": 1,
                    "published_at": _parse_iso(rel.get("published_at")),
                    "collected_at": utcnow_iso(),
                    "raw_text": (rel.get("body") or "")[:500],
                    "signal_type": "ecosystem",
                })
        except Exception as e:
            logger.warning("failed parsing releases for %s: %s", repo, e)

    # 2. GitHub Advisory Database (public REST endpoint)
    adv_url = f"https://api.github.com/advisories?per_page=10&type=reviewed"
    resp = safe_get(adv_url, headers={"Accept": "application/vnd.github+json"})
    if resp is not None:
        try:
            for adv in resp.json():
                if not isinstance(adv, dict):
                    continue
                summary = (adv.get("summary") or "").lower()
                affected = " ".join(
                    p.get("package", {}).get("name", "")
                    for v in adv.get("vulnerabilities", [])
                    for p in [v] if isinstance(v, dict)
                ).lower()
                if kw not in summary and kw not in affected:
                    continue
                items.append({
                    "title": f"[GHSA] {adv.get('summary', '')}",
                    "url": adv.get("html_url", f"https://github.com/advisories/{adv.get('ghsa_id','')}"),
                    "domain": "github.com",
                    "source_tier": 2,
                    "published_at": _parse_iso(adv.get("published_at")),
                    "collected_at": utcnow_iso(),
                    "raw_text": (adv.get("description") or "")[:500],
                    "signal_type": "security",
                })
        except Exception as e:
            logger.warning("failed parsing advisories: %s", e)

    return items
