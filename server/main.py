"""Servidor principal FastAPI (UNO Q): frontend mòbil, vídeo MJPEG i WebSocket.

En arrencar posa en marxa:
  càmera (ffmpeg) -> buffer amb retard -> GET /video (i /stream, sense retard)
  micro (ffmpeg)  -> VAD -> pipeline Aina -> WS /ws (subtítols + doblatge per accent)
I imprimeix la URL local amb un QR al terminal (GET /qr el dona en PNG).
"""

from __future__ import annotations

import asyncio
import re
from collections import deque
import wave
import base64
import io
import os
import socket
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import qrcode
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from qrcode.image.pure import PyPNGImage

from ai_pipeline.context_cards import ContextCard, ContextCardWorker
from ai_pipeline.aina_client import describe_error
from ai_pipeline.pipeline import PipelineResult, TranslationPipeline
from config import VALID_ACCENTS, settings
from ai_pipeline.audio_vad import AudioChunk
from server.audio_capture import AudioCapture
from server.hls import HlsMuxer
from server.video_stream import CameraReader, DelayedVideoBuffer, mjpeg_generator

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
STARTED_AT = time.time()  # els start_ts/end_ts del WS són segons des d'aquí (per al .srt)

video_buffer = DelayedVideoBuffer(delay_seconds=settings.video_delay_seconds)
hls_muxer = HlsMuxer(video_buffer) if settings.hls_enabled else None


@dataclass
class ClientState:
    websocket: WebSocket
    accent: str = settings.aina.default_accent
    dubbing: bool = True


