"""Local FastAPI backend for the Unified Information Retrieval Assistant."""

import json
import logging
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.backend.orchestrator import AssistantOrchestrator
from app.config.settings import Settings, get_settings
from app.connectors.excel_connector import ExcelConnector
from app.connectors.gmail_connector import GmailConnector
from app.connectors.whatsapp_connector import (
    WhatsAppConnector,
    verify_meta_signature,
    verify_webhook_challenge,
)
from app.database.db import DatabaseManager
from app.security.credential_store import CredentialStore
from app.services.file_discovery import is_protected_or_root_path
from app.services.identity_service import IdentityService

logger = logging.getLogger("unified_assistant.api")


class HealthResponse(BaseModel):
    """Health check response model."""

    status: Literal["ok"]
    app_name: str
    app_env: str
    read_only_mode: bool


class SourceStatusItem(BaseModel):
    """Connection or readiness status for a single source or service."""

    name: str
    status: str
    detail: str


class StatusResponse(BaseModel):
    """Overall system and source readiness status."""

    read_only_mode: bool
    sources: list[SourceStatusItem]


class ChatRequest(BaseModel):
    """Incoming user question payload."""

    query: str = Field(..., min_length=1, max_length=2000)
    selected_sources: list[str] | None = Field(default=None)


class SourceReference(BaseModel):
    """Traceable citation reference for a retrieved item."""

    source: str
    title: str
    location: str
    timestamp: str = ""
    structured_data: dict[str, Any] = Field(default_factory=dict)


class ChatResponse(BaseModel):
    """Assistant response with grounded citations and availability notes."""

    answer: str
    sources: list[SourceReference] = Field(default_factory=list)
    unavailable_sources: list[str] = Field(default_factory=list)
    read_only: bool = True


class FolderRequest(BaseModel):
    """Approved folder path to add for local Excel scanning."""

    folder_path: str = Field(..., min_length=1)


class PersonCreateRequest(BaseModel):
    """Create or confirm a canonical person record."""

    display_name: str = Field(..., min_length=1)
    primary_email: str = ""
    phone_number: str = ""
    aliases: list[str] = Field(default_factory=list)
    verified: bool = True


def _load_approved_folders(db: DatabaseManager, profile_id: str = "default") -> list[str]:
    with db.connection() as conn:
        row = conn.execute(
            "SELECT cursor_or_hash FROM sync_state WHERE profile_id = ? AND identifier = 'excel_approved_folders'",
            (profile_id,),
        ).fetchone()
        if not row or not row["cursor_or_hash"]:
            return []
        return json.loads(row["cursor_or_hash"])


def _save_approved_folders(db: DatabaseManager, folders: list[str], profile_id: str = "default") -> None:
    with db.connection() as conn:
        conn.execute(
            """
            INSERT INTO sync_state (profile_id, identifier, cursor_or_hash, status)
            VALUES (?, 'excel_approved_folders', ?, 'configured')
            ON CONFLICT(profile_id, identifier) DO UPDATE SET
                cursor_or_hash = excluded.cursor_or_hash,
                last_checked_at = datetime('now'),
                status = 'configured'
            """,
            (profile_id, json.dumps(folders)),
        )


