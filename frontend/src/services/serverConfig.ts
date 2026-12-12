import { useEffect, useState } from "react";
import { getHttpBaseUrl } from "./streamService";

/** Configuració que publica el servidor de la placa a `GET /health`. */
export interface ServerConfig {
  /** true: el vídeo surt en HLS (`/hls/live.m3u8`) amb el doblatge dins del flux. */
  hls: boolean;
  /** Retard del vídeo respecte al directe (el decideix el servidor). */
  video_delay_seconds: number;
  /** Ajust fi de sincronia de subtítols i veu. */
  sync_offset_seconds: number;
  /** Correcció del rellotge del flux HLS (PROGRAM-DATE-TIME d'ffmpeg avançat). */
  hls_pdt_skew: number;
}

export const DEFAULT_SERVER_CONFIG: ServerConfig = {
  hls: false,
  video_delay_seconds: 8,
  sync_offset_seconds: 0.5,
  hls_pdt_skew: 0,
};

/** Versió d'aquesta pàgina: el nom del JS compilat (`/assets/index-XXXX.js`). */
function currentBuild(): string | null {
  const s = document.querySelector<HTMLScriptElement>('script[src*="/assets/index-"]');
  return s ? s.src.split("/").pop() ?? null : null;
}

/** Llegeix `/health` en connectar i cada 15 s (la correcció del rellotge pot canviar). */
export function useServerConfig(boardHost: string, enabled: boolean) {
  const [config, setConfig] = useState<ServerConfig>(DEFAULT_SERVER_CONFIG);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    const myBuild = currentBuild();
    const load = () => {
      fetch(`${getHttpBaseUrl(boardHost)}/health`)
        .then((r) => r.json())
        .then((h: Partial<ServerConfig> & { app_build?: string }) => {
          if (cancelled) return;
          // Si a la placa s'ha compilat una versió nova de l'app, recarreguem la pàgina
          // (es compara amb el JS que té carregat la pàgina, no amb la primera resposta:
          // així també es recarrega si s'ha reiniciat el servidor o l'efecte)
          if (h.app_build && myBuild && h.app_build !== myBuild) {
            const last = Number(sessionStorage.getItem("samfaina-reload") || 0);
            if (Date.now() - last > 30000) {
              sessionStorage.setItem("samfaina-reload", String(Date.now()));
              window.location.reload();
            }
          }
          setConfig((prev) => ({
            hls: Boolean(h.hls),
            video_delay_seconds: h.video_delay_seconds ?? prev.video_delay_seconds,
            sync_offset_seconds: h.sync_offset_seconds ?? prev.sync_offset_seconds,
            hls_pdt_skew: h.hls_pdt_skew ?? prev.hls_pdt_skew,
          }));
          setLoaded(true);
        })
        .catch(() => {});
    };
    load();
    const timer = window.setInterval(load, 15000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [boardHost, enabled]);

  return { config, loaded };
}
