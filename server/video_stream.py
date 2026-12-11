"""Webcam -> buffer circular amb retard fix per sincronitzar vídeo i subtítols.

- UN SOL lector de càmera: ffmpeg amb `-c copy` (no recodifica: copia el MJPEG
  que ja dona la webcam, la UNO Q gairebé no gasta CPU). Separem els JPEG pels
  marcadors FFD8 (inici) / FFD9 (final).
- Els frames es guarden amb la seva hora en un buffer COMPARTIT: cada mòbil
  rep el frame de fa `delay` segons, sense treure'l als altres.
- Si la càmera cau, ffmpeg es torna a obrir al cap de 2 s.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import AsyncGenerator

from config import settings

SOI, EOI = b"\xff\xd8", b"\xff\xd9"


class DelayedVideoBuffer:
    """Emmagatzema frames JPEG amb timestamp per servir-los amb un retard fix."""

    def __init__(self, delay_seconds: float = settings.video_delay_seconds,
                 fps: int = settings.video_framerate) -> None:
        self.delay_seconds = delay_seconds
        # Prou frames per cobrir el retard + 2 s de marge
        self._frames: deque[tuple[float, bytes]] = deque(maxlen=int(fps * (delay_seconds + 2)) + 1)

    def push_frame(self, jpeg_bytes: bytes) -> None:
        self._frames.append((time.monotonic(), jpeg_bytes))

    def get_delayed_frame(self, delay: float | None = None) -> bytes | None:
        """El frame més nou que tingui com a mínim `delay` segons (no l'esborra)."""
        if not self._frames:
            return None
        target = time.monotonic() - (self.delay_seconds if delay is None else delay)
        for ts, frame in reversed(self._frames):
            if ts <= target:
                return frame
        return self._frames[0][1]  # encara no tenim prou història


class CameraReader:
    """Un únic procés ffmpeg llegint la webcam i alimentant el buffer."""

    def __init__(self, buffer: DelayedVideoBuffer, device: str = settings.camera_device) -> None:
        self.buffer = buffer
        self.device = device
        self._proc: asyncio.subprocess.Process | None = None

    async def run(self) -> None:
        if self.device.startswith("http"):
            # Per a proves: llegir el MJPEG d'un altre servidor (la càmera només admet un lector)
            source = ["-f", "mpjpeg", "-i", self.device]
        else:
            source = ["-f", "v4l2", "-input_format", "mjpeg",
                      "-video_size", settings.video_size,
                      "-framerate", str(settings.video_framerate), "-i", self.device]
        cmd = ["ffmpeg", "-loglevel", "fatal", "-nostdin", *source,
               "-c", "copy", "-f", "mjpeg", "pipe:1"]
        if not self.device.startswith("http"):
            # Amb poca llum la Brio baixa els fps per exposar més: ho desactivem
            # perquè el vídeo vagi sempre a 30 fps (si falla, no passa res)
            ctl = await asyncio.create_subprocess_exec(
                "v4l2-ctl", "-d", self.device, "-c", "exposure_dynamic_framerate=0",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await ctl.wait()
        while True:
            print(f"[cam] obrint {self.device}")
            self._proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE)
            buf = b""
            try:
                while chunk := await self._proc.stdout.read(65536):
                    buf += chunk
                    while True:
                        start = buf.find(SOI)
                        if start < 0:
                            buf = b""
                            break
                        end = buf.find(EOI, start + 2)
                        if end < 0:
                            buf = buf[start:]
                            break
                        self.buffer.push_frame(buf[start:end + 2])
                        buf = buf[end + 2:]
            finally:
                if self._proc.returncode is None:
                    self._proc.kill()
                await self._proc.wait()
            print(f"[cam] ffmpeg ha sortit ({self._proc.returncode}); reintent en 2 s")
            await asyncio.sleep(2)

    def stop(self) -> None:
        if self._proc and self._proc.returncode is None:
            self._proc.kill()


async def mjpeg_generator(buffer: DelayedVideoBuffer, delay: float | None = None,
                          fps: float = settings.video_framerate) -> AsyncGenerator[bytes, None]:
    """Flux `multipart/x-mixed-replace` compatible amb qualsevol navegador mòbil."""
    interval = 1.0 / max(fps, 1.0)
    last: bytes | None = None
    while True:
        frame = buffer.get_delayed_frame(delay)
        if frame is not None and frame is not last:
            last = frame
            yield (b"--frame\r\nContent-Type: image/jpeg\r\n"
                   + f"Content-Length: {len(frame)}\r\n\r\n".encode() + frame + b"\r\n")
        await asyncio.sleep(interval)
