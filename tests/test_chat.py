"""Tests for core.chat: keyword queries, follow-up filtering, session handling."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core import chat as chat_module
from core import scheduler as scheduler_module
from core.chat import HELP_TEXT, ChatService, detect_filters, extract_keyword

NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def no_network_collect(monkeypatch):
    """Chat tests must never hit real collectors through the cold-query path."""
    monkeypatch.setattr(scheduler_module, "collect_keyword", lambda kw: None)


@pytest.fixture
def svc():
    return ChatService()


@pytest.fixture
def eth_signals(add_signal):
    add_signal(keyword="ethereum", title="Ethereum core devs release Pectra notes",
               source_tier=1, signal_type="ecosystem", corroboration_count=3,
               published_at=(NOW - timedelta(hours=20)).isoformat())
    add_signal(keyword="ethereum", title="Ethereum client CVE-2026-1234 patched",
               source_tier=2, signal_type="security", corroboration_count=2,
               published_at=(NOW - timedelta(hours=4)).isoformat())
    add_signal(keyword="ethereum", title="Ethereum community AMA recap",
               source_tier=3, signal_type="general", corroboration_count=1,
               published_at=(NOW - timedelta(hours=1)).isoformat())
    add_signal(keyword="solana", title="Solana validator client advisory",
               source_tier=2, signal_type="security", corroboration_count=1,
               published_at=(NOW - timedelta(hours=3)).isoformat())


def test_ping_returns_pong(svc):
    assert svc.handle("u1", "ping") == "pong"
    assert svc.handle("u1", "PING") == "pong"
    assert svc.handle("u1", "ping?") == "pong"


def test_empty_message_returns_help(svc):
    assert svc.handle("u1", "") == HELP_TEXT
    assert svc.handle("u1", "   ") == HELP_TEXT


def test_keyword_query_returns_scored_brief_with_links(svc, eth_signals):
    reply = svc.handle("u1", "Ethereum")
    assert "SignalPing · ethereum — 3 signal(s)" in reply
    assert "Ethereum core devs release Pectra notes" in reply
    assert "https://example1.com/item-1" in reply
    assert "[91.7]" in reply  # tier1 100 + 3 sources 100 + ~20h old 66.7 -> 91.7
    assert "tier 1" in reply


def test_question_phrasing_extracts_keyword(svc, eth_signals):
    reply = svc.handle("u1", "What's new with Ethereum?")
    assert "SignalPing · ethereum" in reply


def test_followup_security_filter(svc, eth_signals):
    svc.handle("u1", "Ethereum")
    reply = svc.handle("u1", "only security ones")
    assert "Ethereum client CVE-2026-1234 patched" in reply
    assert "Pectra notes" not in reply
    assert "community AMA" not in reply
    assert "SignalPing · ethereum — 1 signal(s)" in reply


def test_followup_chinese_filter(svc, eth_signals):
    svc.handle("u1", "Ethereum")
    reply = svc.handle("u1", "只看安全")
    assert "CVE-2026-1234" in reply
    assert "Pectra notes" not in reply


def test_followup_official_filter(svc, eth_signals):
    svc.handle("u1", "Ethereum")
    reply = svc.handle("u1", "official only")
    assert "Pectra notes" in reply
    assert "CVE-2026-1234" not in reply
    assert "community AMA" not in reply


def test_followup_latest_reorders_by_published_time(svc, add_signal):
    add_signal(keyword="ethereum", title="Strong but older", source_tier=1,
               corroboration_count=3, signal_type="ecosystem",
               published_at=(NOW - timedelta(hours=30)).isoformat())
    add_signal(keyword="ethereum", title="Weak but newest", source_tier=3,
               corroboration_count=1, signal_type="general",
               published_at=(NOW - timedelta(minutes=5)).isoformat())
    first = svc.handle("u1", "ethereum")
    assert first.index("Strong but older") < first.index("Weak but newest")
    reply = svc.handle("u1", "latest")
    assert reply.index("Weak but newest") < reply.index("Strong but older")


def test_followup_more_expands_shown_items(svc, add_signal):
    for i in range(8):
        add_signal(keyword="ethereum", title=f"Ethereum item {i}", source_tier=2,
                   published_at=(NOW - timedelta(hours=i + 1)).isoformat())
    first = svc.handle("u1", "ethereum")
    assert "— 5 signal(s)" in first
    assert "5. [" in first
    more = svc.handle("u1", "more")
    assert "— 8 signal(s)" in more
    assert "8. [" in more


def test_followup_with_no_matches_keeps_session(svc, add_signal):
    add_signal(keyword="ethereum", title="Ethereum official post", source_tier=1,
               signal_type="ecosystem")
    svc.handle("u1", "ethereum")
    empty = svc.handle("u1", "security")
    assert "No signals for 'ethereum' match filter: security" in empty
    # session filters were not mutated by the failed filter -> official still works
    reply = svc.handle("u1", "official")
    assert "Ethereum official post" in reply


def test_new_keyword_resets_session(svc, eth_signals):
    svc.handle("u1", "ethereum")
    solana_reply = svc.handle("u1", "Solana")
    assert "SignalPing · solana" in solana_reply
    assert "Solana validator client advisory" in solana_reply
    followup = svc.handle("u1", "security")
    assert "Solana validator client advisory" in followup
    assert "CVE-2026-1234" not in followup


def test_session_isolation_between_senders(svc, eth_signals):
    svc.handle("alice", "ethereum")
    # bob has no session: a bare filter token has no context -> help
    assert svc.handle("bob", "security") == HELP_TEXT
    svc.handle("bob", "solana")
    alice_reply = svc.handle("alice", "security")
    assert "CVE-2026-1234" in alice_reply
    bob_reply = svc.handle("bob", "security")
    assert "Solana validator client advisory" in bob_reply
    assert "CVE-2026-1234" not in bob_reply


def test_session_ttl_expiry(eth_signals):
    clock = {"t": 1000.0}
    svc = ChatService(session_ttl=60, clock=lambda: clock["t"])
    svc.handle("u1", "ethereum")
    clock["t"] += 61
    assert svc.handle("u1", "security") == HELP_TEXT


def test_unknown_keyword_reports_no_signals(svc):
    reply = svc.handle("u1", "arbitrum")
    assert "No signals found for 'arbitrum'" in reply
    assert "Ethereum" in reply  # hint lists hot keywords


def test_extract_keyword_variants():
    assert extract_keyword("what's new with ethereum?") == "ethereum"
    assert extract_keyword("show me signals about arbitrum") == "arbitrum"
    assert extract_keyword("arbitrum news") == "arbitrum"
    assert extract_keyword("查一下 arbitrum 最新消息") == "arbitrum"
    assert extract_keyword("   ") is None
    assert extract_keyword("only ones") is None


def test_detect_filters_tokens():
    assert detect_filters("only security ones") == {"security"}
    assert detect_filters("official latest") == {"official", "latest"}
    assert detect_filters("只看安全") == {"security"}
    assert detect_filters("show more please") == {"more"}
    assert detect_filters("ethereum") == set()


def test_help_text_mentions_followups():
    assert "security" in chat_module.HELP_TEXT
    assert "official" in chat_module.HELP_TEXT
    assert "BTC" in chat_module.HELP_TEXT


def test_extract_keyword_aliases_and_natural_language():
    assert extract_keyword("BTC") == "bitcoin"
    assert extract_keyword("BTC 这周有什么风险信号") == "bitcoin"
    assert extract_keyword("What are the risk signals for BTC this week?") == "bitcoin"
    assert extract_keyword("eth news") == "ethereum"
    assert extract_keyword("帮我看看 btc 最新消息") == "bitcoin"
    assert extract_keyword("这周有什么风险信号？") is None
    assert extract_keyword("what is going on") is None


def test_natural_language_btc_query_returns_brief(svc, add_signal):
    add_signal(keyword="bitcoin", title="Bitcoin miners face new risk advisory",
               source_tier=2, signal_type="security",
               published_at=(NOW - timedelta(hours=2)).isoformat())
    reply = svc.handle("u1", "BTC 这周有什么风险信号")
    assert "SignalPing · bitcoin" in reply
    assert "Bitcoin miners face new risk advisory" in reply
    assert reply != "pong"


def test_natural_language_without_keyword_returns_examples(svc):
    reply = svc.handle("u1", "这周有什么风险信号？")
    assert reply == HELP_TEXT
    assert "BTC" in reply and "Ethereum" in reply
    assert reply != "pong"


def test_ping_is_exact_not_substring(svc):
    assert svc.handle("u1", "ping") == "pong"
    assert svc.handle("u1", "ping?") == "pong"
    assert svc.handle("u1", "shipping update") != "pong"
    assert svc.handle("u1", "mapping tool") != "pong"
