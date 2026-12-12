"""Configuració centralitzada de SamfAINA per a l'API d'AINA Hack 2026.

Tots els models comparteixen el mateix `AINA_BASE_URL` i la mateixa `AINA_API_KEY`,
llegits des del fitxer `.env` (que NO es puja a Git).
"""

from __future__ import annotations

import glob
import os
from pathlib import Path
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


def _default_camera() -> str:
    """Ruta estable de la càmera: /dev/videoN canvia quan es reconnecta el hub."""
    found = sorted(glob.glob("/dev/v4l/by-id/*-video-index0"))
    return found[0] if found else "/dev/video0"


@dataclass(frozen=True)
class AinaConfig:
    api_key: str
    base_url: str
    whisper_model: str
    salamandra_model: str
    fallback_mt_model: str
    matxa_model: str
    tts_format: str
    default_accent: str
    # Robustesa davant l'API (el directe no pot esperar 60 s)
    timeout_s: float
    mt_timeout_s: float
    # Quota: 60 peticions/min per equip. Els parcials es tallen abans.
    rate_high: int
    rate_low: int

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
    # --- Maquinari de la UNO Q ---
    camera_device: str
    video_size: str
    video_framerate: int
    mic_device: str
    # --- VAD i subtítols parcials ---
    silence_end_ms: int
    min_rms: int
    partials: bool
    partial_every_ms: int
    stale_seconds: float
    asr_parallel: int
    asr_hedge_s: float
    asr_max_tries: int
    source_lang: str
    vad_hold_ratio: float
    hls_dub_max_late_s: float
    dubbing: bool
    sync_subtitles: bool
    hls_enabled: bool
    hls_dir: str
    hls_size: str
    hls_fps: int
    hls_bitrate: str
    hls_accent: str
    hls_audio_lead: float
    hls_fit_duration: bool
    diarization: bool
    asr_upload_ogg: bool
    diarization_model: str
    diarization_threshold: float
    diarization_max_speakers: int
    diarization_min_seconds: float
    diarization_split_threshold: float
    diarization_wait_s: float
    hls_segment_seconds: float
    hls_fit_min: float
    hls_fit_max: float
    sync_offset_seconds: float
    dub_fit_speed: bool
    dub_max_speed: float
    context_cards: bool
    context_model: str
    context_interval_s: float
    context_window: int
    context_cooldown_s: float
    context_max_late_s: float
    context_display_s: float
    context_timeout_s: float
    context_exclude: tuple[str, ...]
    context_log: str
    context_rate: int


