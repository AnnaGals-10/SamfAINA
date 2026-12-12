import { useCallback, useEffect, useRef, useState } from "react";
import { SettingsModal } from "./components/SettingsModal";
import { TopBar } from "./components/TopBar";
import { TranscriptPanel } from "./components/TranscriptPanel";
import { VideoStage } from "./components/VideoStage";
import { useStreamSession } from "./hooks/useStreamSession";
import { useServerConfig } from "./services/serverConfig";
import {
  buildPlainTextTranscript,
  buildSrtContent,
  getHttpBaseUrl,
} from "./services/streamService";
import type {
  HardwareSettings,
  TranscriptEntry,
  TranscriptTag,
} from "./types/subtitle";

export function App() {
  const [settings, setSettings] = useState<HardwareSettings>({
    connectionMode: "live",
    boardHost:
      typeof window !== "undefined" ? window.location.host : "127.0.0.1:8000",
    cameraSource: "CAM-01",
    resolution: "1080p · 60fps",
    dialect: "central",
    dubbingEnabled: false,
    autoScroll: false,
    contextCardsEnabled: true,
  });

  // Retard del vídeo, HLS i correcció de rellotge: els decideix el servidor (`/health`)
  const { config: serverConfig } = useServerConfig(
    settings.boardHost,
    settings.connectionMode === "live"
  );

  const {
    hardwareStatus,
    toggleHardwareStatus,
    captionsEnabled,
    toggleCaptions,
    history,
    liveCaption,
    audioPulse,
    clearHistory,
    contextCard,
  } = useStreamSession(settings, serverConfig);

  const [subtitleFontSize, setSubtitleFontSize] = useState<number>(17);
  const [isTranscriptOpen, setIsTranscriptOpen] = useState<boolean>(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState<boolean>(false);
  const [copiedRecently, setCopiedRecently] = useState<boolean>(false);
  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const [transcriptTags, setTranscriptTags] = useState<TranscriptTag[]>([]);
  const nextTagNumberRef = useRef(1);

  const playerShellRef = useRef<HTMLDivElement | null>(null);
  const [isNativeFullscreen, setIsNativeFullscreen] = useState<boolean>(false);
  const [isPseudoFullscreen, setIsPseudoFullscreen] = useState<boolean>(false);
  const isFullscreen = isNativeFullscreen || isPseudoFullscreen;

  useEffect(() => {
    if (history.length === 0) {
      setTranscriptTags((current) => (current.length === 0 ? current : []));
      nextTagNumberRef.current = 1;
      return;
    }
    const historyIds = new Set(history.map((entry) => entry.id));
    setTranscriptTags((current) => {
      const currentTags = current.filter((tag) =>
        historyIds.has(tag.entryId)
      );
      return currentTags.length === current.length ? current : currentTags;
    });
  }, [history]);

  useEffect(() => {
    const syncFullscreen = () => {
      const doc = document as Document & { webkitFullscreenElement?: Element | null };
      const fsEl = doc.fullscreenElement ?? doc.webkitFullscreenElement ?? null;
      setIsNativeFullscreen(Boolean(fsEl));
      if (!fsEl) {
        setIsPseudoFullscreen(false);
      }
    };

    document.addEventListener("fullscreenchange", syncFullscreen);
    document.addEventListener("webkitfullscreenchange", syncFullscreen);
    return () => {
      document.removeEventListener("fullscreenchange", syncFullscreen);
      document.removeEventListener("webkitfullscreenchange", syncFullscreen);
    };
  }, []);

  const handleToggleFullscreen = useCallback(async () => {
    const doc = document as Document & {
      webkitExitFullscreen?: () => Promise<void> | void;
      webkitFullscreenElement?: Element | null;
    };
    const el = playerShellRef.current as (HTMLDivElement & {
      webkitRequestFullscreen?: () => Promise<void> | void;
    }) | null;

    if (isNativeFullscreen || doc.fullscreenElement || doc.webkitFullscreenElement) {
      try {
        if (doc.exitFullscreen) {
          await doc.exitFullscreen();
        } else if (doc.webkitExitFullscreen) {
          await doc.webkitExitFullscreen();
        }
      } catch {
        setIsPseudoFullscreen(false);
      }
      return;
    }

    if (isPseudoFullscreen) {
      setIsPseudoFullscreen(false);
      return;
    }

    if (el) {
      try {
        if (el.requestFullscreen) {
          await el.requestFullscreen();
          return;
        }
        if (el.webkitRequestFullscreen) {
          await el.webkitRequestFullscreen();
          return;
        }
      } catch {
        // Fallback per a navegadors mòbils (ex. iOS Safari)
      }
    }
    setIsPseudoFullscreen(true);
  }, [isNativeFullscreen, isPseudoFullscreen]);

  const showToast = useCallback((message: string) => {
    setToastMessage(message);
    window.setTimeout(() => {
      setToastMessage((curr) => (curr === message ? null : curr));
    }, 2400);
  }, []);

  const handleUpdateSettings = useCallback(
    (patch: Partial<HardwareSettings>) => {
      setSettings((prev) => ({ ...prev, ...patch }));
    },
    []
  );

  const handleSetSound = useCallback((on: boolean) => {
    setSettings((prev) =>
      prev.dubbingEnabled === on ? prev : { ...prev, dubbingEnabled: on }
    );
  }, []);

  const handleCopyTranscript = useCallback(async () => {
    if (history.length === 0) return;
    const text = buildPlainTextTranscript(history);
    try {
      await navigator.clipboard.writeText(text);
      setCopiedRecently(true);
      showToast("Transcripció copiada al porta-retalls");
      window.setTimeout(() => setCopiedRecently(false), 2000);
    } catch {
      showToast("No s'ha pogut copiar automàticament");
    }
  }, [history, showToast]);

  const handleExportSrt = useCallback(() => {
    if (history.length === 0) return;
    const srtContent = buildSrtContent(history);
    const blob = new Blob([srtContent], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "samfaina-catala.srt";
    link.click();
    URL.revokeObjectURL(url);
    showToast("Fitxer samfaina-catala.srt exportat");
  }, [history, showToast]);

  const handleAddTag = useCallback(
    (entryId: string) => {
      if (transcriptTags.some((tag) => tag.entryId === entryId)) return;
      const number = nextTagNumberRef.current;
      nextTagNumberRef.current += 1;
      setTranscriptTags((current) => [...current, { number, entryId }]);
      showToast(`Tag ${number} afegit`);
    },
    [showToast, transcriptTags]
  );

  const handleRemoveTag = useCallback(
    (tagNumber: number) => {
      setTranscriptTags((current) =>
        current.filter((tag) => tag.number !== tagNumber)
      );
      showToast(`Tag ${tagNumber} eliminat`);
    },
    [showToast]
  );

  const handleExportRanges = useCallback(
    (entries: TranscriptEntry[]) => {
      if (entries.length === 0) return;
      const srtContent = buildSrtContent(entries);
      const blob = new Blob([srtContent], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "samfaina-fragments.srt";
      link.click();
      URL.revokeObjectURL(url);
      showToast("Fragments samfaina-fragments.srt exportats");
    },
    [showToast]
  );

  return (
    <div className="relative flex h-[100dvh] w-full flex-col overflow-hidden bg-[#050505]">
      {/* Aura superior molt discreta */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-x-0 top-0 h-72 -z-0 opacity-30"
        style={{
          background:
            "radial-gradient(65% 55% at 50% 0%, rgba(255, 255, 255, 0.08) 0%, rgba(5, 5, 5, 0) 100%)",
        }}
      />

      <div
        className={`relative z-10 mx-auto flex h-full min-h-0 w-full flex-col transition-[max-width] duration-300 ${
          isTranscriptOpen ? "max-w-[1140px]" : "max-w-[820px]"
        }`}
      >
        <TopBar
          hardwareStatus={hardwareStatus}
          connectionMode={settings.connectionMode}
          onToggleHardwareStatus={toggleHardwareStatus}
        />

        {/* Àrea principal estàtica: el reproductor marca l'alçada i el registre fa scroll intern sense moure la pàgina */}
        <main className="safe-x safe-bottom flex min-h-0 flex-1 flex-col justify-center py-2">
          <div
            ref={playerShellRef}
            className={
              isFullscreen
                ? "fixed inset-0 z-50 h-[100dvh] w-screen bg-black overflow-hidden"
                : `relative w-full transition-[padding] duration-300 ${
                    isTranscriptOpen ? "md:pr-[354px] lg:pr-[384px]" : ""
                  }`
            }
          >
            <div className={isFullscreen ? "h-full w-full" : "w-full"}>
              <VideoStage
                hardwareStatus={hardwareStatus}
                captionsEnabled={captionsEnabled}
                isTranscriptOpen={isTranscriptOpen}
                isFullscreen={isFullscreen}
                transcriptCount={history.length}
                liveCaption={liveCaption}
                contextCard={contextCard}
                subtitleFontSize={subtitleFontSize}
                copiedRecently={copiedRecently}
                audioPulse={audioPulse}
                settings={settings}
                serverConfig={serverConfig}
                onSetSound={handleSetSound}
                onToggleCaptions={toggleCaptions}
                onToggleTranscript={() =>
                  setIsTranscriptOpen((prev) => !prev)
                }
                onToggleFullscreen={handleToggleFullscreen}
                onDecreaseFontSize={() =>
                  setSubtitleFontSize((size) => Math.max(13, size - 2))
                }
                onIncreaseFontSize={() =>
                  setSubtitleFontSize((size) => Math.min(26, size + 2))
                }
                onCopyTranscript={handleCopyTranscript}
                onExportSrt={handleExportSrt}
                onClearHistory={() => {
                  clearHistory();
                  // El resum també torna a començar (memòria de frases de la placa)
                  fetch(`${getHttpBaseUrl(settings.boardHost)}/api/reset-transcript`, {
                    method: "POST",
                  }).catch(() => {});
                  setTranscriptTags([]);
                  nextTagNumberRef.current = 1;
                }}
                onOpenSettings={() => setIsSettingsOpen(true)}
              />
            </div>

            <TranscriptPanel
              isOpen={isTranscriptOpen}
              isFullscreen={isFullscreen}
              history={history}
              liveCaption={liveCaption}
              hardwareStatus={hardwareStatus}
              autoScroll={settings.autoScroll}
              tags={transcriptTags}
              onClose={() => setIsTranscriptOpen(false)}
              onAddTag={handleAddTag}
              onRemoveTag={handleRemoveTag}
              onExportRanges={handleExportRanges}
              boardHost={settings.boardHost}
            />

            {/* Toast i Modal dins playerShellRef perquè també siguin visibles en pantalla completa nativa */}
            {toastMessage && (
              <div
                role="status"
                className="pointer-events-none fixed top-[max(60px,calc(env(safe-area-inset-top)+50px))] left-1/2 z-50 -translate-x-1/2 rounded-full bg-[#111114]/95 backdrop-blur-md border border-white/15 px-4 py-2 text-xs font-medium text-white shadow-[0_12px_30px_rgba(0,0,0,0.85)] whitespace-nowrap"
              >
                {toastMessage}
              </div>
            )}

            <SettingsModal
              isOpen={isSettingsOpen}
              hardwareStatus={hardwareStatus}
              settings={settings}
              onClose={() => setIsSettingsOpen(false)}
              onToggleHardwareStatus={toggleHardwareStatus}
              onUpdateSettings={handleUpdateSettings}
            />
          </div>
        </main>
      </div>
    </div>
  );
}

export default App;
