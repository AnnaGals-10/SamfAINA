"""HLS "com les teles": vídeo + pista d'àudio català en un mateix flux amb marques de temps.

Per què: amb MJPEG el vídeo i el doblatge viatgen per camins separats i sense
rellotge comú, i cada mòbil els desquadra diferent. A HLS (el de YouTube/Twitch)
vídeo i àudio van dins els mateixos segments amb el mateix rellotge, i el
reproductor del mòbil els manté sincronitzats; si la xarxa va malament, espera
en lloc de saltar.

Com:
  DelayedVideoBuffer (frames de fa VIDEO_DELAY_SECONDS) --JPEG--> pipe:0 ─┐
  Mesclador de doblatge (silenci + cada frase al seu instant) --PCM--> pipe:3 ─┤
                                                                         ffmpeg
          H.264 854x480 25 fps (libx264) + AAC ─► segments HLS d'1 s a /dev/shm

Les dues entrades porten l'hora real d'escriptura (-use_wallclock_as_timestamps):
el vídeo que escrivim ara és el de fa D segons, i l'àudio que escrivim ara també
és el "de fa D segons", així que quadren. Cada doblatge es col·loca a la posició
(inici de la frase + offset) del rellotge del contingut; si arriba tard, sona
tan aviat com pot, sense trepitjar el doblatge anterior.

Nota: l'encoder per hardware (qcom-venus, h264_v4l2m2m) no deixa fixar
l'interval de fotogrames clau (amb -g ffmpeg peta), i HLS en necessita un a cada
segment; per això fem servir libx264 a 854x480 (~1,3 nuclis de 4).
"""

from __future__ import annotations

import asyncio
import math
import os
import shutil
import time
from array import array
from datetime import datetime
from pathlib import Path

from ai_pipeline.audio_dsp import decode_to_pcm16, time_stretch_pcm16
from config import settings
from server.video_stream import DelayedVideoBuffer

RATE = 24000            # Hz de la pista de doblatge (mono, 16 bits)
CHUNK_S = 0.04          # escrivim l'àudio en trossos de 40 ms
BYTES_PER_S = RATE * 2


