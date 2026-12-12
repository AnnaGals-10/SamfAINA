"""Identificació de qui parla (diarització) per empremta de veu, a la placa.

Per a cada frase final, un model petit (CAM++ de 3D-Speaker, ONNX, ~29 MB, amb
sherpa-onnx) en treu un vector de 512 números que resumeix la veu. Si s'assembla
prou (similitud cosinus >= DIARIZATION_THRESHOLD) a la d'algú que ja ha parlat,
és aquella persona; si no, és una persona nova ("Persona 2", "Persona 3"...).
Les frases massa curtes (poca veu per comparar) van a l'última persona.
Corre en un fil a part mentre Whisper transcriu, així no afegeix retard.
"""

from __future__ import annotations

import os
import threading
import time

import numpy as np

from config import settings

MAX_AUDIO_S = 3.0  # amb 3 s de veu n'hi ha prou i a la placa triga ~0,7 s


class SpeakerTracker:
    def __init__(self) -> None:
        import sherpa_onnx  # només si la diarització està activada

        self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
            sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=settings.diarization_model, num_threads=1))  # 1 fil: no treu CPU al vídeo
        self._centroids: list[np.ndarray] = []   # una empremta mitjana per persona
        self._counts: list[int] = []
        self._last = 0
        self._lock = threading.Lock()

    def _embed(self, pcm16: bytes, rate: int) -> np.ndarray:
        audio = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        n = int(MAX_AUDIO_S * rate)
        if len(audio) > n:  # el tros central: evita el preroll i el silenci final
            start = (len(audio) - n) // 2
            audio = audio[start:start + n]
        stream = self._extractor.create_stream()
        stream.accept_waveform(rate, audio)
        stream.input_finished()
        emb = np.asarray(self._extractor.compute(stream), dtype=np.float32)
        return emb / (np.linalg.norm(emb) + 1e-9)

    def embed(self, pcm16: bytes, rate: int, speech_s: float) -> tuple[np.ndarray | None, float]:
        """Empremta d'una frase (None si és massa curta). Pensat per a asyncio.to_thread."""
        if speech_s < settings.diarization_min_seconds:
            return None, 0.0
        t0 = time.time()
        try:  # prioritat baixa per a aquest fil: el vídeo (ffmpeg) i el servidor van primer
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)
        except OSError:
            pass
        with self._lock:  # el model no es comparteix entre fils
            emb = self._embed(pcm16, rate)
        return emb, time.time() - t0

    def assign(self, emb: np.ndarray | None,
               speech_s: float | None = None) -> tuple[int, float, str]:
        """Decideix la persona (1, 2, 3...) i actualitza la seva empremta mitjana.
        Només es crida amb frases que tenen text (el soroll no crea persones).
        Torna (persona, similitud, nota per al log).

        Per no confondre veus semblants:
        - Una persona nova només es crea amb una frase llarga (>= DIARIZATION_NEW_MIN_SECONDS):
          una empremta de 1 s és poc fiable i creava persones de més, que després
          s'omplien amb veus d'altres quan s'arribava al màxim.
        - L'empremta mitjana d'una persona només s'actualitza amb frases que se li
          assemblen de debò (>= llindar). Abans, quan s'havia arribat al màxim de persones,
          s'hi barrejaven veus diferents i cada cop s'assemblaven més."""
        if emb is None:
            return self._last or 1, 0.0, ""
        sims = [float(c @ emb) for c in self._centroids]
        best = int(np.argmax(sims)) if sims else -1
        best_sim = sims[best] if sims else 0.0
        note = ""
        if best >= 0 and best_sim >= settings.diarization_threshold:
            k = min(self._counts[best], 20)  # mitjana mòbil: les primeres frases pesen més
            c = (self._centroids[best] * k + emb) / (k + 1)
            self._centroids[best] = c / (np.linalg.norm(c) + 1e-9)
            self._counts[best] += 1
            speaker = best + 1
        elif best >= 0 and (len(self._centroids) >= settings.diarization_max_speakers
                            or (speech_s is not None
                                and speech_s < settings.diarization_new_min_seconds)):
            # No s'assembla prou a ningú, però no podem (o no ens fiem prou per) crear-ne
            # una de nova: va a la més semblant SENSE tocar-ne l'empremta
            speaker = best + 1
            note = ", dubtosa: no actualitzo l'empremta"
        else:
            self._centroids.append(emb)
            self._counts.append(1)
            speaker = len(self._centroids)
            note = ", persona nova"
        self._last = speaker
        return speaker, best_sim, note

    def last_speaker(self) -> int:
        return self._last or 1

    def reset(self) -> None:
        with self._lock:
            self._centroids.clear()
            self._counts.clear()
            self._last = 0
