import { useEffect, useRef, useState } from "react";
import { Copy, Sparkles, X } from "lucide-react";
import { getHttpBaseUrl } from "../services/streamService";
import type { TranscriptEntry } from "../types/subtitle";

interface SummaryModalProps {
  boardHost: string;
  /** Frases del Registre: el resum és només d'aquestes */
  entries: TranscriptEntry[];
  onClose: () => void;
}

interface SummaryResult {
  title: string;
  points: string[];
  phrases: number;
  latency: number;
}

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "done"; result: SummaryResult };

/** Resum en català (títol + punts) del que s'ha dit, fet per ALIA-40b a la placa. */
export function SummaryModal({ boardHost, entries, onClose }: SummaryModalProps) {
  const [state, setState] = useState<State>({ kind: "loading" });
  const [copied, setCopied] = useState(false);
  const [attempt, setAttempt] = useState(0);
  // Les frases del moment d'obrir (o de tornar-ho a provar), no cada vegada que n'arriba una
  const entriesRef = useRef(entries);
  entriesRef.current = entries;

  useEffect(() => {
    let cancelled = false;
    setState({ kind: "loading" });
    (async () => {
      try {
        const phrases = entriesRef.current.map((e) => ({ text: e.textCa, speaker: e.speaker ?? null }));
        const res = await fetch(`${getHttpBaseUrl(boardHost)}/api/summary`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ phrases }),
        });
        const body = await res.json();
        if (cancelled) return;
        setState(
          res.ok
            ? { kind: "done", result: body as SummaryResult }
            : { kind: "error", message: body.detail ?? "Error, torna-ho a provar" }
        );
      } catch {
        if (!cancelled) {
          setState({ kind: "error", message: "No s'ha pogut connectar amb la placa" });
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [boardHost, attempt]);

  const handleCopy = async () => {
    if (state.kind !== "done") return;
    const { title, points } = state.result;
    const text = `${title}\n\n${points.map((p) => `- ${p}`).join("\n")}`;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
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
        aria-labelledby="summary-title"
        className="studio-card flex max-h-[85dvh] w-full max-w-[480px] flex-col overflow-hidden rounded-2xl"
      >
        <header className="flex items-center justify-between border-b border-white/[0.08] px-4 py-3">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-white/70" />
            <h2 id="summary-title" className="font-display text-sm font-semibold text-white">
              Resum de la conversa
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Tancar resum"
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-white/10 bg-white/[0.05] text-white/65 transition hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        <div className="min-h-[140px] flex-1 overflow-y-auto p-4" role="status">
          {state.kind === "loading" && (
            <div className="flex h-full min-h-[120px] flex-col items-center justify-center gap-2 text-center">
              <Sparkles className="h-5 w-5 animate-pulse text-white/70" />
              <p className="text-xs text-white/65">ALIA està resumint la conversa...</p>
            </div>
          )}
          {state.kind === "error" && (
            <div className="flex h-full min-h-[120px] flex-col items-center justify-center gap-3 text-center">
              <p className="text-xs text-amber-300">{state.message}</p>
              <button
                type="button"
                onClick={() => setAttempt((n) => n + 1)}
                className="rounded-lg border border-white/10 bg-white/[0.05] px-3 py-1.5 text-[11px] font-medium text-white/85 transition hover:bg-white/[0.1]"
              >
                Torna-ho a provar
              </button>
            </div>
          )}
          {state.kind === "done" && (
            <div className="space-y-3">
              <h3 className="font-display text-base font-semibold leading-snug text-white">
                {state.result.title}
              </h3>
              <ul className="space-y-2">
                {state.result.points.map((point, i) => (
                  <li key={i} className="flex gap-2 text-[13px] leading-relaxed text-white/85">
                    <span className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-white/50" />
                    <span>{point}</span>
                  </li>
                ))}
              </ul>
              <p className="font-mono-tech text-[10px] text-white/40">
                {state.result.phrases} frases · ALIA-40b · {state.result.latency} s
              </p>
            </div>
          )}
        </div>

        <footer className="flex items-center justify-end gap-2 border-t border-white/[0.08] px-4 py-3">
          <button
            type="button"
            onClick={handleCopy}
            disabled={state.kind !== "done"}
            className="inline-flex items-center gap-2 rounded-lg bg-white px-3 py-2 text-xs font-semibold text-black transition hover:bg-white/85 disabled:cursor-not-allowed disabled:opacity-35"
          >
            <Copy className="h-3.5 w-3.5" />
            {copied ? "Copiat!" : "Copiar"}
          </button>
        </footer>
      </section>
    </div>
  );
}
