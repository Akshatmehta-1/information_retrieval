"""Coordinates push-to-talk recording, local STT, temp audio cleanup, and TTS."""

from __future__ import annotations

from pathlib import Path

from app.voice.audio_recorder import AudioRecorder
from app.voice.speech_to_text import SpeechToText, TranscriptionResult
from app.voice.text_to_speech import TextToSpeech
from app.voice.voice_settings import VoiceSettings


class VoiceController:
    """High-level coordinator for voice input and spoken output."""

    def __init__(
        self,
        temp_audio_dir: Path,
        settings: VoiceSettings | None = None,
        recorder: AudioRecorder | None = None,
        stt: SpeechToText | None = None,
        tts: TextToSpeech | None = None,
    ) -> None:
        self.settings = settings or VoiceSettings()
        self.recorder = recorder or AudioRecorder(
            temp_dir=temp_audio_dir,
            sample_rate=self.settings.sample_rate,
        )
        self.stt = stt or SpeechToText(
            model_size=self.settings.whisper_model,
            device=self.settings.device,
            compute_type=self.settings.compute_type,
            low_confidence_threshold=self.settings.low_confidence_threshold,
        )
        self.tts = tts or TextToSpeech(
            muted=self.settings.muted,
            volume=self.settings.volume,
        )

    def start_listening(self) -> None:
        """Begin push-to-talk recording."""
        self.tts.stop()
        self.recorder.start_recording()

    def stop_and_transcribe(self) -> TranscriptionResult:
        """Stop recording, transcribe locally, and delete temporary WAV by default."""
        wav_path: Path | None = None
        try:
            wav_path = self.recorder.stop_recording()
            return self.stt.transcribe(wav_path, language=self.settings.language)
        finally:
            if not self.settings.retain_audio:
                self.recorder.cleanup_audio(wav_path)

    def speak_answer(self, answer_text: str) -> bool:
        """Read answer aloud via offline TTS unless muted."""
        return self.tts.speak(answer_text)

    def stop_speaking(self) -> None:
        self.tts.stop()

    def replay_answer(self) -> bool:
        return self.tts.replay()

    def set_muted(self, muted: bool) -> None:
        self.settings.muted = muted
        self.tts.set_muted(muted)
