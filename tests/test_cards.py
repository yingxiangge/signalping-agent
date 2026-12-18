"""Tests for ASI:One interactive cards: payload shape, button round-trip, fallback."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core import cards as cards_module
from core import scheduler as scheduler_module
from core.cards import (
    CARD_PROTOCOL_VERSION,
    build_brief_card,
    build_help_card,
    selection_to_text,
)
from core.chat import HELP_TEXT, ChatService

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def no_network_collect(monkeypatch):
    monkeypatch.setattr(scheduler_module, "collect_keyword", lambda kw: None)


def _payload(metadata: dict[str, str]) -> dict:
    return json.loads(metadata["card_payload"])


def _walk(node):
    if isinstance(node, dict):
        yield node
        for child in node.get("children", []) or []:
            yield from _walk(child)
        for item in node.get("items", []) or []:
            yield from _walk(item)


def _buttons(metadata: dict[str, str]) -> list[dict]:
    return [n for n in _walk(_payload(metadata)["root"]) if n.get("type") == "button"]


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


# ---- payload structure ----------------------------------------------------

def test_brief_card_metadata_contract_and_signal_fields():
    signals = [
        {
            "id": "abc123",
            "title": "Ethereum client CVE-2026-1234 patched",
            "url": "https://example.com/cve",
            "domain": "example.com",
            "source_tier": 2,
            "signal_type": "security",
            "published_at": "2026-12-17T10:00:00+00:00",
            "score": 63.4,
            "detail_path": "/b/abc123",
        }
    ]
    meta = build_brief_card("ethereum", signals, 48)
    assert meta["card_protocol_version"] == CARD_PROTOCOL_VERSION == "1"
    assert meta["requires_card_interaction"] == "true"
    assert meta["card_kind"] == "custom"
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in meta.items())
    assert len(meta["card_payload"].encode("utf-8")) <= 64 * 1024

    root = _payload(meta)["root"]
    assert root["type"] == "section"
    assert "ethereum" in root["title"].lower()
    assert "1 signal(s)" in root["subtitle"]

    nodes = list(_walk(root))
    headings = [n["value"] for n in nodes if n.get("type") == "heading"]
    assert headings == ["Ethereum client CVE-2026-1234 patched"]
    badges = [n["label"] for n in nodes if n.get("type") == "badge"]
    assert "Score 63.4" in badges
    assert "tier 2" in badges
    assert "security" in badges
    texts = " ".join(n["value"] for n in nodes if n.get("type") == "text")
    assert "example.com" in texts
    assert "2026-12-17 10:00 UTC" in texts

    buttons = _buttons(meta)
    redirects = [b["action"].get("redirect") for b in buttons if "redirect" in b["action"]]
    assert "https://example.com/cve" in redirects
    selections = [b["action"]["selection"] for b in buttons if "selection" in b["action"]]
    assert selections == [
        {"action": "followup", "filter": name}
        for name in ("security", "official", "latest", "more")
    ]


def test_brief_card_falls_back_to_detail_link_when_url_missing():
    signals = [{
        "id": "abc123", "title": "No url signal", "url": "", "domain": "x.com",
        "source_tier": 2, "signal_type": "general",
        "published_at": "2026-12-17T10:00:00+00:00", "score": 50.0,
        "detail_path": "/b/abc123",
    }]
    meta = build_brief_card("ethereum", signals, 48)
    redirects = [
        b["action"]["redirect"] for b in _buttons(meta) if "redirect" in b["action"]
    ]
    assert redirects == [f"{cards_module.PUBLIC_BASE_URL}/b/abc123"]


def test_brief_card_empty_signals_keeps_followup_buttons():
    meta = build_brief_card("ethereum", [], 48)
    root = _payload(meta)["root"]
    assert any(
        n.get("type") == "text" and "No signals match" in n["value"] for n in _walk(root)
    )
    labels = [b["label"] for b in _buttons(meta)]
    assert labels == ["security", "official", "latest", "more"]


def test_help_card_has_three_tappable_examples():
    meta = build_help_card()
    assert meta["card_kind"] == "custom"
    assert meta["card_protocol_version"] == "1"
    buttons = _buttons(meta)
    assert [(b["label"], b["action"]["selection"]) for b in buttons] == [
        ("Ethereum", {"action": "query", "keyword": "ethereum"}),
        ("Bitcoin (BTC)", {"action": "query", "keyword": "bitcoin"}),
        ("OpenAI", {"action": "query", "keyword": "openai"}),
    ]


# ---- selection parsing ----------------------------------------------------

def test_selection_to_text_handles_json_and_ignores_prose():
    assert selection_to_text('{"action": "followup", "filter": "security"}') == "security"
    assert selection_to_text('{"action": "query", "keyword": "ethereum"}') == "ethereum"
    assert selection_to_text('{"keyword": "Bitcoin"}') == "bitcoin"
    assert selection_to_text("The user picked security from the card") is None
    assert selection_to_text("{not json") is None
    assert selection_to_text("ethereum") is None
    assert selection_to_text('["a", "b"]') is None


# ---- ChatService integration ---------------------------------------------

def test_brief_turn_attaches_card_and_keeps_text(eth_signals):
    svc = ChatService()
    turn = svc.handle_turn("u1", "Ethereum")
    assert "SignalPing · ethereum — 3 signal(s)" in turn.text
    assert turn.card is not None
    root = _payload(turn.card)["root"]
    headings = [n["value"] for n in _walk(root) if n.get("type") == "heading"]
    assert len(headings) == 3
    # legacy handle() still returns just the text
    assert svc.handle("u1", "Ethereum") == turn.text


def test_help_turn_attaches_example_card():
    svc = ChatService()
    turn = svc.handle_turn("u1", "这周有什么风险信号？")
    assert turn.text == HELP_TEXT
    assert turn.card is not None
    labels = [b["label"] for b in _buttons(turn.card)]
    assert labels == ["Ethereum", "Bitcoin (BTC)", "OpenAI"]


def test_ping_turn_has_no_card():
    turn = ChatService().handle_turn("u1", "ping")
    assert turn.text == "pong"
    assert turn.card is None


def test_card_button_json_selection_filters_brief(eth_signals):
    svc = ChatService()
    svc.handle_turn("u1", "Ethereum")
    clicked = json.dumps({"action": "followup", "filter": "security"})
    turn = svc.handle_turn("u1", clicked)
    assert "CVE-2026-1234" in turn.text
    assert "Pectra notes" not in turn.text
    assert turn.card is not None
    headings = [n["value"] for n in _walk(_payload(turn.card)["root"]) if n.get("type") == "heading"]
    assert headings == ["Ethereum client CVE-2026-1234 patched"]


def test_card_button_prose_selection_filters_brief(eth_signals):
    svc = ChatService()
    svc.handle_turn("u1", "Ethereum")
    turn = svc.handle_turn("u1", "The user picked followup security")
    assert "CVE-2026-1234" in turn.text
    assert "Pectra notes" not in turn.text


def test_help_example_button_json_selection_runs_query(eth_signals):
    svc = ChatService()
    turn = svc.handle_turn("u1", '{"action": "query", "keyword": "ethereum"}')
    assert "SignalPing · ethereum" in turn.text
    assert turn.card is not None


def test_card_build_failure_falls_back_to_text(monkeypatch, eth_signals):
    def boom(*args, **kwargs):
        raise RuntimeError("card payload exploded")

    monkeypatch.setattr(cards_module, "build_brief_card", boom)
    monkeypatch.setattr(cards_module, "build_help_card", boom)
    svc = ChatService()

    brief = svc.handle_turn("u1", "Ethereum")
    assert brief.card is None
    assert "SignalPing · ethereum — 3 signal(s)" in brief.text

    help_turn = svc.handle_turn("u1", "这周有什么风险信号？")
    assert help_turn.card is None
    assert help_turn.text == HELP_TEXT

    # follow-up still works after the fallback
    follow = svc.handle_turn("u1", "security")
    assert follow.card is None
    assert "CVE-2026-1234" in follow.text


# ---- agent wiring ---------------------------------------------------------

def test_agent_sends_metadata_content_only_when_card_present(tmp_path):
    env = {
        **os.environ,
        "AGENT_SEED": "test-seed-for-import-only",
        "SIGNALPING_DB_PATH": str(tmp_path / "agent_cards_test.db"),
        "PYTHONPATH": str(ROOT),
    }
    script = r"""
