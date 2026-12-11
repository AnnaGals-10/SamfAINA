import type { TranscriptEntry } from "../types/subtitle";

function isSameOriginHost(boardHost: string): boolean {
  const clean = boardHost.trim().replace(/^https?:\/\//, "").replace(/\/$/, "");
  return !clean || clean === window.location.host;
}

/** Base HTTP del backend ("" si la pàgina la serveix la mateixa placa). */
export function getHttpBaseUrl(boardHost: string): string {
  if (isSameOriginHost(boardHost)) return "";
  const clean = boardHost.trim().replace(/^https?:\/\//, "").replace(/\/$/, "");
  const protocol = window.location.protocol === "https:" ? "https" : "http";
  return `${protocol}://${clean}`;
}

/** URL de la llista HLS (`GET /hls/live.m3u8`): vídeo H.264 + doblatge al mateix flux. */
export function getHlsStreamUrl(boardHost: string): string {
  return `${getHttpBaseUrl(boardHost)}/hls/live.m3u8`;
}

/**
 * URL del flux MJPEG del backend (`GET /video` a server/main.py).
 */
export function getCameraStreamUrl(boardHost: string): string {
  if (isSameOriginHost(boardHost)) {
    return "/video";
  }
  const clean = boardHost.trim().replace(/^https?:\/\//, "").replace(/\/$/, "");
  const protocol = window.location.protocol === "https:" ? "https" : "http";
  return `${protocol}://${clean}/video`;
}

/**
 * URL del WebSocket del backend (`WS /ws` a server/main.py).
 */
export function getTranscriptionWebSocketUrl(boardHost: string): string {
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  if (isSameOriginHost(boardHost)) {
    return `${protocol}://${window.location.host}/ws`;
  }
  const clean = boardHost.trim().replace(/^https?:\/\//, "").replace(/\/$/, "");
  return `${protocol}://${clean}/ws`;
}

export function formatClockTimestamp(totalSeconds: number): string {
  const safeSeconds = Math.max(0, Math.floor(totalSeconds));
  const mins = Math.floor(safeSeconds / 60);
  const secs = safeSeconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function formatSrtTimestamp(totalSeconds: number): string {
  const safeMs = Math.max(0, Math.round(totalSeconds * 1000));
  const ms = safeMs % 1000;
  const sec = Math.floor(safeMs / 1000) % 60;
  const min = Math.floor(safeMs / 60000) % 60;
  const hr = Math.floor(safeMs / 3600000);
  const pad = (n: number, len = 2) => String(n).padStart(len, "0");
  return `${pad(hr)}:${pad(min)}:${pad(sec)},${pad(ms, 3)}`;
}

export function buildSrtContent(entries: TranscriptEntry[]): string {
  return entries
    .map(
      (entry, index) =>
        `${index + 1}\n${formatSrtTimestamp(entry.startSeconds)} --> ${formatSrtTimestamp(entry.endSeconds)}\n${entry.textCa}\n`
    )
    .join("\n");
}

export function buildPlainTextTranscript(entries: TranscriptEntry[]): string {
  return entries
    .map((entry) =>
      entry.textEs
        ? `[${entry.timestamp}] ${entry.textCa}\n        (${entry.textEs})`
        : `[${entry.timestamp}] ${entry.textCa}`
    )
    .join("\n\n");
}
