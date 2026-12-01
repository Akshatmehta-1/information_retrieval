"""Deterministic keyword ranking and deduplication (no semantic/vector scoring)."""

from __future__ import annotations

from app.backend.query_parser import ParsedQuery
from app.services.source_normalizer import NormalizedEvidence


def rank_and_deduplicate(
    items: list[NormalizedEvidence],
    parsed: ParsedQuery,
    person_identifiers: list[str] | None = None,
) -> list[NormalizedEvidence]:
    """Score, deduplicate, and sort evidence by exact sender, phrase, keyword, and date."""
    deduped: dict[tuple[str, str], NormalizedEvidence] = {}
    identifiers = [i.lower() for i in (person_identifiers or []) if i.strip()]
    if parsed.sender:
        identifiers.append(parsed.sender.lower())

    topic_phrase = " ".join(parsed.topic_keywords).lower().strip()
    keywords = [k.lower() for k in parsed.topic_keywords if k.strip()]
    expanded = [k.lower() for k in parsed.expanded_keywords if k.strip()]

    for item in items:
        key = (item.source, item.location + "::" + item.snippet[:120])
        haystack = f"{item.title} {item.sender} {item.snippet}".lower()
        sender_lower = item.sender.lower()

        score = 0.0
        for ident in identifiers:
            if ident in sender_lower or ident in haystack:
                score += 5.0
                break

        if topic_phrase and len(keywords) > 1 and topic_phrase in haystack:
            score += 4.0

        for kw in keywords:
            if kw in haystack:
                score += 2.0

        for exp in expanded:
            if exp in haystack:
                score += 0.8

        if item.timestamp:
            score += 0.5

        scored = item.model_copy(update={"score": round(score, 3)})
        existing = deduped.get(key)
        if existing is None or scored.score > existing.score:
            deduped[key] = scored

    return sorted(
        deduped.values(),
        key=lambda ev: (ev.score, ev.timestamp),
        reverse=True,
    )