class ConnectionManager:
    """Gestiona múltiples mòbils connectats simultàniament amb preferències pròpies."""

    def __init__(self) -> None:
        self._clients: dict[WebSocket, ClientState] = {}

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._clients[websocket] = ClientState(websocket=websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._clients.pop(websocket, None)

    def update_preferences(self, websocket: WebSocket, accent: str | None, dubbing: bool | None) -> None:
        client = self._clients.get(websocket)
        if not client:
            return
        if accent in VALID_ACCENTS:
            client.accent = accent
        if dubbing is not None:
            client.dubbing = dubbing

    def active_accents(self) -> set[str]:
        return {c.accent for c in self._clients.values() if c.dubbing}

    async def broadcast_subtitle(
        self,
        text_ca: str,
        text_es: str = "",
        audio_by_accent: dict[str, str] | None = None,
        audio_format: str = settings.aina.tts_format,
        start_ts: float = 0.0,
        end_ts: float = 0.0,
        phrase_id: int = 0,
        final: bool = True,
        start_abs: float = 0.0,
        speaker: int | None = None,
        lang: str = "es",
        speaker_name: str | None = None,
    ) -> None:
        dead: list[WebSocket] = []
        audio_map = audio_by_accent or {}
        for ws, client in list(self._clients.items()):
            send_audio = audio_map.get(client.accent) if client.dubbing else None
            payload: dict[str, Any] = {
                "type": "subtitle",
                "id": phrase_id,         # mateix id: el parcial es substitueix pel final
                "final": final,          # False = provisional (encara s'està parlant)
                "text_ca": text_ca,
                "text_es": text_es,
                "accent": client.accent,
                "audio_b64": send_audio,
                "audio_format": audio_format,
                "start_ts": start_ts,
                "end_ts": end_ts,
                "start_abs": start_abs,  # hora real d'inici (per sincronitzar amb el rellotge HLS)
                "speaker": speaker,      # 1, 2, 3... qui parla (null si DIARIZATION=false)
                "lang": lang,            # idioma original (text_es): es, en o ca
                "speaker_name": speaker_name,  # nom posat en registrar la veu (o null)
            }
            try:
                await ws.send_json(payload)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        for ws in list(self._clients):
            try:
                await ws.send_json(payload)
            except Exception:  # noqa: BLE001
                self.disconnect(ws)


manager = ConnectionManager()


_sent_final: set[int] = set()   # frases el final de les quals ja s'ha enviat
# Frases finals de la sessió (per al resum): (inici, persona, text en català)
_transcript: deque[tuple[float, int | None, str]] = deque(maxlen=500)
_sync_stats = {"a_temps": 0, "tard": 0}
# Noms de les persones registrades (persona -> nom), posats en registrar la veu
_speaker_names: dict[int, str] = {}


def _who(speaker: int | None) -> str:
    return _speaker_names.get(speaker or 0) or f"Persona {speaker}"


async def _send(r: PipelineResult) -> None:
    await manager.broadcast_subtitle(
        text_ca=r.text_ca, text_es=r.text_es, audio_by_accent=r.audio_by_accent,
        audio_format=r.audio_format, start_ts=round(r.start_ts - STARTED_AT, 2),
        end_ts=round(r.end_ts - STARTED_AT, 2), phrase_id=r.phrase_id, final=r.final,
        start_abs=round(r.start_ts, 3), speaker=r.speaker, lang=r.lang,
        speaker_name=_speaker_names.get(r.speaker or 0))


async def _release_at(r: PipelineResult, when: float) -> None:
    await asyncio.sleep(max(0.0, when - time.time()))
    _sent_final.add(r.phrase_id)
    await _send(r)


async def on_pipeline_result(r: PipelineResult) -> None:
    """SINCRONITZACIÓ: el vídeo va amb VIDEO_DELAY_SECONDS de retard. Cada frase
    s'envia quan comença al vídeo retardat (inici + retard): així el subtítol i
    la veu catalana arrenquen quan la persona comença a parlar a la pantalla.
    Si una frase arriba tard, s'envia de seguida (i aquí sí que ajuden els parcials)."""
    if r.final and r.text_ca:
        _transcript.append((r.start_ts, r.speaker, r.text_ca))
    if context_cards and r.final and r.text_ca:
        context_cards.add_fragment(r.text_ca, r.start_ts, r.phrase_id)
    if hls_muxer and r.final and r.audio_by_accent.get(settings.hls_accent):
        # HLS: el doblatge va a la pista d'àudio del flux, al seu instant
        mp3 = base64.b64decode(r.audio_by_accent[settings.hls_accent])
        asyncio.create_task(hls_muxer.add_dub(
            r.start_ts, mp3, r.phrase_id, r.end_ts, r.tail_s))
    if not settings.sync_subtitles:
        await _send(r)
        return
    # + offset: la frase inclou 0,3 s de pre-roll i el vídeo arriba al mòbil amb
    # una mica de latència (càmera + xarxa); sense això l'àudio s'avança
    when = r.start_ts + settings.video_delay_seconds + settings.sync_offset_seconds
    late = time.time() >= when
    if not r.final:
        # Parcial: només si la frase ja va tard al vídeo i encara no en tenim el final
        if late and r.phrase_id not in _sent_final:
            await _send(r)
        return
    _sync_stats["tard" if late else "a_temps"] += 1
    print(f"[sync #{r.phrase_id}] {'TARD' if late else 'a temps'} "
          f"({time.time() - r.start_ts:.1f} s des de l'inici, retard vídeo {settings.video_delay_seconds:.0f} s) "
          f"total a temps {_sync_stats['a_temps']}/{sum(_sync_stats.values())}")
    asyncio.create_task(_release_at(r, when))  # no bloqueja la frase següent


def _accents_to_dub() -> set[str]:
    """Accents dels mòbils amb doblatge + el de la pista HLS (si n'hi ha)."""
    accents = manager.active_accents()
    if hls_muxer:
        accents.add(settings.hls_accent)
    return accents


pipeline = TranslationPipeline(on_result=on_pipeline_result, get_active_accents=_accents_to_dub)


async def on_context_card(card: ContextCard) -> None:
    """Rètol de context: mateix canal i mateixa sincronia que els subtítols
    (s'allibera quan el vídeo retardat arriba a la menció)."""
    when = card.start_ts + settings.video_delay_seconds + settings.sync_offset_seconds

    async def release() -> None:
        await asyncio.sleep(max(0.0, when - time.time()))
        await manager.broadcast({
            "type": "context_card",
            "id": card.card_id,
            "nom": card.nom,
            "descripcio": card.descripcio,
            "phrase_id": card.phrase_id,
            "start_ts": round(card.start_ts - STARTED_AT, 2),
            "start_abs": round(card.start_ts, 3),
            "duration": settings.context_display_s,
        })
    asyncio.create_task(release())


context_cards = (ContextCardWorker(lambda: pipeline._client, on_context_card)
                 if settings.context_cards else None)


# ---- IP local i QR ------------------------------------------------------------
def local_ip() -> str:
    """IP de la xarxa local (Wi-Fi), no la de Tailscale (100.x) ni Docker (172.17)."""
    bad = ("100.", "127.", "172.17.")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))  # no envia res: només tria la interfície
            ip = s.getsockname()[0]
        if not ip.startswith(bad):
            return ip
    except OSError:
        pass
    for ip in os.popen("hostname -I").read().split():
        if "." in ip and not ip.startswith(bad):
            return ip
    return "127.0.0.1"


