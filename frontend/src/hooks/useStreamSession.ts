import { useCallback, useEffect, useRef, useState } from "react";
import {
  INITIAL_TRANSCRIPT_HISTORY,
  MOCK_CATALAN_STREAM_PHRASES,
} from "../data/mockCatalanPhrases";
import { getPlayingTime } from "../services/playbackClock";
import type { ServerConfig } from "../services/serverConfig";
import { speakerLabel } from "../services/speakers";
import {
  formatClockTimestamp,
  getTranscriptionWebSocketUrl,
} from "../services/streamService";
import type {
  ContextCardState,
  HardwareSettings,
  HardwareStatus,
  LiveCaptionState,
  TranscriptEntry,
} from "../types/subtitle";

interface BackendSubtitlePayload {
  type?: string;
  /** Mateix id per als parcials i el final d'una frase */
  id?: number;
  /** false = subtítol provisional (la frase encara s'està dient) */
  final?: boolean;
  /** Hora UNIX de l'inici de la frase (per sincronitzar amb el vídeo HLS) */
  start_abs?: number;
  /** 1, 2, 3... qui parla (null si el servidor no fa diarització) */
  speaker?: number | null;
  /** Nom posat en registrar la veu (null si no en té) */
  speaker_name?: string | null;
  lang?: string;
  text_ca?: string;
  text_es?: string;
  accent?: string;
  audio_b64?: string | null;
  audio_format?: string;
  start_ts?: number;
  end_ts?: number;
  /** Rètol de context (type === "context_card") */
  nom?: string;
  descripcio?: string;
  /** Segons que es veu el rètol */
  duration?: number;
}

function getInitialLiveCaption(): LiveCaptionState {
  const first = MOCK_CATALAN_STREAM_PHRASES[0];
  return {
    wordsCa: first.textCa.split(" "),
    activeWordIndex: 0,
    wordsEs: first.textEs.split(" "),
    activeWordIndexEs: 0,
    timestamp: formatClockTimestamp(20),
    startSeconds: 20,
  };
}

