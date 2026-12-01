"""Push-to-talk microphone audio recorder with automatic temporary WAV cleanup."""

from __future__ import annotations

import logging
import uuid
import wave
from pathlib import Path
from typing import Any

logger = logging.getLogger("unified_assistant.voice.recorder")


class AudioRecorder:
    """Captures push-to-talk microphone audio into a temporary WAV file."""

    def __init__(self, temp_dir: Path, sample_rate: int = 16000) -> None:
        self.temp_dir = temp_dir
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.sample_rate = sample_rate
        self._frames: list[bytes] = []
        self._stream: Any | None = None
        self._recording: bool = False

    @property
    def is_recording(self) -> bool:
        return self._recording

    def start_recording(self) -> None:
        """Start push-to-talk capture from the default microphone."""
        if self._recording:
            return
        try:
            import sounddevice as sd
        except Exception as exc:
            raise RuntimeError(f"Audio recording library unavailable: {exc}") from exc

        self._frames = []

        def _callback(indata: Any, _frames_count: int, _time_info: Any, status: Any) -> None:
            if status:
                logger.debug("sounddevice status: %s", status)
            self._frames.append(bytes(indata))

        try:
            self._stream = sd.RawInputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="int16",
                callback=_callback,
            )
            self._stream.start()
            self._recording = True
        except Exception as exc:
            self._stream = None
            self._recording = False
            raise RuntimeError(
                f"Could not access microphone. Check Windows microphone permissions: {exc}"
            ) from exc

    def stop_recording(self) -> Path:
        """Stop capture and write a temporary WAV file."""
        if not self._recording or self._stream is None:
            raise RuntimeError("Recording is not active.")

        try:
            self._stream.stop()
            self._stream.close()
        finally:
            self._stream = None
            self._recording = False

        audio_bytes = b"".join(self._frames)
        self._frames = []
        if not audio_bytes:
            raise ValueError("No audio was captured. Please try speaking again.")

        wav_path = self.temp_dir / f"ptt_{uuid.uuid4().hex[:12]}.wav"
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)  # 16-bit PCM
            wf.setframerate(self.sample_rate)
            wf.writeframes(audio_bytes)
        return wav_path

    @staticmethod
    def cleanup_audio(wav_path: Path | None) -> None:
        """Delete temporary WAV file from disk."""
        if wav_path and wav_path.exists():
            try:
                wav_path.unlink()
            except Exception as exc:
                logger.warning("Failed to delete temp audio %s: %s", wav_path, exc)
