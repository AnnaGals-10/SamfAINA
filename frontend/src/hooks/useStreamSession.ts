import { useCallback, useEffect, useRef, useState } from "react";
import {
  INITIAL_TRANSCRIPT_HISTORY,
  MOCK_CATALAN_STREAM_PHRASES,
} from "../data/mockCatalanPhrases";
import {
  formatClockTimestamp,
  getTranscriptionWebSocketUrl,
} from "../services/streamService";
import type {
  HardwareSettings,
  HardwareStatus,
  LiveCaptionState,
  TranscriptEntry,
} from "../types/subtitle";

interface BackendSubtitlePayload {
  type?: string;
  text_ca?: string;
  text_es?: string;
  accent?: string;
  audio_b64?: string | null;
  audio_format?: string;
  start_ts?: number;
  end_ts?: number;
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

export function useStreamSession(settings: HardwareSettings) {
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
  const audioQueueRef = useRef<{ b64: string; format: string }[]>([]);
  const isPlayingAudioRef = useRef<boolean>(false);

  const [liveCaption, setLiveCaption] = useState<LiveCaptionState>(
    getInitialLiveCaption
  );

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
            accent: settings.dialect,
            dubbing: settings.dubbingEnabled,
          })
        );
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data) as BackendSubtitlePayload;
          if (msg.type === "subtitle" && msg.text_ca) {
            const wordsCa = msg.text_ca.trim().split(/\s+/);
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
            });

            setHistory((prev) => [
              ...prev,
              {
                id: `ws-${Date.now()}-${prev.length}`,
                timestamp: clock,
                startSeconds: startSec,
                endSeconds: endSec,
                textCa: msg.text_ca!,
                textEs: textEs || undefined,
                createdAtMs: Date.now(),
              },
            ]);

            setAudioPulse(
              Array.from({ length: 7 }, () => 0.35 + Math.random() * 0.65)
            );

            if (settings.dubbingEnabled && msg.audio_b64) {
              audioQueueRef.current.push({
                b64: msg.audio_b64,
                format: msg.audio_format || "mp3",
              });
              playNextAudio();
            }
          }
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

    return () => {
      cancelled = true;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      socketRef.current?.close();
      socketRef.current = null;
    };
  }, [
    settings.connectionMode,
    settings.boardHost,
    settings.dialect,
    settings.dubbingEnabled,
    playNextAudio,
  ]);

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
          dubbing: settings.dubbingEnabled,
        })
      );
    }
  }, [settings.connectionMode, settings.dialect, settings.dubbingEnabled]);

  return {
    hardwareStatus,
    toggleHardwareStatus,
    captionsEnabled,
    toggleCaptions,
    history,
    liveCaption,
    audioPulse,
    clearHistory,
  };
}
