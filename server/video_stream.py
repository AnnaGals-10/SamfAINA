"""Captura de webcam i buffer circular amb retard fix per sincronitzar vídeo i subtítols."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import AsyncGenerator

from config import settings


class DelayedVideoBuffer:
    """Emmagatzema frames JPEG amb timestamp per servir-los amb un retard fix."""

    def __init__(self, delay_seconds: float = settings.video_delay_seconds) -> None:
        self.delay_seconds = delay_seconds
        self._frames: deque[tuple[float, bytes]] = deque(maxlen=300)

    def push_frame(self, jpeg_bytes: bytes) -> None:
        self._frames.append((time.monotonic(), jpeg_bytes))

    def get_delayed_frame(self) -> bytes | None:
        if not self._frames:
            return None
        target_ts = time.monotonic() - self.delay_seconds
        frame: bytes | None = None
        while len(self._frames) > 1 and self._frames[0][0] <= target_ts:
            _, frame = self._frames.popleft()
        return frame or self._frames[0][1]


async def mjpeg_generator(buffer: DelayedVideoBuffer, fps: float = 20.0) -> AsyncGenerator[bytes, None]:
    """Genera un flux `multipart/x-mixed-replace` compatible amb qualsevol navegador mòbil.

    TODO: Connectar la captura real amb OpenCV (`cv2.VideoCapture(settings.camera_index)`)
    o `ffmpeg` a la UNO Q alimentant `buffer.push_frame(...)`.
    """
    interval = 1.0 / max(fps, 1.0)
    while True:
        frame = buffer.get_delayed_frame()
        if frame is not None:
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
            )
        await asyncio.sleep(interval)
