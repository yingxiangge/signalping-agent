"""Public-only read-only signal collectors.

Each collector:
- NEVER raises (returns empty list + logs warning on failure)
- Uses a 5-second per-source timeout
- Accepts no credentials (public APIs / open RSS only)
- Returns list[dict] with keys: title, url, domain, source_tier,
  published_at (ISO-8601 UTC str), raw_text, signal_type
"""
from .github import collect_github
from .rss import collect_rss
from .nvd import collect_nvd

__all__ = ["collect_github", "collect_rss", "collect_nvd"]