import asyncio, logging, types
_loop = asyncio.new_event_loop()
asyncio.set_event_loop(_loop)
import agent as agent_mod
from uagents_core.contrib.protocols.chat import ChatMessage, MetadataContent, TextContent, EndSessionContent
from core.chat import TurnResult

digest = ChatMessage.build_schema_digest(ChatMessage)
handlers = {**agent_mod.agent._signed_message_handlers, **agent_mod.agent._unsigned_message_handlers}
handler = handlers[digest]

sent = []
class Ctx:
    logger = logging.getLogger("t")
    async def send(self, to, msg):
        sent.append((to, msg))

results = [
    TurnResult(text="brief text", card={"card_protocol_version": "1", "requires_card_interaction": "true", "card_kind": "custom", "card_payload": "{}"}),
    TurnResult(text="pong", card=None),
]
agent_mod.chat_service.handle_turn = lambda sender, text: results.pop(0)

async def drive():
    await handler(Ctx(), "sender1", ChatMessage(content=[TextContent(type="text", text="Ethereum")]))
    await handler(Ctx(), "sender1", ChatMessage(content=[TextContent(type="text", text="ping")]))

asyncio.run(drive())
replies = [msg for _, msg in sent if isinstance(msg, ChatMessage)]
assert len(replies) == 2, replies
first, second = replies
types1 = [type(c).__name__ for c in first.content]
assert types1 == ["TextContent", "MetadataContent"], types1
meta = [c for c in first.content if isinstance(c, MetadataContent)][0]
assert meta.metadata["card_kind"] == "custom"
assert not any(isinstance(c, EndSessionContent) for c in first.content)
types2 = [type(c).__name__ for c in second.content]
assert types2 == ["TextContent", "EndSessionContent"], types2
print("AGENT_CARDS_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "AGENT_CARDS_OK" in proc.stdout
