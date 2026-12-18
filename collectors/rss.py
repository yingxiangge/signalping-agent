"""RSS/Atom collector for security and ecosystem feeds.

Tier mapping:
  1 = official project status pages / release notes
  2 = authoritative security (US-CERT, security blogs)
  3 = aggregators / community
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET

from core.urls import clean_url

from .base import registered_domain, safe_get, utcnow_iso

logger = logging.getLogger("signalping.collector.rss")

FEEDS: list[dict] = [
    # Tier-1 official
    {"url": "https://blog.ethereum.org/feed.xml", "tier": 1, "keywords": ["ethereum", "eth"], "signal_type": "ecosystem"},
    {"url": "https://solana.com/news/rss", "tier": 1, "keywords": ["solana", "sol"], "signal_type": "ecosystem"},
    # Tier-2 security
    {"url": "https://feeds.feedburner.com/TheHackersNews", "tier": 2, "keywords": [], "signal_type": "security"},
    {"url": "https://www.darkreading.com/rss.xml", "tier": 2, "keywords": [], "signal_type": "security"},
    # Tier-2 ecosystem tech
    {"url": "https://openai.com/news/rss", "tier": 2, "keywords": ["openai"], "signal_type": "ecosystem"},
    {"url": "https://binance.com/en/rss/news", "tier": 2, "keywords": ["binance"], "signal_type": "ecosystem"},
    # Tier-3 aggregators
    {"url": "https://hnrss.org/frontpage", "tier": 3, "keywords": [], "signal_type": "general"},
    {"url": "https://cointelegraph.com/rss", "tier": 3, "keywords": [], "signal_type": "general"},
]

NS = {
    "atom": "http://www.w3.org/2005/Atom",
}

_STRIP_HTML = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return _STRIP_HTML.sub("", text or "").strip()


def _parse_date(s: str | None) -> str:
    if not s:
        return utcnow_iso()
    try:
        return parsedate_to_datetime(s).astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).isoformat()
    except Exception:
        return utcnow_iso()


def _parse_feed_xml(xml_bytes: bytes, feed_meta: dict, keyword: str) -> list[dict]:
    kw = keyword.lower()
    items: list[dict] = []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        logger.warning("XML parse error for %s: %s", feed_meta["url"], e)
        return []

    # Detect RSS vs Atom
    is_atom = root.tag.endswith("}feed") or root.tag == "feed"
    if is_atom:
        entries = root.findall("{http://www.w3.org/2005/Atom}entry")
        for entry in entries[:10]:
            title = (entry.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
            link_el = entry.find("{http://www.w3.org/2005/Atom}link")
            link = (link_el.get("href", "") if link_el is not None else "")
            published = entry.findtext("{http://www.w3.org/2005/Atom}published") or \
                        entry.findtext("{http://www.w3.org/2005/Atom}updated")
            summary = _strip_html(entry.findtext("{http://www.w3.org/2005/Atom}summary") or "")
            _maybe_add(items, title, link, summary, published, feed_meta, kw, keyword)
    else:
        # Feeds are newest-first; cap like the Atom branch so one huge feed
        # (e.g. blog.ethereum.org) cannot flood the pool with years of posts.
        for item in list(root.iter("item"))[:10]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pubdate = item.findtext("pubDate")
            desc = _strip_html(item.findtext("description") or "")
            _maybe_add(items, title, link, desc, pubdate, feed_meta, kw, keyword)

    return items


def _maybe_add(
    items: list[dict],
    title: str,
    link: str,
    summary: str,
    pubdate: str | None,
    feed_meta: dict,
    kw: str,
    original_keyword: str,
) -> None:
    # Feed-level keyword filter: if feed has explicit keywords, only include if matched
    feed_kws = feed_meta.get("keywords", [])
    if feed_kws and not any(k in kw for k in feed_kws):
        return
    # Content-level relevance: check keyword in title or summary
    text = (title + " " + summary).lower()
    if kw not in text:
        return
    if not title or not link:
        return
    link = clean_url(link)
    items.append({
        "title": title,
        "url": link,
        "domain": registered_domain(link),
        "source_tier": feed_meta["tier"],
        "published_at": _parse_date(pubdate),
        "collected_at": utcnow_iso(),
        "raw_text": summary[:500],
        "signal_type": feed_meta.get("signal_type", "general"),
    })


def collect_rss(keyword: str) -> list[dict]:
    """Collect relevant RSS items across all feeds."""
    items: list[dict] = []
    for feed in FEEDS:
        resp = safe_get(feed["url"])
        if resp is None:
            continue
        parsed = _parse_feed_xml(resp.content, feed, keyword)
        items.extend(parsed)
    return items
