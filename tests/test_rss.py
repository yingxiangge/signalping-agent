"""Tests for RSS collector signal_type mapping (Day 3 fix)."""
from __future__ import annotations

from collectors.rss import _maybe_add, _parse_feed_xml


def test_security_feed_is_tagged_security():
    items: list[dict] = []
    feed = {"url": "https://feeds.example/sec", "tier": 2, "keywords": [], "signal_type": "security"}
    _maybe_add(items, "Ethereum client patched for CVE", "https://sec.example/a",
               "summary", "Mon, 15 Dec 2026 08:00:00 +0000", feed, "ethereum", "ethereum")
    assert len(items) == 1
    assert items[0]["signal_type"] == "security"
    assert items[0]["source_tier"] == 2


def test_general_feed_defaults_to_general():
    items: list[dict] = []
    feed = {"url": "https://news.example/rss", "tier": 3, "keywords": []}
    _maybe_add(items, "Ethereum news today", "https://news.example/b",
               "summary", None, feed, "ethereum", "ethereum")
    assert len(items) == 1
    assert items[0]["signal_type"] == "general"


def test_parse_rss_xml_applies_feed_signal_type():
    xml = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><title>t</title>
      <item>
        <title>Ethereum security advisory</title>
        <link>https://sec.example/adv</link>
        <pubDate>Mon, 15 Dec 2026 08:00:00 +0000</pubDate>
        <description>&lt;p&gt;details&lt;/p&gt;</description>
      </item>
    </channel></rss>"""
    feed = {"url": "https://sec.example/rss", "tier": 2, "keywords": [], "signal_type": "security"}
    items = _parse_feed_xml(xml, feed, "Ethereum")
    assert len(items) == 1
    assert items[0]["signal_type"] == "security"
    assert items[0]["domain"] == "sec.example"
    assert items[0]["raw_text"] == "details"


def test_parse_feed_filters_unrelated_keyword():
    xml = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><title>t</title>
      <item><title>Solana fees drop</title><link>https://x.example/1</link></item>
    </channel></rss>"""
    feed = {"url": "https://x.example/rss", "tier": 3, "keywords": [], "signal_type": "general"}
    assert _parse_feed_xml(xml, feed, "Ethereum") == []


def test_rss_items_are_capped_at_ten_per_feed():
    items_xml = "".join(
        f"<item><title>Ethereum update {i}</title><link>https://x.example/{i}</link></item>"
        for i in range(25)
    )
    xml = f'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>{items_xml}</channel></rss>'.encode()
    feed = {"url": "https://x.example/rss", "tier": 1, "keywords": [], "signal_type": "ecosystem"}
    items = _parse_feed_xml(xml, feed, "Ethereum")
    assert len(items) == 10
    assert items[0]["title"] == "Ethereum update 0"
    assert items[-1]["title"] == "Ethereum update 9"
