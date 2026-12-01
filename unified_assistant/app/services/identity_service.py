"""Canonical person identity registry with strict ambiguity handling."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Literal

from app.database.db import DatabaseManager

_PHONE_DIGITS_RE = re.compile(r"\D+")


def normalize_phone(raw: str) -> str:
    """Normalize phone numbers to digits for exact matching."""
    digits = _PHONE_DIGITS_RE.sub("", raw or "")
    return digits


@dataclass(frozen=True)
class PersonRecord:
    """Canonical person entity across Gmail, WhatsApp, and Excel."""

    id: int
    display_name: str
    primary_email: str = ""
    phone_number: str = ""
    aliases: list[str] = field(default_factory=list)
    verified: bool = False

    def search_identifiers(self) -> list[str]:
        """Return all non-empty verified identifiers for cross-source lookup."""
        items: list[str] = []
        for candidate in [self.primary_email, self.phone_number, self.display_name, *self.aliases]:
            cleaned = candidate.strip()
            if cleaned and cleaned not in items:
                items.append(cleaned)
        return items


@dataclass(frozen=True)
class ResolutionResult:
    """Outcome of resolving a name, email, or phone number."""

    status: Literal["resolved", "ambiguous", "not_found"]
    person: PersonRecord | None = None
    candidates: list[PersonRecord] = field(default_factory=list)
    message: str = ""


class IdentityService:
    """Manages canonical people and prevents silent merging of ambiguous names."""

    def __init__(self, db: DatabaseManager, profile_id: str = "default") -> None:
        self.db = db
        self.profile_id = profile_id

    def _row_to_person(self, row: object) -> PersonRecord:
        aliases_raw = row["aliases"] or "[]"
        try:
            aliases = json.loads(aliases_raw)
        except Exception:
            aliases = []
        return PersonRecord(
            id=int(row["id"]),
            display_name=str(row["display_name"]),
            primary_email=str(row["primary_email"] or ""),
            phone_number=str(row["phone_number"] or ""),
            aliases=[str(a) for a in aliases if str(a).strip()],
            verified=bool(row["verified"]),
        )

    def list_people(self) -> list[PersonRecord]:
        """List all canonical people for the active profile."""
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM people WHERE profile_id = ? ORDER BY display_name, id",
                (self.profile_id,),
            ).fetchall()
            return [self._row_to_person(r) for r in rows]

    def get_person(self, person_id: int) -> PersonRecord | None:
        """Fetch a single person by ID within the active profile."""
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM people WHERE id = ? AND profile_id = ?",
                (person_id, self.profile_id),
            ).fetchone()
            return self._row_to_person(row) if row else None

    def create_or_get_person(
        self,
        display_name: str,
        primary_email: str = "",
        phone_number: str = "",
        aliases: list[str] | None = None,
        verified: bool = False,
    ) -> PersonRecord:
        """Create a new person unless an exact verified email or phone already matches.

        Never merges two people solely because they share a display_name or first name.
        """
        clean_name = display_name.strip()
        if not clean_name:
            raise ValueError("display_name cannot be empty.")

        clean_email = primary_email.strip().lower()
        clean_phone = normalize_phone(phone_number)

        people = self.list_people()
        if clean_email:
            for person in people:
                if person.primary_email.strip().lower() == clean_email:
                    return person
        if clean_phone:
            for person in people:
                if normalize_phone(person.phone_number) == clean_phone:
                    return person

        person_id = self.db.upsert_person(
            display_name=clean_name,
            primary_email=clean_email,
            phone_number=phone_number.strip(),
            aliases=[a.strip() for a in (aliases or []) if a.strip()],
            verified=verified,
            profile_id=self.profile_id,
        )
        created = self.get_person(person_id)
        assert created is not None
        return created

    def confirm_mapping(
        self,
        person_id: int,
        primary_email: str | None = None,
        phone_number: str | None = None,
        add_alias: str | None = None,
        verified: bool = True,
    ) -> PersonRecord:
        """Apply a user-confirmed mapping of email, phone, or Excel alias to a person."""
        existing = self.get_person(person_id)
        if not existing:
            raise KeyError(f"Person {person_id} not found.")

        new_email = existing.primary_email if primary_email is None else primary_email.strip().lower()
        new_phone = existing.phone_number if phone_number is None else phone_number.strip()
        aliases = list(existing.aliases)
        if add_alias and add_alias.strip() and add_alias.strip() not in aliases:
            aliases.append(add_alias.strip())

        with self.db.connection() as conn:
            conn.execute(
                """
                UPDATE people
                SET primary_email = ?, phone_number = ?, aliases = ?, verified = ?, updated_at = datetime('now')
                WHERE id = ? AND profile_id = ?
                """,
                (new_email, new_phone, json.dumps(aliases), int(verified), person_id, self.profile_id),
            )
        updated = self.get_person(person_id)
        assert updated is not None
        return updated

    def resolve(self, identifier: str) -> ResolutionResult:
        """Resolve an email, phone, or name without silently merging ambiguous matches."""
        query = (identifier or "").strip()
        if not query:
            return ResolutionResult(status="not_found", message="Empty person identifier.")

        people = self.list_people()
        q_lower = query.lower()

        # 1. Exact email match
        if "@" in q_lower:
            email_matches = [p for p in people if p.primary_email.strip().lower() == q_lower]
            if len(email_matches) == 1:
                return ResolutionResult(
                    status="resolved",
                    person=email_matches[0],
                    candidates=email_matches,
                    message=f"Matched verified email {q_lower}.",
                )

        # 2. Exact phone match
        q_phone = normalize_phone(query)
        if len(q_phone) >= 7:
            phone_matches = [p for p in people if normalize_phone(p.phone_number) == q_phone]
            if len(phone_matches) == 1:
                return ResolutionResult(
                    status="resolved",
                    person=phone_matches[0],
                    candidates=phone_matches,
                    message=f"Matched phone number {query}.",
                )

        # 3. Exact display_name or alias match
        exact_name_matches = [
            p
            for p in people
            if p.display_name.strip().lower() == q_lower
            or any(a.strip().lower() == q_lower for a in p.aliases)
        ]
        if len(exact_name_matches) == 1:
            return ResolutionResult(
                status="resolved",
                person=exact_name_matches[0],
                candidates=exact_name_matches,
                message=f"Matched {exact_name_matches[0].display_name}.",
            )
        if len(exact_name_matches) > 1:
            return ResolutionResult(
                status="ambiguous",
                candidates=exact_name_matches,
                message=f"Multiple people match '{query}'. Please select the right person.",
            )

        # 4. Word/token match (e.g., first name 'Rahul' matching 'Rahul Sharma' & 'Rahul Verma')
        token_matches = [
            p
            for p in people
            if q_lower in p.display_name.lower().split()
            or any(q_lower in a.lower().split() for a in p.aliases)
        ]
        if len(token_matches) == 1:
            return ResolutionResult(
                status="resolved",
                person=token_matches[0],
                candidates=token_matches,
                message=f"Matched {token_matches[0].display_name}.",
            )
        if len(token_matches) > 1:
            return ResolutionResult(
                status="ambiguous",
                candidates=token_matches,
                message=f"'{query}' matches {len(token_matches)} people. Please confirm which one.",
            )

        return ResolutionResult(status="not_found", message=f"No person found matching '{query}'.")