def trim_leading_silence(pcm: bytes, threshold: int = 300, keep_ms: int = 30) -> bytes:
    """Matxa comença cada àudio amb ~200 ms de silenci: el traiem perquè la veu
    arrenqui just quan la persona comença a parlar al vídeo."""
    samples = array("h", pcm)
    win = RATE // 100  # 10 ms
    for i in range(0, len(samples) - win, win):
        seg = samples[i:i + win]
        if math.sqrt(sum(x * x for x in seg) / win) > threshold:
            start = max(0, i - RATE * keep_ms // 1000)
            return samples[start:].tobytes()
    return pcm


def trim_trailing_silence(pcm: bytes, threshold: int = 300, keep_ms: int = 30) -> bytes:
    """Treu el silenci final de Matxa perquè la durada mesurada sigui només veu."""
    samples = array("h", pcm)
    win = RATE // 100
    for i in range(len(samples) - win, 0, -win):
        seg = samples[i:i + win]
        if math.sqrt(sum(x * x for x in seg) / win) > threshold:
            end = min(len(samples), i + win + RATE * keep_ms // 1000)
            return samples[:end].tobytes()
    return pcm


async def mp3_to_pcm(audio: bytes) -> bytes:
    """Descodifica l'MP3 de Matxa a PCM 24 kHz mono 16 bits (en Python: ~50 ms;
    amb un ffmpeg nou en trigava ~0,8 s, només d'arrencar-lo)."""
    try:
        return await asyncio.to_thread(decode_to_pcm16, audio, RATE)
    except Exception:  # noqa: BLE001 — format estrany: ho provem amb ffmpeg
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", str(RATE),
            "pipe:1", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        out, _ = await proc.communicate(audio)
        return out


async def fit_duration(pcm: bytes, target_s: float, allow_slow: bool = True) -> tuple[bytes, float]:
    """Accelera o alenteix el doblatge sense canviar el to (WSOLA, en Python)
    perquè duri el mateix que la frase original. Retorna (pcm, factor)."""
    dur = len(pcm) / BYTES_PER_S
    if dur < 0.3 or (target_s < 0.8 and allow_slow):
        return pcm, 1.0
    lo = settings.hls_fit_min if allow_slow else 1.0
    factor = min(settings.hls_fit_max, max(lo, dur / max(target_s, 0.1)))
    if abs(factor - 1) < 0.05:
        return pcm, 1.0
    out = await asyncio.to_thread(time_stretch_pcm16, pcm, RATE, factor)
    return (out or pcm), factor


class HlsMuxer:
    def __init__(self, buffer: DelayedVideoBuffer, out_dir: str = settings.hls_dir) -> None:
        self.buffer = buffer
        self.out_dir = Path(out_dir)
        self.delay = settings.video_delay_seconds
        self._proc: asyncio.subprocess.Process | None = None
        self._tasks: list[asyncio.Task] = []
        # Línia de temps de l'àudio: mostra 0 = instant de contingut self._t0
        self._t0 = 0.0
        self._start_mono = 0.0
        self._start_wall = 0.0
        self.pdt_skew = 0.0                # PROGRAM-DATE-TIME d'ffmpeg − hora real del contingut
        self._written = 0                  # mostres ja enviades a ffmpeg
        self._future = bytearray()         # àudio pendent a partir de self._written
        self._busy_until = 0               # final (en mostres) de l'últim doblatge col·locat

    # ---- doblatge ------------------------------------------------------------
    async def add_dub(self, start_ts: float, mp3: bytes, phrase_id: int = 0,
                      end_ts: float | None = None,
                      tail_s: float = settings.silence_end_ms / 1000) -> None:
        """Col·loca el doblatge d'una frase al seu instant de la pista."""
        if not self._proc or not mp3:
            return
        pcm = trim_trailing_silence(trim_leading_silence(await mp3_to_pcm(mp3)))
        if not pcm:
            return
        # hls_audio_lead: la cadena d'àudio d'ffmpeg (pipe + AAC) endarrereix ~0,28 s
        # el so respecte al vídeo (mesurat al navegador); el compensem aquí
        target = int((start_ts + settings.sync_offset_seconds - settings.hls_audio_lead
                      - self._t0) * RATE)
        # Si ja no pot sonar quan la persona parla al vídeo, no el posem: un doblatge a
        # destemps sona sobre una altra frase (o una altra persona) i endarrereix els següents
        late = (max(target, self._written, self._busy_until) - target) / RATE
        if late > settings.hls_dub_max_late_s:
            print(f"[hls #{phrase_id}] doblatge descartat: arribaria {late:.1f} s tard "
                  f"(màx. {settings.hls_dub_max_late_s:.1f} s); el subtítol surt igualment")
            return
        factor = 1.0
        speech_s = None
        if end_ts is not None and settings.hls_fit_duration:
            # La frase inclou el silenci final que fa tancar-la el VAD: no compta
            speech_s = end_ts - start_ts - tail_s
            orig_s = len(pcm) / BYTES_PER_S
            # Si ha d'esperar que acabi el doblatge anterior, té menys temps: que acabi igualment
            # amb la frase (i mai l'alentim si ja arriba tard)
            wait = max(0, max(self._written, self._busy_until) - target) / RATE
            pcm, factor = await fit_duration(pcm, speech_s - wait, allow_slow=wait < 0.05)
        pos = max(target, self._written, self._busy_until)  # mai al passat ni a sobre d'un altre
        late = (pos - target) / RATE
        rel = (pos - self._written) * 2
        if len(self._future) < rel + len(pcm):
            self._future.extend(bytes(rel + len(pcm) - len(self._future)))
        self._future[rel:rel + len(pcm)] = pcm
        self._busy_until = pos + len(pcm) // 2
        fit = f" (ajustat x{factor:.2f} des de {orig_s:.1f} s)" if factor != 1.0 else ""
        print(f"[hls #{phrase_id}] llest +{time.time() - start_ts:.1f} s; "
              f"doblatge de {len(pcm) / BYTES_PER_S:.1f} s{fit} a la pista"
              + (f" ({late:.1f} s tard)" if late > 0.05 else " (a temps)")
              + (f", acaba {(self._busy_until - target) / RATE - speech_s:+.1f} s respecte la frase"
                 if speech_s else ""))

    # ---- ffmpeg ---------------------------------------------------------------
    async def start(self) -> None:
        shutil.rmtree(self.out_dir, ignore_errors=True)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        audio_r, audio_w = os.pipe()
        gop = max(1, round(settings.hls_fps * settings.hls_segment_seconds))  # 1 keyframe per segment
        cmd = [
            "ffmpeg", "-loglevel", "error", "-nostdin",
            # Rellotge fix (no wallclock): cada JPEG que escrivim és exactament 1/fps,
            # i cada mostra d'àudio 1/RATE. Com que els dos fluxos s'escriuen al
            # ritme del temps real des del mateix instant, queden alineats sense jitter.
            "-thread_queue_size", "64",
            "-f", "mjpeg", "-framerate", str(settings.hls_fps), "-i", "pipe:0",
            "-thread_queue_size", "256",
            "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", f"pipe:{audio_r}",
            "-map", "0:v", "-map", "1:a",
            "-vf", f"scale={settings.hls_size.replace('x', ':')}", "-r", str(settings.hls_fps),
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
            "-b:v", settings.hls_bitrate, "-maxrate", settings.hls_bitrate, "-bufsize", "2M",
            "-pix_fmt", "yuv420p",
            "-af", "aresample=async=1000", "-c:a", "aac", "-b:a", "64k", "-ar", "48000",
            "-f", "hls", "-hls_time", str(settings.hls_segment_seconds), "-hls_list_size", "12",
            "-hls_flags", "delete_segments+independent_segments+program_date_time+omit_endlist",
            "-hls_segment_filename", str(self.out_dir / "seg%05d.ts"),
            str(self.out_dir / "live.m3u8"),
        ]
        self._proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.PIPE, pass_fds=(audio_r,))
        os.close(audio_r)
        loop = asyncio.get_running_loop()
        self._audio_out = os.fdopen(audio_w, "wb", buffering=0)
        self._audio_tr, _ = await loop.connect_write_pipe(asyncio.Protocol, self._audio_out)
        # Esperem el primer frame: així vídeo i àudio comencen junts a l'instant 0
        for _ in range(200):
            if self.buffer.get_delayed_frame() is not None:
                break
            await asyncio.sleep(0.05)
        self._start_mono = time.monotonic()
        self._start_wall = time.time()
        self._t0 = self._start_wall - self.delay  # contingut que escrivim ara = fa D segons
        self._tasks = [asyncio.create_task(self._measure_pdt_skew()),
                       asyncio.create_task(self._video_loop()),
                       asyncio.create_task(self._audio_loop())]
        print(f"[hls] en marxa: {settings.hls_size} {settings.hls_fps} fps, retard {self.delay:.0f} s")

    async def _measure_pdt_skew(self) -> None:
        """ffmpeg posa l'hora (PROGRAM-DATE-TIME) quan escriu la capçalera, no quan
        comença el flux: mesurem la diferència amb el primer segment i el client la resta."""
        playlist = self.out_dir / "live.m3u8"
        for _ in range(300):
            await asyncio.sleep(0.2)
            try:
                text = playlist.read_text()
            except OSError:
                continue
            if "#EXT-X-MEDIA-SEQUENCE:0" not in text:
                continue
            for line in text.splitlines():
                if line.startswith("#EXT-X-PROGRAM-DATE-TIME:"):
                    pdt = datetime.fromisoformat(line.split(":", 1)[1]).timestamp()
                    self.pdt_skew = round(pdt - self._start_wall, 3)
                    print(f"[hls] desfasament de l'hora del flux: {self.pdt_skew:+.2f} s (corregit)")
                    return

    async def _video_loop(self) -> None:
        # Escrivim exactament els frames que toquen pel temps real passat (com l'àudio),
        # perquè el comptador de frames no derivi respecte de les mostres d'àudio.
        fps = settings.hls_fps
        start = self._start_mono
        written = 0
        last = None
        while True:
            due = int((time.monotonic() - start) * fps) + 1 - written
            frame = self.buffer.get_delayed_frame() or last
            if frame is not None and due > 0:
                last = frame
                for _ in range(due):
                    self._proc.stdin.write(frame)
                written += due
                await self._proc.stdin.drain()
            await asyncio.sleep(max(0.0, start + written / fps - time.monotonic()))

    async def _audio_loop(self) -> None:
        start = self._start_mono
        while True:
            # Escrivim exactament les mostres que toquen pel temps real passat
            due = int((time.monotonic() - start) * RATE) - self._written
            if due > 0:
                n = due * 2
                chunk = bytes(self._future[:n])
                del self._future[:n]
                if len(chunk) < n:
                    chunk += bytes(n - len(chunk))      # silenci
                self._audio_tr.write(chunk)
                self._written += due
            await asyncio.sleep(CHUNK_S)

    async def stop(self) -> None:
        if getattr(self, "_audio_tr", None):
            self._audio_tr.close()
        for t in self._tasks:
            t.cancel()
        if self._proc and self._proc.returncode is None:
            self._proc.kill()
            await self._proc.wait()
