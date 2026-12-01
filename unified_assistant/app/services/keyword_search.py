"""Multi-source keyword retrieval across Gmail, local Excel, and stored WhatsApp."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from app.backend.query_parser import ParsedQuery
from app.connectors.excel_connector import ExcelConnector
from app.connectors.gmail_connector import GmailConnector, build_gmail_query
from app.database.db import DatabaseManager
from app.services.identity_service import IdentityService, PersonRecord
from app.services.ranking import rank_and_deduplicate
from app.services.source_normalizer import (
    NormalizedEvidence,
    normalize_excel_hit,
    normalize_source_item,
)


@dataclass
class SearchOutcome:
    """Result of multi-source keyword retrieval."""

    status: str  # ok | ambiguous_person | no_results
    evidence: list[NormalizedEvidence] = field(default_factory=list)
    unavailable_sources: list[str] = field(default_factory=list)
    ambiguous_candidates: list[PersonRecord] = field(default_factory=list)
    message: str = ""


class KeywordSearchService:
    """Retrieves evidence using FTS5, SQL filters, Excel lookups, and Gmail syntax."""

    def __init__(
        self,
        db: DatabaseManager,
        excel_connector: ExcelConnector,
        identity_service: IdentityService,
        gmail_connector: GmailConnector | None = None,
        whatsapp_enabled: bool = False,
        profile_id: str = "default",
    ) -> None:
        self.db = db
        self.excel = excel_connector
        self.identity = identity_service
        self.gmail = gmail_connector
        self.whatsapp_enabled = whatsapp_enabled
        self.profile_id = profile_id

    def search(self, parsed: ParsedQuery, limit: int = 20) -> SearchOutcome:
        """Execute keyword search across requested and available sources."""
        person_identifiers: list[str] = []
        resolved_person: PersonRecord | None = None

        if parsed.sender:
            res = self.identity.resolve(parsed.sender)
            if res.status == "ambiguous":
                return SearchOutcome(
                    status="ambiguous_person",
                    ambiguous_candidates=res.candidates,
                    message=res.message,
                )
            if res.status == "resolved" and res.person is not None:
                resolved_person = res.person
                person_identifiers = res.person.search_identifiers()
            else:
                person_identifiers = [parsed.sender]

        all_evidence: list[NormalizedEvidence] = []
        unavailable: list[str] = []

        # Build keyword query from topic keywords (and optional expanded keywords)
        keyword_terms = list(parsed.topic_keywords)
        fts_query = " ".join(keyword_terms)

        # 1. Local Excel retrieval
        if "excel" in parsed.requested_sources:
            excel_query = fts_query or " ".join(person_identifiers)
            if excel_query.strip():
                excel_hits = self.excel.search_rows(excel_query, limit=limit)
                if not excel_hits and person_identifiers and fts_query:
                    excel_hits = self.excel.search_rows(" ".join(person_identifiers), limit=limit)
                if parsed.date_from and parsed.date_from == parsed.date_to:
                    date_filtered = [
                        h for h in excel_hits if parsed.date_from in str(h.get("searchable_text", ""))
                    ]
                    if date_filtered:
                        excel_hits = date_filtered
                all_evidence.extend(normalize_excel_hit(hit) for hit in excel_hits)

        # 2. Gmail retrieval (live API if connected + stored FTS5 Gmail items)
        if "gmail" in parsed.requested_sources:
            if self.gmail and self.gmail.is_connected():
                sender_email = (
                    resolved_person.primary_email
                    if resolved_person and resolved_person.primary_email
                    else parsed.sender
                )
                gmail_date_to = parsed.date_to
                if gmail_date_to and len(gmail_date_to) == 10:
                    try:
                        gmail_date_to = (date.fromisoformat(gmail_date_to) + timedelta(days=1)).isoformat()
                    except ValueError:
                        pass
                gmail_q = build_gmail_query(
                    sender=sender_email,
                    topic=" ".join(parsed.topic_keywords),
                    date_from=parsed.date_from,
                    date_to=gmail_date_to,
                )
                if gmail_q:
                    self.gmail.search_messages(gmail_q, max_results=limit)
            else:
                unavailable.append("Gmail (not connected yet)")

            sender_filter = (
                resolved_person.primary_email
                if resolved_person and resolved_person.primary_email
                else parsed.sender
            )
            stored_gmail = self.db.search_fts(
                keyword_query=fts_query,
                profile_id=self.profile_id,
                source="gmail",
                sender=sender_filter,
                date_from=parsed.date_from,
                date_to=parsed.date_to,
                limit=limit,
            )
            all_evidence.extend(normalize_source_item(row) for row in stored_gmail)

        # 3. WhatsApp Business retrieval (only if officially enabled)
        if "whatsapp" in parsed.requested_sources:
            if not self.whatsapp_enabled:
                unavailable.append("WhatsApp Business (pending official Meta eligibility)")
            else:
                wa_sender = (
                    resolved_person.phone_number
                    if resolved_person and resolved_person.phone_number
                    else parsed.sender
                )
                stored_wa = self.db.search_fts(
                    keyword_query=fts_query,
                    profile_id=self.profile_id,
                    source="whatsapp",
                    sender=wa_sender,
                    date_from=parsed.date_from,
                    date_to=parsed.date_to,
                    limit=limit,
                )
                all_evidence.extend(normalize_source_item(row) for row in stored_wa)

        ranked = rank_and_deduplicate(all_evidence, parsed, person_identifiers=person_identifiers)
        status = "ok" if ranked else "no_results"
        return SearchOutcome(
            status=status,
            evidence=ranked[:limit],
            unavailable_sources=unavailable,
        )
