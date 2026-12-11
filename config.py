"""Configuració centralitzada de SamfAINA per a l'API d'AINA Hack 2026.

Tots els models comparteixen el mateix `AINA_BASE_URL` i la mateixa `AINA_API_KEY`,
llegits des del fitxer `.env` (que NO es puja a Git).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


VALID_ACCENTS: dict[str, str] = {
    "central": "Català central",
    "nord-occidental": "Català nord-occidental",
    "valencia": "Valencià",
    "balear": "Balear",
}

# Matxa TTS (`matxa-tts-ca`) accepta veus de "0" a "7".
# IMPORTANT: Escolta les 8 veus a la guia HTML (#tts) i ajusta aquest mapa
# al número de veu exacte que vulguis per a cada opció del selector.
ACCENT_TO_MATXA_VOICE: dict[str, str] = {
    "central": "0",
    "nord-occidental": "2",
    "valencia": "4",
    "balear": "6",
}

VALID_MATXA_VOICES: set[str] = {str(i) for i in range(8)}


def resolve_matxa_voice(accent_or_voice: str | None) -> str:
    """Converteix un nom d'accent (o un ID directe '0'..'7') a una veu vàlida de Matxa."""
    if not accent_or_voice:
        return ACCENT_TO_MATXA_VOICE.get(settings.aina.default_accent, "0")
    if accent_or_voice in VALID_MATXA_VOICES:
        return accent_or_voice
    return ACCENT_TO_MATXA_VOICE.get(accent_or_voice, ACCENT_TO_MATXA_VOICE["central"])


def _get_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AinaConfig:
    api_key: str
    base_url: str
    whisper_model: str
    salamandra_model: str
    matxa_model: str
    tts_format: str
    default_accent: str

    def validate(self) -> None:
        if not self.api_key:
            raise ValueError("Falta definir AINA_API_KEY al fitxer .env")
        if not self.base_url:
            raise ValueError("Falta definir AINA_BASE_URL al fitxer .env")


@dataclass(frozen=True)
class Settings:
    aina: AinaConfig
    use_local_whisper: bool
    local_whisper_model: str
    video_delay_seconds: float
    audio_chunk_min_seconds: float
    audio_chunk_max_seconds: float
    camera_index: int
    audio_sample_rate: int
    host: str
    port: int


settings = Settings(
    aina=AinaConfig(
        api_key=os.getenv("AINA_API_KEY", ""),
        base_url=os.getenv(
            "AINA_BASE_URL",
            "https://hackathon-api.applied-intelligence.bsc.es/v1",
        ).rstrip("/"),
        whisper_model=os.getenv("AINA_WHISPER_MODEL", "whisper"),
        salamandra_model=os.getenv("AINA_SALAMANDRA_MODEL", "salamandra-ta-7b"),
        matxa_model=os.getenv("AINA_MATXA_MODEL", "matxa-tts-ca"),
        tts_format=os.getenv("AINA_TTS_FORMAT", "mp3"),
        default_accent=os.getenv("DEFAULT_ACCENT", "central"),
    ),
    use_local_whisper=_get_bool("USE_LOCAL_WHISPER", False),
    local_whisper_model=os.getenv("LOCAL_WHISPER_MODEL", "small"),
    video_delay_seconds=float(os.getenv("VIDEO_DELAY_SECONDS", "3.0")),
    audio_chunk_min_seconds=float(os.getenv("AUDIO_CHUNK_MIN_SECONDS", "3.0")),
    audio_chunk_max_seconds=float(os.getenv("AUDIO_CHUNK_MAX_SECONDS", "4.5")),
    camera_index=int(os.getenv("CAMERA_INDEX", "0")),
    audio_sample_rate=int(os.getenv("AUDIO_SAMPLE_RATE", "16000")),
    host=os.getenv("HOST", "0.0.0.0"),
    port=int(os.getenv("PORT", "8000")),
)
