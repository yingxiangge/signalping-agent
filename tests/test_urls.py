"""Tests for URL tracking-parameter cleanup (chat link clickability fix)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from collectors.rss import _maybe_add
from core.chat import ChatService
from core.query import format_brief, get_brief
from core.urls import clean_url

NOW = datetime.now(timezone.utc)


def test_clean_url_strips_utm_and_keeps_meaningful_params():
    dirty = (
        "https://cointelegraph.com/news/foo-bar"
        "?utm_source=rss_feed&utm_medium=rss&utm_campaign=rss_partner_inbound"
    )
    assert clean_url(dirty) == "https://cointelegraph.com/news/foo-bar"

    mixed = "https://example.com/item?id=42&utm_source=x&fbclid=abc&lang=en"
    assert clean_url(mixed) == "https://example.com/item?id=42&lang=en"


def test_clean_url_leaves_clean_or_unparseable_urls_untouched():
    for raw in (
        "https://example.com/path",
        "https://example.com/path?id=7",
        "",
        "not a url",
        "/relative/path",
    ):
        assert clean_url(raw) == raw


def test_rss_collector_stores_clean_url():
    items: list[dict] = []
    feed = {"url": "https://cointelegraph.com/rss", "tier": 3, "keywords": []}
    _maybe_add(
        items,
        "Ethereum staking update",
        "https://cointelegraph.com/news/eth-staking?utm_source=rss_feed&utm_medium=rss",
        "summary",
        None,
        feed,
        "ethereum",
        "ethereum",
    )
    assert len(items) == 1
    assert items[0]["url"] == "https://cointelegraph.com/news/eth-staking"


def test_brief_and_card_use_clean_url_for_legacy_rows(add_signal):
    add_signal(
        keyword="ethereum",
        title="Ethereum legacy row with tracking url",
        url="https://cointelegraph.com/news/legacy?utm_source=rss_feed&utm_medium=rss&utm_campaign=rss_partner_inbound",
        domain="cointelegraph.com",
        published_at=(NOW - timedelta(hours=2)).isoformat(),
    )
    brief = get_brief("ethereum")
    assert brief["signals"][0]["url"] == "https://cointelegraph.com/news/legacy"
    text = format_brief(brief)
    assert "https://cointelegraph.com/news/legacy" in text
    assert "utm_source" not in text

    turn = ChatService().handle_turn("u1", "ethereum")
    assert "utm_source" not in turn.text
    assert turn.card is not None
    assert "utm_source" not in turn.card["card_payload"]
    assert "https://cointelegraph.com/news/legacy" in turn.card["card_payload"]