PUBLIC_URL = f"http://{local_ip()}:{settings.port}/"


@asynccontextmanager
async def lifespan(_: FastAPI):
    camera = CameraReader(video_buffer)
    audio = AudioCapture(on_chunk=pipeline.enqueue_audio)
    await pipeline.start()
    tasks = [asyncio.create_task(camera.run())]
    if settings.mic_device != "none":  # MIC_DEVICE=none: sense micro (proves)
        tasks.append(asyncio.create_task(audio.start()))
    if hls_muxer:
        await hls_muxer.start()
    if context_cards:
        context_cards.start()
    print(f"\n  SamfAINA a punt: {PUBLIC_URL}\n")
    qr = qrcode.QRCode(border=1)
    qr.add_data(PUBLIC_URL)
    qr.print_ascii(invert=True)
    yield
    audio.stop()
    camera.stop()
    if hls_muxer:
        await hls_muxer.stop()
    if context_cards:
        await context_cards.stop()
    for t in tasks:
        t.cancel()
    await pipeline.stop()


app = FastAPI(title="SamfAINA", version="0.2.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

# App React dels companys, compilada (cd frontend && npm ci && npm run build)
APP_DIST = FRONTEND_DIR / "dist"
if (APP_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=APP_DIST / "assets"), name="app-assets")


class TestSubtitleRequest(BaseModel):
    text_ca: str
    text_es: str = ""
    start_ts: float | None = None  # segons des de l'inici; per defecte, ara mateix
    end_ts: float | None = None
    dub: bool = False  # True: també genera el doblatge amb Matxa (gasta quota)


@app.get("/")
async def index() -> FileResponse:
    """Pàgina principal (la del QR): l'app React compilada si hi és; si no, la
    pàgina HLS senzilla (o la clàssica MJPEG sense HLS)."""
    if (APP_DIST / "index.html").is_file():
        return FileResponse(APP_DIST / "index.html", headers={"Cache-Control": "no-cache"})
    return FileResponse(FRONTEND_DIR / ("hls.html" if settings.hls_enabled else "classic.html"))


def _app_build() -> str:
    """Identificador de la versió compilada de l'app (el nom amb hash del JS)."""
    assets = APP_DIST / "assets"
    if not assets.is_dir():
        return ""
    return ",".join(sorted(p.name for p in assets.glob("index-*.js")))


@app.get("/icon.svg")
async def app_icon() -> FileResponse:
    return FileResponse(APP_DIST / "icon.svg")


@app.get("/manifest.webmanifest")
async def app_manifest() -> FileResponse:
    return FileResponse(APP_DIST / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/classic")
async def classic_page() -> FileResponse:
    """Pàgina MJPEG original (sense HLS)."""
    return FileResponse(FRONTEND_DIR / "classic.html")


@app.get("/hls")
async def hls_page() -> FileResponse:
    """Versió HLS: vídeo i doblatge al mateix flux (cal HLS_ENABLED=true)."""
    return FileResponse(FRONTEND_DIR / "hls.html")


@app.get("/hls/{name}")
async def hls_file(name: str) -> Response:
    if not hls_muxer or "/" in name or not (name.endswith(".m3u8") or name.endswith(".ts")):
        return Response(status_code=404)
    path = Path(settings.hls_dir) / name
    if not path.exists():
        return Response(status_code=404)
    if name.endswith(".m3u8"):  # la llista canvia cada segon: mai a la memòria cau
        return Response(path.read_bytes(), media_type="application/vnd.apple.mpegurl",
                        headers={"Cache-Control": "no-cache, no-store"})
    return FileResponse(path, media_type="video/mp2t")


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "started_at": STARTED_AT,
        "url": PUBLIC_URL,
        "connected_clients": len(manager._clients),
        "active_accents": sorted(manager.active_accents()),
        "video_delay_seconds": settings.video_delay_seconds,
        "sync_subtitles": settings.sync_subtitles,
        "sync_offset_seconds": settings.sync_offset_seconds,
        "hls": bool(hls_muxer),
        "diarization": settings.diarization,
        "context_cards": bool(context_cards),
        "hls_pdt_skew": hls_muxer.pdt_skew if hls_muxer else 0.0,
        "app_build": _app_build(),  # canvia amb cada npm run build: l'app es recarrega sola
        "sync_stats": _sync_stats,
        "use_local_whisper": settings.use_local_whisper,
        "source_lang": pipeline.source_lang,
        "camera": settings.camera_device,
        "mic": settings.mic_device,
    }