settings = Settings(
    aina=AinaConfig(
        # També accepta els noms del .env antic de la UNO Q (AI_API_KEY, AINA_URL_BASE)
        api_key=os.getenv("AINA_API_KEY") or os.getenv("AI_API_KEY", ""),
        base_url=(
            os.getenv("AINA_BASE_URL")
            or os.getenv("AINA_URL_BASE")
            or "https://hackathon-api.applied-intelligence.bsc.es/v1"
        ).rstrip("/"),
        whisper_model=os.getenv("AINA_WHISPER_MODEL", "whisper"),
        salamandra_model=os.getenv("AINA_SALAMANDRA_MODEL", "salamandra-ta-7b"),
        fallback_mt_model=os.getenv("AINA_FALLBACK_MT_MODEL", "alia-40b"),
        matxa_model=os.getenv("AINA_MATXA_MODEL", "matxa-tts-ca"),
        tts_format=os.getenv("AINA_TTS_FORMAT", "mp3"),
        default_accent=os.getenv("DEFAULT_ACCENT", "central"),
        timeout_s=float(os.getenv("AINA_TIMEOUT_S", "10")),
        mt_timeout_s=float(os.getenv("AINA_MT_TIMEOUT_S", "4")),
        rate_high=int(os.getenv("AINA_RATE_HIGH", "54")),
        rate_low=int(os.getenv("AINA_RATE_LOW", "36")),
    ),
    use_local_whisper=_get_bool("USE_LOCAL_WHISPER", False),
    local_whisper_model=os.getenv("LOCAL_WHISPER_MODEL", "small"),
    # 12 s: amb Whisper lent (5-10 s) la majoria de frases encara arriben a temps de doblar
    video_delay_seconds=float(os.getenv("VIDEO_DELAY_SECONDS", "12.0")),
    # Una frase amb menys veu que això és un cop o una tos; més llarga es talla
    audio_chunk_min_seconds=float(os.getenv("AUDIO_CHUNK_MIN_SECONDS", "0.3")),
    # Frases de màx. 5 s: les llargues arribarien tard al vídeo retardat
    audio_chunk_max_seconds=float(os.getenv("AUDIO_CHUNK_MAX_SECONDS", "4.0")),
    camera_index=int(os.getenv("CAMERA_INDEX", "0")),
    audio_sample_rate=int(os.getenv("AUDIO_SAMPLE_RATE", "16000")),
    host=os.getenv("HOST", "0.0.0.0"),
    port=int(os.getenv("PORT", "8000")),
    camera_device=os.getenv("CAMERA_DEVICE") or _default_camera(),
    video_size=os.getenv("VIDEO_SIZE", "1280x720"),
    video_framerate=int(os.getenv("VIDEO_FRAMERATE", "30")),
    # Receptor USB dels micros de solapa. El de la webcam: hw:CARD=B105,DEV=0
    mic_device=os.getenv("MIC_DEVICE", "hw:CARD=Device,DEV=0"),
    silence_end_ms=int(os.getenv("SILENCE_END_MS", "500")),
    min_rms=int(os.getenv("MIN_RMS", "400")),
    partials=_get_bool("PARTIALS", True),
    partial_every_ms=int(os.getenv("PARTIAL_EVERY_MS", "1500")),
    stale_seconds=float(os.getenv("STALE_SECONDS", "15")),
    # Frases finals en paral·lel (Whisper + traducció): una frase lenta no frena les següents
    asr_parallel=int(os.getenv("ASR_PARALLEL", "2")),
    # Si Whisper no respon en aquests segons, s'envia una segona petició igual i es queda
    # la primera que arriba (0 = mai). Només si queda quota.
    asr_hedge_s=float(os.getenv("ASR_HEDGE_S", "2.5")),
    # Whisper a vegades es penja (no respon mai): fins a 3 peticions esglaonades
    # (a 0 s, ASR_HEDGE_S i 2*ASR_HEDGE_S); es queda la primera que arriba
    asr_max_tries=int(os.getenv("ASR_MAX_TRIES", "3")),
    # Idioma de qui parla: auto (Whisper el detecta: castellà, anglès o català), es o en.
    # Es pot canviar en directe des dels Ajustes del mòbil (POST /api/source-lang)
    source_lang=os.getenv("SOURCE_LANG", "auto"),
    # VAD amb histèresi: per començar una frase cal el llindar normal, però un cop
    # començada, la veu baixa (fins a aquesta fracció del llindar) també compta.
    # 1.0 = com abans (sense histèresi)
    vad_hold_ratio=float(os.getenv("VAD_HOLD_RATIO", "0.67")),
    # HLS: si el doblatge arribaria més tard que això respecte als llavis, no sona
    # (el subtítol surt igualment). Un doblatge a destemps trepitja la frase següent.
    hls_dub_max_late_s=float(os.getenv("HLS_DUB_MAX_LATE_S", "1.0")),
    dubbing=_get_bool("DUBBING", True),
    # Reté cada subtítol fins que la frase comença al vídeo retardat
    sync_subtitles=_get_bool("SYNC_SUBTITLES", True),
    # HLS: vídeo H.264 + pista de doblatge al mateix flux (GET /hls/live.m3u8, pàgina /hls)
    hls_enabled=_get_bool("HLS_ENABLED", False),
    hls_dir=os.getenv("HLS_DIR", "/dev/shm/samfaina-hls"),
    hls_size=os.getenv("HLS_SIZE", "854x480"),
    hls_fps=int(os.getenv("HLS_FPS", "25")),
    hls_bitrate=os.getenv("HLS_BITRATE", "900k"),
    hls_accent=os.getenv("HLS_ACCENT", "central"),
    hls_audio_lead=float(os.getenv("HLS_AUDIO_LEAD", "0.28")),
    # Ajusta cada doblatge (atempo) a la durada exacta de la frase original
    hls_fit_duration=_get_bool("HLS_FIT_DURATION", True),
    # Qui parla: empremta de veu per frase (models/…onnx, sherpa-onnx). Apagat per defecte.
    diarization=_get_bool("DIARIZATION", False),
    # Puja l'àudio a Whisper en OGG Vorbis en lloc de WAV (mesurat: ~0,6 s més ràpid)
    asr_upload_ogg=_get_bool("ASR_UPLOAD_OGG", True),
    diarization_model=os.getenv("DIARIZATION_MODEL", str(
        Path(__file__).resolve().parent / "models" / "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx")),
    diarization_threshold=float(os.getenv("DIARIZATION_THRESHOLD", "0.45")),
    diarization_max_speakers=int(os.getenv("DIARIZATION_MAX_SPEAKERS", "4")),
    diarization_min_seconds=float(os.getenv("DIARIZATION_MIN_SECONDS", "1.0")),
    # Si les dues meitats d'una frase s'assemblen menys que això, són dues persones
    diarization_split_threshold=float(os.getenv("DIARIZATION_SPLIT_THRESHOLD", "0.35")),
    # Espera màxima de l'empremta un cop Whisper ha acabat
    diarization_wait_s=float(os.getenv("DIARIZATION_WAIT_S", "1.5")),
    # Segments més curts = el mòbil va més a prop del directe (menys retard total)
    hls_segment_seconds=float(os.getenv("HLS_SEGMENT_SECONDS", "1.0")),
    hls_fit_min=float(os.getenv("HLS_FIT_MIN", "0.8")),
    hls_fit_max=float(os.getenv("HLS_FIT_MAX", "1.4")),
    # Positiu = subtítol i veu surten més tard (si l'àudio s'avança al vídeo, puja-ho)
    sync_offset_seconds=float(os.getenv("SYNC_OFFSET_SECONDS", "0.5")),
    # Accelera el doblatge si dura més que la frase original (paràmetre speed de Matxa)
    dub_fit_speed=_get_bool("DUB_FIT_SPEED", True),
    dub_max_speed=float(os.getenv("DUB_MAX_SPEED", "1.3")),
    # Rètols de context (lower thirds) amb ALIA-40b. Apagat per defecte.
    context_cards=_get_bool("CONTEXT_CARDS", False),
    context_model=os.getenv("CONTEXT_MODEL", "alia-40b"),
    context_interval_s=float(os.getenv("CONTEXT_INTERVAL_S", "8")),
    context_window=int(os.getenv("CONTEXT_WINDOW", "3")),
    context_cooldown_s=float(os.getenv("CONTEXT_COOLDOWN_S", "18")),
    context_max_late_s=float(os.getenv("CONTEXT_MAX_LATE_S", "10")),
    context_display_s=float(os.getenv("CONTEXT_DISPLAY_S", "6")),
    context_timeout_s=float(os.getenv("CONTEXT_TIMEOUT_S", "8")),
    # Entitats que mai tenen rètol (minúscules, separades per comes)
    context_exclude=tuple(x.strip().lower() for x in os.getenv(
        "CONTEXT_EXCLUDE",
        "espanya,españa,europa,catalunya,barcelona,madrid,frança,alemanya,itàlia,"
        "portugal,estats units,eeuu,món,terra,unió europea,ue,ainahack,aina,samfaina",
    ).split(",") if x.strip()),
    context_rate=int(os.getenv("CONTEXT_RATE", "48")),
    context_log=os.getenv("CONTEXT_LOG", str(Path(__file__).resolve().parent / "context_cards.log")),
)
