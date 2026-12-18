"""In-session chat logic for the uAgent.

Handles:
- `ping` -> `pong` (kept from Day 1 for external reachability checks)
- keyword queries -> scored brief via core.query
- in-session follow-up filtering: security / official / latest / more

Deterministic and network-free so it can be unit-tested directly.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field

from core import cards as card_builder
from core import query as query_service
from core.score import parse_dt
from core.scheduler import HOT_KEYWORDS

logger = logging.getLogger("signalping.chat")

SESSION_TTL_SECONDS = 30 * 60

DEFAULT_SHOWN = 5
MORE_SHOWN = 10

HELP_TEXT = (
    "Send a keyword like Ethereum, Bitcoin (BTC), Solana, OpenAI or Binance to get a scored "
    "signal brief (3-dimension Signal Quality Score + source links).\n"
    "Natural-language questions work too, e.g. 'What are the risk signals for BTC this week?'.\n"
    "Follow-ups on the same brief: 'security' · 'official' · 'latest' · 'more'."
)

# Common tickers / synonyms mapped to canonical pool keywords.
_KEYWORD_ALIASES: dict[str, str] = {
    "btc": "bitcoin",
    "bitcoin": "bitcoin",
    "比特币": "bitcoin",
    "eth": "ethereum",
    "ethereum": "ethereum",
    "以太坊": "ethereum",
    "sol": "solana",
    "solana": "solana",
    "bnb": "binance",
    "binance": "binance",
    "币安": "binance",
    "uni": "uniswap",
    "uniswap": "uniswap",
    "gpt": "openai",
    "chatgpt": "openai",
    "openai": "openai",
}

# Exact ping only: avoid treating words like "shipping" as reachability pings.
_PING_RE = re.compile(r"^ping\s*[?!.。]*$")
_QUESTION_MARKERS = (
    "什么", "这周", "今天", "最近", "有哪些", "哪些", "怎么", "如何",
    "为什么", "吗", "呢", "帮我", "请问", "风险信号",
)

_FILTER_KEYWORDS: dict[str, tuple[str, ...]] = {
    "security": ("security", "vulnerab", "cve", "exploit", "advisory", "漏洞", "安全"),
    "official": ("official", "first-party", "first party", "tier 1", "tier1", "官方", "一手"),
    "latest": ("latest", "newest", "most recent", "最新", "最近"),
    "more": ("more", "expand", "next", "继续", "更多", "再给"),
}

_LEAD_NOISE = re.compile(
    r"^(?:what'?s?\s+(?:new|up)\s+(?:with|on|about)?\s*|"
    r"any\s+(?:signals?|news|updates?)\s+(?:about|on|for)?\s*|"
    r"show\s+me(?:\s+(?:signals?|news))?(?:\s+(?:about|on|for))?\s*|"
    r"tell\s+me\s+about\s+|search(?:\s+for)?\s+|query\s+|look\s*up\s+|"
    r"查一下|查查|看看|关于|搜索)\s*"
)
_TRAIL_NOISE = re.compile(
    r"\s*(?:signals?|news|updates?|brief|intel|report|最新消息|最新|消息|简报|信号|[?？!！。.,，])+\s*$"
)
_FILLER = re.compile(
    r"(?<![a-z0-9])(?:only|just|ones?|filter|filters|please|items?)(?![a-z0-9])|只看|只要|仅看|仅|筛出|过滤"
)
_EDGE_PUNCT = " \t\r\n?？!！。.,，:：;；\"'“”‘’()（）[]【】"


def _is_ascii(token: str) -> bool:
    return all(ord(ch) < 128 for ch in token)


def _has_token(low: str, token: str) -> bool:
    if _is_ascii(token):
        return re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", low) is not None
    return token in low


def detect_filters(text: str) -> set[str]:
    low = (text or "").lower()
    return {
        name
        for name, tokens in _FILTER_KEYWORDS.items()
        if any(_has_token(low, tok) for tok in tokens)
    }


def strip_filter_tokens(text: str, filters: set[str]) -> str:
    low = text.lower()
    for name in filters:
        for tok in _FILTER_KEYWORDS[name]:
            if _is_ascii(tok):
                low = re.sub(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", " ", low)
            else:
                low = low.replace(tok, " ")
    return " ".join(low.split())


def _known_keywords() -> list[str]:
    known = {k.lower() for k in HOT_KEYWORDS}
    try:
        known.update(k.lower() for k in query_service.list_keywords())
    except Exception as e:
        logger.warning("could not load pool keywords: %s", e)
    return sorted(known, key=len, reverse=True)


def extract_keyword(text: str) -> str | None:
    """Pull a query keyword out of a free-form chat message."""
    low = " ".join((text or "").lower().split())
    if not low:
        return None
    for kw in _known_keywords():
        if _has_token(low, kw):
            return kw
    for alias, canonical in _KEYWORD_ALIASES.items():
        if _has_token(low, alias):
            return canonical
    cleaned = _LEAD_NOISE.sub("", low)
    cleaned = _FILLER.sub(" ", cleaned)
    cleaned = _TRAIL_NOISE.sub("", cleaned)
    cleaned = " ".join(cleaned.split()).strip(_EDGE_PUNCT)
    if not cleaned or len(cleaned) > 64:
        return None
    # Reject leftover natural-language phrases instead of querying garbage.
    if " " in cleaned or any(m in cleaned for m in _QUESTION_MARKERS):
        return None
    return cleaned


@dataclass
class TurnResult:
    """Text reply plus optional ASI:One interactive card metadata."""

    text: str
    card: dict[str, str] | None = None


@dataclass
class SessionState:
    keyword: str
    all_signals: list[dict]
    window_hours: int
    filters: set[str] = field(default_factory=set)
    shown: int = DEFAULT_SHOWN
    updated_at: float = 0.0


def _matches_filters(signal: dict, filters: set[str]) -> bool:
    if "security" in filters and signal.get("signal_type") != "security":
        return False
    if "official" in filters and int(signal.get("source_tier", 3)) != 1:
        return False
    return True


def _order(signals: list[dict], filters: set[str]) -> list[dict]:
    ordered = [s for s in signals if _matches_filters(s, filters)]
    if "latest" in filters:
        ordered.sort(key=lambda s: parse_dt(s.get("published_at")).timestamp(), reverse=True)
    return ordered


class ChatService:
    """Stateful per-sender chat handler (in-memory sessions)."""

    def __init__(self, *, session_ttl: float = SESSION_TTL_SECONDS, clock=time.time) -> None:
        self._sessions: dict[str, SessionState] = {}
        self._ttl = session_ttl
        self._clock = clock

    def reset(self) -> None:
        self._sessions.clear()

    def _get_session(self, sender: str) -> SessionState | None:
        state = self._sessions.get(sender)
        if state is None:
            return None
        if self._clock() - state.updated_at > self._ttl:
            self._sessions.pop(sender, None)
            return None
        return state

    @staticmethod
    def _safe_card(builder) -> dict[str, str] | None:
        """Build card metadata; any failure degrades to a text-only reply."""
        try:
            return builder()
        except Exception as e:  # noqa: BLE001 - cards must never break chat
            logger.warning("interactive card build failed, sending text only: %s", e)
            return None

    def _render_turn(self, state: SessionState, signals: list[dict]) -> TurnResult:
        shown = signals[: state.shown]
        brief = {
            "keyword": state.keyword,
            "window_hours": state.window_hours,
            "signals": shown,
        }
        text = query_service.format_brief(brief)
        card = self._safe_card(
            lambda: card_builder.build_brief_card(state.keyword, shown, state.window_hours)
        )
        return TurnResult(text=text, card=card)

    def handle(self, sender: str, text: str) -> str:
        return self.handle_turn(sender, text).text

    def handle_turn(self, sender: str, text: str) -> TurnResult:
        raw = (text or "").strip()
        # Card buttons send a selection JSON when the user @mentions the agent
        # directly; map it back to the plain command the parser understands.
        selected = card_builder.selection_to_text(raw)
        if selected is not None:
            raw = selected
        if not raw:
            return TurnResult(HELP_TEXT, self._safe_card(card_builder.build_help_card))
        low = raw.lower()
        if _PING_RE.match(low.strip()):
            return TurnResult("pong")

        filters = detect_filters(low)
        keyword = extract_keyword(strip_filter_tokens(low, filters))
        session = self._get_session(sender)

        if session and filters and (keyword is None or keyword == session.keyword):
            return self._apply_followup(sender, session, filters)
        if keyword is None:
            return TurnResult(HELP_TEXT, self._safe_card(card_builder.build_help_card))
        return self._new_query(sender, keyword, filters)

    def _new_query(self, sender: str, keyword: str, filters: set[str]) -> TurnResult:
        brief = query_service.get_brief(keyword, limit=query_service.MAX_LIMIT)
        all_signals = brief.get("signals") or []
        shown = MORE_SHOWN if "more" in filters else DEFAULT_SHOWN
        active_filters = set(filters) - {"more"}
        window_hours = brief.get("window_hours", query_service.DEFAULT_MAX_AGE_HOURS)
        if not all_signals:
            self._sessions.pop(sender, None)
            return TurnResult(query_service.format_brief(brief))

        ordered = _order(all_signals, active_filters)
        state = SessionState(
            keyword=keyword,
            all_signals=all_signals,
            window_hours=window_hours,
            filters=active_filters,
            shown=shown,
            updated_at=self._clock(),
        )
        if not ordered:
            # Pool has signals for the keyword but none match the requested filter.
            self._sessions[sender] = state
            return TurnResult(
                self._empty_filter_reply(state, active_filters),
                self._safe_card(
                    lambda: card_builder.build_brief_card(keyword, [], window_hours)
                ),
            )
        self._sessions[sender] = state
        return self._render_turn(state, ordered)

    def _apply_followup(self, sender: str, session: SessionState, filters: set[str]) -> TurnResult:
        new_filters = set(filters) - {"more"}
        combined = session.filters | new_filters
        shown = MORE_SHOWN if "more" in filters else max(session.shown, DEFAULT_SHOWN)
        ordered = _order(session.all_signals, combined)
        if not ordered:
            return TurnResult(
                self._empty_filter_reply(session, combined),
                self._safe_card(
                    lambda: card_builder.build_brief_card(session.keyword, [], session.window_hours)
                ),
            )
        session.filters = combined
        session.shown = shown
        session.updated_at = self._clock()
        self._sessions[sender] = session
        return self._render_turn(session, ordered)

    def _empty_filter_reply(self, state: SessionState, filters: set[str]) -> str:
        label = ", ".join(sorted(filters)) or "requested"
        return (
            f"No signals for '{state.keyword}' match filter: {label}. "
            f"Pool has {len(state.all_signals)} signal(s) for this keyword; "
            "try 'more' or send a new keyword."
        )
