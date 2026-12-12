import { useEffect, useState } from "react";
import {
  Camera,
  Cpu,
  Languages,
  Mic,
  RefreshCw,
  Users,
  Volume2,
  Wifi,
  X,
} from "lucide-react";
import {
  getCameraStreamUrl,
  getHttpBaseUrl,
  getTranscriptionWebSocketUrl,
} from "../services/streamService";
import type {
  CatalanDialect,
  ConnectionMode,
  HardwareSettings,
  HardwareStatus,
} from "../types/subtitle";

interface SettingsModalProps {
  isOpen: boolean;
  hardwareStatus: HardwareStatus;
  settings: HardwareSettings;
  onClose: () => void;
  onToggleHardwareStatus: () => void;
  onUpdateSettings: (patch: Partial<HardwareSettings>) => void;
}

const DIALECT_OPTIONS: { value: CatalanDialect; label: string }[] = [
  { value: "central", label: "Català central" },
  { value: "nord-occidental", label: "Nord-occidental" },
  { value: "valencia", label: "Valencià" },
  { value: "balear", label: "Balear" },
];

const SOURCE_LANG_OPTIONS: { value: string; label: string }[] = [
  { value: "auto", label: "Automàtic" },
  { value: "es", label: "Castellà" },
  { value: "en", label: "Anglès" },
];

