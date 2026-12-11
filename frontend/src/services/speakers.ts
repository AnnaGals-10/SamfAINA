/** Colors dels subtítols per persona (diarització). Sense persona: blanc. */
const SPEAKER_COLORS = ["#FDE68A", "#93C5FD", "#86EFAC", "#F9A8D4", "#C4B5FD", "#FDBA74"];

export function speakerColor(speaker?: number | null): string | undefined {
  if (!speaker) return undefined;
  return SPEAKER_COLORS[(speaker - 1) % SPEAKER_COLORS.length];
}

export function speakerLabel(speaker?: number | null): string | undefined {
  return speaker ? `Persona ${speaker}` : undefined;
}
