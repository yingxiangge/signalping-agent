"""FastAPI service for SignalPing Agent.

Endpoints
---------
GET /                    Public no-login HTML landing page
GET /query?keyword=...   Ranked brief (3-5 scored signals with source links)
GET /b/{id}              Public read-only HTML detail page for one signal
GET /stats               Anonymized aggregate stats
GET /health              Liveness probe

The background collector scheduler is started in the app lifespan so the
intelligence pool keeps refreshing while the API is up.
"""
from __future__ import annotations

import html
import logging
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse

from core import query as query_service
from core.db import init_db
from core.scheduler import start_scheduler, stop_scheduler

logger = logging.getLogger("signalping.api")

AGENT_ADDRESS = "agent1qvvjvp67jkvmrd84j93ygnqxvcmqllg5ull2rh62mcmf0w4uxf0t6r32cnt"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    try:
        start_scheduler()
    except Exception:
        # Never fail silently: queries still work via cold fallback without scheduler.
        logger.exception("failed to start background scheduler")
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(title="SignalPing Agent API", version="0.3.0", lifespan=lifespan)


@app.get("/", response_class=HTMLResponse)
def landing() -> HTMLResponse:
    return HTMLResponse(_render_landing(query_service.get_frontpage(limit=8)))


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/query")
def query_brief(
    keyword: str = Query(..., min_length=1, max_length=100),
    limit: int = Query(query_service.DEFAULT_LIMIT, ge=1, le=query_service.MAX_LIMIT),
    max_age_hours: int = Query(query_service.DEFAULT_MAX_AGE_HOURS, ge=1, le=168),
    cold: bool = Query(True, description="allow on-demand collection for cold keywords"),
) -> dict:
    kw = query_service.normalize_keyword(keyword)
    if not kw:
        raise HTTPException(status_code=422, detail="keyword must not be blank")
    return query_service.get_brief(
        kw,
        limit=limit,
        max_age_hours=max_age_hours,
        allow_cold_fallback=cold,
    )


@app.get("/stats")
def stats() -> dict:
    return query_service.get_stats()


@app.get("/b/{signal_id}", response_class=HTMLResponse)
def brief_detail(signal_id: str) -> HTMLResponse:
    signal = query_service.get_signal(signal_id)
    if signal is None:
        raise HTTPException(status_code=404, detail="signal not found")
    return HTMLResponse(_render_detail(signal))


