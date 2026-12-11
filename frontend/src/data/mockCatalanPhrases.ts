import type { BilingualPhrase, TranscriptEntry } from "../types/subtitle";

export const INITIAL_TRANSCRIPT_HISTORY: TranscriptEntry[] = [
  {
    id: "init-1",
    timestamp: "00:04",
    startSeconds: 4,
    endSeconds: 10,
    speaker: "Ponent 1",
    textCa:
      "Bona tarda a tothom, avui presentem el sistema de subtitulació en català en temps real.",
    textEs:
      "Buenas tardes a todos, hoy presentamos el sistema de subtitulación en catalán en tiempo real.",
    createdAtMs: Date.now() - 4000,
  },
  {
    id: "init-2",
    timestamp: "00:12",
    startSeconds: 12,
    endSeconds: 18,
    speaker: "Ponent 1",
    textCa:
      "La càmera connectada a la placa captura el vídeo i l'àudio amb una latència mínima.",
    textEs:
      "La cámara conectada a la placa captura el vídeo y el audio con una latencia mínima.",
    createdAtMs: Date.now() - 1500,
  },
];

export const MOCK_CATALAN_STREAM_PHRASES: BilingualPhrase[] = [
  {
    textCa:
      "Aquesta tecnologia permet que qualsevol acte públic sigui accessible en català des del primer segon.",
    textEs:
      "Esta tecnología permite que cualquier acto público sea accesible en catalán desde el primer segundo.",
  },
  {
    textCa:
      "Cada paraula que pronunciem apareix sincronitzada sobre el vídeo amb alta llegibilitat i contrast.",
    textEs:
      "Cada palabra que pronunciamos aparece sincronizada sobre el vídeo con alta legibilidad y contraste.",
  },
  {
    textCa:
      "Volem impulsar l'ús quotidià del català en conferències, aules universitàries i contingut digital.",
    textEs:
      "Queremos impulsar el uso cotidiano del catalán en conferencias, aulas universitarias y contenido digital.",
  },
  {
    textCa:
      "El processament de veu reconeix expressions naturals i s'adapta a les diferents variants del territori.",
    textEs:
      "El procesamiento de voz reconoce expresiones naturales y se adapta a las diferentes variantes del territorio.",
  },
  {
    textCa:
      "Si necessiteu guardar l'acta de la xerrada, podeu copiar el text o exportar-lo directament en format SRT.",
    textEs:
      "Si necesitáis guardar el acta de la charla, podéis copiar el texto o exportarlo directamente en formato SRT.",
  },
  {
    textCa:
      "Tot funciona des d'una interfície lleugera pensada per consultar-la còmodament amb una sola mà.",
    textEs:
      "Todo funciona desde una interfaz ligera pensada para consultarla cómodamente con una sola mano.",
  },
];
