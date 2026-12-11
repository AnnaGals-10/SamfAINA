"""Servidor principal FastAPI (UNO Q): frontend mòbil, vídeo MJPEG i WebSocket."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config import VALID_ACCENTS, settings
from server.video_stream import DelayedVideoBuffer, mjpeg_generator

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(title="SamfAINA", version="0.1.0")
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

video_buffer = DelayedVideoBuffer(delay_seconds=settings.video_delay_seconds)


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
    ) -> None:
        dead: list[WebSocket] = []
        audio_map = audio_by_accent or {}
        for ws, client in self._clients.items():
            send_audio = audio_map.get(client.accent) if client.dubbing else None
            payload: dict[str, Any] = {
                "type": "subtitle",
                "text_ca": text_ca,
                "text_es": text_es,
                "accent": client.accent,
                "audio_b64": send_audio,
                "audio_format": audio_format,
                "start_ts": start_ts,
                "end_ts": end_ts,
            }
            try:
                await ws.send_json(payload)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


manager = ConnectionManager()


class TestSubtitleRequest(BaseModel):
    text_ca: str
    text_es: str = ""
    start_ts: float = 0.0
    end_ts: float = 3.0


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "connected_clients": len(manager._clients),
        "video_delay_seconds": settings.video_delay_seconds,
        "use_local_whisper": settings.use_local_whisper,
    }


@app.get("/api/accents")
async def get_accents() -> dict[str, str]:
    return VALID_ACCENTS


@app.get("/video")
async def video_feed() -> StreamingResponse:
    return StreamingResponse(
        mjpeg_generator(video_buffer),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.post("/api/test-subtitle")
async def test_subtitle(body: TestSubtitleRequest) -> dict[str, str]:
    """Endpoint de proves per validar el frontend mòbil sense necessitat de càmera ni API."""
    await manager.broadcast_subtitle(
        text_ca=body.text_ca,
        text_es=body.text_es,
        start_ts=body.start_ts,
        end_ts=body.end_ts,
    )
    return {"status": "sent"}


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
