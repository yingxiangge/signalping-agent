"""ASI:One Interactive Card builders (Agent Chat Protocol metadata content).

Reference: ASI Interactive Cards v1
(https://innovationlab.fetch.ai/resources/docs/interactive-cards/asi-interactive-cards).
A card is a ``MetadataContent`` block whose ``metadata`` carries
``card_protocol_version="1"``, ``requires_card_interaction="true"``,
``card_kind`` and a JSON-stringified ``card_payload``.

All builders return plain ``dict[str, str]`` metadata (or raise). Callers in
``core.chat`` treat any exception as "text only" so a card bug can never break
the chat reply.
"""
from __future__ import annotations

import json
import os
from datetime import timezone

from core.score import parse_dt

CARD_PROTOCOL_VERSION = "1"
PREFERRED_DRAWER_WIDTH_PX = "560"

# Base URL used for detail-page links when a signal has no usable source URL.
PUBLIC_BASE_URL = os.environ.get(
    "SIGNALPING_PUBLIC_BASE_URL", "https://signalping.yingxianghub.com"
).rstrip("/")

FOLLOWUP_BUTTONS: tuple[str, ...] = ("security", "official", "latest", "more")

# Tappable example keywords for the help card: (button label, canonical keyword).
HELP_EXAMPLES: tuple[tuple[str, str], ...] = (
    ("Ethereum", "ethereum"),
    ("Bitcoin (BTC)", "bitcoin"),
    ("OpenAI", "openai"),
)

MAX_TITLE_CHARS = 160


def _metadata(card_kind: str, payload: dict) -> dict[str, str]:
    return {
        "card_protocol_version": CARD_PROTOCOL_VERSION,
        "requires_card_interaction": "true",
        "card_kind": card_kind,
        "card_payload": json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        "preferred_drawer_width_px": PREFERRED_DRAWER_WIDTH_PX,
    }


def _followup_buttons() -> list[dict]:
    return [
        {
            "type": "button",
            "label": label,
            "action": {"selection": {"action": "followup", "filter": label}},
        }
        for label in FOLLOWUP_BUTTONS
    ]


def _link_for(signal: dict) -> tuple[str, str]:
    """Return (href, button label) for a signal: source URL, else detail page."""
    url = str(signal.get("url") or "").strip()
    if url.startswith("http://") or url.startswith("https://"):
        return url, "Open source"
    detail = f"{PUBLIC_BASE_URL}{signal.get('detail_path') or '/b/' + str(signal.get('id', ''))}"
    return detail, "Open details"


def _fmt_published(published_at: object) -> str:
    raw = str(published_at or "").strip()
    if not raw:
        return "time unknown"
    try:
        dt = parse_dt(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (ValueError, TypeError, OverflowError):
        return raw[:32]


def _score_variant(score: float) -> str:
    if score >= 70:
        return "success"
    if score >= 50:
        return "info"
    return "warning"


def _signal_item(signal: dict) -> dict:
    title = " ".join(str(signal.get("title") or "(untitled)").split())[:MAX_TITLE_CHARS]
    score = float(signal.get("score", 0) or 0)
    tier = int(signal.get("source_tier", 3) or 3)
    signal_type = str(signal.get("signal_type") or "general")
    domain = str(signal.get("domain") or "").strip()
    href, link_label = _link_for(signal)
    meta_parts = [p for p in (domain, _fmt_published(signal.get("published_at"))) if p]
    badges = [
        {"type": "badge", "label": f"Score {score:.1f}", "variant": _score_variant(score)},
        {"type": "badge", "label": f"tier {tier}", "variant": "info"},
        {"type": "badge", "label": signal_type, "variant": "warning" if signal_type == "security" else "info"},
    ]
    return {
        "children": [
            {"type": "heading", "value": title, "level": 3},
            {"type": "group", "direction": "row", "gap": 8, "children": badges},
            {"type": "text", "value": " · ".join(meta_parts), "style": "muted"},
            {"type": "button", "label": link_label, "action": {"redirect": href}},
        ]
    }


def build_brief_card(keyword: str, signals: list[dict], window_hours: int) -> dict[str, str]:
    """Build the signal-list card: one item per signal + follow-up buttons."""
    signals = list(signals or [])[:10]
    subtitle = (
        f"{len(signals)} signal(s) · last {int(window_hours)}h · "
        "Signal Quality Score"
    )
    children: list[dict] = []
    if signals:
        children.append({"type": "list", "items": [_signal_item(s) for s in signals]})
    else:
        children.append(
            {"type": "text", "value": "No signals match the current filter.", "style": "muted"}
        )
    children.append({"type": "divider"})
    children.append(
        {
            "type": "text",
            "value": "Refine this brief:",
            "style": "muted",
        }
    )
    children.append(
        {"type": "group", "direction": "row", "gap": 8, "children": _followup_buttons()}
    )
    payload = {
        "root": {
            "type": "section",
            "title": f"SignalPing · {keyword}",
            "subtitle": subtitle,
            "children": children,
        }
    }
    return _metadata("custom", payload)


def build_help_card() -> dict[str, str]:
    """Build the help card with tappable example keyword buttons."""
    buttons = [
        {
            "type": "button",
            "label": label,
            "primary": i == 0,
            "action": {"selection": {"action": "query", "keyword": canonical}},
        }
        for i, (label, canonical) in enumerate(HELP_EXAMPLES)
    ]
    payload = {
        "root": {
            "type": "section",
            "title": "SignalPing · pick a keyword",
            "subtitle": "Tap a keyword to get a scored signal brief (48h window)",
            "children": [
                {
                    "type": "text",
                    "value": (
                        "Or type any Web3/AI keyword, e.g. 'BTC 这周有什么风险信号'. "
                        "Follow-ups: security · official · latest · more."
                    ),
                    "style": "muted",
                },
                {"type": "group", "direction": "row", "gap": 8, "children": buttons},
            ],
        }
    }
    return _metadata("custom", payload)


def selection_to_text(text: str) -> str | None:
    """Map a JSON card-selection payload to the plain chat command it stands for.

    Returns ``None`` for anything that is not a JSON object (including planner
    prose), so callers keep the original text and let the existing keyword /
    filter parsing handle it.
    """
    raw = (text or "").strip()
    if not raw.startswith("{"):
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    for key in ("filter", "followup"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().lower()
    for key in ("keyword", "query"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().lower()
    action = data.get("action")
    if isinstance(action, str) and action.strip():
        return action.strip().lower()
    return None
