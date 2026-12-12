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
from typing import TYPE_CHECKING, Awaitable, Callable

from ai_pipeline.aina_client import AinaClient, RateLimited, describe_error
from ai_pipeline.audio_vad import AudioChunk, pcm_to_wav, wav_to_pcm
from ai_pipeline.local_fallback import LocalWhisperFallback
from ai_pipeline.audio_dsp import wav_to_ogg
from config import resolve_matxa_voice, settings

if TYPE_CHECKING:  # només es carrega de debò si DIARIZATION=true
    from ai_pipeline.diarization import VoiceSegment

SPLIT_HEADROOM = 10        # peticions lliures/min per partir una frase amb dues veus
ENROLL_MIN_S = 2.0       # veu útil mínima per registrar una persona si s'acaba el temps
SPLIT_MAX_WAIT_S = 4.0    # espera màxima per transcriure els dos trossos d'una frase partida
SECOND_VOICE_ID = 500_000  # id del segon tros = id de la frase + això
MATXA_CHARS_PER_S = 15.8  # velocitat de parla de Matxa a speed=1 (mesurat)

# Frases que Whisper s'inventa amb soroll o silenci
HALLUCINATIONS = ("amara.org", "subtítulos realizados", "subtitulado por",
                  "subtítulos por la comunidad", "gracias por ver el vídeo",
                  "suscríbete al canal", "thanks for watching", "thank you for watching",
                  "please subscribe", "like and subscribe")
# Frases curtes que Whisper s'inventa amb soroll o silenci (sobretot "Gracias."):
# si la transcripció és NOMÉS això, la descartem.
HALLUCINATION_EXACT = {"gracias", "muchas gracias", "gracias a todos", "adiós", "chao",
                       "hasta luego", "hasta la próxima", "gracias por ver", "música",
                       "aplausos", "risas", "silencio", "subtítulos", "mm", "eh", "ah",
                       "thank you", "thanks", "thank you very much", "bye", "you", "music"}
