"""Cua asíncrona del pipeline: Àudio -> Whisper (ES) -> SalamandraTA (CA) -> Matxa TTS.

- Frases FINALS: es processen EN ORDRE en una cua. Si una frase porta massa
  estona esperant (>15 s) ja no serveix de subtítol i se salta.
- Subtítols PARCIALS: mentre es parla, la "foto" de la frase passa per
  Whisper + traducció i s'envia com a provisional (final=False). Només n'hi ha
  un en curs alhora i mai si hi ha finals pendents, per no gastar quota.
- DOBLATGE: per a cada frase final es genera l'àudio amb Matxa només per als
  accents que tenen triats els mòbils connectats (en paral·lel). Una segona cua
  manté l'ordre i no frena el reconeixement de la frase següent.
"""

from __future__ import annotations

import asyncio
import re
import base64
import time
from dataclasses import dataclass
from typing import Awaitable, Callable

from ai_pipeline.aina_client import AinaClient, RateLimited, describe_error
from ai_pipeline.audio_vad import AudioChunk
from ai_pipeline.local_fallback import LocalWhisperFallback
from ai_pipeline.audio_dsp import wav_to_ogg
from config import resolve_matxa_voice, settings

MATXA_CHARS_PER_S = 15.8  # velocitat de parla de Matxa a speed=1 (mesurat)

# Frases que Whisper s'inventa amb soroll o silenci
HALLUCINATIONS = ("amara.org", "subtítulos realizados", "subtitulado por",
                  "subtítulos por la comunidad", "gracias por ver el vídeo",
                  "suscríbete al canal")
# Frases curtes que Whisper s'inventa amb soroll o silenci (sobretot "Gracias."):
# si la transcripció és NOMÉS això, la descartem.
HALLUCINATION_EXACT = {"gracias", "muchas gracias", "gracias a todos", "adiós", "chao",
                       "hasta luego", "hasta la próxima", "gracias por ver", "música",
                       "aplausos", "risas", "silencio", "subtítulos", "mm", "eh", "ah"}


def _normalize(text: str) -> str:
    return re.sub(r"[^\wáéíóúüñ ]+", "", text.lower()).strip()


@dataclass
class PipelineResult:
    """Resultat enviat per WebSocket als mòbils connectats."""

    text_es: str
    text_ca: str
    audio_by_accent: dict[str, str]
    audio_format: str
    start_ts: float
    end_ts: float
    phrase_id: int = 0
    final: bool = True
    speaker: int | None = None   # 1, 2, 3... si DIARIZATION=true


ResultCallback = Callable[[PipelineResult], Awaitable[None]]


