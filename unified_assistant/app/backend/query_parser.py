"""Query parser: Gemini structured JSON extraction with deterministic fallback."""

from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

logger = logging.getLogger("unified_assistant.query_parser")

_STOPWORDS = {
    "what", "has", "have", "had", "did", "does", "do", "is", "are", "was", "were",
    "can", "could", "would", "will", "should", "you", "your", "out", "any", "all",
    "the", "a", "an", "about", "on", "in", "at", "for", "to", "of", "and", "or",
    "me", "my", "please", "find", "show", "get", "tell", "give", "shared", "share",
    "sent", "send", "latest", "update", "updates", "from", "by", "with", "regarding",
    "gmail", "email", "emails", "mail", "excel", "sheet", "sheets", "spreadsheet",
    "workbook", "csv", "whatsapp", "message", "messages", "today", "yesterday",
    "ids", "id", "records", "record", "data", "info", "information", "last", "past",
    "days", "week", "month", "details", "detail", "worked", "working", "work",
    "done", "listed", "mention", "mentioned", "contain", "contains", "related",
    "associated", "everything", "anything", "something",
}

_SENDER_PATTERNS = [
    re.compile(r"\bfrom\s+([A-Za-z0-9_.@+\-]+(?:\s+[A-Z][a-z]+)?)", re.IGNORECASE),
    re.compile(r"\b(?:what|which)\s+(?:has|have|did)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+(?:shared|sent|said|written)", re.IGNORECASE),
    re.compile(r"\bsent\s+by\s+([A-Za-z0-9_.@+\-]+(?:\s+[A-Z][a-z]+)?)", re.IGNORECASE),
    re.compile(r"\bby\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)", re.IGNORECASE),
]

_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_NATURAL_DATE_DMY_RE = re.compile(
    r"\b(\d{1,2})\s+(january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+(\d{4})\b",
    re.IGNORECASE,
)
_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_WORD_RE = re.compile(r"[A-Za-z0-9_.\-]+")


class ParsedQuery(BaseModel):
    """Structured search filters extracted from a natural-language question."""

    raw_query: str
    sender: str | None = None
    topic_keywords: list[str] = Field(default_factory=list)
    expanded_keywords: list[str] = Field(default_factory=list)
    date_from: str | None = None
    date_to: str | None = None
    requested_sources: list[Literal["gmail", "excel", "whatsapp"]] = Field(
        default_factory=lambda: ["gmail", "excel", "whatsapp"]
    )
    parser_mode: Literal["gemini", "deterministic"] = "deterministic"


def parse_query_deterministic(question: str, today: date | None = None) -> ParsedQuery:
    """Extract sender, topic keywords, dates, and sources without an LLM call."""
    text = question.strip()
    lower = text.lower()
    ref_today = today or date.today()

    # 1. Extract sender
    sender: str | None = None
    for pattern in _SENDER_PATTERNS:
        match = pattern.search(text)
        if match:
            candidate = match.group(1).strip(" ?.,")
            if candidate.lower() not in _STOPWORDS:
                sender = candidate
                break

    # 2. Extract dates
    date_from: str | None = None
    date_to: str | None = None
    iso_dates = _ISO_DATE_RE.findall(text)
    natural_dates: list[str] = []
    for day_s, mon_s, yr_s in _NATURAL_DATE_DMY_RE.findall(text):
        mon_num = _MONTHS.get(mon_s.lower())
        if mon_num:
            try:
                natural_dates.append(date(int(yr_s), mon_num, int(day_s)).isoformat())
            except ValueError:
                pass
    all_dates = iso_dates or natural_dates
    if len(all_dates) >= 2:
        date_from, date_to = all_dates[0], all_dates[1]
    elif len(all_dates) == 1:
        date_from = all_dates[0]
        date_to = all_dates[0]
    elif "today" in lower:
        date_from = ref_today.isoformat()
        date_to = ref_today.isoformat()
    elif "yesterday" in lower:
        y = (ref_today - timedelta(days=1)).isoformat()
        date_from, date_to = y, y
    elif "last 7 days" in lower or "past week" in lower:
        date_from = (ref_today - timedelta(days=7)).isoformat()
        date_to = ref_today.isoformat()

    # 3. Requested sources
    sources: list[Literal["gmail", "excel", "whatsapp"]] = []
    if any(w in lower for w in ("gmail", "email", "emails", "mail")):
        sources.append("gmail")
    if any(w in lower for w in ("excel", "spreadsheet", "workbook", "sheet", "csv")):
        sources.append("excel")
    if "whatsapp" in lower:
        sources.append("whatsapp")
    if not sources:
        sources = ["gmail", "excel", "whatsapp"]

    # 4. Topic keywords (excluding stopwords, sender tokens, and ISO dates)
    sender_tokens = set(sender.lower().split()) if sender else set()
    keywords: list[str] = []
    for token in _WORD_RE.findall(text):
        tok_lower = token.lower()
        if tok_lower in _STOPWORDS or tok_lower in sender_tokens:
            continue
        if token in iso_dates or len(token) < 2:
            continue
        if token not in keywords:
            keywords.append(token)

    return ParsedQuery(
        raw_query=text,
        sender=sender,
        topic_keywords=keywords,
        expanded_keywords=[],
        date_from=date_from,
        date_to=date_to,
        requested_sources=sources,
        parser_mode="deterministic",
    )


class QueryParser:
    """Uses Gemini structured JSON output when configured; falls back deterministically."""

    def __init__(
        self,
        api_key: str = "",
        model: str = "gemini-3.8-flash",
        client: Any | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.model = model
        self._client = client

    def parse(self, question: str) -> ParsedQuery:
        """Parse a natural-language question into a validated ParsedQuery."""
        if not self.api_key and self._client is None:
            return parse_query_deterministic(question)

        try:
            client = self._client
            if client is None:
                from google import genai

                client = genai.Client(api_key=self.api_key, http_options={"timeout": 15000})

            prompt = (
                "Extract structured search filters from the user question as JSON.\n"
                f"Today's date is {date.today().isoformat()}.\n"
                "Fields: sender (string or null), topic_keywords (list of core topic nouns/terms, NOT filler words like 'records', 'emails', 'ids', 'yesterday'), "
                "expanded_keywords (up to 4 related keyword synonyms), "
                "date_from (YYYY-MM-DD or null), date_to (YYYY-MM-DD or null), "
                "requested_sources (subset of ['gmail', 'excel', 'whatsapp']).\n"
                f"Question: {question}"
            )
            response = client.models.generate_content(
                model=self.model,
                contents=prompt,
                config={"response_mime_type": "application/json"},
            )
            data = json.loads(response.text)
            return ParsedQuery(
                raw_query=question.strip(),
                sender=data.get("sender") or None,
                topic_keywords=[str(k) for k in data.get("topic_keywords", []) if str(k).strip()],
                expanded_keywords=[str(k) for k in data.get("expanded_keywords", [])[:4] if str(k).strip()],
                date_from=data.get("date_from") or None,
                date_to=data.get("date_to") or None,
                requested_sources=data.get("requested_sources") or ["gmail", "excel", "whatsapp"],
                parser_mode="gemini",
            )
        except Exception as exc:
            logger.warning("Gemini query parsing failed, using deterministic fallback: %s", exc)
            return parse_query_deterministic(question)
