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
pip install -r requirements.txt
cp .env.example .env   # fill in AGENT_SEED
python agent.py                 # uAgent on ASI:One + background scheduler + FastAPI sidecar (:8002)
uvicorn api:app --port 8080     # optional: run FastAPI standalone on another port
```

The FastAPI sidecar started by `agent.py` listens on `SIGNALPING_API_HOST`:`SIGNALPING_API_PORT`
(default `0.0.0.0:8002`); set `SIGNALPING_API_PORT=0` to disable it.

Tests: `pip install -r requirements-dev.txt && pytest`

Backup: `python scripts/backup_db.py --keep 7` (writes `data/backups/signals-<UTC>.db`).

Requires Python 3.10–3.13.

## Architecture

- **Fetch.ai uAgents** (`0.25.5`) + Mailbox + Agent Chat Protocol `0.3.0`
- **FastAPI** backend: `/` (public no-login landing page with top scored signals and keyword chips), `/query` (scored brief JSON), `/b/{id}` (public HTML detail page), `/stats` (anonymized aggregates), `/health`
- **SQLite WAL** intelligence pool + APScheduler background collectors (20-min cycle, 5 hot keywords, on-demand cold-query fallback)
- **3-dimension Signal Quality Score**: Source Quality (40%) · Independent Corroboration (35%) · Timeliness (25%)
- **In-session follow-up filtering**: `security` · `official` · `latest` · `more`
- **ASI Interactive Cards** (v0.6): briefs render as signal cards with source links and follow-up buttons; help replies offer tappable keyword examples; text brief remains as fallback
- **Pool maintenance**: `scripts/cleanup_pool.py` (dry-run by default; `--apply` prunes >48h rows and backfills legacy `signal_type`); `scripts/backup_db.py` (online SQLite backup + keeps the 7 newest backups, verified with `PRAGMA integrity_check`)
- Public no-login landing page (Day 4+)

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
| Day 2 (2026-12-14) | v0.2 | SQLite WAL pool, 3-source collectors (GitHub/RSS/NVD), dedup + corroboration engine; VPS cold-start ingest 20 Ethereum signals |
| Day 3 (2026-12-15) | v0.3 | FastAPI `/query` `/b/{id}` `/stats`; 3-dimension Signal Quality Score; real chat briefs + follow-up filtering; scheduler wired into API & agent startup; `corroboration_count` persisted (with legacy DB migration); RSS signal-type & per-feed cap fixes; 62 pytest tests |
| Day 3 (2026-12-15) | v0.3.1 | FastAPI sidecar started from `agent.py` (port 8002, `SIGNALPING_API_PORT` to override/disable) so `/health` `/stats` `/query` are served alongside the uAgent; sidecar regression test (63 pytest tests) |
| Day 4 (2026-12-15) | v0.4 | Public landing page `GET /` (top-8 scored signals, keyword chips, agent address, stats); `get_frontpage()`; `scripts/cleanup_pool.py` (prune stale >48h + backfill legacy `signal_type`, dry-run default); pool cleanup on VPS (419 → 11 fresh signals); README demo evidence (72 pytest tests) |
| Day 4 (2026-12-16) | v0.4.1 | Public HTTPS entry via Cloudflare Tunnel (`https://signalping.yingxianghub.com/` → localhost:8002); direct `:8002` exposure closed at the firewall; demo links updated |
| Day 5 (2026-12-17) | v0.5 | Operations hardening: `scripts/backup_db.py` (online SQLite backup, integrity-checked, keeps 7); VPS runs under systemd (`Restart=always`, auto-restart verified) with daily backup timer and log rotation; agent display name aligned to `SignalPing Agent`; 76 pytest tests |
| Day 5 (2026-12-17) | v0.5.1 | Peer-review fix: chat understands natural-language questions via ticker/topic aliases (`BTC`→`bitcoin`, `ETH`→`ethereum`, `SOL`, `BNB`, `UNI`, `GPT`, Chinese names), returns keyword examples instead of pong/help when no keyword is found, and `ping`→`pong` is exact-match only; 80 pytest tests |
| Day 6 (2026-12-18) | v0.6 | ASI Interactive Cards: briefs attach a `custom` card (per-signal title, score, tier, type, published time, source link + `security`/`official`/`latest`/`more` buttons), help replies attach tappable keyword examples (`Ethereum`, `Bitcoin (BTC)`, `OpenAI`); card button selections (JSON or planner prose) map back to the existing follow-up parser; text brief kept as fallback if card building fails; verified end-to-end via Agentverse Mailbox; 93 pytest tests |
| Day 6 (2026-12-18) | v0.6.1 | Link hygiene from @wendy's review: `core/urls.py` strips tracking params (`utm_*`, `fbclid`, …) from RSS links at ingest and from existing rows at read time, so chat brief / card / API URLs are short canonical links; 97 pytest tests |

## Demo & Live Evidence

Live test instance (Day 4, public no-login, HTTPS via Cloudflare Tunnel): `https://signalping.yingxianghub.com/`

Verified on 2026-12-16 (UTC):

- `GET /health` → `200` `{"status":"ok"}` through the Cloudflare edge and tunnel.
- `GET /` → `200`; renders the agent address, top scored signals linking to `/b/{id}`, keyword chips (`/query?keyword=...`) and pool stats.
- `GET /query?keyword=ethereum&cold=false` → 4 scored signals in the 48h window (e.g. top item score `56.1`), each with source tier, `signal_type`, timeliness and detail path.
- `GET /b/c2d5976885902c39` → `200`, detail page with Signal Quality Score breakdown and escaped title.
- `GET /stats` → 34 signals at time of check (`by_signal_type`: ecosystem 17 / security 11 / general 6), with the background scheduler having run a fresh 20-minute collection cycle.
- External probe identity (registered independently on Almanac, not the owner account) sent `Ethereum` over Agent Chat Protocol via Agentverse Mailbox and received:

```
SignalPing · ethereum — 4 signal(s) (last 48h)
1. [56.1] Ethereum tests faster staking exits as $2B in ETH awaits withdrawal
   cointelegraph.com · tier 3 · 6h ago · general · 1 source
2. [54.3] Etherscan Says Attackers Exploited ASP.NET and IIS Flaws to Breach Some Servers
   thehackernews.com · tier 2 · 39h ago · security · 1 source
...
```

### Interactive Cards (v0.6, verified 2026-12-18 via Agentverse Mailbox)

- `Ethereum` → text brief + `MetadataContent` card (`card_protocol_version=1`, `requires_card_interaction=true`, `card_kind=custom`, ~3.9 KB payload): each item shows title, `Score 66.1`, `tier 2`, signal type, domain + UTC published time and an `Open source` redirect button; footer buttons `security` / `official` / `latest` / `more`.
- Tapping `security` (selection `{"action":"followup","filter":"security"}`) → filtered brief (`1 signal(s)`) with a matching re-rendered card.
- No-keyword question → help text + card with tappable `Ethereum` / `Bitcoin (BTC)` / `OpenAI` buttons; tapping `Bitcoin (BTC)` returns the bitcoin brief + card.
- `ping` → `pong` (text only, no card).
- If card construction raises, the chat still replies with the plain text brief (covered by tests).