def _build_source_statuses(
    settings: Settings,
    db: DatabaseManager,
    gmail_connector: GmailConnector | None = None,
) -> list[SourceStatusItem]:
    gmail_connected = gmail_connector.is_connected() if gmail_connector else False
    gmail_configured = bool(settings.gmail_client_secret_path.strip())
    gemini_configured = bool(settings.gemini_api_key.strip())
    folders = _load_approved_folders(db)
    with db.connection() as conn:
        excel_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM excel_files WHERE profile_id = 'default' AND scan_status = 'indexed'"
        ).fetchone()["cnt"]

    whatsapp_detail = (
        "Enabled (awaiting webhook/verification)"
        if settings.whatsapp_enabled
        else "Pending / Not configured (Phase 10-11)"
    )

    if gmail_connected:
        gmail_status, gmail_detail = "connected", "Authorized (read-only)"
    elif gmail_configured:
        gmail_status, gmail_detail = "configured", "OAuth client ready — click Connect Gmail"
    else:
        gmail_status, gmail_detail = "not_configured", "Credentials not added yet (Phase 11)"

    return [
        SourceStatusItem(
            name="Gmail",
            status=gmail_status,
            detail=gmail_detail,
        ),
        SourceStatusItem(
            name="Local Excel",
            status="indexed" if excel_count > 0 else ("approved" if folders else "ready_for_setup"),
            detail=f"{len(folders)} approved folder(s), {excel_count} workbook(s) indexed",
        ),
        SourceStatusItem(
            name="WhatsApp Business",
            status="configured" if settings.whatsapp_enabled else "pending",
            detail=whatsapp_detail,
        ),
        SourceStatusItem(
            name="Gemini AI",
            status="configured" if gemini_configured else "not_configured",
            detail=(
                f"Model: {settings.gemini_model}"
                if gemini_configured
                else "API key not added yet (Phase 11)"
            ),
        ),
    ]


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the local FastAPI application."""
    cfg = settings or get_settings()
    cfg.ensure_directories()
    db = DatabaseManager(cfg.db_path)
    db.initialize()
    excel_connector = ExcelConnector(db)
    identity_service = IdentityService(db)
    gmail_connector = GmailConnector(
        db,
        credential_store=CredentialStore(fallback_dir=cfg.data_dir / ".secrets"),
    )
    whatsapp_connector = WhatsAppConnector(db, own_phone_number=cfg.whatsapp_phone_number_id)
    orchestrator = AssistantOrchestrator(
        settings=cfg,
        db=db,
        excel_connector=excel_connector,
        identity_service=identity_service,
        gmail_connector=gmail_connector,
    )

    app = FastAPI(title=cfg.app_name, version="0.4.0")

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            app_name=cfg.app_name,
            app_env=cfg.app_env,
            read_only_mode=cfg.read_only_mode,
        )

    @app.get("/status", response_model=StatusResponse)
    def status() -> StatusResponse:
        return StatusResponse(
            read_only_mode=cfg.read_only_mode,
            sources=_build_source_statuses(cfg, db, gmail_connector=gmail_connector),
        )

    @app.get("/excel/folders")
    def get_excel_folders() -> dict[str, list[str]]:
        return {"folders": _load_approved_folders(db)}

    @app.post("/excel/folders")
    def add_excel_folder(payload: FolderRequest) -> dict[str, object]:
        folder = Path(payload.folder_path).expanduser().resolve()
        if not folder.exists() or not folder.is_dir():
            raise HTTPException(status_code=400, detail="Folder does not exist.")
        if is_protected_or_root_path(folder):
            raise HTTPException(status_code=400, detail="Root or protected system folders cannot be scanned.")
        folders = _load_approved_folders(db)
        if str(folder) not in folders:
            folders.append(str(folder))
            _save_approved_folders(db, folders)
        return {"folders": folders}

    @app.post("/excel/scan")
    def scan_excel() -> dict[str, object]:
        folders = [Path(p) for p in _load_approved_folders(db)]
        summary = excel_connector.scan_folders(folders)
        return {
            "scanned_files": summary.scanned_files,
            "skipped_unchanged": summary.skipped_unchanged,
            "indexed_rows": summary.indexed_rows,
            "errors": summary.errors,
        }

    @app.get("/excel/files")
    def list_excel_files() -> dict[str, object]:
        return {"files": excel_connector.list_indexed_files()}

    @app.get("/people")
    def list_people() -> dict[str, object]:
        people = identity_service.list_people()
        return {
            "people": [
                {
                    "id": p.id,
                    "display_name": p.display_name,
                    "primary_email": p.primary_email,
                    "phone_number": p.phone_number,
                    "aliases": p.aliases,
                    "verified": p.verified,
                }
                for p in people
            ]
        }

    @app.post("/people")
    def create_person(payload: PersonCreateRequest) -> dict[str, object]:
        p = identity_service.create_or_get_person(
            display_name=payload.display_name,
            primary_email=payload.primary_email,
            phone_number=payload.phone_number,
            aliases=payload.aliases,
            verified=payload.verified,
        )
        return {
            "id": p.id,
            "display_name": p.display_name,
            "primary_email": p.primary_email,
            "phone_number": p.phone_number,
            "aliases": p.aliases,
            "verified": p.verified,
        }

    @app.get("/people/resolve")
    def resolve_person(q: str) -> dict[str, object]:
        res = identity_service.resolve(q)
        return {
            "status": res.status,
            "message": res.message,
            "person": (
                {
                    "id": res.person.id,
                    "display_name": res.person.display_name,
                    "primary_email": res.person.primary_email,
                    "phone_number": res.person.phone_number,
                }
                if res.person
                else None
            ),
            "candidates": [
                {
                    "id": c.id,
                    "display_name": c.display_name,
                    "primary_email": c.primary_email,
                    "phone_number": c.phone_number,
                }
                for c in res.candidates
            ],
        }

    @app.get("/webhooks/whatsapp", response_class=PlainTextResponse)
    def whatsapp_verify(
        hub_mode: str | None = Query(default=None, alias="hub.mode"),
        hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
        hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
    ) -> PlainTextResponse:
        if not cfg.whatsapp_enabled:
            raise HTTPException(
                status_code=503,
                detail="WhatsApp Business integration is pending official Meta Coexistence eligibility.",
            )
        try:
            challenge = verify_webhook_challenge(
                mode=hub_mode,
                token=hub_verify_token,
                challenge=hub_challenge,
                expected_token=cfg.whatsapp_verify_token,
            )
            return PlainTextResponse(content=challenge)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.post("/webhooks/whatsapp")
    async def whatsapp_webhook(request: Request) -> dict[str, object]:
        if not cfg.whatsapp_enabled:
            raise HTTPException(
                status_code=503,
                detail="WhatsApp Business integration is pending official Meta Coexistence eligibility.",
            )
        raw_body = await request.body()
        signature = request.headers.get("X-Hub-Signature-256")
        if not verify_meta_signature(raw_body, signature, cfg.whatsapp_app_secret):
            raise HTTPException(status_code=403, detail="Invalid Meta webhook signature.")
        payload = json.loads(raw_body.decode("utf-8"))
        ingested = whatsapp_connector.ingest_webhook_payload(payload)
        return {"status": "ok", "ingested": ingested}

    @app.post("/gmail/connect")
    def gmail_connect() -> dict[str, str]:
        secret_path = cfg.gmail_client_secret_path.strip()
        if not secret_path:
            raise HTTPException(
                status_code=400,
                detail="GMAIL_CLIENT_SECRET_PATH is not set in .env.",
            )
        try:
            candidate = Path(secret_path).expanduser()
            resolved_secret = candidate if candidate.is_absolute() else cfg.base_dir / candidate
            gmail_connector.authorize_desktop(
                resolved_secret,
                redirect_port=cfg.gmail_redirect_port,
            )
            return {"status": "connected"}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Gmail OAuth failed: {exc}") from exc

    @app.post("/gmail/disconnect")
    def gmail_disconnect() -> dict[str, str]:
        gmail_connector.disconnect()
        return {"status": "disconnected"}

    @app.post("/privacy/clear-data")
    def clear_local_data() -> dict[str, str]:
        with db.connection() as conn:
            for table in ("attachments", "source_items", "excel_records", "excel_files", "search_history", "search_fts"):
                if table == "attachments":
                    conn.execute("DELETE FROM attachments")
                else:
                    conn.execute(f"DELETE FROM {table} WHERE profile_id = 'default'")
        return {"status": "cleared"}

    @app.post("/chat", response_model=ChatResponse)
    def chat(payload: ChatRequest) -> ChatResponse:
        question = payload.query.strip()
        logger.info("Received chat query (length=%d)", len(question))
        result = orchestrator.handle_question(question, selected_sources=payload.selected_sources)
        return ChatResponse(
            answer=result["answer"],
            sources=[SourceReference(**s) for s in result["sources"]],
            unavailable_sources=result["unavailable_sources"],
            read_only=result["read_only"],
        )

    return app
