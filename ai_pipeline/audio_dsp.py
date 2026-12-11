"""Processament d'àudio en Python, sense llançar ffmpeg (a la placa, cada ffmpeg
nou triga ~0,75 s només a arrencar): descodificar l'MP3 de Matxa, canviar la
freqüència de mostreig, allargar/escurçar la veu sense canviar el to (WSOLA) i
comprimir l'àudio que s'envia a Whisper (OGG Vorbis: ~7 vegades menys bytes)."""

from __future__ import annotations

import io

import numpy as np
import soundfile as sf


def decode_to_pcm16(audio: bytes, rate: int) -> bytes:
    """MP3/WAV -> PCM 16 bits mono a `rate` Hz."""
    data, sr = sf.read(io.BytesIO(audio), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if sr != rate and len(mono):
        n_out = int(round(len(mono) * rate / sr))
        mono = np.interp(np.linspace(0, len(mono) - 1, n_out), np.arange(len(mono)), mono)
    return (np.clip(mono, -1, 1) * 32767).astype(np.int16).tobytes()


def time_stretch_pcm16(pcm: bytes, rate: int, factor: float) -> bytes:
    """WSOLA: factor > 1 accelera (més curt), < 1 alenteix. Conserva el to."""
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    if abs(factor - 1) < 1e-3 or len(x) < rate // 10:
        return pcm
    frame = int(0.030 * rate)          # finestres de 30 ms
    hop_out = frame // 2               # 50 % de solapament a la sortida
    hop_in = hop_out * factor
    tol = int(0.010 * rate)            # busquem el millor encaix ±10 ms
    win = np.hanning(frame).astype(np.float32)
    n_frames = int((len(x) - frame - tol) / hop_in)
    if n_frames < 2:
        return pcm
    x = np.concatenate([x, np.zeros(frame + 2 * tol, dtype=np.float32)])
    out = np.zeros(n_frames * hop_out + frame, dtype=np.float32)
    norm = np.zeros_like(out)
    prev = 0  # posició d'entrada del tros anterior
    for k in range(n_frames):
        ideal = int(k * hop_in)
        if k == 0:
            pos = 0
        else:
            # Allò que "hauria de venir" després del tros anterior, per enganxar sense salts
            natural = x[prev + hop_out: prev + hop_out + frame]
            lo = max(0, ideal - tol)
            region = x[lo: ideal + tol + frame]
            corr = np.correlate(region, natural, mode="valid")
            pos = lo + int(np.argmax(corr))
        seg = x[pos: pos + frame] * win
        o = k * hop_out
        out[o: o + frame] += seg
        norm[o: o + frame] += win
        prev = pos
    out /= np.maximum(norm, 1e-3)
    return np.clip(out, -32768, 32767).astype(np.int16).tobytes()


def wav_to_ogg(wav: bytes) -> bytes:
    """WAV -> OGG Vorbis (Whisper respon ~0,6 s abans: puja molts menys bytes)."""
    data, sr = sf.read(io.BytesIO(wav), dtype="int16")
    out = io.BytesIO()
    sf.write(out, data, sr, format="OGG", subtype="VORBIS", compression_level=0.9)
    return out.getvalue()
