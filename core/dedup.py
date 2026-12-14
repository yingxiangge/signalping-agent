"""URL normalisation and cross-source deduplication.

Rules
-----
1. Canonical URL: strip utm_* / ref / source / fbclid params, strip trailing
   slash, lowercase scheme+host, drop www., sort remaining params.
2. Domain dedup: given a set of items for the same event, items from the same
   registered domain are considered syndicated copies; only the first
   (earliest published_at) is kept.
3. Fuzzy title dedup (rapidfuzz): items with title similarity >= TITLE_SIM_THRESHOLD
   from *different* domains are flagged as corroborated rather than dupes —
   independent corroboration is a positive signal.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

try:
    from rapidfuzz import fuzz  # type: ignore
    _RAPIDFUZZ = True
except ImportError:
    _RAPIDFUZZ = False

TITLE_SIM_THRESHOLD = 80  # treat titles as "same event" above this

_STRIP_PARAMS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "ref", "source", "fbclid", "gclid", "mc_cid", "mc_eid", "yclid",
})


def canonical_url(url: str) -> str:
    """Normalise a URL for deduplication purposes."""
    try:
        p = urlparse(url.strip())
        scheme = p.scheme.lower()
        host = p.netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        qs = {
            k: v
            for k, v in parse_qs(p.query, keep_blank_values=False).items()
            if k.lower() not in _STRIP_PARAMS
        }
        clean_query = urlencode(sorted(qs.items()), doseq=True)
        path = p.path.rstrip("/") or "/"
        return urlunparse((scheme, host, path, "", clean_query, ""))
    except Exception:
        return url


def registered_domain(url: str) -> str:
    """Return eTLD+1 approximation (good enough for dedup without tldextract)."""
    try:
        host = urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        parts = host.split(".")
        return ".".join(parts[-2:]) if len(parts) >= 2 else host
    except Exception:
        return url


def _title_sim(a: str, b: str) -> float:
    if not _RAPIDFUZZ:
        # Simple fallback: word overlap ratio
        wa = set(re.sub(r"[^\w\s]", "", a.lower()).split())
        wb = set(re.sub(r"[^\w\s]", "", b.lower()).split())
        if not wa and not wb:
            return 100.0
        if not wa or not wb:
            return 0.0
        return 100.0 * len(wa & wb) / max(len(wa), len(wb))
    return fuzz.token_sort_ratio(a, b)


def dedup_items(items: list[dict]) -> tuple[list[dict], int]:
    """Deduplicate a list of signal dicts (must have url, title, domain keys).

    Returns (deduplicated_items, removed_count).
    Same-domain duplicates are dropped; cross-domain near-duplicates are kept
    but their corroboration_count is updated.
    """
    seen_urls: dict[str, dict] = {}     # canonical_url -> item
    seen_domains: dict[str, str] = {}   # domain -> canonical_url first seen
    result: list[dict] = []
    removed = 0

    for item in items:
        url = canonical_url(item.get("url", ""))
        domain = registered_domain(url)
        title = item.get("title", "")

        # Exact URL deduplicate
        if url in seen_urls:
            removed += 1
            continue

        # Same-domain syndication: check if same domain already has a near-duplicate title
        if domain in seen_domains:
            existing = seen_urls[seen_domains[domain]]
            if _title_sim(title, existing.get("title", "")) >= TITLE_SIM_THRESHOLD:
                removed += 1
                continue

        # Cross-domain corroboration: scan existing items for same event
        for existing_url, existing_item in seen_urls.items():
            if registered_domain(existing_url) != domain:
                if _title_sim(title, existing_item.get("title", "")) >= TITLE_SIM_THRESHOLD:
                    # Different domain, same event → increment corroboration
                    existing_item["corroboration_count"] = existing_item.get("corroboration_count", 1) + 1
                    break

        item = dict(item)  # shallow copy
        item.setdefault("corroboration_count", 1)
        seen_urls[url] = item
        if domain not in seen_domains:
            seen_domains[domain] = url
        result.append(item)

    return result, removed
