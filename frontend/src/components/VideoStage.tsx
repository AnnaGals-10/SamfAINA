import { useCallback, useEffect, useRef, useState } from "react";
import {
  Check,
  Copy,
  Download,
  Maximize2,
  Minimize2,
  MoreVertical,
  PanelRight,
  RotateCcw,
  SlidersHorizontal,
  Subtitles,
  VideoOff,
  VolumeX,
} from "lucide-react";
import type { ServerConfig } from "../services/serverConfig";
import { getCameraStreamUrl, getHlsStreamUrl } from "../services/streamService";
import { speakerColor, speakerLabel } from "../services/speakers";
import { ContextCardLowerThird } from "./ContextCardLowerThird";
import { HlsVideo } from "./HlsVideo";
import type {
  ContextCardState,
  HardwareSettings,
  HardwareStatus,
  LiveCaptionState,
} from "../types/subtitle";

interface VideoStageProps {
  hardwareStatus: HardwareStatus;
  captionsEnabled: boolean;
  isTranscriptOpen: boolean;
  isFullscreen: boolean;
  transcriptCount: number;
  liveCaption: LiveCaptionState;
  /** Rètol de context actual (o null) */
  contextCard: ContextCardState | null;
  subtitleFontSize: number;
  copiedRecently: boolean;
  audioPulse: number[];
  settings: HardwareSettings;
  serverConfig: ServerConfig;
  /** Activa/desactiva el so del doblatge (amb HLS, el so del vídeo) */
  onSetSound: (on: boolean) => void;
  onToggleCaptions: () => void;
  onToggleTranscript: () => void;
  onToggleFullscreen: () => void;
  onDecreaseFontSize: () => void;
  onIncreaseFontSize: () => void;
  onCopyTranscript: () => void;
  onExportSrt: () => void;
  onClearHistory: () => void;
  onOpenSettings: () => void;
}

