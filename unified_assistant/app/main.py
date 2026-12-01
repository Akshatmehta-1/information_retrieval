"""Desktop application entry point: starts local FastAPI server and PySide6 UI."""

import sys
import threading
import time

import httpx
import uvicorn
from PySide6.QtWidgets import QApplication

from app.backend.api import create_app
from app.config.logging_config import setup_logging
from app.config.settings import get_settings
from app.ui.main_window import MainWindow
from app.voice.voice_controller import VoiceController
from app.voice.voice_settings import VoiceSettings


def _wait_for_backend(base_url: str, timeout_seconds: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"{base_url}/health", timeout=0.5)
            if resp.status_code == 200:
                return
        except Exception:
            time.sleep(0.1)


def main() -> int:
    """Start the local FastAPI backend in a background thread and launch PySide6 UI."""
    settings = get_settings()
    settings.ensure_directories()
    logger = setup_logging(settings.log_dir, settings.log_level)

    api_app = create_app(settings)
    base_url = f"http://{settings.app_host}:{settings.app_port}"

    server_config = uvicorn.Config(
        api_app,
        host=settings.app_host,
        port=settings.app_port,
        log_level=settings.log_level.lower(),
    )
    server = uvicorn.Server(server_config)

    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    logger.info("Starting local FastAPI backend at %s", base_url)

    _wait_for_backend(base_url)

    voice_cfg = VoiceSettings(
        whisper_model=settings.voice_whisper_model,
        device=settings.voice_device,
        compute_type=settings.voice_compute_type,
        language=settings.voice_default_language,
        retain_audio=settings.voice_retain_audio,
    )
    voice_controller = VoiceController(
        temp_audio_dir=settings.temp_audio_dir,
        settings=voice_cfg,
    )

    qt_app = QApplication(sys.argv)
    window = MainWindow(
        api_base_url=base_url,
        app_name=settings.app_name,
        voice_controller=voice_controller,
    )
    window.show()

    exit_code = qt_app.exec()
    server.should_exit = True
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