class TranslationPipeline:
    """Desacobla la captura d'àudio de les crides d'IA mitjançant cues asíncrones."""

    def __init__(
        self,
        on_result: ResultCallback,
        get_active_accents: Callable[[], set[str]] | None = None,
    ) -> None:
        self._audio_queue: asyncio.Queue[AudioChunk] = asyncio.Queue()
        self._out_queue: asyncio.Queue[PipelineResult] = asyncio.Queue()
        self._on_result = on_result
        self._get_active_accents = get_active_accents or (lambda: {settings.aina.default_accent})
        self._tasks: list[asyncio.Task[None]] = []
        self._fallback = LocalWhisperFallback()
        self._client: AinaClient | None = None
        self._partial_busy = False
        self._closed: set[int] = set()   # frases ja tancades: no més parcials
        self._partial_es: dict[int, str] = {}  # últim parcial de cada frase (per si Whisper falla)
        self._speakers = None            # SpeakerTracker si DIARIZATION=true
        # Frases finals en curs, en ordre d'arribada: (frase, tasca Whisper+traducció)
        self._ordered: asyncio.Queue[tuple[AudioChunk, asyncio.Task]] = asyncio.Queue()
        self._sem = asyncio.Semaphore(max(1, settings.asr_parallel))
        self._inflight = 0

    async def enqueue_audio(self, chunk: AudioChunk) -> None:
        """Rep un fragment del VAD sense bloquejar la captura."""
        if not chunk.final:
            # Parcials: mai si hi ha finals pendents o en curs (no els han de frenar)
            if not self._partial_busy and self._audio_queue.empty() and self._inflight == 0:
                self._partial_busy = True
                asyncio.create_task(self._partial(chunk))
            return
        self._closed.add(chunk.phrase_id)
        if chunk.wav_bytes:
            await self._audio_queue.put(chunk)
            print(f"[mic] frase #{chunk.phrase_id} de {chunk.end_ts - chunk.start_ts:.1f} s "
                  f"a la cua ({self._audio_queue.qsize()})")

    async def start(self) -> None:
        self._client = AinaClient()
        if settings.diarization:
            from ai_pipeline.diarization import SpeakerTracker
            self._speakers = await asyncio.to_thread(SpeakerTracker)
            print(f"[diar] activada (llindar {settings.diarization_threshold})")
        self._tasks = [asyncio.create_task(self._dispatcher()),
                       asyncio.create_task(self._worker()),
                       asyncio.create_task(self._out_worker())]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
        if self._client:
            await self._client.close()

    # ---- ASR -------------------------------------------------------------
    async def _transcribe(self, chunk: AudioChunk, low: bool = False) -> str:
        if settings.use_local_whisper:
            return await asyncio.to_thread(self._fallback.transcribe, chunk.wav_bytes)
        if settings.asr_upload_ogg:
            # OGG Vorbis: ~7 vegades menys bytes per la Wi-Fi; Whisper respon ~0,6 s abans
            audio = await asyncio.to_thread(wav_to_ogg, chunk.wav_bytes)
            text = await self._client.transcribe(audio, language="es", low=low,
                                                 filename="frase.ogg", mime="audio/ogg")
        else:
            text = await self._client.transcribe(chunk.wav_bytes, language="es", low=low)
        if any(h in text.lower() for h in HALLUCINATIONS) or _normalize(text) in HALLUCINATION_EXACT:
            print(f"[asr] descartat: {text!r}")
            return ""
        return text

    async def _transcribe_hedged(self, chunk: AudioChunk) -> tuple[str, str]:
        """Whisper amb "peticions de reserva": Whisper a vegades tarda molt o es penja
        (no respon mai). Si no ha respost en ASR_HEDGE_S, s'envia una altra petició igual
        (prioritat baixa: només si queda quota), i una altra al doble (fins a
        ASR_MAX_TRIES). Es queda la primera que arriba. Torna (text, nota per al log)."""
        if settings.use_local_whisper or settings.asr_hedge_s <= 0:
            return await self._transcribe(chunk), ""
        tries = max(1, settings.asr_max_tries)
        first = asyncio.create_task(self._transcribe(chunk))
        names = {first: "1a"}
        pending: set[asyncio.Task] = {first}
        error: BaseException | None = None
        started = time.time()
        try:
            while pending:
                next_at = started + settings.asr_hedge_s * len(names)
                timeout = max(0.0, next_at - time.time()) if len(names) < tries else None
                done, pending = await asyncio.wait(pending, timeout=timeout,
                                                   return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    exc = task.exception()
                    if exc is None:
                        note = f", reserva: guanya la {names[task]}" if len(names) > 1 else ""
                        return task.result(), note
                    if task is first or not isinstance(exc, RateLimited):
                        error = exc
                if len(names) < tries and (not done or not pending):
                    # Encara no hi ha resposta (o totes han fallat): una petició més
                    extra = asyncio.create_task(self._transcribe(chunk, low=True))
                    names[extra] = f"{len(names) + 1}a"
                    pending.add(extra)
        finally:
            for task in pending:
                task.cancel()
        raise error or RuntimeError("Whisper sense resposta")

    async def _recognize(self, chunk: AudioChunk):
        """Whisper + traducció d'una frase final (fins a ASR_PARALLEL alhora)."""
        try:
            async with self._sem:
                a = time.time()
                # Qui parla: es calcula en un fil mentre Whisper transcriu (no afegeix retard)
                who = None
                if self._speakers is not None:
                    who = asyncio.create_task(asyncio.to_thread(
                        self._speakers.embed, chunk.wav_bytes[44:], settings.audio_sample_rate,
                        chunk.end_ts - chunk.start_ts - settings.silence_end_ms / 1000))
                try:
                    text_es, hedge = await self._transcribe_hedged(chunk)
                except Exception as exc:  # noqa: BLE001
                    # Whisper ha fallat del tot: si en teníem un parcial, millor que res
                    text_es = self._partial_es.get(chunk.phrase_id, "")
                    if not text_es:
                        raise
                    hedge = f", Whisper ha fallat ({describe_error(exc)}): uso el parcial"
                b = time.time()
                if not text_es:
                    return None
                text_ca = await self._client.translate(text_es, "es", "ca")
                return text_es, text_ca, who, a, b, time.time(), hedge
        finally:
            self._inflight -= 1
            self._partial_es.pop(chunk.phrase_id, None)

    async def _dispatcher(self) -> None:
        """Arrenca cada frase final de seguida (en paral·lel) i en guarda l'ordre."""
        while True:
            chunk = await self._audio_queue.get()
            age = time.time() - chunk.start_ts
            if age > settings.stale_seconds:  # anem tard: ens posem al dia
                print(f"[pipe] frase #{chunk.phrase_id} descartada per vella ({age:.0f} s)")
                continue
            self._inflight += 1
            await self._ordered.put((chunk, asyncio.create_task(self._recognize(chunk))))

    # ---- parcials ----------------------------------------------------------
    async def _partial(self, chunk: AudioChunk) -> None:
        try:
            text_es = await self._transcribe(chunk, low=True)
            if not text_es:
                return
            if len(self._partial_es) > 100:
                self._partial_es.clear()
            self._partial_es[chunk.phrase_id] = text_es
            if chunk.phrase_id in self._closed:
                return
            text_ca = await self._client.translate(text_es, "es", "ca", low=True)
            if not text_ca or chunk.phrase_id in self._closed:  # ja n'hi ha (o n'hi haurà) el final
                return
            print(f"[parcial #{chunk.phrase_id}] {text_ca!r} (+{time.time() - chunk.start_ts:.1f} s)")
            await self._on_result(PipelineResult(
                text_es=text_es, text_ca=text_ca, audio_by_accent={},
                audio_format=settings.aina.tts_format, start_ts=chunk.start_ts,
                end_ts=chunk.end_ts, phrase_id=chunk.phrase_id, final=False))
        except RateLimited:
            pass  # sense quota: aquest parcial se salta, el final arribarà igualment
        except Exception as exc:  # noqa: BLE001
            print(f"[parcial] error: {describe_error(exc)}")
        finally:
            self._partial_busy = False

    # ---- finals: es processen en paral·lel però surten EN ORDRE ------------------
    async def _worker(self) -> None:
        """Surten en ordre; però si la frase més antiga ja fa tard (passat el retard
        del vídeo) i n'hi ha de posteriors llestes, aquestes no l'esperen."""
        pending: list[tuple[AudioChunk, asyncio.Task]] = []
        while True:
            if not pending:
                pending.append(await self._ordered.get())
            while not self._ordered.empty():
                pending.append(self._ordered.get_nowait())
            head_chunk, head_task = pending[0]
            if head_task.done():
                pending.pop(0)
                await self._emit(head_chunk, head_task)
                continue
            if time.time() > head_chunk.start_ts + settings.video_delay_seconds:
                ready = next((i for i, (_, t) in enumerate(pending[1:], 1) if t.done()), None)
                if ready is not None:
                    chunk, task = pending.pop(ready)
                    print(f"[pipe] #{chunk.phrase_id} no espera #{head_chunk.phrase_id} (Whisper lent)")
                    await self._emit(chunk, task)
                    continue
            await asyncio.sleep(0.05)

    async def _emit(self, chunk: AudioChunk, task: asyncio.Task) -> None:
        try:
            res = task.result()
            if res is None:
                return
            text_es, text_ca, who, a, b, c, hedge = res
            speaker = None
            if not text_ca:
                return
            if who is not None:
                # Mai esperem l'empremta: si no és a punt, la frase va a l'última persona
                # (i l'empremta s'aprofita igualment per a les següents quan acabi)
                speaker = self._speaker_now(who, chunk)
            print(f"[sub #{chunk.phrase_id}] {text_es!r} -> {text_ca!r} "
                  f"(asr {b - a:.2f} s{hedge}, mt {c - b:.2f} s, +{c - chunk.start_ts:.1f} s, "
                  f"surt +{time.time() - chunk.start_ts:.1f} s)")
            await self._out_queue.put(PipelineResult(
                text_es=text_es, text_ca=text_ca, audio_by_accent={},
                audio_format=settings.aina.tts_format, start_ts=chunk.start_ts,
                end_ts=chunk.end_ts, phrase_id=chunk.phrase_id, final=True,
                speaker=speaker))
        except RateLimited as exc:
            print(f"[pipe] frase #{chunk.phrase_id} saltada: sense quota ({exc})")
        except Exception as exc:  # noqa: BLE001 — una frase fallida no atura la resta
            print(f"[pipe] error #{chunk.phrase_id}: {describe_error(exc)}")

    def _speaker_now(self, who: asyncio.Task, chunk: AudioChunk) -> int:
        tracker = self._speakers
        phrase_id = chunk.phrase_id
        speech_s = chunk.end_ts - chunk.start_ts - settings.silence_end_ms / 1000
        if who.done() and not who.exception():
            emb, dt = who.result()
            speaker, sim, note = tracker.assign(emb, speech_s)
            print(f"[diar #{phrase_id}] persona {speaker} (similitud {sim:.2f}, {dt:.2f} s{note})")
            return speaker

        def _late(task: asyncio.Task) -> None:
            if not task.cancelled() and not task.exception():
                tracker.assign(task.result()[0], speech_s)
        who.add_done_callback(_late)
        print(f"[diar #{phrase_id}] empremta encara no a punt: última persona")
        return tracker.last_speaker()

    # ---- doblatge ajustat a la durada original -------------------------------------
    @staticmethod
    def _dub_speed(result: PipelineResult) -> float:
        """Velocitat de Matxa perquè el català no duri més que la frase original.
        Matxa parla a ~15,8 caràcters/s a velocitat 1 (mesurat), així que ho
        podem predir del text i fer UNA sola crida (màx. DUB_MAX_SPEED)."""
        if not settings.dub_fit_speed:
            return 1.0
        if settings.hls_enabled and settings.hls_fit_duration:
            return 1.0  # amb HLS, el servidor ajusta la durada real després (atempo)
        speech_s = result.end_ts - result.start_ts - settings.silence_end_ms / 1000
        dub_s = len(result.text_ca) / MATXA_CHARS_PER_S
        if speech_s < 0.8:
            return 1.0
        return round(min(settings.dub_max_speed, max(1.0, dub_s / speech_s)), 2)

    @staticmethod
    def _voice_for(accent: str, speaker: int | None) -> str:
        """Cada persona amb una veu de Matxa diferent: la de l'accent per a la
        persona 1 i les següents veus ("0".."7") per a la 2, la 3..."""
        if not speaker or speaker <= 1:
            return accent
        return str((int(resolve_matxa_voice(accent)) + speaker - 1) % 8)

    # ---- doblatge (Matxa) i enviament, en ordre ----------------------------------
    async def _out_worker(self) -> None:
        while True:
            result = await self._out_queue.get()
            accents = self._get_active_accents() if settings.dubbing else set()
            late = time.time() - (result.start_ts + settings.video_delay_seconds)
            if accents and settings.hls_enabled and late > settings.hls_dub_max_late_s:
                # Amb HLS el doblatge ja no quadraria amb els llavis: no el fem (estalvia
                # quota per a Whisper); el subtítol surt igualment
                print(f"[dub #{result.phrase_id}] sense doblatge: arriba {late:.1f} s tard al vídeo")
                accents = set()
            if accents:
                async def _synth(accent: str) -> tuple[str, str | None]:
                    try:
                        audio = await self._client.synthesize(
                            result.text_ca, accent=self._voice_for(accent, result.speaker),
                            speed=speed)
                        return accent, base64.b64encode(audio).decode("ascii") if audio else None
                    except Exception as exc:  # noqa: BLE001 — sense àudio, el subtítol surt igual
                        print(f"[dub] #{result.phrase_id} {accent}: {describe_error(exc)}")
                        return accent, None

                speed = self._dub_speed(result)
                a = time.time()
                pairs = await asyncio.gather(*(_synth(acc) for acc in accents))
                result.audio_by_accent = {acc: b64 for acc, b64 in pairs if b64}
                print(f"[dub #{result.phrase_id}] {sorted(result.audio_by_accent)} x{speed} "
                      f"en {time.time() - a:.2f} s")
            try:
                await self._on_result(result)
            except Exception as exc:  # noqa: BLE001
                print(f"[pipe] error enviant #{result.phrase_id}: {exc!r}")