/** Idioma de qui parla (el servidor el fa servir per a Whisper i la traducció). */
function SourceLangSelector({ boardHost }: { boardHost: string }) {
  const [lang, setLang] = useState<string | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    fetch(`${getHttpBaseUrl(boardHost)}/api/source-lang`)
      .then((res) => res.json())
      .then((body) => setLang(body.lang))
      .catch(() => setError(true));
  }, [boardHost]);

  const choose = async (value: string) => {
    const previous = lang;
    setLang(value);
    setError(false);
    try {
      const res = await fetch(`${getHttpBaseUrl(boardHost)}/api/source-lang`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lang: value }),
      });
      if (!res.ok) throw new Error();
    } catch {
      setLang(previous);
      setError(true);
    }
  };

  return (
    <div className="space-y-2 rounded-xl bg-white/[0.02] border border-white/[0.08] p-3">
      <div className="flex items-center gap-2.5">
        <Languages className="h-4 w-4 shrink-0 text-[#A1A1AA]" />
        <div className="min-w-0">
          <p className="text-xs font-medium text-white">Idioma de qui parla</p>
          <p className="text-[11px] text-[#71717A]" role="status">
            {error
              ? "No s'ha pogut connectar amb la placa"
              : "Automàtic detecta castellà, anglès o català"}
          </p>
        </div>
      </div>
      <div className="grid grid-cols-3 gap-1.5">
        {SOURCE_LANG_OPTIONS.map((option) => (
          <button
            key={option.value}
            type="button"
            onClick={() => choose(option.value)}
            aria-pressed={lang === option.value}
            className={`rounded-lg border px-2 py-1.5 text-[11px] font-medium transition active:scale-95 ${
              lang === option.value
                ? "bg-white text-black border-white"
                : "bg-white/[0.05] border-white/10 text-white/85 hover:bg-white/[0.1]"
            }`}
          >
            {option.label}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Botó que buida el registre de persones (diarització) del servidor. */
function ResetSpeakersButton({ boardHost }: { boardHost: string }) {
  const [state, setState] = useState<"idle" | "busy" | "ok" | "error">("idle");

  const reset = async () => {
    setState("busy");
    try {
      const res = await fetch(
        `${getHttpBaseUrl(boardHost)}/api/reset-speakers`,
        {
          method: "POST",
        },
      );
      setState(res.ok ? "ok" : "error");
    } catch {
      setState("error");
    }
    window.setTimeout(() => setState("idle"), 2500);
  };

  const label =
    state === "busy"
      ? "Reiniciant..."
      : state === "ok"
        ? "Fet! Tornem a Persona 1"
        : state === "error"
          ? "Error, torna-ho a provar"
          : "Reiniciar";

  return (
    <div className="flex items-center justify-between gap-3 rounded-xl bg-white/[0.02] border border-white/[0.08] p-3">
      <div className="flex items-center gap-2.5 min-w-0">
        <Users className="h-4 w-4 shrink-0 text-[#A1A1AA]" />
        <div className="min-w-0">
          <p className="text-xs font-medium text-white">Registre de persones</p>
          <p className="text-[11px] text-[#71717A]">
            Oblida les veus i torna a començar per la Persona 1
          </p>
        </div>
      </div>
      <button
        type="button"
        onClick={reset}
        disabled={state === "busy"}
        className={`flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium transition active:scale-95 ${
          state === "ok"
            ? "bg-emerald-500/15 border-emerald-400/40 text-emerald-300"
            : state === "error"
              ? "bg-red-500/15 border-red-400/40 text-red-300"
              : "bg-white/[0.05] border-white/10 text-white/90 hover:bg-white/[0.1]"
        }`}
      >
        <RefreshCw
          className={`h-3 w-3 ${state === "busy" ? "animate-spin" : ""}`}
        />
        <span>{label}</span>
      </button>
    </div>
  );
}

/** Registra la veu d'una persona (parla sola uns 6 s) perquè la diarització la reconegui. */
function EnrollSpeakerButton({ boardHost }: { boardHost: string }) {
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [message, setMessage] = useState(
    "Escriu el nom, prem Registrar i parla uns 10 segons",
  );

  const enroll = async () => {
    setBusy(true);
    setMessage("Parla tu sol, a prop del micro, uns 10 segons...");
    try {
      const res = await fetch(
        `${getHttpBaseUrl(boardHost)}/api/enroll-speaker`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: name.trim() || null }),
        },
      );
      const body = await res.json();
      setMessage(
        res.ok
          ? `Fet! ${body.name ?? `Ets la Persona ${body.speaker}`} (${body.people} en total)`
          : (body.detail ?? "Error, torna-ho a provar"),
      );
      if (res.ok) setName("");
    } catch {
      setMessage("Error, torna-ho a provar");
    }
    setBusy(false);
  };

  return (
    <div className="rounded-xl bg-white/[0.02] border border-white/[0.08] p-3 space-y-2.5">
      <div className="flex items-center gap-2.5 min-w-0">
        <Mic className="h-4 w-4 shrink-0 text-[#A1A1AA]" />
        <div className="min-w-0">
          <p className="text-xs font-medium text-white">Registrar una veu</p>
          <p className="text-[11px] text-[#71717A]" role="status">
            {message}
          </p>
        </div>
      </div>
      <div className="flex items-center gap-2">
        <input
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !busy) enroll();
          }}
          maxLength={24}
          placeholder="Nom (p. ex. Anna)"
          aria-label="Nom de la persona"
          disabled={busy}
          className="min-w-0 flex-1 rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1.5 text-xs text-white placeholder:text-[#52525B] outline-none focus:border-white/25"
        />
        <button
          type="button"
          onClick={enroll}
          disabled={busy}
          className="flex shrink-0 items-center gap-1.5 rounded-lg border bg-white/[0.05] border-white/10 px-2.5 py-1.5 text-[11px] font-medium text-white/90 hover:bg-white/[0.1] transition active:scale-95"
        >
          <Mic
            className={`h-3 w-3 ${busy ? "animate-pulse text-red-400" : ""}`}
          />
          <span>{busy ? "Escoltant..." : "Registrar"}</span>
        </button>
      </div>
    </div>
  );
}

