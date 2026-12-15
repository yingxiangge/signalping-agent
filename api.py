"""FastAPI service for SignalPing Agent.

Endpoints
---------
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

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse

from core import query as query_service
from core.db import init_db
from core.scheduler import start_scheduler, stop_scheduler

logger = logging.getLogger("signalping.api")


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
