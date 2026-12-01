"""Phase 9 tests: voice settings, temp WAV cleanup, STT confidence, and TTS controls."""

from pathlib import Path
from types import SimpleNamespace

from app.voice.audio_recorder import AudioRecorder
from app.voice.speech_to_text import SpeechToText
from app.voice.text_to_speech import TextToSpeech
from app.voice.voice_controller import VoiceController
from app.voice.voice_settings import VoiceSettings


def test_voice_privacy_defaults_do_not_retain_audio() -> None:
    """Raw audio retention must be disabled by default."""
    cfg = VoiceSettings()
    assert cfg.retain_audio is False
    assert cfg.whisper_model == "small"
    assert cfg.compute_type == "int8"


def test_speech_to_text_flags_low_confidence_and_empty_audio(tmp_path: Path) -> None:
    """Low-confidence or empty transcriptions are flagged for user confirmation."""
    wav_file = tmp_path / "sample.wav"
    wav_file.write_bytes(b"RIFF....WAVE")

    class _FakeModel:
        def transcribe(self, path: str, language: str | None = None):
            segs = [SimpleNamespace(text="Find latest update from Rahul", avg_logprob=-0.2)]
            info = SimpleNamespace(language="en")
            return segs, info

    stt = SpeechToText(model=_FakeModel(), low_confidence_threshold=-1.0)
    res = stt.transcribe(wav_file)
    assert res.text == "Find latest update from Rahul"
    assert res.low_confidence is False

    class _EmptyModel:
        def transcribe(self, path: str, language: str | None = None):
            return [], SimpleNamespace(language="en")

    low_stt = SpeechToText(model=_EmptyModel())
    empty_res = low_stt.transcribe(wav_file)
    assert empty_res.low_confidence is True


def test_voice_controller_deletes_temp_wav_after_transcription(tmp_path: Path) -> None:
    """Temporary WAV recording is deleted automatically after transcription."""
    wav_path = tmp_path / "ptt_test.wav"
    wav_path.write_bytes(b"RIFF....WAVE")

    class _FakeRecorder:
        def start_recording(self) -> None:
            pass

        def stop_recording(self) -> Path:
            return wav_path

        @staticmethod
        def cleanup_audio(path: Path | None) -> None:
            AudioRecorder.cleanup_audio(path)

    class _FakeModel:
        def transcribe(self, path: str, language: str | None = None):
            return [SimpleNamespace(text="Budget update from Rahul", avg_logprob=-0.3)], SimpleNamespace(language="en")

    controller = VoiceController(
        temp_audio_dir=tmp_path,
        recorder=_FakeRecorder(),  # type: ignore[arg-type]
        stt=SpeechToText(model=_FakeModel()),
    )
    res = controller.stop_and_transcribe()
    assert res.text == "Budget update from Rahul"
    assert not wav_path.exists()


def test_tts_mute_and_replay_behavior() -> None:
    """Muted TTS refuses playback; unmuted TTS records last_spoken_text for replay."""
    spoken: list[str] = []

    class _FakeEngine:
        def setProperty(self, name: str, val: object) -> None:
            pass

        def say(self, text: str) -> None:
            spoken.append(text)

        def runAndWait(self) -> None:
            pass

        def stop(self) -> None:
            pass

    tts = TextToSpeech(muted=True, engine_factory=_FakeEngine)
    assert tts.speak("Secret salary") is False
    assert tts.last_spoken_text == "Secret salary"

    tts.set_muted(False)
    assert tts.replay() is True