def _render_landing(front: dict) -> str:
    e = lambda v: html.escape(str(v), quote=True)  # noqa: E731
    signals = front.get("signals") or []

    keyword_chips = "".join(
        f'<a class="chip" href="/query?keyword={quote(kw)}" title="JSON brief for {e(kw)}">'
        f"{e(kw)} <span>{cnt}</span></a>"
        for kw, cnt in (front.get("keywords") or {}).items()
    ) or '<span class="muted">no keywords collected yet</span>'

    if signals:
        rows = []
        for s in signals:
            age = s.get("age_hours", 0)
            age_txt = "&lt;1h ago" if age < 1 else f"{int(round(age))}h ago"
            corr = int(s.get("corroboration_count", 1))
            rows.append(
                f'<li class="signal">'
                f'<div class="score-badge">{s["score"]:g}</div>'
                f'<div class="signal-body">'
                f'<a class="signal-title" href="/b/{e(s["id"])}">{e(s["title"])}</a>'
                f'<div class="meta">{e(s["domain"])} · tier {e(s["source_tier"])} · {age_txt} · '
                f'{e(s.get("signal_type", "general"))} · {corr} source{"s" if corr > 1 else ""}</div>'
                f'<a class="source" href="{e(s["url"])}" rel="noopener noreferrer" target="_blank">'
                f'open source ↗</a>'
                f'</div></li>'
            )
        signals_html = '<ul class="signals">' + "".join(rows) + "</ul>"
    else:
        signals_html = (
            '<p class="muted">No signals in the last '
            f'{e(front.get('window_hours', 48))}h yet — the collector runs every 20 minutes.</p>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SignalPing — Evidence-Backed Signal Radar</title>
<meta name="description" content="SignalPing Agent: multi-source security & ecosystem signal radar with a 3-dimension Signal Quality Score, on Fetch.ai ASI:One.">
<style>
  :root {{ color-scheme: light dark; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
         max-width: 860px; margin: 2rem auto; padding: 0 1rem; line-height: 1.55; }}
  .brand {{ font-weight: 700; letter-spacing: .02em; color: #2563eb; font-size: 1.05rem; }}
  h1 {{ font-size: 1.8rem; margin: .5rem 0 .3rem; }}
  .tagline {{ color: #6b7280; margin: 0 0 1.2rem; }}
  .card {{ border: 1px solid #e5e7eb; border-radius: 10px; padding: 1rem 1.1rem; margin: 1rem 0; }}
  .agent-box {{ display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }}
  .agent-addr {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .85rem;
                word-break: break-all; background: rgba(37,99,235,.08); padding: .35rem .5rem;
                border-radius: 6px; }}
  button.copy {{ border: 1px solid #2563eb; color: #2563eb; background: transparent;
                border-radius: 6px; padding: .25rem .6rem; cursor: pointer; font-size: .8rem; }}
  .actions {{ margin-top: .7rem; display: flex; flex-wrap: wrap; gap: .6rem; }}
  .btn {{ display: inline-block; text-decoration: none; background: #2563eb; color: #fff;
         padding: .45rem .85rem; border-radius: 8px; font-size: .9rem; }}
  .btn.ghost {{ background: transparent; color: #2563eb; border: 1px solid #2563eb; }}
  .chips {{ display: flex; flex-wrap: wrap; gap: .4rem; }}
  .chip {{ text-decoration: none; color: inherit; border: 1px solid #e5e7eb; border-radius: 999px;
          padding: .15rem .6rem; font-size: .85rem; }}
  .chip span {{ color: #6b7280; font-size: .78rem; }}
  .signals {{ list-style: none; padding: 0; margin: 0; }}
  .signal {{ display: flex; gap: .7rem; padding: .7rem 0; border-bottom: 1px solid #e5e7eb; }}
  .signal:last-child {{ border-bottom: none; }}
  .score-badge {{ min-width: 3rem; text-align: center; font-weight: 700; color: #2563eb;
                 background: rgba(37,99,235,.08); border-radius: 8px; padding: .25rem 0;
                 height: fit-content; }}
  .signal-title {{ font-weight: 600; text-decoration: none; color: inherit; }}
  .signal-title:hover {{ color: #2563eb; }}
  .meta {{ color: #6b7280; font-size: .82rem; }}
  .source {{ font-size: .8rem; color: #2563eb; }}
  .stats {{ display: flex; flex-wrap: wrap; gap: 1.5rem; }}
  .stat b {{ display: block; font-size: 1.25rem; }}
  .stat span {{ color: #6b7280; font-size: .8rem; }}
  .muted {{ color: #6b7280; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: .8rem; }}
  .grid h3 {{ margin: 0 0 .25rem; font-size: .95rem; }}
  .grid p {{ margin: 0; color: #6b7280; font-size: .85rem; }}
  a {{ color: #2563eb; }}
  footer {{ margin-top: 2rem; color: #6b7280; font-size: .8rem; }}
</style>
</head>
<body>
  <div class="brand">SignalPing</div>
  <h1>Evidence-backed signal radar for Web3 &amp; AI</h1>
  <p class="tagline">A Fetch.ai uAgent on ASI:One that turns multi-source noise into 3–5 scored signals
  with source links, independent corroboration, and in-session follow-up filtering.</p>

  <div class="card">
    <div class="agent-box">
      <strong>Chat with the agent on ASI:One</strong>
      <code class="agent-addr" id="agent-addr">{e(AGENT_ADDRESS)}</code>
      <button class="copy" type="button" onclick="navigator.clipboard&&navigator.clipboard.writeText(document.getElementById('agent-addr').textContent)">copy</button>
    </div>
    <div class="actions">
      <a class="btn" href="https://asi1.ai" rel="noopener noreferrer" target="_blank">Open ASI:One ↗</a>
      <a class="btn ghost" href="/stats">/stats</a>
      <a class="btn ghost" href="/docs">API docs</a>
    </div>
  </div>

  <div class="card">
    <strong>Hot keywords</strong> <span class="muted">(click for JSON brief)</span>
    <div class="chips" style="margin-top:.5rem">{keyword_chips}</div>
  </div>

  <div class="card">
    <strong>Top scored signals</strong>
    <span class="muted">(last {e(front.get('window_hours', 48))}h · Signal Quality Score /100)</span>
    {signals_html}
  </div>

  <div class="card">
    <div class="stats">
      <div class="stat"><b>{e(front.get('total_in_window', 0))}</b><span>signals in window</span></div>
      <div class="stat"><b>{e(front.get('total_signals', 0))}</b><span>pool size</span></div>
      <div class="stat"><b>{e(len(front.get('keywords') or {}))}</b><span>keywords tracked</span></div>
      <div class="stat"><b>{e(str(front.get('latest_collected_at') or 'n/a')[:19])}</b><span>last collected (UTC)</span></div>
    </div>
  </div>

  <div class="grid">
    <div class="card"><h3>1 · Multi-source collection</h3><p>GitHub releases &amp; advisories, security RSS feeds, NVD CVEs — refreshed every 20 minutes.</p></div>
    <div class="card"><h3>2 · Dedup &amp; 3D scoring</h3><p>Canonical URL + fuzzy title dedup across domains; score = source quality 40% + corroboration 35% + timeliness 25%.</p></div>
    <div class="card"><h3>3 · Chat &amp; API</h3><p>Ask in ASI:One or call <code>/query?keyword=Ethereum</code>; follow-ups: <code>security</code>, <code>official</code>, <code>latest</code>, <code>more</code>.</p></div>
  </div>

  <footer>SignalPing Agent · built from scratch for Merry Shipmas 2026 (Fetch.ai) · public read-only view · <a href="/stats">stats</a> · <a href="/health">health</a></footer>
</body>
</html>"""


def _render_detail(s: dict) -> str:
    dims = s["score_dimensions"]
    e = lambda v: html.escape(str(v), quote=True)  # noqa: E731

    def bar(label: str, value: float) -> str:
        pct = max(0, min(100, int(round(value))))
        return (
            f'<div class="dim"><div class="dim-head"><span>{e(label)}</span>'
            f'<span>{value:g}/100</span></div>'
            f'<div class="bar"><div class="fill" style="width:{pct}%"></div></div></div>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(s['title'])} · SignalPing</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
         max-width: 760px; margin: 2rem auto; padding: 0 1rem; line-height: 1.55; }}
  .brand {{ font-weight: 700; letter-spacing: .02em; color: #2563eb; }}
  h1 {{ font-size: 1.35rem; margin: .6rem 0 .4rem; }}
  .meta {{ color: #6b7280; font-size: .9rem; margin-bottom: 1rem; }}
  .score {{ display: flex; align-items: baseline; gap: .6rem; margin: 1rem 0; }}
  .score .total {{ font-size: 2rem; font-weight: 700; }}
  .card {{ border: 1px solid #e5e7eb; border-radius: 10px; padding: 1rem 1.1rem; margin: 1rem 0; }}
  .dim {{ margin: .5rem 0; }}
  .dim-head {{ display: flex; justify-content: space-between; font-size: .9rem; margin-bottom: .2rem; }}
  .bar {{ height: 8px; background: #e5e7eb; border-radius: 4px; overflow: hidden; }}
  .fill {{ height: 100%; background: #2563eb; }}
  .summary {{ white-space: pre-wrap; }}
  a {{ color: #2563eb; }}
  footer {{ margin-top: 2rem; color: #6b7280; font-size: .8rem; }}
</style>
</head>
<body>
  <div class="brand">SignalPing</div>
  <h1>{e(s['title'])}</h1>
  <div class="meta">
    {e(s['domain'])} · tier {e(s['source_tier'])} · {e(s['signal_type'])} ·
    published {e(s['published_at'])} · {e(s['corroboration_count'])} source(s)
  </div>
  <p><a href="{e(s['url'])}" rel="noopener noreferrer" target="_blank">Open original source ↗</a></p>
  <div class="score"><span class="total">{s['score']:g}</span><span>/100 Signal Quality Score</span></div>
  <div class="card">
    {bar('Source quality (40%)', dims['source_quality'])}
    {bar('Independent corroboration (35%)', dims['corroboration'])}
    {bar('Timeliness (25%)', dims['timeliness'])}
  </div>
  <div class="card summary">{e(s.get('raw_text') or 'No summary available.')}</div>
  <div class="meta">Keyword: {e(s['keyword'])} · collected {e(s.get('collected_at') or 'n/a')} · id {e(s['id'])}</div>
  <footer>SignalPing Agent · read-only signal detail · data from public first-party and security sources</footer>
</body>
</html>"""
