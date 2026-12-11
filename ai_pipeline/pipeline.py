"""Cua asíncrona del pipeline: Àudio -> Whisper (ES) -> SalamandraTA (CA) -> Matxa TTS."""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from typing import Awaitable, Callable

from ai_pipeline.aina_client import AinaClient
from ai_pipeline.audio_vad import AudioChunk
from ai_pipeline.local_fallback import LocalWhisperFallback
from config import settings


@dataclass
class PipelineResult:
    """Resultat enviat per WebSocket als mòbils connectats (1 missatge per frase)."""

    text_es: str
    text_ca: str
    audio_by_accent: dict[str, str]
    audio_format: str
    start_ts: float
    end_ts: float


ResultCallback = Callable[[PipelineResult], Awaitable[None]]


class TranslationPipeline:
    """Desacobla la captura d'àudio de les crides d'IA mitjançant cues asíncrones."""

    def __init__(
        self,
        on_result: ResultCallback,
        get_active_accents: Callable[[], set[str]] | None = None,
    ) -> None:
        self._audio_queue: asyncio.Queue[AudioChunk] = asyncio.Queue(maxsize=8)
        self._on_result = on_result
        self._get_active_accents = get_active_accents or (lambda: {settings.aina.default_accent})
        self._running = False
        self._worker_task: asyncio.Task[None] | None = None
        self._fallback = LocalWhisperFallback()

    async def enqueue_audio(self, chunk: AudioChunk) -> None:
        """Enfila un fragment d'àudio sense bloquejar la captura."""
        if self._audio_queue.full():
            # Descartem el fragment més antic per no acumular latència en directe.
            _ = self._audio_queue.get_nowait()
        await self._audio_queue.put(chunk)

    async def start(self) -> None:
        self._running = True
        self._worker_task = asyncio.create_task(self._worker())

    async def stop(self) -> None:
        self._running = False
        if self._worker_task:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass

    async def _worker(self) -> None:
        async with AinaClient() as client:
            while self._running:
                chunk = await self._audio_queue.get()
                try:
                    await self._process_chunk(client, chunk)
                except Exception as exc:  # noqa: BLE001
                    print(f"[Pipeline] Error processant fragment: {exc}")
                finally:
                    self._audio_queue.task_done()

    async def _process_chunk(self, client: AinaClient, chunk: AudioChunk) -> None:
        # 1. Transcripció (Aina Whisper o Pla B local)
        if settings.use_local_whisper:
            text_es = await asyncio.to_thread(self._fallback.transcribe, chunk.wav_bytes)
        else:
            text_es = await client.transcribe(chunk.wav_bytes, language="es")

        if not text_es:
            return

        # 2. Traducció al català (SalamandraTA)
        text_ca = await client.translate(text_es, source_lang="es", target_lang="ca")
        if not text_ca:
            return

        # 3. Síntesi de veu en paral·lel només per als accents actius als mòbils (Matxa TTS)
        accents = self._get_active_accents()
        audio_by_accent: dict[str, str] = {}

        if accents:
            async def _synth(accent: str) -> tuple[str, str | None]:
                audio_bytes = await client.synthesize(text_ca, accent=accent)
                audio_b64 = base64.b64encode(audio_bytes).decode("ascii") if audio_bytes else None
                return accent, audio_b64

            results = await asyncio.gather(*(_synth(accent) for accent in accents))
            audio_by_accent = {acc: b64 for acc, b64 in results if b64}

        await self._on_result(
            PipelineResult(
                text_es=text_es,
                text_ca=text_ca,
                audio_by_accent=audio_by_accent,
                audio_format=settings.aina.tts_format,
                start_ts=chunk.start_ts,
                end_ts=chunk.end_ts,
            )
        )
