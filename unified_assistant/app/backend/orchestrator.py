"""End-to-end question orchestrator: parse -> resolve identity -> keyword search -> grounded answer."""

from __future__ import annotations

from typing import Any, Literal

from app.backend.answer_generator import AnswerGenerator
from app.backend.query_parser import QueryParser
from app.config.settings import Settings
from app.connectors.excel_connector import ExcelConnector
from app.connectors.gmail_connector import GmailConnector
from app.database.db import DatabaseManager
from app.services.identity_service import IdentityService
from app.services.keyword_search import KeywordSearchService


class AssistantOrchestrator:
    """Coordinates the read-only retrieval and grounded summarization pipeline."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        excel_connector: ExcelConnector,
        identity_service: IdentityService,
        gmail_connector: GmailConnector | None = None,
        query_parser: QueryParser | None = None,
        answer_generator: AnswerGenerator | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.query_parser = query_parser or QueryParser(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
        )
        self.search_service = KeywordSearchService(
            db=db,
            excel_connector=excel_connector,
            identity_service=identity_service,
            gmail_connector=gmail_connector,
            whatsapp_enabled=settings.whatsapp_enabled,
        )
        self.answer_generator = answer_generator or AnswerGenerator(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
        )

    def handle_question(
        self,
        question: str,
        selected_sources: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run full read-only retrieval and return answer + verified source citations."""
        parsed = self.query_parser.parse(question)
        if selected_sources:
            allowed: list[Literal["gmail", "excel", "whatsapp"]] = [
                s for s in selected_sources if s in {"gmail", "excel", "whatsapp"}  # type: ignore[misc]
            ]
            if allowed:
                parsed = parsed.model_copy(update={"requested_sources": allowed})

        outcome = self.search_service.search(parsed)

        if outcome.status == "ambiguous_person":
            options = "\n".join(
                f"- {c.display_name} ({c.primary_email or c.phone_number or 'no contact'})"
                for c in outcome.ambiguous_candidates
            )
            answer_text = (
                f"{outcome.message}\n\nPossible matches:\n{options}\n\n"
                "Please specify the full name or email address."
            )
            self.db.record_search_history(question, "ambiguous_person")
            return {
                "answer": answer_text,
                "sources": [],
                "unavailable_sources": outcome.unavailable_sources,
                "read_only": self.settings.read_only_mode,
            }

        generated = self.answer_generator.generate(
            question=question,
            evidence=outcome.evidence,
            unavailable_sources=outcome.unavailable_sources,
        )

        by_id = {ev.evidence_id: ev for ev in outcome.evidence}
        verified_sources = [
            {
                "source": by_id[cid].source,
                "title": by_id[cid].title,
                "location": by_id[cid].location,
                "timestamp": by_id[cid].timestamp,
                "structured_data": by_id[cid].structured_data,
            }
            for cid in generated.cited_evidence_ids
            if cid in by_id
        ]

        self.db.record_search_history(question, f"citations={len(verified_sources)}")
        return {
            "answer": generated.answer,
            "sources": verified_sources,
            "unavailable_sources": outcome.unavailable_sources,
            "read_only": self.settings.read_only_mode,
        }
