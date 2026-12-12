export type HardwareStatus = "connected" | "searching";

export type ConnectionMode = "mock" | "live";

export type CatalanDialect = "central" | "nord-occidental" | "valencia" | "balear";

export interface BilingualPhrase {
  textCa: string;
  textEs: string;
}

export interface TranscriptEntry {
  id: string;
  timestamp: string;
  startSeconds: number;
  endSeconds: number;
  textCa: string;
  textEs?: string;
  speaker?: string;
  /** 1, 2, 3... qui parla (diarització al servidor) */
  speakerId?: number;
  /** Idioma original de qui parla: es, en o ca */
  lang?: string;
  createdAtMs: number;
}

export interface TranscriptTag {
  number: number;
  entryId: string;
}

export interface LiveCaptionState {
  wordsCa: string[];
  activeWordIndex: number;
  wordsEs: string[];
  activeWordIndexEs: number;
  timestamp: string;
  startSeconds: number;
  /** Qui parla (si el servidor té DIARIZATION=true) */
  speaker?: number;
  /** Nom de qui parla, si es va registrar amb nom */
  speakerName?: string;
}

export interface HardwareSettings {
  connectionMode: ConnectionMode;
  boardHost: string;
  cameraSource: string;
  resolution: "1080p · 60fps" | "720p · 30fps";
  dialect: CatalanDialect;
  dubbingEnabled: boolean;
  autoScroll: boolean;
  /** Rètols de context (lower thirds) generats per ALIA-40b */
  contextCardsEnabled: boolean;
}

/** Rètol de context: "Nom · descripció" sobre els subtítols */
export interface ContextCardState {
  id: number;
  nom: string;
  descripcio: string;
  /** false mentre fa l'animació de sortida */
  visible: boolean;
}
