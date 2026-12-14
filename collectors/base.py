"""Shared HTTP helper with timeout + retry."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

logger = logging.getLogger("signalping.collector")

DEFAULT_TIMEOUT = 5.0   # seconds per request
MAX_RETRIES = 1


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def registered_domain(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        parts = host.split(".")
        return ".".join(parts[-2:]) if len(parts) >= 2 else host
    except Exception:
        return url


def safe_get(url: str, *, timeout: float = DEFAULT_TIMEOUT, headers: dict | None = None) -> httpx.Response | None:
    """GET a URL with timeout and one retry. Returns None on any failure."""
    h = {"User-Agent": "SignalPing-Agent/0.1 (Merry Shipmas 2026; public data only)"}
    if headers:
        h.update(headers)
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = httpx.get(url, headers=h, timeout=timeout, follow_redirects=True)
            resp.raise_for_status()
            return resp
        except httpx.TimeoutException:
            logger.warning("timeout fetching %s (attempt %d)", url, attempt + 1)
        except httpx.HTTPStatusError as e:
            logger.warning("HTTP %d fetching %s", e.response.status_code, url)
            return None
        except Exception as e:
            logger.warning("error fetching %s: %s", url, e)
            if attempt == MAX_RETRIES:
                return None
        time.sleep(0.3)
    return None
