"""URL normalization helpers shared by collectors and query output."""
from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Query keys that only exist for campaign/click attribution and add noise
# (and length) to the links we show in chat briefs and cards.
_TRACKING_PREFIXES = ("utm_",)
_TRACKING_KEYS = {
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "igshid",
    "ref_src",
    "ref_url",
    "cmpid",
    "ncid",
    "sr_share",
    "__twitter_impression",
}


def clean_url(url: str) -> str:
    """Strip tracking query parameters from an http(s) URL.

    Non-http(s) values, empty strings and unparseable input are returned as-is
    so callers never lose a link because of normalization.
    """
    raw = (url or "").strip()
    if not raw:
        return raw
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return raw
    if not parts.query:
        return raw
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    kept = [
        (k, v)
        for k, v in pairs
        if not (k.lower().startswith(_TRACKING_PREFIXES) or k.lower() in _TRACKING_KEYS)
    ]
    if len(kept) == len(pairs):
        return raw
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), parts.fragment))
