import { useMemo, useState } from "react";
import { Download, X } from "lucide-react";
import type { TranscriptEntry, TranscriptTag } from "../types/subtitle";

interface ExportRangesModalProps {
  history: TranscriptEntry[];
  tags: TranscriptTag[];
  onClose: () => void;
  onExport: (entries: TranscriptEntry[]) => void;
}

interface TranscriptRange {
  startEntryId: string;
  endEntryId: string;
}

export function ExportRangesModal({
  history,
  tags,
  onClose,
  onExport,
}: ExportRangesModalProps) {
  const entries = useMemo(
    () =>
      history
        .map((entry, originalIndex) => ({ entry, originalIndex }))
        .sort(
          (a, b) =>
            a.entry.startSeconds - b.entry.startSeconds ||
            a.originalIndex - b.originalIndex
        )
        .map(({ entry }) => entry),
    [history]
  );
  const [ranges, setRanges] = useState<Record<number, TranscriptRange>>({});

  const selectedRanges = tags.map((tag) => {
    const range = ranges[tag.number];
    const startIndex = entries.findIndex(
      (entry) => entry.id === range?.startEntryId
    );
    const endIndex = entries.findIndex(
      (entry) => entry.id === range?.endEntryId
    );
    const hasSelection = Boolean(range?.startEntryId && range?.endEntryId);
    return {
      tag,
      range,
      startIndex,
      endIndex,
      hasSelection,
      isValid: hasSelection && startIndex >= 0 && endIndex >= startIndex,
    };
  });
  const hasInvalidRange = selectedRanges.some(
    (range) => range.hasSelection && !range.isValid
  );
  const validRangeCount = selectedRanges.filter((range) => range.isValid).length;

  const updateRange = (
    tagNumber: number,
    field: keyof TranscriptRange,
    value: string
  ) => {
    setRanges((current) => ({
      ...current,
      [tagNumber]: {
        startEntryId: current[tagNumber]?.startEntryId ?? "",
        endEntryId: current[tagNumber]?.endEntryId ?? "",
        [field]: value,
      },
    }));
  };

  const handleExport = () => {
    const selectedEntries = new Map<string, TranscriptEntry>();
    for (const range of selectedRanges) {
      if (!range.isValid) continue;
      for (const entry of entries.slice(range.startIndex, range.endIndex + 1)) {
        selectedEntries.set(entry.id, entry);
      }
    }

    onExport(entries.filter((entry) => selectedEntries.has(entry.id)));
  };

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="export-ranges-title"
        className="studio-card flex max-h-[85dvh] w-full max-w-[560px] flex-col overflow-hidden rounded-2xl"
      >
        <header className="flex items-center justify-between border-b border-white/[0.08] px-4 py-3">
          <div>
            <h2
              id="export-ranges-title"
              className="font-display text-sm font-semibold text-white"
            >
              Exportar fragments SRT
            </h2>
            <p className="mt-1 text-[11px] text-white/55">
              Tria un subtítol d'inici i un de final per a cada tag.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Tancar exportació"
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-white/10 bg-white/[0.05] text-white/65 transition hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        <div className="transcript-scroll min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
          {selectedRanges.map(({ tag, range, hasSelection, isValid }) => {
            const taggedEntry = entries.find((entry) => entry.id === tag.entryId);
            return (
              <article
                key={tag.number}
                className="space-y-2 rounded-xl border border-white/[0.08] bg-white/[0.025] p-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <p className="text-xs font-semibold text-white">
                    Tag {tag.number}
                  </p>
                  {taggedEntry && (
                    <p className="font-mono-tech text-[10px] tabular-nums text-white/55">
                      Marcat a {taggedEntry.timestamp}
                    </p>
                  )}
                </div>
                <label className="block space-y-1">
                  <span className="text-[10px] font-medium text-white/55">
                    Inici
                  </span>
                  <select
                    value={range?.startEntryId ?? ""}
                    onChange={(event) =>
                      updateRange(tag.number, "startEntryId", event.target.value)
                    }
                    className="w-full rounded-lg border border-white/10 bg-[#111114] px-2.5 py-2 text-xs text-white outline-none focus:border-white/30"
                  >
                    <option value="">Tria el subtítol inicial</option>
                    {entries.map((entry) => (
                      <option key={entry.id} value={entry.id}>
                        {entry.timestamp} · {entry.textCa}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block space-y-1">
                  <span className="text-[10px] font-medium text-white/55">
                    Final
                  </span>
                  <select
                    value={range?.endEntryId ?? ""}
                    onChange={(event) =>
                      updateRange(tag.number, "endEntryId", event.target.value)
                    }
                    className="w-full rounded-lg border border-white/10 bg-[#111114] px-2.5 py-2 text-xs text-white outline-none focus:border-white/30"
                  >
                    <option value="">Tria el subtítol final</option>
                    {entries.map((entry) => (
                      <option key={entry.id} value={entry.id}>
                        {entry.timestamp} · {entry.textCa}
                      </option>
                    ))}
                  </select>
                </label>
                {hasSelection && !isValid && (
                  <p role="alert" className="text-[11px] text-amber-300">
                    El subtítol final ha d'anar després de l'inicial. Buida un
                    dels camps per excloure aquest tag.
                  </p>
                )}
              </article>
            );
          })}
        </div>

        <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.08] px-4 py-3">
          <p className="text-[11px] text-white/50">
            Els tags sense interval complet no s'exporten.
          </p>
          <button
            type="button"
            disabled={validRangeCount === 0 || hasInvalidRange}
            onClick={handleExport}
            className="inline-flex items-center gap-2 rounded-lg bg-white px-3 py-2 text-xs font-semibold text-black transition hover:bg-white/85 disabled:cursor-not-allowed disabled:opacity-35"
          >
            <Download className="h-3.5 w-3.5" />
            Descarregar SRT ({validRangeCount})
          </button>
        </footer>
      </section>
    </div>
  );
}
