import Hls from "hls.js";
import { useEffect, useRef } from "react";
import { setPlayingTimeSource } from "../services/playbackClock";

interface HlsVideoProps {
  src: string;
  /** Correcció del rellotge del flux que dona el servidor (`hls_pdt_skew`) */
  pdtSkew: number;
  muted: boolean;
  /** El navegador no ha deixat sonar el vídeo (cal un toc de l'usuari) */
  onSoundBlocked: () => void;
  onError: () => void;
}

/**
 * Vídeo en directe en HLS: H.264 + la pista de doblatge al mateix flux, de manera
 * que imatge i veu van sempre juntes. hls.js a Chrome/Android; natiu a Safari/iOS.
 */
export function HlsVideo({ src, pdtSkew, muted, onSoundBlocked, onError }: HlsVideoProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const hlsRef = useRef<Hls | null>(null);
  const skewRef = useRef(pdtSkew);
  skewRef.current = pdtSkew;

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    if (Hls.isSupported()) {
      // ~1,5 s darrere del directe; si ens endarrerim, accelera una mica (fins a x1,1)
      const hls = new Hls({
        liveSyncDuration: 1.5,
        liveMaxLatencyDuration: 5,
        maxLiveSyncPlaybackRate: 1.1,
      });
      hlsRef.current = hls;
      hls.loadSource(src);
      hls.attachMedia(video);
      hls.on(Hls.Events.ERROR, (_event, data) => {
        if (!data.fatal) return;
        if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
          window.setTimeout(() => hls.startLoad(), 1000);
        } else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
          hls.recoverMediaError();
        } else {
          onError();
        }
      });
    } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
      video.src = src; // Safari / iOS
    } else {
      onError();
      return;
    }
    video.play().catch(() => {});

    // Hora del contingut que es veu ara, segons el flux (PROGRAM-DATE-TIME)
    setPlayingTimeSource(() => {
      const hls = hlsRef.current;
      if (hls?.playingDate) return hls.playingDate.getTime() / 1000 - skewRef.current;
      const v = video as HTMLVideoElement & { getStartDate?: () => Date };
      const d = v.getStartDate?.();
      if (d && !isNaN(d.getTime())) {
        return d.getTime() / 1000 + video.currentTime - skewRef.current;
      }
      return null;
    });

    return () => {
      setPlayingTimeSource(null);
      hlsRef.current?.destroy();
      hlsRef.current = null;
      video.removeAttribute("src");
      video.load();
    };
  }, [src, onError]);

  // Activar o treure el so (el doblatge va dins del vídeo)
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    video.muted = muted;
    if (!muted) {
      video.play().catch(() => {
        video.muted = true;
        onSoundBlocked();
      });
    }
  }, [muted, onSoundBlocked]);

  return (
    <video
      ref={videoRef}
      autoPlay
      muted
      playsInline
      className="h-full w-full object-cover"
    />
  );
}