@app.get("/api/accents")
async def get_accents() -> dict[str, str]:
    return VALID_ACCENTS


@app.get("/video")
async def video_feed() -> StreamingResponse:
    """Vídeo amb el retard de VIDEO_DELAY_SECONDS (per quadrar amb els subtítols)."""
    return StreamingResponse(
        mjpeg_generator(video_buffer),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache, no-store"},
    )


@app.get("/stream")
async def live_feed() -> StreamingResponse:
    """Vídeo en directe sense retard (per comprovar la càmera)."""
    return StreamingResponse(
        mjpeg_generator(video_buffer, delay=0),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache, no-store"},
    )


@app.get("/qr")
async def qr_png() -> Response:
    out = io.BytesIO()
    qrcode.make(PUBLIC_URL, image_factory=PyPNGImage, box_size=10).save(out)
    return Response(out.getvalue(), media_type="image/png")


_test_ids = iter(range(1_000_000, 10**9))


@app.post("/api/test-subtitle")
async def test_subtitle(body: TestSubtitleRequest) -> dict[str, str]:
    """Endpoint de proves per validar el frontend mòbil sense necessitat de càmera ni API."""
    now = time.time()
    start = STARTED_AT + body.start_ts if body.start_ts is not None else now
    end = STARTED_AT + body.end_ts if body.end_ts is not None else start + 3.0
    result = PipelineResult(
        text_es=body.text_es, text_ca=body.text_ca, audio_by_accent={},
        audio_format=settings.aina.tts_format, start_ts=start,
        end_ts=end, phrase_id=next(_test_ids), final=True)
    if body.dub:
        await pipeline._out_queue.put(result)  # passa pel doblatge com una frase real
    else:
        await on_pipeline_result(result)
    return {"status": "sent"}


@app.post("/api/test-audio")
async def test_audio(request: Request) -> dict[str, str]:
    """Proves sense micro: envia un WAV (16 kHz mono) com si fos una frase que
    s'acaba de dir pel micro de solapa (passa per Whisper, traducció i doblatge)."""
    wav = await request.body()
    with wave.open(io.BytesIO(wav)) as w:
        dur = w.getnframes() / w.getframerate()
    now = time.time()
    chunk = AudioChunk(wav_bytes=wav, start_ts=now - dur - settings.silence_end_ms / 1000,
                       end_ts=now, phrase_id=next(_test_ids), final=True)
    await pipeline.enqueue_audio(chunk)
    return {"status": "queued", "phrase_id": str(chunk.phrase_id)}


@app.post("/api/reset-speakers")
async def reset_speakers() -> dict[str, str]:
    """Oblida les persones reconegudes (p. ex. abans de començar la demo)."""
    if pipeline._speakers is not None:
        pipeline._speakers.reset()
    _speaker_names.clear()
    return {"status": "ok"}


class EnrollRequest(BaseModel):
    name: str | None = None


@app.post("/api/enroll-speaker")
async def enroll_speaker(req: EnrollRequest | None = None) -> dict[str, Any]:
    """Registra una veu: la persona ha de parlar sola uns segons. Respon quan acaba.
    Amb {"name": "Anna"} els subtítols, el registre i el resum diran «Anna»."""
    if pipeline._speakers is None:
        raise HTTPException(409, "La diarització està apagada (DIARIZATION=false)")
    try:
        speaker = await pipeline.enroll_speaker()
    except (TimeoutError, ValueError):
        raise HTTPException(408, "No s'ha sentit prou veu") from None
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None
    name = " ".join((req.name or "").split())[:24] if req else ""
    if name:
        _speaker_names[speaker] = name
    print(f"[diar] registrada la persona {speaker}" + (f" ({name})" if name else ""))
    return {"speaker": speaker, "people": pipeline._speakers.people,
            "name": _speaker_names.get(speaker)}


SUMMARY_MIN_PHRASES = 3
SUMMARY_MAX_CHARS = 6000   # les últimes frases que hi caben (ALIA respon en ~3 s)
SUMMARY_PROMPT = (
    "Aquesta és la transcripció (traduïda al català) d'una conversa en directe{who}.\n"
    "Escriu-ne un resum en català amb aquest format exacte:\n"
    "Títol: <un títol curt d'una línia>\n"
    "- <punt 1>\n- <punt 2>\n- <punt 3>\n"
    "Entre 3 i 5 punts curts amb els temes principals. No t'inventis res que no sigui "
    "al text, ni xifres ni cites literals. Només el títol i els punts.\n\n{text}"
)


