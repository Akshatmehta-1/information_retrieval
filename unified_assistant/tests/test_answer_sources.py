"""Phase 8 tests: grounded answer generation, payload bounds, citation validation, and orchestrator."""

from pathlib import Path
from types import SimpleNamespace

import openpyxl

from app.backend.answer_generator import AnswerGenerator, build_bounded_context
from app.backend.orchestrator import AssistantOrchestrator
from app.config.settings import Settings
from app.connectors.excel_connector import ExcelConnector
from app.database.db import DatabaseManager
from app.services.identity_service import IdentityService
from app.services.source_normalizer import NormalizedEvidence


def test_payload_context_bounds_limit_items_and_size() -> None:
    """Context builder limits both item count and total characters."""
    items = [
        NormalizedEvidence(
            evidence_id=f"excel:{i}",
            source="excel",
            title=f"Book {i}",
            location=f"book.xlsx | Sheet1 | Row {i}",
            snippet="X" * 800,
        )
        for i in range(15)
    ]
    context, selected = build_bounded_context(items, max_items=8, max_chars=2500)
    assert len(selected) <= 4
    assert len(context) <= 2600


def test_citation_validator_strips_hallucinated_source_ids() -> None:
    """Only source IDs present in retrieved evidence are kept in cited_evidence_ids."""

    class _FakeModels:
        def generate_content(self, model: str, contents: str, config: dict) -> SimpleNamespace:
            return SimpleNamespace(
                text='{"answer": "Rahul confirmed Tracker budget is $5000.", "cited_evidence_ids": ["excel:1", "fake:999"]}'
            )

    gen = AnswerGenerator(api_key="dummy-key", client=SimpleNamespace(models=_FakeModels()))
    evidence = [
        NormalizedEvidence(
            evidence_id="excel:1",
            source="excel",
            title="budget.xlsx (Sheet1, Row 2)",
            sender="Rahul",
            location="budget.xlsx | Sheet1 | Row 2",
            snippet="Project: Tracker | Budget: $5000",
        )
    ]
    res = gen.generate("What is Tracker budget?", evidence)
    assert res.used_gemini is True
    assert res.cited_evidence_ids == ["excel:1"]


def test_orchestrator_end_to_end_grounded_excel_and_gmail_response(tmp_path: Path) -> None:
    """Orchestrator retrieves Excel + stored Gmail records and returns traceable citations."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()
    excel = ExcelConnector(db)
    identity = IdentityService(db)

    wb_path = tmp_path / "tracker.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Milestones"
    ws.append(["Owner", "Project", "Status"])
    ws.append(["Rahul", "Tracker", "Phase 1 Complete"])
    wb.save(wb_path)
    wb.close()
    excel.scan_folders([tmp_path])

    rahul = identity.create_or_get_person(
        display_name="Rahul",
        primary_email="rahul@company.com",
        verified=True,
    )
    db.upsert_source_item(
        source="gmail",
        external_id="msg-55",
        person_id=rahul.id,
        sender="rahul@company.com",
        recipient="me@company.com",
        subject="Tracker Status",
        body_text="Tracker testing starts Monday.",
        timestamp="2026-11-25T09:00:00",
        source_url_or_path="gmail://msg-55",
    )

    orchestrator = AssistantOrchestrator(
        settings=Settings(db_path=tmp_path / "test.db"),
        db=db,
        excel_connector=excel,
        identity_service=identity,
    )
    result = orchestrator.handle_question("What has Rahul shared about Tracker?")
    assert result["read_only"] is True
    assert len(result["sources"]) == 2
    locations = {s["location"] for s in result["sources"]}
    assert "tracker.xlsx | Milestones | Row 2" in locations
    assert "gmail://msg-55" in locations