export function SettingsModal({
  isOpen,
  hardwareStatus,
  settings,
  onClose,
  onToggleHardwareStatus,
  onUpdateSettings,
}: SettingsModalProps) {
  if (!isOpen) return null;

  const isConnected = hardwareStatus === "connected";
  const isMock = settings.connectionMode === "mock";

  return (
    <div
      className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/75 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="settings-modal-title"
      onClick={onClose}
    >
      <div
        className="studio-card animate-sheet-up w-full max-w-[460px] rounded-t-[24px] sm:rounded-[20px] px-5 pt-3 pb-[max(20px,env(safe-area-inset-bottom))] max-h-[88dvh] overflow-y-auto transcript-scroll"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mx-auto mb-3 h-1 w-10 rounded-full bg-white/15 sm:hidden" />

        {/* Capçalera */}
        <div className="flex items-center justify-between gap-3 pb-4 border-b border-white/[0.08]">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-white/[0.06] border border-white/10 text-white/90">
              <Cpu className="h-4 w-4" />
            </div>
            <div>
              <h2
                id="settings-modal-title"
                className="font-display text-sm font-bold text-white"
              >
                Connexió i configuració
              </h2>
              <p className="text-[11px] text-[#71717A]">
                Origen del senyal de vídeo i subtítols
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Tancar ajustos"
            className="flex h-8 w-8 items-center justify-center rounded-lg bg-white/[0.05] border border-white/10 text-[#A1A1AA] hover:text-white transition active:scale-95"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-4">
          {/* Selector de mode: Simulació vs Backend real */}
          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-white/90">
              Font de dades
            </span>
            <div className="grid grid-cols-2 gap-2 rounded-xl bg-[#09090B] border border-white/10 p-1">
              {(
                [
                  { value: "mock", label: "Simulació (Demo)" },
                  { value: "live", label: "Backend real" },
                ] as { value: ConnectionMode; label: string }[]
              ).map((mode) => {
                const active = settings.connectionMode === mode.value;
                return (
                  <button
                    key={mode.value}
                    type="button"
                    onClick={() =>
                      onUpdateSettings({ connectionMode: mode.value })
                    }
                    className={`rounded-lg py-2 text-xs font-medium transition ${
                      active
                        ? "bg-white text-[#050505]"
                        : "text-[#A1A1AA] hover:text-white"
                    }`}
                  >
                    {mode.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Estat de connexió */}
          <div className="flex items-center justify-between gap-3 rounded-xl bg-white/[0.02] border border-white/[0.08] p-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <Wifi
                className={`h-4 w-4 shrink-0 ${
                  isConnected ? "text-emerald-400" : "text-amber-400"
                }`}
              />
              <div className="min-w-0">
                <p className="text-xs font-medium text-white">
                  {isConnected ? "Connectat" : "Cercant connexió..."}
                </p>
                <p className="text-[11px] text-[#71717A] truncate">
                  {isMock
                    ? "Mode demo local actiu"
                    : getTranscriptionWebSocketUrl(settings.boardHost)}
                </p>
              </div>
            </div>

            {isMock && (
              <button
                type="button"
                onClick={onToggleHardwareStatus}
                className="flex shrink-0 items-center gap-1.5 rounded-lg bg-white/[0.05] border border-white/10 px-2.5 py-1.5 text-[11px] font-medium text-white/90 hover:bg-white/[0.1] transition active:scale-95"
              >
                <RefreshCw className="h-3 w-3" />
                <span>{isConnected ? "Simular tall" : "Connectar"}</span>
              </button>
            )}
          </div>

          {/* Reiniciar persones (diarització) */}
          {!isMock && <SourceLangSelector boardHost={settings.boardHost} />}
          {!isMock && <EnrollSpeakerButton boardHost={settings.boardHost} />}
          {!isMock && <ResetSpeakersButton boardHost={settings.boardHost} />}

          {/* Host / IP del backend */}
          <div className="space-y-1.5">
            <label
              htmlFor="board-host-input"
              className="block text-xs font-medium text-white/90"
            >
              Adreça del servidor / placa (FastAPI)
            </label>
            <input
              id="board-host-input"
              type="text"
              value={settings.boardHost}
              onChange={(e) => onUpdateSettings({ boardHost: e.target.value })}
              placeholder="127.0.0.1:8000"
              className="w-full rounded-xl bg-[#09090B] border border-white/10 px-3 py-2 font-mono-tech text-xs text-white placeholder-[#71717A] focus:border-white/30 focus:outline-none transition"
            />
            <p className="font-mono-tech text-[10px] text-[#71717A] truncate">
              Vídeo: {getCameraStreamUrl(settings.boardHost)}
            </p>
          </div>

          {/* Càmera i resolució */}
          <div className="grid grid-cols-2 gap-2.5">
            <div className="space-y-1.5">
              <label
                htmlFor="camera-source-select"
                className="flex items-center gap-1.5 text-xs font-medium text-white/90"
              >
                <Camera className="h-3.5 w-3.5 text-[#71717A]" />
                <span>Càmera</span>
              </label>
              <select
                id="camera-source-select"
                value={settings.cameraSource}
                onChange={(e) =>
                  onUpdateSettings({ cameraSource: e.target.value })
                }
                className="w-full rounded-xl bg-[#09090B] border border-white/10 px-3 py-2 font-mono-tech text-xs text-white focus:border-white/30 focus:outline-none"
              >
                <option value="CAM-01">CAM-01 · USB</option>
                <option value="CAM-02">CAM-02 · HDMI</option>
              </select>
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="resolution-select"
                className="block text-xs font-medium text-white/90"
              >
                Resolució
              </label>
              <select
                id="resolution-select"
                value={settings.resolution}
                onChange={(e) =>
                  onUpdateSettings({
                    resolution: e.target
                      .value as HardwareSettings["resolution"],
                  })
                }
                className="w-full rounded-xl bg-[#09090B] border border-white/10 px-3 py-2 font-mono-tech text-xs text-white focus:border-white/30 focus:outline-none"
              >
                <option value="1080p · 60fps">1080p · 60fps</option>
                <option value="720p · 30fps">720p · 30fps</option>
              </select>
            </div>
          </div>

          {/* Variant dialectal */}
          <div className="space-y-2">
            <div className="flex items-center gap-1.5">
              <Volume2 className="h-3.5 w-3.5 text-[#A1A1AA]" />
              <span className="text-xs font-medium text-white/90">
                Varietat del català (Matxa TTS)
              </span>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {DIALECT_OPTIONS.map((option) => {
                const active = settings.dialect === option.value;
                return (
                  <button
                    key={option.value}
                    type="button"
                    onClick={() => onUpdateSettings({ dialect: option.value })}
                    className={`rounded-xl px-3 py-2 text-xs font-medium border transition ${
                      active
                        ? "bg-white/12 border-white/35 text-white"
                        : "bg-[#09090B] border-white/10 text-[#A1A1AA] hover:text-white"
                    }`}
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Doblatge i scroll automàtic */}
          <div className="space-y-2">
            <label className="flex items-center justify-between gap-3 rounded-xl bg-white/[0.02] border border-white/[0.08] p-3 cursor-pointer">
              <div>
                <p className="text-xs font-medium text-white">
                  Doblatge en àudio (Matxa TTS)
                </p>
                <p className="text-[11px] text-[#71717A]">
                  Veu en català sincronitzada amb el vídeo
                </p>
              </div>
              <input
                type="checkbox"
                checked={settings.dubbingEnabled}
                onChange={(e) =>
                  onUpdateSettings({ dubbingEnabled: e.target.checked })
                }
                className="h-4 w-4 rounded accent-white cursor-pointer"
              />
            </label>

            <label className="flex items-center justify-between gap-3 rounded-xl bg-white/[0.02] border border-white/[0.08] p-3 cursor-pointer">
              <div>
                <p className="text-xs font-medium text-white">
                  Rètols de context (ALIA-40b)
                </p>
                <p className="text-[11px] text-[#71717A]">
                  Qui és qui: persones, llocs i entitats poc coneguts
                </p>
              </div>
              <input
                type="checkbox"
                checked={settings.contextCardsEnabled}
                onChange={(e) =>
                  onUpdateSettings({ contextCardsEnabled: e.target.checked })
                }
                className="h-4 w-4 rounded accent-white cursor-pointer"
              />
            </label>

            <label className="flex items-center justify-between gap-3 rounded-xl bg-white/[0.02] border border-white/[0.08] p-3 cursor-pointer">
              <div>
                <p className="text-xs font-medium text-white">
                  Scroll automàtic del registre
                </p>
                <p className="text-[11px] text-[#71717A]">
                  Desplaça el llistat quan arriben noves frases
                </p>
              </div>
              <input
                type="checkbox"
                checked={settings.autoScroll}
                onChange={(e) =>
                  onUpdateSettings({ autoScroll: e.target.checked })
                }
                className="h-4 w-4 rounded accent-white cursor-pointer"
              />
            </label>
          </div>
        </div>

        <button
          type="button"
          onClick={onClose}
          className="mt-5 w-full rounded-xl bg-white py-2.5 font-display text-xs font-bold text-[#050505] hover:bg-white/90 transition active:scale-[0.98]"
        >
          Desar i tancar
        </button>
      </div>
    </div>
  );
}
