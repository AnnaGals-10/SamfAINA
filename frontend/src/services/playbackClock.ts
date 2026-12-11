/**
 * Rellotge compartit entre el reproductor i els subtítols: retorna l'hora UNIX
 * (segons) del contingut que s'està veient, o null si encara no se sap.
 * El reproductor HLS (VideoStage) el registra; useStreamSession el consulta.
 */
type ClockSource = () => number | null;

let source: ClockSource = () => null;

export function setPlayingTimeSource(fn: ClockSource | null): void {
  source = fn ?? (() => null);
}

export function getPlayingTime(): number | null {
  return source();
}
