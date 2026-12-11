"""Troceig d'àudio en finestres de 2 a 4 segons amb detecció d'activitat de veu (VAD)."""

from __future__ import annotations

from dataclasses import dataclass

from config import settings


@dataclass
class AudioChunk:
    """Fragment d'àudio llest per enviar al pipeline d'IA."""

    wav_bytes: bytes
    start_ts: float
    end_ts: float


class VadChunker:
    """Acumula mostres PCM i talla en pauses naturals entre min_s i max_s segons."""

    def __init__(
        self,
        sample_rate: int = settings.audio_sample_rate,
        min_seconds: float = settings.audio_chunk_min_seconds,
        max_seconds: float = settings.audio_chunk_max_seconds,
    ) -> None:
        self.sample_rate = sample_rate
        self.min_seconds = min_seconds
        self.max_seconds = max_seconds
        self._buffer = bytearray()

    def push_pcm(self, pcm_frame: bytes, timestamp: float) -> AudioChunk | None:
        """Afegeix un frame PCM (16-bit mono) i retorna un AudioChunk quan toca tallar.

        TODO: Integrar `webrtcvad` o detecció d'energia RMS per tallar només en silencis
        un cop superats `min_seconds` (o forçar el tall a `max_seconds`).
        """
        self._buffer.extend(pcm_frame)
        bytes_per_second = self.sample_rate * 2  # PCM 16-bit mono
        if len(self._buffer) >= int(bytes_per_second * self.max_seconds):
            raw = bytes(self._buffer)
            self._buffer.clear()
            duration = len(raw) / bytes_per_second
            return AudioChunk(
                wav_bytes=raw,  # TODO: embolcallar amb capçalera WAV abans d'enviar a Whisper
                start_ts=max(0.0, timestamp - duration),
                end_ts=timestamp,
            )
        return None
