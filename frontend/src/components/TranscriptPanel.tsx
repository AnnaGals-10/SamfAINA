import { useEffect, useRef, useState } from "react";
import { Download, Flag, Sparkles, X } from "lucide-react";
import { ExportRangesModal } from "./ExportRangesModal";
import { SummaryModal } from "./SummaryModal";
import { speakerColor } from "../services/speakers";
import type {
  HardwareStatus,
  LiveCaptionState,
  TranscriptEntry,
  TranscriptTag,
} from "../types/subtitle";

interface TranscriptPanelProps {
  isOpen: boolean;
  isFullscreen: boolean;
  history: TranscriptEntry[];
  liveCaption: LiveCaptionState;
  hardwareStatus: HardwareStatus;
  autoScroll: boolean;
  tags: TranscriptTag[];
  onClose: () => void;
  onAddTag: (entryId: string) => void;
  onRemoveTag: (tagNumber: number) => void;
  onExportRanges: (entries: TranscriptEntry[]) => void;
  boardHost: string;
}

const SCREEN_VISIBLE_MS = 10000;
const SCREEN_FADE_MS = 1200;
const MAX_RECENT_VISIBLE = 4;

export function TranscriptPanel({
  isOpen,
  isFullscreen,
  history,
  liveCaption,
  hardwareStatus,
  autoScroll,
  tags,
  onClose,
  onAddTag,
  onRemoveTag,
  onExportRanges,
  boardHost,
}: TranscriptPanelProps) {
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const [showAllHistory, setShowAllHistory] = useState(false);
  const [isExportModalOpen, setIsExportModalOpen] = useState(false);
  const [isSummaryOpen, setIsSummaryOpen] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const isConnected = hardwareStatus === "connected";

  const activeWordsCa = liveCaption.wordsCa.slice(
    0,
    liveCaption.activeWordIndex + 1
  );
  const activeWordsEs = liveCaption.wordsEs.slice(
    0,
    liveCaption.activeWordIndexEs + 1
  );

  useEffect(() => {
    if (!isOpen || showAllHistory) return;
    setNowMs(Date.now());
    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 500);
    return () => window.clearInterval(timer);
  }, [isOpen, showAllHistory]);

  const visibleEntries = showAllHistory
    ? history
    : history
        .filter((item) => nowMs - item.createdAtMs < SCREEN_VISIBLE_MS)
        .slice(-MAX_RECENT_VISIBLE);

  // Només fa scroll automàtic si l'usuari l'activa explícitament als ajustos
  useEffect(() => {
    const container = scrollContainerRef.current;
    if (!isOpen || !autoScroll || !container) return;
    container.scrollTo({
      top: container.scrollHeight,
      behavior: "smooth",
    });
  }, [isOpen, history.length, autoScroll, showAllHistory]);

  if (!isOpen) return null;

  // En pantalla completa: panell translúcid flotant a la dreta sobre el vídeo.
  // Fora de pantalla completa: ancorat exactament a l'alçada del reproductor (md:inset-y-0 md:right-0) perquè no creixi ni mogui la pàgina.
  const wrapperClass = isFullscreen
    ? "absolute top-[max(12px,env(safe-area-inset-top))] right-3 bottom-[max(56px,calc(env(safe-area-inset-bottom)+48px))] z-30 flex justify-end w-[84vw] max-w-[340px]"
    : "fixed inset-0 z-40 flex justify-end md:absolute md:inset-y-0 md:right-0 md:left-auto md:z-20 md:w-[340px] lg:w-[370px]";

  const asideClass = isFullscreen
    ? "animate-drawer-right relative z-10 flex h-full w-full flex-col rounded-2xl bg-black/55 backdrop-blur-md border border-white/12 overflow-hidden shadow-[0_20px_50px_rgba(0,0,0,0.65)]"
    : "studio-card animate-drawer-right relative z-10 flex h-full w-[86vw] max-w-[360px] flex-col rounded-l-[20px] md:h-full md:w-full md:max-w-none md:rounded-[16px] overflow-hidden safe-top md:pt-0 safe-bottom md:pb-0";

  return (
    <div className={wrapperClass}>
      {!isFullscreen && (
        <div
          aria-hidden="true"
          onClick={onClose}
          className="fixed inset-0 bg-black/65 backdrop-blur-[2px] md:hidden"
        />
      )}

      <aside aria-label="Registre bilingüe" className={asideClass}>
        {/* Capçalera fixa dins del panell */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-white/[0.08] px-3.5 py-2.5">
          <div className="flex items-center gap-1.5 min-w-0">
            <h2 className="font-display text-[13px] font-semibold tracking-tight text-white truncate">
              Registre
            </h2>

            <div className="flex items-center rounded-md bg-white/[0.05] border border-white/10 p-0.5">
              <button
                type="button"
                onClick={() => setShowAllHistory(false)}
                className={`rounded px-1.5 py-0.5 text-[10px] font-medium transition ${
                  !showAllHistory
                    ? "bg-white/15 text-white"
                    : "text-[#A1A1AA] hover:text-white"
                }`}
              >
                En pantalla
              </button>
              <button
                type="button"
                onClick={() => setShowAllHistory(true)}
                className={`rounded px-1.5 py-0.5 font-mono-tech text-[10px] font-medium transition tabular-nums ${
                  showAllHistory
                    ? "bg-white/15 text-white"
                    : "text-[#A1A1AA] hover:text-white"
                }`}
              >
                Tot ({history.length})
              </button>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1">
            <button
              type="button"
              onClick={() => setIsSummaryOpen(true)}
              title="Resum en català de la conversa (ALIA-40b)"
              aria-label="Resum de la conversa"
              className="flex h-7 items-center gap-1 rounded-lg border border-white/10 bg-white/[0.05] px-2 text-[10px] font-medium text-white/75 transition hover:text-white"
            >
              <Sparkles className="h-3 w-3" />
              Resum
            </button>
            <button
              type="button"
              onClick={() => setIsExportModalOpen(true)}
              disabled={tags.length === 0 || history.length === 0}
              title="Exportar fragments marcats en SRT"
              aria-label="Exportar fragments marcats en SRT"
              className="flex h-7 items-center gap-1 rounded-lg border border-white/10 bg-white/[0.05] px-2 text-[10px] font-medium text-white/75 transition hover:text-white disabled:cursor-not-allowed disabled:opacity-35"
            >
              <Download className="h-3 w-3" />
              Fragments
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Tancar registre"
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white/[0.05] border border-white/10 text-[#A1A1AA] hover:text-white transition active:scale-95"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Àrea d'scroll estrictament acotada dins dels marges del panell */}
        <div
          ref={scrollContainerRef}
          className="transcript-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-2.5 space-y-2"
        >
          {visibleEntries.length === 0 &&
          (!isConnected || activeWordsCa.length === 0) ? (
            <div className="flex h-full min-h-[120px] flex-col items-center justify-center px-4 text-center gap-1">
              <p className="text-xs text-white/65">
                {showAllHistory
                  ? "Encara no hi ha cap segment registrat."
                  : "Pantalla neta · s'aniran mostrant les noves frases."}
              </p>
              {!showAllHistory && history.length > 0 && (
                <button
                  type="button"
                  onClick={() => setShowAllHistory(true)}
                  className="text-[11px] font-medium text-white/80 underline underline-offset-4 hover:text-white"
                >
                  Veure els {history.length} guardats
                </button>
              )}
            </div>
          ) : (
            <>
              {visibleEntries.map((item) => {
                const ageMs = nowMs - item.createdAtMs;
                const isFading =
                  !showAllHistory && ageMs >= SCREEN_VISIBLE_MS - SCREEN_FADE_MS;
                const tag = tags.find((candidate) => candidate.entryId === item.id);

                return (
                  <article
                    key={item.id}
                    className={`flex items-start gap-2.5 rounded-xl border px-3 py-2 transition-all duration-700 ${
                      isFullscreen
                        ? "bg-black/35 border-white/10"
                        : "bg-white/[0.025] border-white/[0.06]"
                    } ${isFading ? "opacity-0 -translate-y-1" : "opacity-100 translate-y-0"}`}
                  >
                    <div className="flex shrink-0 flex-col items-center gap-1">
                      <span className="font-mono-tech text-[10px] text-white/55 tabular-nums">
                        {item.timestamp}
                      </span>
                      {tag ? (
                        <button
                          type="button"
                          onClick={() => onRemoveTag(tag.number)}
                          aria-label={`Eliminar Tag ${tag.number}`}
                          title={`Eliminar Tag ${tag.number}`}
                          className="inline-flex items-center gap-0.5 rounded-md border border-amber-300/25 bg-amber-300/10 px-1 py-0.5 text-[9px] font-semibold text-amber-200"
                        >
                          <Flag className="h-2.5 w-2.5 fill-current" />
                          Tag {tag.number}
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => onAddTag(item.id)}
                          aria-label={`Afegir tag al subtítol de ${item.timestamp}`}
                          title="Marcar aquest subtítol"
                          className="flex h-5 w-5 items-center justify-center rounded-md border border-white/10 text-white/45 transition hover:border-amber-300/30 hover:text-amber-200"
                        >
                          <Flag className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                    <div className="min-w-0 space-y-0.5">
                      {item.speaker && (
                        <p
                          className="text-[10px] font-semibold uppercase tracking-wider"
                          style={{ color: speakerColor(item.speakerId) }}
                        >
                          {item.speaker}
                        </p>
                      )}
                      <p className="text-[13px] font-medium leading-snug text-white">
                        {item.textCa}
                      </p>
                      {item.textEs && item.lang !== "ca" && (
                        <p className="text-[11px] leading-snug text-white/55">
                          {item.lang && (
                            <span className="mr-1.5 rounded border border-white/15 bg-white/[0.06] px-1 py-px font-mono-tech text-[9px] font-semibold uppercase tracking-wider text-white/70">
                              {item.lang}
                            </span>
                          )}
                          {item.textEs}
                        </p>
                      )}
                    </div>
                  </article>
                );
              })}

              {isConnected && activeWordsCa.length > 0 && (
                <article
                  className={`flex items-start gap-2.5 rounded-xl border px-3 py-2 ${
                    isFullscreen
                      ? "bg-black/45 border-white/18"
                      : "bg-white/[0.05] border-white/15"
                  }`}
                >
                  <span className="mt-0.5 shrink-0 font-mono-tech text-[10px] font-medium text-white/75 tabular-nums">
                    {liveCaption.timestamp}
                  </span>
                  <div className="min-w-0 space-y-0.5">
                    <p className="text-[13px] font-medium leading-snug text-white">
                      {activeWordsCa.join(" ")}
                      <span
                        aria-hidden="true"
                        className="ml-1 inline-block h-3.5 w-[1.5px] align-middle bg-white/75 animate-pulse"
                      />
                    </p>
                    {activeWordsEs.length > 0 && (
                      <p className="text-[11px] leading-snug text-white/55">
                        {activeWordsEs.join(" ")}
                      </p>
                    )}
                  </div>
                </article>
              )}
            </>
          )}
        </div>
      </aside>
      {isSummaryOpen && (
        <SummaryModal
          boardHost={boardHost}
          entries={history}
          onClose={() => setIsSummaryOpen(false)}
        />
      )}
      {isExportModalOpen && (
        <ExportRangesModal
          history={history}
          tags={tags}
          onClose={() => setIsExportModalOpen(false)}
          onExport={(entries) => {
            onExportRanges(entries);
            setIsExportModalOpen(false);
          }}
        />
      )}
    </div>
  );
}
