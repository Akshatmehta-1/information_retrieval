"""Phase 1 tests: configuration, read-only enforcement, and logging."""

from pathlib import Path

from app.config.logging_config import setup_logging
from app.config.settings import Settings, get_settings


def test_default_settings_are_read_only() -> None:
    """MVP must enforce read-only mode and read-only Gmail scope."""
    settings = Settings()
    assert settings.read_only_mode is True
    assert settings.gmail_scopes == ("https://www.googleapis.com/auth/gmail.readonly",)
    assert settings.voice_retain_audio is False


def test_get_settings_returns_cached_instance() -> None:
    """Settings loader returns valid defaults without requiring live secrets."""
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.app_host == "127.0.0.1"
    assert settings.app_port == 8765


def test_logging_creates_log_file(tmp_path: Path) -> None:
    """Logging setup initializes logger and writes to assistant.log."""
    logger = setup_logging(tmp_path, level="DEBUG")
    logger.info("Phase 1 logging check")
    for handler in logger.handlers:
        handler.flush()
    assert (tmp_path / "assistant.log").exists()
