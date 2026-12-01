"""Phase 7 tests: query parsing, multi-source keyword retrieval, ranking, and no vector DB."""

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import openpyxl

from app.backend.query_parser import QueryParser, parse_query_deterministic
from app.connectors.excel_connector import ExcelConnector
from app.database.db import DatabaseManager
from app.services.identity_service import IdentityService
from app.services.keyword_search import KeywordSearchService


def test_deterministic_query_parser_extracts_sender_topic_date_and_source() -> None:
    """Natural-language question parses cleanly into structured filters."""
    parsed = parse_query_deterministic(
        "What has Rahul shared about Tracker in Excel yesterday?",
        today=date(2026, 11, 30),
    )
    assert parsed.sender == "Rahul"
    assert "Tracker" in parsed.topic_keywords
    assert parsed.requested_sources == ["excel"]
    assert parsed.date_from == "2026-11-29"
    assert parsed.parser_mode == "deterministic"


def test_gemini_query_parser_with_mocked_client() -> None:
    """Gemini structured JSON response is validated into ParsedQuery."""

    class _FakeModels:
        def generate_content(self, model: str, contents: str, config: dict) -> SimpleNamespace:
            return SimpleNamespace(
                text='{"sender": "Rahul", "topic_keywords": ["Tracker"], "expanded_keywords": ["milestone"], "date_from": null, "date_to": null, "requested_sources": ["gmail", "excel"]}'
            )

    fake_client = SimpleNamespace(models=_FakeModels())
    parser = QueryParser(api_key="dummy-key", client=fake_client)
    parsed = parser.parse("What has Rahul shared about Tracker?")
    assert parsed.parser_mode == "gemini"
    assert parsed.sender == "Rahul"
    assert parsed.topic_keywords == ["Tracker"]
    assert parsed.expanded_keywords == ["milestone"]


def test_multi_source_keyword_search_and_ambiguity_handling(tmp_path: Path) -> None:
    """Keyword search retrieves ranked Excel + Gmail evidence and stops on ambiguous people."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()
    excel = ExcelConnector(db)
    identity = IdentityService(db)

    # Index sample Excel workbook
    wb_path = tmp_path / "tracker.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Milestones"
    ws.append(["Owner", "Project", "Status"])
    ws.append(["Rahul Sharma", "Tracker", "Budget Approved"])
    wb.save(wb_path)
    wb.close()
    excel.scan_folders([tmp_path])

    # Add canonical person + stored Gmail record
    rahul = identity.create_or_get_person(
        display_name="Rahul Sharma",
        primary_email="rahul@company.com",
        verified=True,
    )
    db.upsert_source_item(
        source="gmail",
        external_id="msg-1",
        person_id=rahul.id,
        sender="rahul@company.com",
        recipient="me@company.com",
        subject="Tracker Budget",
        body_text="Tracker budget is approved for Q4.",
        timestamp="2026-11-20T10:00:00",
        source_url_or_path="gmail://msg-1",
    )

    search_svc = KeywordSearchService(db=db, excel_connector=excel, identity_service=identity)
    parsed = parse_query_deterministic("What has Rahul shared about Tracker?")
    outcome = search_svc.search(parsed)

    assert outcome.status == "ok"
    sources_found = {ev.source for ev in outcome.evidence}
    assert sources_found == {"excel", "gmail"}
    assert "WhatsApp Business (pending official Meta eligibility)" in outcome.unavailable_sources

    # Adding a second Rahul must trigger ambiguity rather than merging
    identity.create_or_get_person(display_name="Rahul Verma", primary_email="rverma@vendor.com", verified=True)
    ambiguous_outcome = search_svc.search(parsed)
    assert ambiguous_outcome.status == "ambiguous_person"
    assert len(ambiguous_outcome.ambiguous_candidates) == 2
