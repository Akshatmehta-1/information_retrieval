"""Voice assistant configuration and privacy defaults."""

from pydantic import BaseModel, Field


class VoiceSettings(BaseModel):
    """Settings for push-to-talk STT and offline Windows SAPI TTS."""

    whisper_model: str = Field(default="small")
    device: str = Field(default="cpu")
    compute_type: str = Field(default="int8")
    language: str = Field(default="auto")
    retain_audio: bool = Field(default=False)
    sample_rate: int = Field(default=16000)
    muted: bool = Field(default=False)
    volume: float = Field(default=0.9, ge=0.0, le=1.0)
    low_confidence_threshold: float = Field(default=-1.0)