LANGS = ("es", "en", "ca")      # idiomes que acceptem de qui parla (la resta -> l'anterior)
SHORT_FOR_DETECT_S = 1.5        # frases més curtes: idioma de la frase anterior (detectar falla)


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
    tail_s: float = settings.silence_end_ms / 1000   # silenci inclòs al final
    lang: str = "es"             # idioma original: es, en o ca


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
        self.source_lang = settings.source_lang  # auto | es | en (es canvia des dels Ajustes)
        self._last_lang = "es"           # idioma de l'última frase detectada
        self._lang: dict[int, str] = {}  # idioma de cada frase (i tros)
        self._partial_es: dict[int, str] = {}  # últim parcial de cada frase (per si Whisper falla)
        self._speakers = None            # SpeakerTracker si DIARIZATION=true
        # Frases finals en curs, en ordre d'arribada: (frase, tasca Whisper+traducció)
        self._ordered: asyncio.Queue[tuple[AudioChunk, asyncio.Task]] = asyncio.Queue()
        self._sem = asyncio.Semaphore(max(1, settings.asr_parallel))
        self._inflight = 0
        self._enroll_queue: asyncio.Queue[AudioChunk] | None = None  # registrant una veu

    async def enqueue_audio(self, chunk: AudioChunk) -> None:
        """Rep un fragment del VAD sense bloquejar la captura."""
        if self._enroll_queue is not None:
            if chunk.final and chunk.wav_bytes:
                self._enroll_queue.put_nowait(chunk)
            return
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
        if self._speakers is not None:
            self._speakers.executor.shutdown(wait=False, cancel_futures=True)
        if self._client:
            await self._client.close()

    # ---- ASR -------------------------------------------------------------
    async def _transcribe(self, chunk: AudioChunk, low: bool = False) -> str:
        """Whisper. Guarda l'idioma de la frase a self._lang[phrase_id] ("es", "en" o "ca")."""
        if settings.use_local_whisper:
            self._lang[chunk.phrase_id] = "es"
            return await asyncio.to_thread(self._fallback.transcribe, chunk.wav_bytes)
        if settings.asr_upload_ogg:
            # OGG Vorbis: ~7 vegades menys bytes per la Wi-Fi; Whisper respon ~0,6 s abans
            audio = await asyncio.to_thread(wav_to_ogg, chunk.wav_bytes)
            kw = {"filename": "frase.ogg", "mime": "audio/ogg"}
        else:
            audio, kw = chunk.wav_bytes, {}
        lang = self.source_lang if self.source_lang in ("es", "en") else None
        speech_s = chunk.end_ts - chunk.start_ts - chunk.tail_s
        if lang is None and speech_s < SHORT_FOR_DETECT_S:
            lang = self._last_lang  # massa curta per detectar l'idioma amb fiabilitat
        if lang is None:
            text, found = await self._client.transcribe_detect(audio, low=low, **kw)
            if found not in LANGS or not text:
                # Idioma estrany (o text buit): ho tornem a demanar amb l'anterior
                print(f"[asr] idioma {found or '?'} no previst: torno a provar en {self._last_lang}")
                lang = self._last_lang
                text = await self._client.transcribe(audio, language=lang, low=low, **kw)
            else:
                lang = found
                # El català no s'hereta: si un castellà amb accent es detectés com a
                # català, les frases curtes següents sortirien sense traduir
                if chunk.final and lang != "ca":
                    self._last_lang = lang
        else:
            text = await self._client.transcribe(audio, language=lang, low=low, **kw)
        if len(self._lang) > 300:
            self._lang.clear()
        self._lang[chunk.phrase_id] = lang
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
        """Whisper + qui parla + traducció d'una frase final (fins a ASR_PARALLEL alhora).
        Torna (trossos, a, b, c, nota); cada tros és (frase, es, ca o error, persona):
        normalment un, o dos si a mitja frase ha canviat la veu."""
        try:
            async with self._sem:
                a = time.time()
                # Qui parla: es calcula al fil de la diarització mentre Whisper transcriu
                who = self._analyze(chunk) if self._speakers is not None else None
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
                parts = [(chunk, text_es, None)]
                if who is not None:
                    parts = await self._by_speaker(chunk, text_es, who)
                texts_ca = await asyncio.gather(
                    *(self._client.translate(es, self._lang.get(p.phrase_id, "es"), "ca")
                      for p, es, _ in parts),
                    return_exceptions=True)
                return ([(p, es, ca, spk) for (p, es, spk), ca in zip(parts, texts_ca)],
                        a, b, time.time(), hedge)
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
            text_ca = await self._client.translate(
                text_es, self._lang.get(chunk.phrase_id, "es"), "ca", low=True)
            if not text_ca or chunk.phrase_id in self._closed:  # ja n'hi ha (o n'hi haurà) el final
                return
            print(f"[parcial #{chunk.phrase_id}] {text_ca!r} (+{time.time() - chunk.start_ts:.1f} s)")
            await self._on_result(PipelineResult(
                text_es=text_es, text_ca=text_ca, audio_by_accent={},
                audio_format=settings.aina.tts_format, start_ts=chunk.start_ts,
                end_ts=chunk.end_ts, phrase_id=chunk.phrase_id, final=False,
                lang=self._lang.get(chunk.phrase_id, "es")))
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
            parts, a, b, c, hedge = res
            for part, es, ca, speaker in parts:
                if isinstance(ca, RateLimited):
                    print(f"[pipe] frase #{part.phrase_id} saltada: sense quota ({ca})")
                    continue
                if isinstance(ca, BaseException):
                    print(f"[pipe] error #{part.phrase_id}: {describe_error(ca)}")
                    continue
                if not ca:
                    continue
                print(f"[sub #{part.phrase_id}] [{self._lang.get(part.phrase_id, 'es')}] {es!r} -> {ca!r} "
                      f"(asr {b - a:.2f} s{hedge}, mt {c - b:.2f} s, +{c - part.start_ts:.1f} s, "
                      f"surt +{time.time() - part.start_ts:.1f} s)")
                await self._out_queue.put(PipelineResult(
                    text_es=es, text_ca=ca, audio_by_accent={},
                    audio_format=settings.aina.tts_format, start_ts=part.start_ts,
                    end_ts=part.end_ts, phrase_id=part.phrase_id, final=True,
                    speaker=speaker, tail_s=part.tail_s,
                    lang=self._lang.get(part.phrase_id, "es")))
        except RateLimited as exc:
            print(f"[pipe] frase #{chunk.phrase_id} saltada: sense quota ({exc})")
        except Exception as exc:  # noqa: BLE001 — una frase fallida no atura la resta
            print(f"[pipe] error #{chunk.phrase_id}: {describe_error(exc)}")

    # ---- qui parla ---------------------------------------------------------------
    def _analyze(self, chunk: AudioChunk) -> asyncio.Future[list[VoiceSegment]]:
        pcm, rate = wav_to_pcm(chunk.wav_bytes)
        return asyncio.get_running_loop().run_in_executor(
            self._speakers.executor, self._speakers.analyze, pcm, rate)

    async def _by_speaker(self, chunk: AudioChunk, text_es: str, who: asyncio.Future,
                          ) -> list[tuple[AudioChunk, str, int]]:
        """La frase amb la seva persona o, si hi parlen dues veus, els dos trossos
        (cadascun transcrit a part, perquè el text quedi amb qui l'ha dit)."""
        tracker = self._speakers
        await asyncio.wait({who}, timeout=settings.diarization_wait_s)
        if not who.done():
            # La placa va molt carregada: no frenem el subtítol
            def _late(fut: asyncio.Future) -> None:
                if not fut.cancelled() and not fut.exception():
                    tracker.assign(max(fut.result(), key=lambda s: s.speech_s))
            who.add_done_callback(_late)
            print(f"[diar #{chunk.phrase_id}] empremta encara no a punt: última persona")
            return [(chunk, text_es, tracker.last_speaker())]
        if who.exception():
            print(f"[diar #{chunk.phrase_id}] error: {who.exception()!r}")
            return [(chunk, text_es, tracker.last_speaker())]

        segments = who.result()
        # Partir una frase gasta 4 peticions més (2 ASR, 1 traducció i 1 doblatge)
        if (len(segments) == 2 and not tracker.same_person(*segments)
                and self._client.headroom() >= SPLIT_HEADROOM):
            pcm, rate = wav_to_pcm(chunk.wav_bytes)
            cut = int(segments[1].start_s * rate) * 2
            middle = chunk.start_ts + segments[1].start_s
            pieces = [
                AudioChunk(pcm_to_wav(pcm[:cut], rate), chunk.start_ts, middle,
                           chunk.phrase_id, True, tail_s=0.0),
                AudioChunk(pcm_to_wav(pcm[cut:], rate), middle, chunk.end_ts,
                           chunk.phrase_id + SECOND_VOICE_ID, True, tail_s=chunk.tail_s),
            ]
            try:
                # Si Whisper va lent, no fem esperar la frase: surt sencera (sense partir)
                texts = await asyncio.wait_for(
                    asyncio.gather(*(self._transcribe(p) for p in pieces),
                                   return_exceptions=True),
                    timeout=SPLIT_MAX_WAIT_S)
            except TimeoutError:
                print(f"[diar #{chunk.phrase_id}] Whisper lent: no parteixo la frase")
                texts = []
            if texts and all(isinstance(t, str) and t for t in texts):
                out = []
                for piece, text, seg in zip(pieces, texts, segments):
                    speaker, sim = tracker.assign(seg)
                    print(f"[diar #{piece.phrase_id}] persona {speaker} (similitud {sim:.2f}, "
                          "frase partida: hi parlen dues veus)")
                    out.append((piece, text, speaker))
                return out
        speaker, sim = tracker.assign(max(segments, key=lambda s: s.speech_s))
        print(f"[diar #{chunk.phrase_id}] persona {speaker} (similitud {sim:.2f})")
        return [(chunk, text_es, speaker)]

    async def enroll_speaker(self, seconds: float = 4.0, timeout: float = 25.0) -> int:
        """Escolta el micro fins a tenir `seconds` de veu d'UNA persona i la registra.
        Mentrestant les frases no se subtitulen. Si s'acaba el temps però ja hi ha
        prou veu per a una empremta (ENROLL_MIN_S), la registra igualment: amb el micro
        de solapa lluny, el VAD trosseja la veu i abans no s'arribava mai als 6 s."""
        if self._speakers is None:
            raise RuntimeError("la diarització està apagada")
        if self._enroll_queue is not None:
            raise RuntimeError("ja s'està registrant una altra persona")
        self._enroll_queue = queue = asyncio.Queue()
        since = time.time() - 0.5  # el que ja s'estava dient abans no compta
        segments: list[VoiceSegment] = []
        total = 0.0
        try:
            try:
                async with asyncio.timeout(timeout):
                    while total < seconds:
                        chunk = await queue.get()
                        if chunk.start_ts < since:
                            continue
                        found = await self._analyze(chunk)
                        segments += [s for s in found if s.embedding is not None]
                        total = sum(s.speech_s for s in segments)
                        print(f"[diar] registre: tros de {chunk.end_ts - chunk.start_ts:.1f} s, "
                              f"veu útil {total:.1f}/{seconds:.0f} s")
            except TimeoutError:
                if total < ENROLL_MIN_S:
                    print(f"[diar] registre fallit: només {total:.1f} s de veu útil "
                          "(cal parlar a prop del micro de solapa)")
                    raise
            return self._speakers.enroll(segments)
        finally:
            self._enroll_queue = None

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
        speech_s = result.end_ts - result.start_ts - result.tail_s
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
