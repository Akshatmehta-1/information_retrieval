"""Phase 6 tests: canonical person identity matching and ambiguity handling."""

from pathlib import Path

from app.database.db import DatabaseManager
from app.services.identity_service import IdentityService


def test_exact_email_and_phone_resolve_without_ambiguity(tmp_path: Path) -> None:
    """Verified email and phone identifiers resolve unambiguously even with shared names."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()
    svc = IdentityService(db)

    p1 = svc.create_or_get_person(
        display_name="Rahul Sharma",
        primary_email="rahul.sharma@company.com",
        phone_number="+91 98765 00001",
        verified=True,
    )
    p2 = svc.create_or_get_person(
        display_name="Rahul Verma",
        primary_email="rahul.verma@vendor.com",
        phone_number="+91 98765 00002",
        verified=True,
    )

    assert p1.id != p2.id

    res_email = svc.resolve("rahul.verma@vendor.com")
    assert res_email.status == "resolved"
    assert res_email.person is not None
    assert res_email.person.id == p2.id

    res_phone = svc.resolve("919876500001")
    assert res_phone.status == "resolved"
    assert res_phone.person is not None
    assert res_phone.person.id == p1.id


def test_ambiguous_first_name_does_not_merge_people(tmp_path: Path) -> None:
    """Two people sharing a first name must stay separate and trigger disambiguation."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()
    svc = IdentityService(db)

    svc.create_or_get_person(display_name="Rahul", primary_email="r1@company.com", verified=True)
    svc.create_or_get_person(display_name="Rahul", primary_email="r2@company.com", verified=True)

    assert len(svc.list_people()) == 2

    res = svc.resolve("Rahul")
    assert res.status == "ambiguous"
    assert res.person is None
    assert len(res.candidates) == 2


def test_user_confirmed_mapping_links_excel_alias(tmp_path: Path) -> None:
    """User-confirmed mapping attaches Excel alias to canonical person."""
    db = DatabaseManager(tmp_path / "test.db")
    db.initialize()
    svc = IdentityService(db)

    p = svc.create_or_get_person(display_name="Anita Desai", primary_email="anita@company.com")
    updated = svc.confirm_mapping(
        p.id,
        phone_number="+91 99999 11111",
        add_alias="A. Desai",
        verified=True,
    )

    assert updated.verified is True
    assert "A. Desai" in updated.aliases

    res = svc.resolve("A. Desai")
    assert res.status == "resolved"
    assert res.person is not None
    assert res.person.id == p.id
