"""Application configuration loaded from environment variables and .env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseModel):
    """Typed application settings with strict read-only MVP defaults."""

    app_name: str = Field(default="Unified Information Retrieval Assistant")
    app_env: Literal["development", "production", "test"] = Field(default="development")
    app_host: str = Field(default="127.0.0.1")
    app_port: int = Field(default=8765, ge=1024, le=65535)
    log_level: str = Field(default="INFO")

    # Enforce read-only MVP constraint at the config level
    read_only_mode: bool = Field(default=True, frozen=True)

    # Local storage paths
    base_dir: Path = Field(default=BASE_DIR)
    data_dir: Path = Field(default=BASE_DIR / "data")
    db_path: Path = Field(default=BASE_DIR / "data" / "assistant.db")
    temp_audio_dir: Path = Field(default=BASE_DIR / "data" / "temp_audio")
    log_dir: Path = Field(default=BASE_DIR / "logs")

    # Gemini API
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.8-flash")

    # Gmail OAuth (read-only scope enforced)
    gmail_client_secret_path: str = Field(default="")
    gmail_redirect_port: int = Field(default=0, ge=0, le=65535)
    gmail_scopes: tuple[str, ...] = Field(
        default=("https://www.googleapis.com/auth/gmail.readonly",),
        frozen=True,
    )

    # WhatsApp Business Cloud API / Coexistence (conditional feasibility gate)
    whatsapp_enabled: bool = Field(default=False)
    whatsapp_verify_token: str = Field(default="")
    whatsapp_app_secret: str = Field(default="")
    whatsapp_access_token: str = Field(default="")
    whatsapp_phone_number_id: str = Field(default="")

    # Voice assistant defaults
    voice_whisper_model: str = Field(default="small")
    voice_device: str = Field(default="cpu")
    voice_compute_type: str = Field(default="int8")
    voice_default_language: str = Field(default="auto")
    voice_retain_audio: bool = Field(default=False)

    def ensure_directories(self) -> None:
        """Create local runtime directories if they do not exist."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.temp_audio_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)


def _resolve_path(raw: str | None, default: Path) -> Path:
    if not raw:
        return default
    candidate = Path(raw)
    return candidate if candidate.is_absolute() else BASE_DIR / candidate


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load settings once from .env and process environment."""
    import os

    env_path = BASE_DIR / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)

    data_dir = _resolve_path(os.getenv("DATA_DIR"), BASE_DIR / "data")
    db_path = _resolve_path(os.getenv("DB_PATH"), data_dir / "assistant.db")
    temp_audio_dir = _resolve_path(
        os.getenv("TEMP_AUDIO_DIR"), data_dir / "temp_audio"
    )
    log_dir = _resolve_path(os.getenv("LOG_DIR"), BASE_DIR / "logs")

    app_env_raw = os.getenv("APP_ENV", "development").strip().lower()
    app_env: Literal["development", "production", "test"] = (
        app_env_raw if app_env_raw in {"development", "production", "test"} else "development"
    )

    return Settings(
        app_name=os.getenv("APP_NAME", "Unified Information Retrieval Assistant"),
        app_env=app_env,
        app_host=os.getenv("APP_HOST", "127.0.0.1"),
        app_port=int(os.getenv("APP_PORT", "8765")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        data_dir=data_dir,
        db_path=db_path,
        temp_audio_dir=temp_audio_dir,
        log_dir=log_dir,
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        gmail_client_secret_path=os.getenv("GMAIL_CLIENT_SECRET_PATH", ""),
        gmail_redirect_port=int(os.getenv("GMAIL_REDIRECT_PORT", "0")),
        whatsapp_enabled=_parse_bool(os.getenv("WHATSAPP_ENABLED"), False),
        whatsapp_verify_token=os.getenv("WHATSAPP_VERIFY_TOKEN", ""),
        whatsapp_app_secret=os.getenv("WHATSAPP_APP_SECRET", ""),
        whatsapp_access_token=os.getenv("WHATSAPP_ACCESS_TOKEN", ""),
        whatsapp_phone_number_id=os.getenv("WHATSAPP_PHONE_NUMBER_ID", ""),
        voice_whisper_model=os.getenv("VOICE_WHISPER_MODEL", "small"),
        voice_device=os.getenv("VOICE_DEVICE", "cpu"),
        voice_compute_type=os.getenv("VOICE_COMPUTE_TYPE", "int8"),
        voice_default_language=os.getenv("VOICE_DEFAULT_LANGUAGE", "auto"),
        voice_retain_audio=_parse_bool(os.getenv("VOICE_RETAIN_AUDIO"), False),
    )

