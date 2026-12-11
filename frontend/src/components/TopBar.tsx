import type { ConnectionMode, HardwareStatus } from "../types/subtitle";

interface TopBarProps {
  hardwareStatus: HardwareStatus;
  connectionMode: ConnectionMode;
  onToggleHardwareStatus: () => void;
}

export function TopBar({
  hardwareStatus,
  connectionMode,
  onToggleHardwareStatus,
}: TopBarProps) {
  const isConnected = hardwareStatus === "connected";

  return (
    <header className="safe-top safe-x shrink-0 z-20 flex items-center justify-between gap-2 pb-2.5">
      {/* Logo i marca minimalista */}
      <div className="flex items-center gap-2.5 min-w-0">
        <div
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#111114] border border-white/10 shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]"
          aria-hidden="true"
        >
          <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none">
            <rect x="3" y="9" width="2.2" height="6" rx="1.1" fill="#71717A" />
            <rect x="7.5" y="5" width="2.2" height="14" rx="1.1" fill="#E4E4E7" />
            <rect x="12" y="3" width="2.2" height="18" rx="1.1" fill="#FFFFFF" />
            <rect x="16.5" y="7" width="2.2" height="10" rx="1.1" fill="#A1A1AA" />
          </svg>
        </div>

        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <h1 className="font-display text-[16px] font-bold tracking-tight text-white leading-none">
              SamfAINA
            </h1>
            <span className="rounded bg-white/[0.06] border border-white/10 px-1.5 py-0.5 font-mono-tech text-[9px] font-medium tracking-wider text-[#A1A1AA]">
              {connectionMode === "live" ? "LIVE" : "DEMO"}
            </span>
          </div>
          <p className="mt-0.5 text-[11px] text-[#71717A] truncate">
            Subtitulació en català
          </p>
        </div>
      </div>

      {/* Badge d'estat sobri */}
      <button
        type="button"
        onClick={onToggleHardwareStatus}
        title={
          connectionMode === "mock"
            ? "Toca per provar l'estat de connexió simulat"
            : "Estat de la connexió WebSocket amb la placa"
        }
        className={`flex shrink-0 items-center gap-2 rounded-full bg-[#111114] border px-3 py-1.5 text-[10px] sm:text-[11px] font-medium tracking-wide transition active:scale-95 touch-manipulation ${
          isConnected
            ? "border-white/12 text-white/90"
            : "border-white/10 text-[#A1A1AA]"
        }`}
      >
        <span className="relative flex h-1.5 w-1.5 shrink-0 items-center justify-center">
          {isConnected ? (
            <>
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
              <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-emerald-400" />
            </>
          ) : (
            <span className="inline-flex h-1.5 w-1.5 rounded-full bg-amber-400 animate-pulse" />
          )}
        </span>
        <span className="whitespace-nowrap">
          {isConnected ? "CÀMERA CONNECTADA · EN DIRECTE" : "CERCANT PLACA..."}
        </span>
      </button>
    </header>
  );
}
