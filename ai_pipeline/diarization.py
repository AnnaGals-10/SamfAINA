"""Identificació de qui parla (diarització) per empremta de veu, a la placa.

Un model petit (CAM++ de 3D-Speaker, ONNX, ~29 MB, amb sherpa-onnx) converteix un
tros de veu en un vector de 512 números, l'"empremta". Dues empremtes de la mateixa
persona s'assemblen (cosinus ~0,6); de persones diferents, poc (~0,2).

Per a cada frase final:
  1. `analyze`: si a mitja frase canvia la veu, diu on s'ha de tallar (el VAD només talla
     amb silencis, i en una conversa ràpida una frase pot portar dues veus).
  2. `assign`: compara l'empremta amb la de cada persona coneguda.

Qui són les persones conegudes:
  - REGISTRADES (POST /api/enroll-speaker, recomanat): cadascú parla ~6 s abans de
    començar. Les empremtes queden fixes i no es creen persones noves.
  - Sense registre: es descobreixen soles ("Persona 1", "Persona 2"...) a mesura que
    parlen. Falla més, perquè el que s'aprèn al principi pot estar barrejat.

Les empremtes només són a la memòria: en reiniciar el servidor s'obliden.
"""

from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from config import settings

FRAME_S = 0.02           # resolució amb què busquem on tallar
MAX_AUDIO_S = 3.0        # amb 3 s de veu n'hi ha prou per a una empremta
MIN_SIDE_S = 0.8         # veu mínima a cada costat d'un tall
MIN_MATCH_S = 0.4        # amb menys veu no es pot comparar: última persona
MIN_NEW_S = 1.5          # veu mínima per crear una persona nova
SAME_VOICE = 0.55        # registrar una veu ja registrada l'actualitza, no la duplica


@dataclass
class VoiceSegment:
    """Tros d'una frase amb una sola veu (segons des de l'inici de la frase)."""

    start_s: float
    end_s: float
    speech_s: float              # segons amb veu (sense els silencis)
    embedding: np.ndarray | None


def _unit(v: np.ndarray) -> np.ndarray:
    return v / (np.linalg.norm(v) + 1e-9)


