# SignalPing Agent

**Evidence-Backed Security & Ecosystem Signal Radar on ASI:One**

A Fetch.ai uAgent that helps Web3/AI independent researchers and small trading teams cut through multi-source noise to surface evidence-backed signals with a 3-dimension Signal Quality Score, source traceability, and in-session follow-up filtering.

Built for [Merry Shipmas 2026](https://merryshipmas.com) — Fetch.ai challenge.

## Quick Start (Chat on ASI:One)

Search for `SignalPing Agent` on [ASI:One Chat](https://asi1.ai) or use the agent address:

```
agent1qvvjvp67jkvmrd84j93ygnqxvcmqllg5ull2rh62mcmf0w4uxf0t6r32cnt
```

## Setup (self-hosted)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install "uagents==0.25.5" python-dotenv
cp .env.example .env   # fill in AGENT_SEED and ASI1_API_KEY
python agent.py
```

Requires Python 3.10–3.13.

## Architecture

- **Fetch.ai uAgents** (`0.25.5`) + Mailbox + Agent Chat Protocol `0.3.0`
- **FastAPI** backend (Day 2+)
- **SQLite WAL** intelligence cache with APScheduler background collectors (Day 2+)
- **3-dimension Signal Quality Score**: Source Quality · Independent Corroboration · Timeliness (Day 3+)
- Public no-login landing page + `/b/{id}` detail pages + `/stats` (Day 3+)

## Prior Art & Code Reuse Disclosure

To ensure full transparency and compliance with Merry Shipmas rules (Dec 12–19, 2026 PT / Dec 13–20, 2026 UTC+8):

- **Built from scratch during Merry Shipmas (Dec 13–19, 2026)**:
  - New public repository (`signalping-agent`), new domain, and zero starting users.
  - Fetch.ai `uAgents` (`0.25.5`, Agent Chat Protocol `0.3.0`, Mailbox mode) integration with ASI:One.
  - FastAPI backend, SQLite WAL intelligence cache, cold-query fallback, and in-session follow-up filtering.
  - Cross-source deduplication engine and 3-dimension Signal Quality Score.
  - Public no-login landing page, read-only web preview, brief detail pages (`/b/{id}`), and anonymized `/stats`.
- **Collector utilities (subject to Dec 12 official rules)**:
  - Selected read-only public RSS/API parsing helpers from personal scripts may be refactored into `collectors/` if permitted by rules; otherwise all collectors written from scratch.
- **Explicitly excluded**:
  - Zero smart contracts, frontend code, databases, or user bases from prior projects were reused.

## Iteration Log

| Day | Version | Key Changes |
|-----|---------|-------------|
| Day 1 (2026-12-13) | Starting Point | uAgent + Mailbox + ACP 0.3.0 — ping/pong verified 3/3 on ASI:One |
