"""Tall de l'àudio en frases amb un detector de veu (VAD) per energia.

Cada 20 ms mesurem el volum (RMS). El soroll de fons s'aprèn sol mentre ningú
parla; si un tros sona més de 3 vegades per sobre, és veu i comença una frase.
La frase es tanca amb ~0,7 s de silenci (o als 8 s com a màxim). Guardem 0,3 s
d'abans perquè no es mengi la primera síl·laba.

Mentre la frase creix, cada `partial_every_ms` emetem també una "foto" del que
portem dit (final=False) per fer subtítols parcials.
"""

from __future__ import annotations

import io
import math
import time
import wave
from array import array
from collections import deque
from dataclasses import dataclass

from config import settings

FRAME_MS = 20
PREROLL_MS = 300


@dataclass
class AudioChunk:
    """Fragment d'àudio llest per enviar al pipeline d'IA."""

    wav_bytes: bytes
    start_ts: float          # time.time() de l'inici de la frase
    end_ts: float
    phrase_id: int = 0       # mateix id per als parcials i el final d'una frase
    final: bool = True       # False = foto parcial d'una frase que encara creix
    tail_s: float = settings.silence_end_ms / 1000   # silenci inclòs al final


def pcm_to_wav(pcm: bytes, sample_rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return out.getvalue()


def wav_to_pcm(wav: bytes) -> tuple[bytes, int]:
    with wave.open(io.BytesIO(wav)) as w:
        return w.readframes(w.getnframes()), w.getframerate()


def rms(pcm: bytes) -> float:
    samples = array("h", pcm)
    return math.sqrt(sum(x * x for x in samples) / len(samples)) if samples else 0.0


class VadChunker:
    """Rep trossos PCM de 20 ms (16-bit mono) i retorna AudioChunks quan toca."""

    def __init__(
        self,
        sample_rate: int = settings.audio_sample_rate,
        min_seconds: float = settings.audio_chunk_min_seconds,
        max_seconds: float = settings.audio_chunk_max_seconds,
    ) -> None:
        self.sample_rate = sample_rate
        self.frame_bytes = sample_rate * FRAME_MS // 1000 * 2
        self.min_speech_ms = int(min_seconds * 1000)
        self.max_phrase_ms = int(max_seconds * 1000)
        self.silence_end_ms = settings.silence_end_ms
        self.min_rms = settings.min_rms
        self.hold_ratio = min(1.0, max(0.3, settings.vad_hold_ratio))
        self._peak = 0.0
        self.partial_every_ms = settings.partial_every_ms if settings.partials else 0

        self._noise = float(self.min_rms)
        self._preroll: deque[bytes] = deque(maxlen=PREROLL_MS // FRAME_MS)
        self._phrase: list[bytes] = []
        self._speech_ms = self._silence_ms = self._last_partial_ms = 0
        self._start_ts = 0.0
        self._next_id = 1
        self._phrase_id = 0

    def _chunk(self, final: bool) -> AudioChunk:
        return AudioChunk(
            wav_bytes=pcm_to_wav(b"".join(self._phrase), self.sample_rate),
            start_ts=self._start_ts,
            end_ts=time.time(),
            phrase_id=self._phrase_id,
            final=final,
        )

    def push_pcm(self, frame: bytes) -> AudioChunk | None:
        level = rms(frame)
        threshold = max(self.min_rms, self._noise * 3)
        if self._phrase:
            # Histèresi: dins una frase, la veu fluixa (final de paraula, algú més
            # lluny del micro) també compta, i no es tallen ni es perden frases
            threshold *= self.hold_ratio
        is_voice = level > threshold
        if level <= max(self.min_rms, self._noise * 3):
            # el soroll de fons només s'aprèn quan no es parla (llindar sense histèresi,
            # perquè el soroll s'aprengui igual que abans)
            self._noise = 0.95 * self._noise + 0.05 * level
        if self._phrase:
            self._peak = max(self._peak, level)

        if not self._phrase:
            self._preroll.append(frame)
            if is_voice:  # comença una frase
                self._phrase = list(self._preroll)
                self._speech_ms, self._silence_ms, self._last_partial_ms = FRAME_MS, 0, 0
                self._start_ts = time.time() - len(self._phrase) * FRAME_MS / 1000
                self._phrase_id, self._next_id = self._next_id, self._next_id + 1
                self._peak = level
            return None

        self._phrase.append(frame)
        if is_voice:
            self._speech_ms += FRAME_MS
            self._silence_ms = 0
        else:
            self._silence_ms += FRAME_MS
        total_ms = len(self._phrase) * FRAME_MS

        if self._silence_ms >= self.silence_end_ms or total_ms >= self.max_phrase_ms:
            chunk = self._chunk(final=True) if self._speech_ms >= self.min_speech_ms else None
            if chunk is None:  # era soroll: avisem igualment per tancar l'id
                if self._peak > self.min_rms:  # per afinar el llindar amb dades
                    print(f"[vad] activació descartada #{self._phrase_id}: "
                          f"{self._speech_ms / 1000:.2f} s de veu, pic {self._peak:.0f}, "
                          f"soroll {self._noise:.0f}")
                chunk = AudioChunk(b"", self._start_ts, time.time(), self._phrase_id, True)
            self._phrase = []
            self._preroll.clear()
            return chunk

        if (self.partial_every_ms and self._speech_ms >= self.min_speech_ms
                and total_ms - self._last_partial_ms >= self.partial_every_ms):
            self._last_partial_ms = total_ms
            return self._chunk(final=False)
        return None