export function VideoStage({
  hardwareStatus,
  captionsEnabled,
  isTranscriptOpen,
  isFullscreen,
  transcriptCount,
  liveCaption,
  contextCard,
  subtitleFontSize,
  copiedRecently,
  audioPulse,
  settings,
  serverConfig,
  onSetSound,
  onToggleCaptions,
  onToggleTranscript,
  onToggleFullscreen,
  onDecreaseFontSize,
  onIncreaseFontSize,
  onCopyTranscript,
  onExportSrt,
  onClearHistory,
  onOpenSettings,
}: VideoStageProps) {
  const isConnected = hardwareStatus === "connected";
  const isLiveMode = settings.connectionMode === "live";
  const [mjpegError, setMjpegError] = useState(false);
  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const menuContainerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setMjpegError(false);
  }, [settings.connectionMode, settings.boardHost, serverConfig.hls]);

  const handleVideoError = useCallback(() => setMjpegError(true), []);
  const handleSoundBlocked = useCallback(() => onSetSound(false), [onSetSound]);
  const useHls = isLiveMode && serverConfig.hls;

  useEffect(() => {
    if (!isMenuOpen) return;

    const handlePointerDown = (event: MouseEvent) => {
      if (
        menuContainerRef.current &&
        !menuContainerRef.current.contains(event.target as Node)
      ) {
        setIsMenuOpen(false);
      }
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setIsMenuOpen(false);
      }
    };

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [isMenuOpen]);

  const revealedCa = liveCaption.wordsCa.slice(
    0,
    liveCaption.activeWordIndex + 1
  );
  const windowStartCa = Math.max(0, revealedCa.length - 12);
  const visibleCa = revealedCa.slice(windowStartCa);

  const revealedEs = liveCaption.wordsEs.slice(
    0,
    liveCaption.activeWordIndexEs + 1
  );
  const windowStartEs = Math.max(0, revealedEs.length - 12);
  const visibleEs = revealedEs.slice(windowStartEs);

  const hasTranscript = transcriptCount > 0;

  return (
    <section
      className={`relative ${isFullscreen ? "h-full w-full" : "w-full"}`}
      aria-label="Reproductor de vídeo en directe"
    >
      {/* Resplandor ambiental molt subtil darrere del reproductor (només fora de pantalla completa) */}
      {!isFullscreen && (
        <div
          aria-hidden="true"
          className="animate-ambient-subtle pointer-events-none absolute -inset-4 -z-10 rounded-[28px] blur-3xl"
          style={{
            background:
              "radial-gradient(60% 60% at 50% 50%, rgba(255, 255, 255, 0.08) 0%, rgba(161, 161, 170, 0.03) 55%, rgba(5, 5, 5, 0) 100%)",
          }}
        />
      )}

      {/* Contenidor del reproductor: 16:9 normal o 100% en pantalla completa */}
      <div
        className={`relative bg-[#08080A] ${
          isFullscreen
            ? "h-full w-full rounded-none border-0"
            : "studio-video-frame aspect-video w-full rounded-[16px]"
        }`}
      >
        {/* Capa interna amb overflow-hidden per retallar el vídeo i els subtítols */}
        <div
          className={`relative h-full w-full overflow-hidden ${
            isFullscreen ? "rounded-none" : "rounded-[16px]"
          }`}
        >
          {isConnected ? (
            useHls && !mjpegError ? (
              <HlsVideo
                src={getHlsStreamUrl(settings.boardHost)}
                pdtSkew={serverConfig.hls_pdt_skew}
                muted={!settings.dubbingEnabled}
                onSoundBlocked={handleSoundBlocked}
                onError={handleVideoError}
              />
            ) : isLiveMode && !mjpegError ? (
              <img
                src={getCameraStreamUrl(settings.boardHost)}
                alt="Senyal de vídeo en directe des de la placa"
                onError={() => setMjpegError(true)}
                className="h-full w-full object-cover"
              />
            ) : (
              <div className="relative h-full w-full overflow-hidden bg-[#08080B]">
                <div
                  className="animate-camera-drift absolute -inset-6 opacity-80"
                  style={{
                    background:
                      "radial-gradient(circle at 30% 34%, rgba(255, 255, 255, 0.07) 0%, transparent 45%), radial-gradient(circle at 72% 30%, rgba(161, 161, 170, 0.05) 0%, transparent 42%), radial-gradient(circle at 50% 82%, rgba(255, 255, 255, 0.03) 0%, transparent 55%)",
                  }}
                />

                <div
                  className="pointer-events-none absolute inset-0 opacity-[0.04]"
                  style={{
                    backgroundImage:
                      "linear-gradient(rgba(255,255,255,0.3) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.3) 1px, transparent 1px)",
                    backgroundSize: "48px 48px",
                  }}
                />

                <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
                  <div className="flex flex-col items-center -translate-y-4">
                    <div className="flex h-20 w-20 items-center justify-center rounded-full border border-white/10 bg-white/[0.02]">
                      <div className="h-12 w-12 rounded-full bg-gradient-to-b from-white/10 to-white/[0.02] border border-white/10" />
                    </div>
                    <div className="mt-2 h-7 w-22 rounded-t-full bg-gradient-to-b from-white/[0.07] to-transparent border-t border-white/10" />
                    {isLiveMode && mjpegError && (
                      <span className="mt-3 rounded-full bg-black/60 border border-white/10 px-2.5 py-1 font-mono-tech text-[10px] text-[#A1A1AA]">
                        Esperant el vídeo de la placa...
                      </span>
                    )}
                  </div>
                </div>
              </div>
            )
          ) : (
            <div className="flex h-full w-full flex-col items-center justify-center gap-2 bg-[#08080A] px-6 text-center">
              <VideoOff className="h-5 w-5 text-[#71717A]" />
              <p className="font-display text-sm font-semibold text-white/90">
                Sense senyal de càmera
              </p>
              <p className="text-xs text-[#71717A]">
                Cercant placa a{" "}
                <span className="font-mono-tech text-[#A1A1AA]">
                  {settings.boardHost}
                </span>
              </p>
            </div>
          )}

          {/* Els mòbils no deixen sonar el vídeo sense un toc: botó per activar el doblatge */}
          {isConnected && useHls && !mjpegError && !settings.dubbingEnabled && (
            <button
              type="button"
              onClick={() => onSetSound(true)}
              className="absolute left-1/2 top-1/2 z-20 flex -translate-x-1/2 -translate-y-1/2 items-center gap-2 rounded-full bg-[#EF4444] px-4 py-2.5 text-sm font-semibold text-white shadow-[0_10px_30px_rgba(0,0,0,0.6)] transition active:scale-95 touch-manipulation"
            >
              <VolumeX className="h-4 w-4" />
              <span>Toca per activar el doblatge</span>
            </button>
          )}

          {/* Scrim suau inferior */}
          <div className="pointer-events-none absolute inset-x-0 bottom-0 h-40 bg-gradient-to-t from-black/85 via-black/35 to-transparent" />

          {/* Telemetria superior discreta */}
          <div
            className={`pointer-events-none absolute left-3 right-3 flex items-center justify-between gap-2 ${
              isFullscreen ? "top-[max(12px,env(safe-area-inset-top))]" : "top-3"
            }`}
          >
            <div className="flex items-center gap-1.5 rounded-md bg-black/45 backdrop-blur-sm border border-white/10 px-2 py-1">
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  isConnected ? "bg-emerald-400" : "bg-zinc-500"
                }`}
              />
              <span className="font-mono-tech text-[10px] font-medium tracking-wider text-white/85">
                {settings.cameraSource} · {settings.resolution.split(" · ")[0]}
              </span>
            </div>

            {isConnected && !isFullscreen && (
              <div
                className="flex items-end gap-[2px] h-3 rounded-md bg-black/45 backdrop-blur-sm border border-white/10 px-2 py-1"
                aria-hidden="true"
              >
                {audioPulse.slice(0, 5).map((level, idx) => (
                  <span
                    key={idx}
                    className="w-[2px] rounded-full bg-white/75 transition-all duration-150"
                    style={{
                      height: captionsEnabled
                        ? `${Math.max(25, Math.round(level * 100))}%`
                        : "25%",
                    }}
                  />
                ))}
              </div>
            )}
          </div>

          {/* RÈTOL DE CONTEXT (lower third), a baix a l'esquerra per sobre dels subtítols */}
          {isConnected && settings.contextCardsEnabled && contextCard && (
            <div
              className={`pointer-events-none absolute left-3 z-10 max-w-[78%] sm:max-w-[60%] ${
                isFullscreen
                  ? "bottom-[max(150px,calc(env(safe-area-inset-bottom)+140px))]"
                  : "bottom-[118px] sm:bottom-[128px]"
              }`}
            >
              <ContextCardLowerThird key={contextCard.id} card={contextCard} />
            </div>
          )}

          {/* SUBTÍTOLS TRANSPARENTS BILINGÜES (Original subtil + Català protagonista) */}
          {isConnected && captionsEnabled && (
            <div
              role="status"
              aria-live="polite"
              className={`pointer-events-none absolute inset-x-3.5 flex flex-col items-center gap-1 text-center transition-[padding] duration-200 ${
                isFullscreen
                  ? `bottom-[max(56px,calc(env(safe-area-inset-bottom)+48px))] ${
                      isTranscriptOpen ? "md:pr-[356px]" : ""
                    }`
                  : "bottom-12 sm:bottom-13"
              }`}
            >
              {/* Qui parla (només si el servidor fa diarització) */}
              {liveCaption.speaker && visibleCa.length > 0 && (
                <span
                  className="subtitle-shadow text-[10.5px] font-semibold uppercase tracking-wider"
                  style={{ color: speakerColor(liveCaption.speaker) }}
                >
                  {speakerLabel(liveCaption.speaker, liveCaption.speakerName)}
                </span>
              )}

              {/* Transcripció de l'idioma original (en segon pla) */}
              {visibleEs.length > 0 && (
                <p className="subtitle-shadow max-w-[92%] text-[11px] sm:text-[12.5px] font-normal leading-tight text-white/60">
                  {visibleEs.join(" ")}
                </p>
              )}

              {/* Traducció al català (protagonista, més gran i nítida) */}
              <p
                className="subtitle-shadow max-w-[95%] font-display font-semibold leading-snug tracking-tight text-white transition-[font-size] duration-150"
                style={{
                  fontSize: `${isFullscreen ? Math.min(30, subtitleFontSize + 3) : subtitleFontSize}px`,
                  color: speakerColor(liveCaption.speaker),
                }}
              >
                {visibleCa.length > 0 ? (
                  visibleCa.map((word, idx) => {
                    return (
                      <span
                        key={`${liveCaption.startSeconds}-${windowStartCa + idx}`}
                      >
                        <span
                          className={
                            liveCaption.speaker ? "" : "text-white"
                          }
                        >
                          {word}
                        </span>
                        {idx < visibleCa.length - 1 ? " " : ""}
                      </span>
                    );
                  })
                ) : (
                  <span className="text-sm font-normal text-white/60">
                    Esperant veu en català...
                  </span>
                )}
              </p>
            </div>
          )}
        </div>

        {/* BARRA DE CONTROLS DEL REPRODUCTOR */}
        <div
          ref={menuContainerRef}
          className={`absolute inset-x-2.5 z-30 flex items-center justify-end gap-1.5 ${
            isFullscreen
              ? "bottom-[max(10px,env(safe-area-inset-bottom))]"
              : "bottom-2"
          }`}
        >
          {/* Botó Captions */}
          <button
            type="button"
            onClick={onToggleCaptions}
            aria-pressed={captionsEnabled}
            title={
              captionsEnabled
                ? "Desactivar subtítols (Captions)"
                : "Activar subtítols (Captions)"
            }
            className={`flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-[11px] font-medium backdrop-blur-md transition active:scale-95 touch-manipulation ${
              captionsEnabled
                ? "bg-white/15 border-white/30 text-white"
                : "bg-black/50 border-white/10 text-white/60 hover:text-white/90"
            }`}
          >
            <Subtitles className="h-3.5 w-3.5 shrink-0" />
            <span>Captions</span>
          </button>

          {/* Desplegable del registre complet a la dreta */}
          <button
            type="button"
            onClick={onToggleTranscript}
            aria-expanded={isTranscriptOpen}
            title={
              isTranscriptOpen
                ? "Amagar registre"
                : "Desplegar registre a la dreta"
            }
            className={`flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-[11px] font-medium backdrop-blur-md transition active:scale-95 touch-manipulation ${
              isTranscriptOpen
                ? "bg-white/15 border-white/30 text-white"
                : "bg-black/50 border-white/10 text-white/75 hover:text-white"
            }`}
          >
            <PanelRight className="h-3.5 w-3.5 shrink-0" />
            <span>Registre</span>
            <span className="rounded bg-white/10 px-1 py-0.2 font-mono-tech text-[9.5px] text-white/80 tabular-nums">
              {transcriptCount}
            </span>
          </button>

          {/* Botó Pantalla Completa */}
          <button
            type="button"
            onClick={onToggleFullscreen}
            aria-pressed={isFullscreen}
            aria-label={
              isFullscreen
                ? "Sortir de pantalla completa"
                : "Veure en pantalla completa"
            }
            title={
              isFullscreen
                ? "Sortir de pantalla completa"
                : "Pantalla completa"
            }
            className={`flex h-8 w-8 items-center justify-center rounded-lg border backdrop-blur-md transition active:scale-95 touch-manipulation ${
              isFullscreen
                ? "bg-white/15 border-white/30 text-white"
                : "bg-black/50 border-white/10 text-white/75 hover:text-white"
            }`}
          >
            {isFullscreen ? (
              <Minimize2 className="h-3.5 w-3.5" />
            ) : (
              <Maximize2 className="h-3.5 w-3.5" />
            )}
          </button>

          {/* Menú de tres punts (⋮): totes les opcions visuals i de descàrrega */}
          <button
            type="button"
            onClick={() => setIsMenuOpen((prev) => !prev)}
            aria-expanded={isMenuOpen}
            aria-haspopup="menu"
            aria-label="Opcions visuals, descàrrega i connexió"
            className={`flex h-8 w-8 items-center justify-center rounded-lg border backdrop-blur-md transition active:scale-95 touch-manipulation ${
              isMenuOpen
                ? "bg-white/15 border-white/30 text-white"
                : "bg-black/50 border-white/10 text-white/75 hover:text-white"
            }`}
          >
            <MoreVertical className="h-4 w-4" />
          </button>

          {/* Desplegable dels tres punts */}
          {isMenuOpen && (
            <div
              role="menu"
              aria-label="Opcions visuals i de descàrrega"
              className="studio-card absolute right-0 bottom-10 z-40 w-60 rounded-2xl p-1.5 text-left"
            >
              {/* Mida dels subtítols */}
              <div className="flex items-center justify-between gap-2 rounded-xl px-2.5 py-2">
                <span className="text-xs font-medium text-white/85">
                  Mida subtítol
                </span>
                <div className="flex items-center gap-1 rounded-lg bg-[#09090B] border border-white/10 p-0.5">
                  <button
                    type="button"
                    onClick={onDecreaseFontSize}
                    disabled={subtitleFontSize <= 13}
                    aria-label="Reduir mida del subtítol"
                    className="flex h-6 w-7 items-center justify-center rounded-md text-[11px] font-semibold text-[#A1A1AA] hover:bg-white/10 hover:text-white disabled:opacity-35 transition"
                  >
                    A-
                  </button>
                  <span className="px-1 font-mono-tech text-[10.5px] text-white/80 tabular-nums">
                    {subtitleFontSize}
                  </span>
                  <button
                    type="button"
                    onClick={onIncreaseFontSize}
                    disabled={subtitleFontSize >= 26}
                    aria-label="Augmentar mida del subtítol"
                    className="flex h-6 w-7 items-center justify-center rounded-md text-[11px] font-semibold text-[#A1A1AA] hover:bg-white/10 hover:text-white disabled:opacity-35 transition"
                  >
                    A+
                  </button>
                </div>
              </div>

              <div className="my-1 h-px bg-white/[0.08]" />

              {/* Copiar transcripció */}
              <button
                type="button"
                role="menuitem"
                disabled={!hasTranscript}
                onClick={() => {
                  onCopyTranscript();
                  setIsMenuOpen(false);
                }}
                className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs font-medium text-white/90 hover:bg-white/[0.06] disabled:opacity-35 transition"
              >
                {copiedRecently ? (
                  <Check className="h-3.5 w-3.5 text-emerald-400" />
                ) : (
                  <Copy className="h-3.5 w-3.5 text-[#A1A1AA]" />
                )}
                <span>
                  {copiedRecently ? "Copiat al porta-retalls" : "Copiar transcripció"}
                </span>
              </button>

              {/* Descarregar .SRT */}
              <button
                type="button"
                role="menuitem"
                disabled={!hasTranscript}
                onClick={() => {
                  onExportSrt();
                  setIsMenuOpen(false);
                }}
                className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs font-medium text-white/90 hover:bg-white/[0.06] disabled:opacity-35 transition"
              >
                <Download className="h-3.5 w-3.5 text-[#A1A1AA]" />
                <span>Descarregar subtítols (.SRT)</span>
              </button>

              {/* Netejar registre */}
              <button
                type="button"
                role="menuitem"
                disabled={!hasTranscript}
                onClick={() => {
                  onClearHistory();
                  setIsMenuOpen(false);
                }}
                className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs font-medium text-white/90 hover:bg-white/[0.06] disabled:opacity-35 transition"
              >
                <RotateCcw className="h-3.5 w-3.5 text-[#A1A1AA]" />
                <span>Netejar registre</span>
              </button>

              <div className="my-1 h-px bg-white/[0.08]" />

              {/* Ajustos de placa i connexió */}
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setIsMenuOpen(false);
                  onOpenSettings();
                }}
                className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs font-medium text-white/90 hover:bg-white/[0.06] transition"
              >
                <SlidersHorizontal className="h-3.5 w-3.5 text-[#A1A1AA]" />
                <span>Ajustos de placa i càmera</span>
              </button>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
