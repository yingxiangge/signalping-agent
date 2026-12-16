"""Tests for the FastAPI surface and scheduler wiring in the app lifespan."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import api as api_module
from api import app
from core import scheduler as scheduler_module


@pytest.fixture
def client(monkeypatch):
    calls = {"start": 0, "stop": 0}

    def fake_start():
        calls["start"] += 1

    def fake_stop():
        calls["stop"] += 1

    monkeypatch.setattr(api_module, "start_scheduler", fake_start)
    monkeypatch.setattr(api_module, "stop_scheduler", fake_stop)
    with TestClient(app) as c:
        yield c, calls


def test_lifespan_starts_scheduler_on_startup(client):
    _, calls = client
    assert calls["start"] == 1


def test_lifespan_stops_scheduler_on_shutdown(monkeypatch):
    calls = {"start": 0, "stop": 0}
    monkeypatch.setattr(api_module, "start_scheduler", lambda: calls.__setitem__("start", calls["start"] + 1))
    monkeypatch.setattr(api_module, "stop_scheduler", lambda: calls.__setitem__("stop", calls["stop"] + 1))
    with TestClient(app):
        assert calls == {"start": 1, "stop": 0}
    assert calls == {"start": 1, "stop": 1}


def test_health(client):
    c, _ = client
    r = c.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_landing_page_renders_frontpage(client, add_signal):
    add_signal(keyword="ethereum", title="<b>Ethereum</b> upgrade live", source_tier=1,
               corroboration_count=3, signal_type="ecosystem")
    add_signal(keyword="solana", title="Solana advisory", source_tier=2, signal_type="security")
    c, _ = client
    r = c.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    body = r.text
    assert "SignalPing" in body
    assert "agent1qvvjvp67jkvmrd84j93ygnqxvcmqllg5ull2rh62mcmf0w4uxf0t6r32cnt" in body
    assert 'href="/query?keyword=ethereum"' in body
    assert 'href="/query?keyword=solana"' in body
    assert 'href="/b/sig0001"' in body
    assert "&lt;b&gt;Ethereum&lt;/b&gt; upgrade live" in body
    assert "<b>Ethereum</b>" not in body
    assert "signals in window" in body
    assert "source quality 40%" in body


def test_landing_page_empty_state(client):
    c, _ = client
    r = c.get("/")
    assert r.status_code == 200
    assert "No signals in the last 48h yet" in r.text
    assert 'href="/stats"' in r.text


def test_query_endpoint_returns_scored_brief(client, add_signal):
    add_signal(keyword="ethereum", title="Ethereum official release", source_tier=1,
               corroboration_count=3, signal_type="ecosystem")
    add_signal(keyword="ethereum", title="Ethereum community post", source_tier=3,
               corroboration_count=1, signal_type="general")
    c, _ = client
    r = c.get("/query", params={"keyword": "Ethereum", "cold": "false"})
    assert r.status_code == 200
    data = r.json()
    assert data["keyword"] == "ethereum"
    assert data["count"] == 2
    titles = [s["title"] for s in data["signals"]]
    assert titles == ["Ethereum official release", "Ethereum community post"]
    top = data["signals"][0]
    assert top["score"] > data["signals"][1]["score"]
    assert top["detail_path"] == f"/b/{top['id']}"
    assert "source_quality" in top["score_dimensions"]


def test_query_endpoint_limit_and_validation(client, add_signal):
    for i in range(3):
        add_signal(keyword="ethereum", title=f"Ethereum {i}")
    c, _ = client
    r = c.get("/query", params={"keyword": "ethereum", "limit": 1, "cold": "false"})
    assert r.status_code == 200
    assert r.json()["count"] == 1
    assert c.get("/query", params={"keyword": "   ", "cold": "false"}).status_code == 422
    assert c.get("/query").status_code == 422
    assert c.get("/query", params={"keyword": "x", "limit": 99}).status_code == 422


def test_query_endpoint_cold_disabled(client):
    c, _ = client
    r = c.get("/query", params={"keyword": "arbitrum", "cold": "false"})
    assert r.status_code == 200
    assert r.json()["count"] == 0
    assert r.json()["cold_fallback"] is False


def test_query_endpoint_cold_fallback(client, monkeypatch, add_signal):
    def fake_collect(keyword):
        add_signal(keyword=keyword, title="Arbitrum DAO vote", source_tier=2)

    monkeypatch.setattr(scheduler_module, "collect_keyword", fake_collect)
    c, _ = client
    r = c.get("/query", params={"keyword": "arbitrum"})
    assert r.status_code == 200
    data = r.json()
    assert data["cold_fallback"] is True
    assert data["count"] == 1
    assert data["signals"][0]["title"] == "Arbitrum DAO vote"


def test_detail_page_renders_and_escapes(client, add_signal):
    row = add_signal(
        keyword="ethereum",
        title="<script>alert(1)</script> Ethereum CVE",
        raw_text="<b>raw</b> body & more",
        source_tier=1,
        corroboration_count=2,
        signal_type="security",
        url="https://sec.example/eth-cve",
    )
    c, _ = client
    r = c.get(f"/b/{row['id']}")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    body = r.text
    assert "<script>alert(1)</script>" not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert "&lt;b&gt;raw&lt;/b&gt; body &amp; more" in body
    assert "Signal Quality Score" in body
    assert "Source quality (40%)" in body
    assert "https://sec.example/eth-cve" in body


def test_detail_page_404(client):
    c, _ = client
    assert c.get("/b/nonexistent-id").status_code == 404


def test_agent_sidecar_serves_health(monkeypatch):
    """Regression: agent.py must actually run the FastAPI app, not just define it.

    Spins the real sidecar on a scratch port and hits it over HTTP.
    """
    import asyncio
    import json
    import time
    import urllib.request

    _loop = asyncio.new_event_loop()
    asyncio.set_event_loop(_loop)
    monkeypatch.setenv("AGENT_SEED", "test-seed-for-sidecar")
    # Import here so env is set before module-level Agent() construction.
    import importlib

    import agent as agent_mod

    importlib.reload(agent_mod)
    monkeypatch.setattr(agent_mod, "API_PORT", 18099)
    monkeypatch.setattr(agent_mod, "API_HOST", "127.0.0.1")
    agent_mod._api_thread = None
    thread = agent_mod.start_api_sidecar()
    assert thread is not None and thread.is_alive()
    # idempotent: a second call returns the same thread
    assert agent_mod.start_api_sidecar() is thread
    deadline = time.time() + 10
    body = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                "http://127.0.0.1:18099/health", timeout=3
            ) as resp:
                body = json.loads(resp.read().decode())
                assert resp.status == 200
                break
        except Exception:
            time.sleep(0.3)
    assert body == {"status": "ok"}, body


def test_stats_endpoint(client, add_signal):
    add_signal(keyword="ethereum", source_tier=1, signal_type="ecosystem")
    add_signal(keyword="solana", source_tier=2, signal_type="security")
    c, _ = client
    r = c.get("/stats")
    assert r.status_code == 200
    data = r.json()
    assert data["total_signals"] == 2
    assert data["by_keyword"] == {"ethereum": 1, "solana": 1}
    assert data["by_source_tier"] == {"1": 1, "2": 1}
    assert set(data) == {
        "total_signals",
        "by_keyword",
        "by_source_tier",
        "by_signal_type",
        "latest_collected_at",
        "latest_published_at",
        "feedback_count",
    }
