"""Captura del micròfon de solapa a la UNO Q cap al `VadChunker` i el pipeline.

ffmpeg llegeix el micro per ALSA (48 kHz mono, el que dona el receptor USB) i
ens el passa a 16 kHz mono PCM 16-bit, el que esperen els models de veu.
Si el micro es desconnecta, el tornem a obrir al cap de 2 s.
"""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from ai_pipeline.audio_vad import AudioChunk, VadChunker
from config import settings

ChunkHandler = Callable[[AudioChunk], Awaitable[None]]


class AudioCapture:
    """Llegeix àudio PCM 16-bit mono del micro de solapa i el passa pel VAD."""

    def __init__(self, on_chunk: ChunkHandler, device: str = settings.mic_device) -> None:
        self.on_chunk = on_chunk
        self.device = device
        self.chunker = VadChunker(sample_rate=settings.audio_sample_rate)
        self._proc: asyncio.subprocess.Process | None = None
        self._running = False

    async def start(self) -> None:
        """Bucle de captura (llançar amb asyncio.create_task)."""
        self._running = True
        cmd = [
            "ffmpeg", "-loglevel", "fatal", "-nostdin",
            "-f", "alsa", "-channels", "1", "-sample_rate", "48000", "-i", self.device,
            "-ac", "1", "-ar", str(settings.audio_sample_rate), "-f", "s16le", "pipe:1",
        ]
        while self._running:
            print(f"[mic] obrint {self.device}")
            self._proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE)
            try:
                while True:
                    frame = await self._proc.stdout.readexactly(self.chunker.frame_bytes)
                    chunk = self.chunker.push_pcm(frame)
                    if chunk is not None:
                        await self.on_chunk(chunk)
            except asyncio.IncompleteReadError:
                pass
            finally:
                if self._proc.returncode is None:
                    self._proc.kill()
                await self._proc.wait()
            if self._running:
                print(f"[mic] ffmpeg ha sortit ({self._proc.returncode}); reintent en 2 s")
                await asyncio.sleep(2)

    def stop(self) -> None:
        self._running = False
        if self._proc and self._proc.returncode is None:
            self._proc.kill()