export function useStreamSession(
  settings: HardwareSettings,
  serverConfig: ServerConfig
) {
  // Ref perquè el WebSocket sempre llegeixi la configuració actual sense reconnectar
  const serverConfigRef = useRef<ServerConfig>(serverConfig);
  serverConfigRef.current = serverConfig;
  const pendingRef = useRef<BackendSubtitlePayload[]>([]);
  // Igual per als ajustos: canviar d'accent o activar el so no ha de reconnectar
  // (ni esborrar l'historial); les preferències s'envien a l'efecte de sota
  const settingsRef = useRef<HardwareSettings>(settings);
  settingsRef.current = settings;

  const [hardwareStatus, setHardwareStatus] =
    useState<HardwareStatus>("connected");
  const [captionsEnabled, setCaptionsEnabled] = useState<boolean>(true);
  const [history, setHistory] = useState<TranscriptEntry[]>(
    INITIAL_TRANSCRIPT_HISTORY
  );

  const phraseIndexRef = useRef<number>(0);
  const elapsedSecondsRef = useRef<number>(20);
  const wordIndexRef = useRef<number>(0);
  const phraseStartRef = useRef<number>(20);

  const socketRef = useRef<WebSocket | null>(null);
  const showMessageRef = useRef<((msg: BackendSubtitlePayload) => void) | null>(
    null
  );
  const audioQueueRef = useRef<{ b64: string; format: string }[]>([]);
  const isPlayingAudioRef = useRef<boolean>(false);

  const [liveCaption, setLiveCaption] = useState<LiveCaptionState>(
    getInitialLiveCaption
  );

  // Rètols de context: es retenen fins a l'instant de la menció al vídeo (com els subtítols)
  const [contextCard, setContextCard] = useState<ContextCardState | null>(null);
  const cardPendingRef = useRef<BackendSubtitlePayload[]>([]);
  const cardTimersRef = useRef<number[]>([]);
  const clearCardTimers = () => {
    cardTimersRef.current.forEach((t) => window.clearTimeout(t));
    cardTimersRef.current = [];
  };
  const showCard = useCallback((msg: BackendSubtitlePayload) => {
    if (!settingsRef.current.contextCardsEnabled || !msg.nom) return;
    clearCardTimers();
    const id = msg.id ?? Date.now();
    setContextCard({ id, nom: msg.nom, descripcio: msg.descripcio ?? "", visible: true });
    const ms = Math.max(2, msg.duration ?? 6) * 1000;
    cardTimersRef.current.push(
      window.setTimeout(
        () => setContextCard((c) => (c && c.id === id ? { ...c, visible: false } : c)),
        ms
      ),
      window.setTimeout(
        () => setContextCard((c) => (c && c.id === id ? null : c)),
        ms + 450
      )
    );
  }, []);

  useEffect(() => {
    if (!settings.contextCardsEnabled) {
      clearCardTimers();
      cardPendingRef.current = [];
      setContextCard(null);
    }
  }, [settings.contextCardsEnabled]);

  const [audioPulse, setAudioPulse] = useState<number[]>([
    0.35, 0.72, 0.55, 0.88, 0.42, 0.65, 0.3,
  ]);

  const toggleHardwareStatus = useCallback(() => {
    if (settings.connectionMode === "live") return;
    setHardwareStatus((prev) =>
      prev === "connected" ? "searching" : "connected"
    );
  }, [settings.connectionMode]);

  const toggleCaptions = useCallback(() => {
    setCaptionsEnabled((prev) => !prev);
  }, []);

  const clearHistory = useCallback(() => {
    setHistory([]);
    phraseIndexRef.current = 0;
    wordIndexRef.current = 0;
    elapsedSecondsRef.current = 0;
    phraseStartRef.current = 0;
    const first = MOCK_CATALAN_STREAM_PHRASES[0];
    setLiveCaption({
      wordsCa: first.textCa.split(" "),
      activeWordIndex: 0,
      wordsEs: first.textEs.split(" "),
      activeWordIndexEs: 0,
      timestamp: formatClockTimestamp(0),
      startSeconds: 0,
    });
  }, []);

  const playNextAudio = useCallback(() => {
    if (isPlayingAudioRef.current || audioQueueRef.current.length === 0) return;
    isPlayingAudioRef.current = true;
    const next = audioQueueRef.current.shift();
    if (!next) {
      isPlayingAudioRef.current = false;
      return;
    }
    const mime = next.format === "mp3" ? "audio/mpeg" : "audio/wav";
    const audio = new Audio(`data:${mime};base64,${next.b64}`);
    audio.onended = () => {
      isPlayingAudioRef.current = false;
      playNextAudio();
    };
    audio.onerror = () => {
      isPlayingAudioRef.current = false;
      playNextAudio();
    };
    audio.play().catch(() => {
      isPlayingAudioRef.current = false;
    });
  }, []);

  // Mode 1: Simulació local bilingüe (sense backend)
  useEffect(() => {
    if (settings.connectionMode !== "mock") return;
    if (hardwareStatus !== "connected") return;

    const tickMs = 310;
    const interval = window.setInterval(() => {
      const currentPhrase =
        MOCK_CATALAN_STREAM_PHRASES[
          phraseIndexRef.current % MOCK_CATALAN_STREAM_PHRASES.length
        ];
      const wordsCa = currentPhrase.textCa.split(" ");
      const wordsEs = currentPhrase.textEs.split(" ");
      const nextWordIdx = wordIndexRef.current + 1;

      if (nextWordIdx < wordsCa.length) {
        wordIndexRef.current = nextWordIdx;
        const progress = nextWordIdx / Math.max(1, wordsCa.length - 1);
        const esIdx = Math.min(
          wordsEs.length - 1,
          Math.round(progress * (wordsEs.length - 1))
        );

        setLiveCaption({
          wordsCa,
          activeWordIndex: nextWordIdx,
          wordsEs,
          activeWordIndexEs: esIdx,
          timestamp: formatClockTimestamp(phraseStartRef.current),
          startSeconds: phraseStartRef.current,
        });
        setAudioPulse(
          Array.from({ length: 7 }, () => 0.25 + Math.random() * 0.75)
        );
      } else {
        const startSec = phraseStartRef.current;
        const durationSec = Math.max(
          4,
          Math.round((wordsCa.length * tickMs) / 1000)
        );
        const endSec = startSec + durationSec;

        const completedEntry: TranscriptEntry = {
          id: `seg-${Date.now()}-${phraseIndexRef.current}`,
          timestamp: formatClockTimestamp(startSec),
          startSeconds: startSec,
          endSeconds: endSec,
          speaker: "Ponent 1",
          textCa: currentPhrase.textCa,
          textEs: currentPhrase.textEs,
          createdAtMs: Date.now(),
        };

        setHistory((prev) => [...prev, completedEntry]);

        phraseIndexRef.current += 1;
        wordIndexRef.current = 0;
        elapsedSecondsRef.current = endSec + 1;
        phraseStartRef.current = elapsedSecondsRef.current;

        const nextPhrase =
          MOCK_CATALAN_STREAM_PHRASES[
            phraseIndexRef.current % MOCK_CATALAN_STREAM_PHRASES.length
          ];
        setLiveCaption({
          wordsCa: nextPhrase.textCa.split(" "),
          activeWordIndex: 0,
          wordsEs: nextPhrase.textEs.split(" "),
          activeWordIndexEs: 0,
          timestamp: formatClockTimestamp(phraseStartRef.current),
          startSeconds: phraseStartRef.current,
        });
      }
    }, tickMs);

    return () => window.clearInterval(interval);
  }, [settings.connectionMode, hardwareStatus]);

  // Mode 2: Connexió real amb el backend FastAPI (`WS /ws`)
  useEffect(() => {
    if (settings.connectionMode !== "live") {
      socketRef.current?.close();
      socketRef.current = null;
      return;
    }

    let cancelled = false;
    let reconnectTimer: number | null = null;
    setHardwareStatus("searching");
    setHistory([]);
    setLiveCaption({
      wordsCa: [],
      activeWordIndex: 0,
      wordsEs: [],
      activeWordIndexEs: 0,
      timestamp: "00:00",
      startSeconds: 0,
    });

    const connect = () => {
      if (cancelled) return;
      const wsUrl = getTranscriptionWebSocketUrl(settings.boardHost);
      const ws = new WebSocket(wsUrl);
      socketRef.current = ws;

      ws.onopen = () => {
        if (cancelled) {
          ws.close();
          return;
        }
        setHardwareStatus("connected");
        ws.send(
          JSON.stringify({
            type: "preferences",
            accent: settingsRef.current.dialect,
            // Amb HLS el doblatge ja va dins del vídeo: no cal l'àudio a part
            dubbing: serverConfigRef.current.hls
              ? false
              : settingsRef.current.dubbingEnabled,
          })
        );
      };

      // Mostra un subtítol: el provisional només a la pantalla; el final també a l'historial
      const showMessage = (msg: BackendSubtitlePayload) => {
        const wordsCa = msg.text_ca!.trim().split(/\s+/);
        const textEs = msg.text_es?.trim() || "";
        const wordsEs = textEs ? textEs.split(/\s+/) : [];
        const startSec = msg.start_ts ?? 0;
        const endSec = msg.end_ts ?? startSec + 3;
        const clock = formatClockTimestamp(startSec);

        setLiveCaption({
          wordsCa,
          activeWordIndex: Math.max(0, wordsCa.length - 1),
          wordsEs,
          activeWordIndexEs: Math.max(0, wordsEs.length - 1),
          timestamp: clock,
          startSeconds: startSec,
          speaker: msg.speaker ?? undefined,
          speakerName: msg.speaker_name ?? undefined,
        });
        setAudioPulse(
          Array.from({ length: 7 }, () => 0.35 + Math.random() * 0.65)
        );
        if (msg.final === false) return;

        const entryId = msg.id !== undefined ? `ws-${msg.id}` : `ws-${Date.now()}`;
        const entry: TranscriptEntry = {
          id: entryId,
          timestamp: clock,
          startSeconds: startSec,
          endSeconds: endSec,
          textCa: msg.text_ca!,
          textEs: textEs || undefined,
          speaker: speakerLabel(msg.speaker, msg.speaker_name),
          speakerId: msg.speaker ?? undefined,
          lang: msg.lang,
          createdAtMs: Date.now(),
        };
        setHistory((prev) =>
          prev.some((e) => e.id === entryId)
            ? prev.map((e) => (e.id === entryId ? entry : e))
            : [...prev, entry]
        );

        // Sense HLS, el doblatge arriba com a àudio a part (amb HLS ja va dins del vídeo)
        if (
          !serverConfigRef.current.hls &&
          settingsRef.current.dubbingEnabled &&
          msg.audio_b64
        ) {
          audioQueueRef.current.push({
            b64: msg.audio_b64,
            format: msg.audio_format || "mp3",
          });
          playNextAudio();
        }
      };
      showMessageRef.current = showMessage;

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data) as BackendSubtitlePayload;
          if (msg.type === "context_card") {
            if (!serverConfigRef.current.hls || msg.start_abs === undefined) {
              showCard(msg); // el servidor ja l'envia al moment just per al vídeo MJPEG
            } else {
              cardPendingRef.current.push(msg);
              cardPendingRef.current.sort(
                (x, y) => (x.start_abs ?? 0) - (y.start_abs ?? 0)
              );
            }
            return;
          }
          if (msg.type !== "subtitle" || !msg.text_ca) return;
          if (!serverConfigRef.current.hls || msg.start_abs === undefined) {
            showMessage(msg); // el servidor ja l'envia al moment just per al vídeo MJPEG
            return;
          }
          // HLS: el retenim fins que el vídeo arribi a l'instant de la frase.
          // Un parcial substitueix el pendent de la mateixa frase; el final, tots.
          const pending = pendingRef.current;
          if (msg.final === false) {
            const i = pending.findIndex((m) => m.id === msg.id);
            if (i >= 0) pending.splice(i, 1);
          } else {
            for (let i = pending.length - 1; i >= 0; i--) {
              if (pending[i].id === msg.id) pending.splice(i, 1);
            }
          }
          pending.push(msg);
          pending.sort((x, y) => (x.start_abs ?? 0) - (y.start_abs ?? 0));
        } catch {
          // Ignorem trames mal formades
        }
      };

      ws.onclose = () => {
        if (cancelled) return;
        setHardwareStatus("searching");
        reconnectTimer = window.setTimeout(connect, 2500);
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    connect();

    // Allibera els subtítols retinguts quan el vídeo HLS arriba al seu instant
    const releaseTimer = window.setInterval(() => {
      const pending = pendingRef.current;
      const cfg = serverConfigRef.current;
      const now = getPlayingTime();
      while (pending.length) {
        const msg = pending[0];
        const due =
          (msg.start_abs ?? 0) + cfg.video_delay_seconds + cfg.sync_offset_seconds;
        if (now !== null && now < due) break;
        pending.shift();
        showMessageRef.current?.(msg);
      }
      // Rètols: mateix rellotge; si ja fa més de 10 s de la menció, es descarta
      const cards = cardPendingRef.current;
      while (cards.length) {
        const card = cards[0];
        const due =
          (card.start_abs ?? 0) + cfg.video_delay_seconds + cfg.sync_offset_seconds;
        if (now !== null && now < due) break;
        cards.shift();
        if (now === null || now - due <= 10) showCard(card);
      }
    }, 50);

    return () => {
      cancelled = true;
      window.clearInterval(releaseTimer);
      pendingRef.current = [];
      cardPendingRef.current = [];
      clearCardTimers();
      setContextCard(null);
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      socketRef.current?.close();
      socketRef.current = null;
    };
  }, [settings.connectionMode, settings.boardHost, playNextAudio, showCard]);

  useEffect(() => {
    const ws = socketRef.current;
    if (
      settings.connectionMode === "live" &&
      ws &&
      ws.readyState === WebSocket.OPEN
    ) {
      ws.send(
        JSON.stringify({
          type: "preferences",
          accent: settings.dialect,
          dubbing: serverConfig.hls ? false : settings.dubbingEnabled,
        })
      );
    }
  }, [
    settings.connectionMode,
    settings.dialect,
    settings.dubbingEnabled,
    serverConfig.hls,
  ]);

  return {
    hardwareStatus,
    toggleHardwareStatus,
    captionsEnabled,
    toggleCaptions,
    history,
    liveCaption,
    audioPulse,
    clearHistory,
    contextCard,
  };
}
