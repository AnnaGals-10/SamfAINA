"""Captura del micròfon de solapa a la UNO Q cap al `VadChunker` i el pipeline."""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from ai_pipeline.audio_vad import AudioChunk, VadChunker
from config import settings

ChunkHandler = Callable[[AudioChunk], Awaitable[None]]


class AudioCapture:
    """Llegeix àudio PCM 16-bit mono del micro de solapa i el passa pel VAD."""

    def __init__(self, on_chunk: ChunkHandler) -> None:
        self.on_chunk = on_chunk
        self.chunker = VadChunker(sample_rate=settings.audio_sample_rate)
        self._running = False

    async def start(self) -> None:
        """Inicia la captura en segon pla.

        TODO: Integrar `sounddevice.InputStream` o `arecord` (ALSA a Linux/UNO Q)
        i cridar `self.chunker.push_pcm(...)` + `await self.on_chunk(chunk)`.
        """
        self._running = True
        while self._running:
            await asyncio.sleep(1.0)

    def stop(self) -> None:
        self._running = False
