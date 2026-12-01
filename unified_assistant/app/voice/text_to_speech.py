"""Offline Windows SAPI text-to-speech playback with Stop, Mute, and Replay."""

from __future__ import annotations

import logging
import threading
from typing import Any

logger = logging.getLogger("unified_assistant.voice.tts")


class TextToSpeech:
    """Offline TTS wrapper around pyttsx3 / Windows SAPI."""

    def __init__(
        self,
        muted: bool = False,
        volume: float = 0.9,
        engine_factory: Any | None = None,
    ) -> None:
        self.muted = muted
        self.volume = max(0.0, min(1.0, volume))
        self.last_spoken_text: str = ""
        self._engine_factory = engine_factory
        self._active_engine: Any | None = None
        self._lock = threading.Lock()

    def set_muted(self, muted: bool) -> None:
        self.muted = muted
        if muted:
            self.stop()

    def set_volume(self, volume: float) -> None:
        self.volume = max(0.0, min(1.0, volume))

    def speak(self, text: str) -> bool:
        """Speak text asynchronously if not muted. Returns True if playback started."""
        cleaned = (text or "").strip()
        if not cleaned:
            return False
        self.last_spoken_text = cleaned
        if self.muted:
            return False

        self.stop()
        thread = threading.Thread(target=self._run_tts, args=(cleaned,), daemon=True)
        thread.start()
        return True

    def replay(self) -> bool:
        """Replay the last spoken answer even if previously stopped."""
        if not self.last_spoken_text or self.muted:
            return False
        return self.speak(self.last_spoken_text)

    def stop(self) -> None:
        """Stop active speech playback if running."""
        with self._lock:
            if self._active_engine is not None:
                try:
                    self._active_engine.stop()
                except Exception as exc:
                    logger.debug("TTS stop error ignored: %s", exc)

    def _run_tts(self, text: str) -> None:
        try:
            if self._engine_factory is not None:
                engine = self._engine_factory()
            else:
                import pyttsx3

                engine = pyttsx3.init()
            with self._lock:
                self._active_engine = engine
            engine.setProperty("volume", self.volume)
            engine.say(text)
            engine.runAndWait()
        except Exception as exc:
            logger.warning("TTS playback failed: %s", exc)
        finally:
            with self._lock:
                self._active_engine = None
