"""Local offline speech-to-text using faster-whisper (small model, CPU int8)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel

logger = logging.getLogger("unified_assistant.voice.stt")


class TranscriptionResult(BaseModel):
    """Transcribed speech output with language and confidence metadata."""

    text: str
    language: str = "unknown"
    confidence: float = 0.0
    low_confidence: bool = False


class SpeechToText:
    """Lazy-loaded local faster-whisper transcription wrapper."""

    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        low_confidence_threshold: float = -1.0,
        model: Any | None = None,
    ) -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.low_confidence_threshold = low_confidence_threshold
        self._model = model

    def _get_model(self) -> Any:
        if self._model is None:
            from faster_whisper import WhisperModel

            logger.info(
                "Loading faster-whisper model=%s device=%s compute=%s",
                self.model_size,
                self.device,
                self.compute_type,
            )
            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
        return self._model

    def transcribe(self, wav_path: Path, language: str = "auto") -> TranscriptionResult:
        """Transcribe a WAV file locally and flag empty or low-confidence output."""
        if not wav_path.exists():
            raise FileNotFoundError(f"Audio file not found: {wav_path}")

        model = self._get_model()
        lang_arg = None if not language or language == "auto" else language
        segments, info = model.transcribe(str(wav_path), language=lang_arg)

        texts: list[str] = []
        logprobs: list[float] = []
        for seg in segments:
            seg_text = getattr(seg, "text", "").strip()
            if seg_text:
                texts.append(seg_text)
            if hasattr(seg, "avg_logprob"):
                logprobs.append(float(seg.avg_logprob))

        full_text = " ".join(texts).strip()
        avg_conf = sum(logprobs) / len(logprobs) if logprobs else -99.0
        is_low = (not full_text) or (avg_conf < self.low_confidence_threshold)

        return TranscriptionResult(
            text=full_text,
            language=getattr(info, "language", "unknown") or "unknown",
            confidence=round(avg_conf, 3),
            low_confidence=is_low,
        )