def _parse_summary(raw: str) -> tuple[str, list[str]]:
    title, points = "", []
    for line in raw.splitlines():
        line = line.replace("**", "").strip()
        if not line:
            continue
        m = re.match(r"^(t[íi]tol)\s*:\s*(.+)$", line, re.I)
        if m and not title:
            title = m.group(2).strip()
            continue
        m = re.match(r"^(?:[-*•]|\d+[.)])\s*(.+)$", line)
        if m:
            points.append(m.group(1).strip())
        elif not title:
            title = line.rstrip(":")
    return title or "Resum de la conversa", points[:6]


class SummaryPhrase(BaseModel):
    text: str
    speaker: str | None = None


class SummaryRequest(BaseModel):
    # Les frases del Registre del mòbil: el resum és exactament el que s'hi veu
    # (si s'esborra el Registre, el resum torna a començar). Sense cos: memòria del servidor.
    phrases: list[SummaryPhrase] | None = None


@app.post("/api/summary")
async def summary(req: SummaryRequest | None = None) -> dict[str, Any]:
    """Resum en català (títol + 3-5 punts) del que s'ha dit, amb ALIA-40b."""
    if req is not None and req.phrases is not None:
        items = [((p.speaker or "").strip()[:40] or None, " ".join(p.text.split()))
                 for p in req.phrases[-500:]]
        items = [(s, t) for s, t in items if t]
    else:
        items = [(_who(s) if s else None, t) for _, s, t in _transcript]
    if len(items) < SUMMARY_MIN_PHRASES:
        raise HTTPException(409, "Encara no hi ha prou frases al Registre per fer un resum")
    lines: list[str] = []
    size = 0
    for speaker, text in reversed(items):
        line = f"{speaker}: {text}" if speaker else text
        if size + len(line) > SUMMARY_MAX_CHARS:
            break
        lines.append(line)
        size += len(line) + 1
    lines.reverse()
    speakers = {s for s, _ in items if s}
    who = " entre diverses persones" if len(speakers) > 1 else ""
    a = time.time()
    try:
        raw = await pipeline._client.summarize(
            SUMMARY_PROMPT.format(who=who, text="\n".join(lines)))
    except Exception as exc:  # noqa: BLE001
        print(f"[resum] error: {describe_error(exc)}")
        raise HTTPException(503, "El model no ha respost, torna-ho a provar") from None
    title, points = _parse_summary(raw)
    latency = round(time.time() - a, 1)
    print(f"[resum] {len(lines)} frases, {latency} s: {title!r} {points}")
    if not points:
        raise HTTPException(503, "El resum ha sortit buit, torna-ho a provar")
    return {"title": title, "points": points, "phrases": len(lines), "latency": latency}


class SourceLangRequest(BaseModel):
    lang: str


@app.get("/api/source-lang")
async def get_source_lang() -> dict[str, str]:
    return {"lang": pipeline.source_lang}


@app.post("/api/source-lang")
async def set_source_lang(body: SourceLangRequest) -> dict[str, str]:
    """Idioma de qui parla: auto (detectat: castellà, anglès o català), es o en."""
    if body.lang not in ("auto", "es", "en"):
        raise HTTPException(400, "Idioma no vàlid (auto, es o en)")
    pipeline.source_lang = body.lang
    print(f"[asr] idioma de qui parla: {body.lang}")
    return {"lang": body.lang}


@app.post("/api/reset-transcript")
async def reset_transcript() -> dict[str, str]:
    """Oblida les frases de la sessió (el resum torna a començar)."""
    _transcript.clear()
    return {"status": "ok"}


@app.post("/api/reset-context")
async def reset_context() -> dict[str, str]:
    """Oblida els rètols ja mostrats (es poden tornar a mostrar)."""
    if context_cards is not None:
        context_cards.reset()
    return {"status": "ok"}


@app.get("/overlay")
async def overlay_page() -> FileResponse:
    """Només els rètols, amb fons transparent (font de navegador d'OBS)."""
    return FileResponse(FRONTEND_DIR / "overlay.html")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await manager.connect(websocket)
    try:
        while True:
            msg = await websocket.receive_json()
            if msg.get("type") == "preferences":
                manager.update_preferences(
                    websocket,
                    accent=msg.get("accent"),
                    dubbing=msg.get("dubbing"),
                )
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:  # noqa: BLE001 — JSON mal format o connexió tallada
        manager.disconnect(websocket)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.host, port=settings.port)