class SpeakerTracker:
    def __init__(self) -> None:
        import sherpa_onnx  # només si la diarització està activada

        self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
            sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=settings.diarization_model, num_threads=1))  # 1 fil: no treu CPU al vídeo
        # Fil propi amb prioritat baixa: si fos el de asyncio.to_thread, el mateix fil faria
        # després el doblatge també amb prioritat baixa. Un sol fil: el model no es comparteix.
        self.executor = ThreadPoolExecutor(1, "diar", initializer=self._low_priority)
        self._centroids: list[np.ndarray] = []   # una empremta per persona
        self._seconds: list[float] = []          # veu acumulada a cada empremta
        self._enrolled = False
        self._last = 0

    @staticmethod
    def _low_priority() -> None:
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)
        except (OSError, AttributeError):  # AttributeError: Windows
            pass

    @property
    def people(self) -> int:
        return len(self._centroids)

    @property
    def enrolled(self) -> bool:
        return self._enrolled

    # ---- empremtes (al fil `executor`) -------------------------------------------
    def _embed(self, audio: np.ndarray, rate: int) -> np.ndarray:
        stream = self._extractor.create_stream()
        stream.accept_waveform(rate, audio[:int(MAX_AUDIO_S * rate)])
        stream.input_finished()
        return _unit(np.asarray(self._extractor.compute(stream), dtype=np.float32))

    def analyze(self, pcm16: bytes, rate: int) -> list[VoiceSegment]:
        """Un o dos trossos: dos si la veu canvia a mitja frase."""
        audio = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        size = int(FRAME_S * rate)
        n = len(audio) // size
        if n == 0:
            return [VoiceSegment(0.0, len(audio) / rate, 0.0, None)]
        level = np.sqrt(np.mean(audio[:n * size].reshape(n, size) ** 2, axis=1))
        voiced = level > max(settings.min_rms / 32768, float(np.percentile(level, 10)) * 2.5)
        total = len(audio) / rate

        def part(a: int, b: int) -> VoiceSegment:
            end = total if b == n else b * FRAME_S
            idx = np.flatnonzero(voiced[a:b])
            speech = len(idx) * FRAME_S
            if speech < MIN_MATCH_S:
                return VoiceSegment(a * FRAME_S, end, speech, None)
            clip = audio[(a + idx[0]) * size:(a + idx[-1] + 1) * size]
            return VoiceSegment(a * FRAME_S, end, speech, self._embed(clip, rate))

        # El millor lloc per tallar és el moment més fluix amb prou veu a cada costat
        before = np.cumsum(voiced) * FRAME_S
        candidates = np.flatnonzero((before >= MIN_SIDE_S) & (before[-1] - before >= MIN_SIDE_S))
        if len(candidates) == 0:
            return [part(0, n)]
        smooth = np.convolve(level, np.ones(5) / 5, "same")
        cut = int(candidates[np.argmin(smooth[candidates])])
        left, right = part(0, cut), part(cut, n)
        if float(left.embedding @ right.embedding) < settings.diarization_split_threshold:
            return [left, right]
        both = _unit(left.embedding * left.speech_s + right.embedding * right.speech_s)
        return [VoiceSegment(0.0, total, left.speech_s + right.speech_s, both)]

    # ---- persones ------------------------------------------------------------------
    def same_person(self, a: VoiceSegment, b: VoiceSegment) -> bool:
        """Amb les veus registrades sabem si els dos trossos són de la mateixa persona
        (llavors no cal partir la frase). Sense registre, podria ser algú nou."""
        if not self._enrolled:
            return False
        who = [int(np.argmax([c @ s.embedding for c in self._centroids])) for s in (a, b)]
        return who[0] == who[1]

    def assign(self, seg: VoiceSegment) -> tuple[int, float]:
        """Decideix la persona (1, 2, 3...). Només es crida amb frases que tenen text
        (el soroll no crea persones)."""
        emb = seg.embedding
        if emb is None:
            return self.last_speaker(), 0.0
        sims = [float(c @ emb) for c in self._centroids]
        best = int(np.argmax(sims)) if sims else -1
        sim = sims[best] if sims else 0.0
        if self._enrolled:  # persones fixes: la que més s'assembla
            pass
        elif best < 0 or (sim < settings.diarization_threshold and seg.speech_s >= MIN_NEW_S
                          and self.people < settings.diarization_max_speakers):
            self._centroids.append(emb)
            self._seconds.append(seg.speech_s)
            best = self.people - 1
        elif (sim >= settings.diarization_threshold
              and seg.speech_s >= settings.diarization_min_seconds):
            # Només aprenem de les frases clares: les dubtoses embrutarien l'empremta
            self._centroids[best] = _unit(self._centroids[best] * min(self._seconds[best], 40.0)
                                          + emb * seg.speech_s)
            self._seconds[best] += seg.speech_s
        self._last = best + 1
        return self._last, sim

    def enroll(self, segments: list[VoiceSegment]) -> int:
        """Registra (o actualitza) una persona amb uns quants trossos de veu."""
        good = [s for s in segments if s.embedding is not None]
        if not good:
            raise ValueError("no hi ha prou veu")
        emb = _unit(sum(s.embedding * s.speech_s for s in good))
        seconds = sum(s.speech_s for s in good)
        if not self._enrolled:  # el que s'havia descobert sol ja no serveix
            self.reset()
            self._enrolled = True
        sims = [float(c @ emb) for c in self._centroids]
        if sims and max(sims) >= SAME_VOICE:
            who = int(np.argmax(sims))
            self._centroids[who], self._seconds[who] = emb, seconds
        else:
            self._centroids.append(emb)
            self._seconds.append(seconds)
            who = self.people - 1
        self._last = who + 1
        return self._last

    def last_speaker(self) -> int:
        return self._last or 1

    def reset(self) -> None:
        self._centroids.clear()
        self._seconds.clear()
        self._enrolled = False
        self._last = 0
