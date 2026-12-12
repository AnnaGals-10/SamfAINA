# Guia del codi propi de SamfAINA

## Abast i objectiu

Aquesta guia explica l'arquitectura i els fitxers propis de SamfAINA que hi ha
en aquesta còpia del repositori. No intenta descriure línia per línia les
biblioteques de tercers, els fitxers compilats ni els fitxers de dependències.
La branca local no s'ha actualitzat amb els canvis recents de `origin/main`;
per tant, la guia correspon al codi present al workspace i no inclou funcionalitats
que només hi hagi a la branca remota.

El projecte és una aplicació de subtitulació i doblatge en català. La càmera i el
micròfon es connecten a un servidor Python (pensat per a Arduino UNO Q). El
servidor detecta frases, demana transcripció, traducció i veu a l'API d'AINA i
envia els resultats al navegador. El frontend React mostra el vídeo i els
subtítols i permet revisar o exportar la transcripció.

## Visió general: què passa quan algú parla

```text
Webcam
  └─ ffmpeg → CameraReader → buffer circular amb retard
                              ├─ /video (MJPEG)
                              └─ HlsMuxer → HLS (vídeo + pista d'àudio)

Micròfon
  └─ ffmpeg → AudioCapture → VadChunker → cua d'àudio de TranslationPipeline
                                             ├─ Whisper: veu → text en castellà
                                             ├─ SalamandraTA / ALIA: castellà → català
                                             └─ Matxa TTS: català → veu
                                                    └─ FastAPI /ws
                                                           └─ React: vídeo,
                                                              subtítols i registre
```

1. `AudioCapture` obre el dispositiu d'àudio amb `ffmpeg` i converteix el senyal
   a PCM mono de 16 kHz.
2. `VadChunker` mesura l'energia de l'àudio en blocs de 20 ms i identifica
   l'inici i el final de cada frase. També pot crear captures parcials mentre
   la persona encara parla.
3. `TranslationPipeline` processa les frases finals per ordre. Whisper les
   transcriu, el model de traducció les passa al català i Matxa pot sintetitzar
   el doblatge.
4. El servidor envia els resultats als clients connectats amb WebSocket. Un
   missatge parcial i el missatge final d'una mateixa frase comparteixen ID, de
   manera que el frontend pot substituir la frase provisional.
5. El navegador mostra el text i, segons el mode de vídeo, reprodueix l'àudio
   separat o el rep dins del flux HLS. El retard del vídeo dona temps al
   pipeline per preparar subtítols i doblatge.

## Mapa del repositori

| Ruta | Responsabilitat |
| --- | --- |
| `config.py`, `.env.example` | Configuració central i valors ajustables per entorn. |
| `ai_pipeline/` | Captura lògica de frases, clients d'IA, traducció, doblatge i diarització. |
| `server/` | Servidor FastAPI, captura de dispositius, vídeo retardat, HLS i WebSocket. |
| `frontend/src/` | Aplicació mòbil React/TypeScript actual. |
| `frontend/*.html`, `frontend/*.js` | Clients anteriors senzills: clàssic MJPEG i HLS. |
| `frontend/styles.css` | Estils dels clients HTML senzills. |
| `mobile-preview.html` | Prototip visual estàtic; no és l'aplicació connectada al servidor. |
| `docs/pitch.md` | Pitch, cost estimat i checklist de demostració. |
| `requirements.txt`, `frontend/package.json` | Dependències de Python i scripts/dependències de frontend. |

## Configuració i arrencada

### `config.py`

Llegeix les variables d'entorn (inclòs `.env`) una vegada i crea l'objecte
immutable `settings`. El codi del servidor i del pipeline consulta aquest objecte
en lloc de llegir variables disperses.

- `AinaConfig` conté API key, URL, noms de models, formats, accent i límits de
  temps/quota. `validate()` atura l'inici del client AINA si falta la clau o URL.
- `Settings` agrupa ajustos de maquinari, servidor, detecció de veu,
  sincronització, HLS i diarització.
- `_get_bool()` interpreta valors textuals com `true` o `1`.
- `_default_camera()` intenta trobar una ruta estable de càmera Linux; si no,
  assumeix `/dev/video0`.
- `resolve_matxa_voice()` converteix l'accent escollit en una veu de Matxa o
  accepta directament un identificador de veu vàlid.

### `.env.example`

És una plantilla, no s'ha d'utilitzar per guardar una clau real. Es copia a
`.env` i els grups de variables configuren:

- API i models AINA: `AINA_API_KEY`, `AINA_BASE_URL` i models Whisper,
  SalamandraTA, ALIA i Matxa.
- Captura: `CAMERA_DEVICE`, `VIDEO_SIZE`, `VIDEO_FRAMERATE`, `MIC_DEVICE` i
  `AUDIO_SAMPLE_RATE`.
- Segmentació: llindars de soroll, durada mínima/màxima de frase i freqüència
  dels parcials.
- Sincronització: `VIDEO_DELAY_SECONDS`, `SYNC_SUBTITLES` i `SYNC_OFFSET_SECONDS`.
- HLS: activació, mida, fotogrames per segon, bitrate, durada dels segments,
  accent i ajust de durada del doblatge.
- Diarització: activació, model local i llindars per assignar parlants.

No s'han d'incloure secrets en Git. `.gitignore` exclou `.env`, entorns virtuals,
models locals i diversos fitxers temporals.

### Dependències i ordres

- `requirements.txt` declara FastAPI/Uvicorn, httpx, qrcode i llibreries per
  tractament d'àudio. `ffmpeg` és una dependència del sistema, no de pip.
- `frontend/package.json` defineix `dev`, `build`, `preview` i `typecheck`.
  `npm run build` executa primer el compilador TypeScript i després Vite.
- `frontend/package-lock.json` fixa les versions resoltes per npm; no conté
  lògica pròpia de l'aplicació.
- `frontend/tsconfig.json` activa TypeScript estricte, comprovacions de codi no
  utilitzat i JSX de React.

## Backend: `server/`

### `server/main.py`

És el punt d'entrada FastAPI. Crea el buffer de vídeo, el gestor de clients
WebSocket i el pipeline. El `lifespan` arrenca i atura els recursos de llarga
durada: càmera, micròfon, pipeline i, si està activat, multiplexor HLS.

`ConnectionManager` registra els dispositius connectats i les seves preferències
d'accent/doblatge. Quan arriba un subtítol, construeix un missatge JSON amb
textos, timestamps, ID, indicador final/parcial, parlant i àudio adequat per a
l'accent de cada client.

`on_pipeline_result()` gestiona la sincronització. En el mode normal espera fins
que el vídeo retardat arriba a l'instant de la frase. En HLS pot afegir el
doblatge a la pista d'àudio del multiplexor. Si el resultat arriba tard,
s'envia tan aviat com es pot.

Rutes importants:

- `/`: serveix l'aplicació React compilada si existeix `frontend/dist`; altrament
  selecciona `hls.html` o `classic.html`.
- `/health`: estat, retard, HLS, clients, càmera, micròfon i identificador del
  build.
- `/video` i `/stream`: vídeo MJPEG retardat o sense retard.
- `/hls` i `/hls/{name}`: pàgina i segments HLS.
- `/ws`: WebSocket de subtítols i preferències.
- `/api/test-subtitle`, `/api/test-audio`: proves sense flux habitual de micro.
- `/api/reset-speakers`: esborra les empremtes de parlant en memòria.
- `/qr`: genera el QR de la URL local del servidor.

### `server/video_stream.py`

`CameraReader` executa un únic procés `ffmpeg` i separa els fotogrames JPEG pels
marcadors d'inici/final. `DelayedVideoBuffer` desa cada fotograma amb el seu
instant monotònic i permet a diversos clients llegir el mateix vídeo retardat.
`mjpeg_generator()` converteix els fotogrames en una resposta multipart que
funciona com a flux MJPEG al navegador.

### `server/audio_capture.py`

`AudioCapture` executa `ffmpeg` contra el dispositiu ALSA, llegeix blocs de la
mida que espera el VAD i envia cada frase a la funció asíncrona que li han
passat (`pipeline.enqueue_audio`). Si el procés del micro s'atura, intenta
obrir-lo de nou. `stop()` atura la captura.

### `server/hls.py`

`HlsMuxer` combina fotogrames del buffer i àudio PCM en una única sortida HLS
codificada. L'àudio generat per Matxa es descodifica a PCM, es neteja de silencis
i s'ubica a la línia temporal de la frase. `fit_duration()` pot accelerar o
alenteix l'àudio amb WSOLA per aproximar-lo a la durada de la frase original.
Dos bucles escriuen els fluxos de vídeo i àudio al procés `ffmpeg`; el servidor
exposa la llista `.m3u8` i els segments `.ts`.

## Pipeline d'IA: `ai_pipeline/`

### `ai_pipeline/audio_vad.py`

Defineix `AudioChunk`, el paquet amb bytes WAV, hora d'inici/final, identificador
de frase i booleà `final`. `rms()` calcula el volum d'un bloc PCM, `pcm_to_wav()`
afegeix la capçalera WAV i `VadChunker.push_pcm()` manté l'estat per detectar
veu, silenci, preroll, tancament de frase i emissions parcials.

### `ai_pipeline/pipeline.py`

`TranslationPipeline` desacobla captura i crides de xarxa amb dues cues:

- La cua d'àudio processa frases finals en ordre.
- La cua de sortida manté l'ordre dels resultats mentre es genera el doblatge.

Els parcials només es processen quan no hi ha una feina de prioritat superior;
no es guarden com a frases definitives. Els finals antics es descarten per no
mostrar traduccions obsoletes. El pipeline també filtra algunes al·lucinacions
comunes de Whisper, pot demanar diarització en paral·lel i genera àudio només
per als accents que estan sent utilitzats.

### `ai_pipeline/aina_client.py`

`AinaClient` és el client HTTP asíncron d'AINA. `transcribe()` crida
`/audio/transcriptions`, `translate()` crida `/chat/completions` i
`synthesize()` crida `/audio/speech`. La traducció prova primer SalamandraTA i,
si falla (excepte quan la quota respon 429), passa temporalment a ALIA. El client
aplica límits de crides per minut, una pausa després del 429 i timeouts curts.
`describe_error()` evita imprimir capçaleres que puguin exposar la clau.

### `ai_pipeline/audio_dsp.py`

Conté operacions en memòria per evitar arrencar `ffmpeg` repetidament:
descodificació i conversió a PCM mono, conversió WAV a OGG per reduir la mida de
la pujada a Whisper i `time_stretch_pcm16()` per canviar la durada sense
modificar gaire el to.

### `ai_pipeline/diarization.py`

`SpeakerTracker` utilitza `sherpa_onnx` per crear un vector d'empremta de veu per
frase i compara els vectors amb similitud cosinus. Si una veu s'assembla a una
persona coneguda, actualitza el seu centre; si no, assigna una persona nova fins
al límit configurat. S'executa en fil separat i es pot reiniciar amb `reset()`.
La funció està desactivada per defecte a la configuració.

### `ai_pipeline/local_fallback.py`

És la carcassa prevista per al Pla B amb Whisper local. El codi de càrrega de
`faster-whisper` encara és un `TODO` i `load()`/`transcribe()` aixequen
`NotImplementedError`. Per tant, activar `USE_LOCAL_WHISPER` no és avui una ruta
alternativa funcional fins que s'implementi i instal·li aquesta dependència.

### `ai_pipeline/__init__.py` i `server/__init__.py`

Fitxers de paquet Python; permeten importar els mòduls amb noms com
`ai_pipeline.pipeline` i `server.main`.

## Frontend actual: `frontend/src/`

### Arrencada i composició

- `main.tsx` importa els estils i munta l'`App` de React dins `#root`.
- `App.tsx` manté l'estat global de la pantalla: configuració de connexió,
  historial, subtítol en curs, modal, pantalla completa, tags i missatges
  temporals. Connecta `useServerConfig`, `useStreamSession` i els components.
  També copia/exporta la transcripció i gestiona els tags `Tag 1`, `Tag 2`, etc.
- `vite-env.d.ts` carrega les declaracions de tipus que proporciona Vite.

### Connexió i dades

#### `hooks/useStreamSession.ts`

És el controlador de les dades de sessió. En mode `mock`, revela les frases
fictícies paraula a paraula i crea entrades d'historial. En mode `live`, obre
`/ws`, envia preferències i interpreta missatges JSON. Manté el subtítol parcial
separat de l'historial, hi desa només el final i evita duplicats amb l'ID de
frase. En HLS, ordena els missatges pendents i espera que el rellotge del vídeo
arribi al timestamp abans de mostrar-los.

També administra una cua d'àudio per reproduir el doblatge si no està incorporat
al vídeo HLS, i torna a connectar el WebSocket si cau.

#### `services/streamService.ts`

Construeix les URL HTTP, MJPEG, HLS i WebSocket segons si el backend és al mateix
host o en un altre. També formata timestamps i crea el text pla o el contingut
SRT a partir d'entrades `TranscriptEntry`.

#### `services/serverConfig.ts`

Defineix el tipus `ServerConfig` i el hook `useServerConfig()`. En mode live
consulta `/health` en connectar i cada 15 segons per descobrir HLS, retard i
correcció del rellotge. Si detecta un `app_build` diferent del primer que ha
vist, recarrega la pàgina per recollir el build nou. Les fallades de consulta
es deixen sense notificació i es conserva la darrera configuració vàlida.

#### `services/playbackClock.ts`

Proporciona un rellotge compartit: `HlsVideo` registra una funció que retorna
l'instant de contingut que s'està reproduint i el hook de sessió la consulta per
alliberar subtítols pendents.

#### `services/speakers.ts`

Converteix l'ID numèric del parlant en un nom (`Persona 1`) i un color per a la
interfície.

#### `types/subtitle.ts`

Descriu les dades que comparteixen els components: mode de connexió, dialecte,
configuració de maquinari, `TranscriptEntry`, `LiveCaptionState` i `TranscriptTag`.
Els tipus deixen clar què és opcional, per exemple la traducció original o la
identitat del parlant.

#### `data/mockCatalanPhrases.ts`

Conté parelles de frases fictícies en català i castellà per a la demo local i
dues entrades inicials que il·lustren l'historial.

### Components visuals

- `TopBar.tsx`: marca de l'app, mode DEMO/LIVE i indicador de connexió.
- `VideoStage.tsx`: reproductor principal, subtítols sobreposats, indicador
  d'àudio i controls (captions, registre, pantalla completa, còpia/exportació i
  ajustos). Decideix entre vídeo HLS, MJPEG o vista d'espera.
- `HlsVideo.tsx`: integra `hls.js` en navegadors compatibles i HLS natiu a
  Safari. Recupera errors de xarxa/reproductor, observa si el vídeo queda
  encallat i publica el rellotge de reproducció.
- `TranscriptPanel.tsx`: panell amb frases recents o historial complet, parlant,
  timestamp, scroll opcional i controls de tag i exportació de fragments.
- `ExportRangesModal.tsx`: per a cada tag permet escollir una frase d'inici i de
  final. Inclou els extrems, rebutja un interval invertit, omet tags sense rang
  complet i combina els resultats sense duplicar frases abans de generar l'SRT.
- `SettingsModal.tsx`: permet escollir demo/live, servidor, dialecte, doblatge i
  scroll. El botó `ResetSpeakersButton` crida `/api/reset-speakers`.

### Estils

`index.css` importa Tailwind i afegeix variables de color, àrees segures per a
mòbils, efectes del reproductor, scrollbar i animacions. La major part de les
classes de disposició de React són utilitats de Tailwind aplicades directament
als components.

## Clients alternatius i prototips

A més de React, el repositori manté pàgines senzilles servides per FastAPI:

- `frontend/classic.html` defineix la interfície MJPEG mínima amb selector
  d'accent, doblatge, mida del text i exportació.
- `frontend/app.js` connecta la pàgina clàssica al WebSocket, actualitza el
  subtítol, posa l'àudio en cua i construeix un fitxer SRT al navegador.
- `frontend/hls.html` defineix la pàgina alternativa per al vídeo i el doblatge
  dins del flux HLS.
- `frontend/hls-app.js` és la lògica d'aquesta pàgina: carrega el reproductor,
  consulta `/health`, reté subtítols fins que el vídeo arribi al seu instant i
  exporta l'historial SRT.
- `frontend/styles.css` conté els estils dels dos clients HTML.
- `mobile-preview.html` és una maqueta autònoma amb dades de mostra i CSS/JS
  incrustats. Serveix per presentar l'aspecte visual; no obre el WebSocket ni
  mostra dades reals.

## Configuració de la interfície i empaquetatge web

- `frontend/index.html` és la plantilla d'entrada Vite: metadades mòbils, fonts,
  manifest i contenidor `#root`.
- `frontend/vite.config.ts` activa React i Tailwind i configura el servidor de
  desenvolupament amb proxy per als endpoints HTTP, HLS i WebSocket de FastAPI.
- `frontend/capacitor.config.ts` descriu els identificadors i preferències
  perquè el frontend es pugui empaquetar amb Capacitor. La configuració no
  instal·la ni compila les plataformes natives per si sola.
- `frontend/public/manifest.webmanifest` conté les metadades de la PWA.
- `frontend/public/icon.svg` és la icona vectorial de l'aplicació.
- `frontend/vite.single.config.ts` és un fitxer buit en aquesta còpia; no
  participa en la compilació definida per `package.json`.
- `frontend/vendor/hls.min.js` és una biblioteca externa minificada i no es
  documenta internament aquí.
- `.vscode/settings.json` conté una preferència local de VS Code relacionada
  amb la càrrega de variables d'entorn del terminal Python.
- `LICENSE` declara els termes de distribució del projecte. La presentació
  `Presentacio_FontDirecta.pptx` és un artefacte binari, no codi font.

## Protocol entre el navegador i el servidor

El servidor envia missatges `subtitle` amb camps com aquests:

```json
{
  "type": "subtitle",
  "id": 42,
  "final": true,
  "text_es": "¿Qué tal?",
  "text_ca": "Com va?",
  "start_ts": 12.4,
  "end_ts": 14.1,
  "start_abs": 1770000000.4,
  "speaker": 1,
  "audio_b64": null,
  "audio_format": "mp3"
}
```

`start_ts` i `end_ts` són temps relatius a l'arrencada del servidor, útils per a
transcripció i SRT. `start_abs` és temps UNIX i serveix per sincronitzar amb el
rellotge absolut de HLS. El navegador envia missatges `preferences` amb accent i
si vol rebre el doblatge. Quan HLS ja porta l'àudio dins del vídeo, el client no
demana àudio duplicat.

## Limitacions i detalls que convé recordar

- El Pla B de Whisper local està preparat com a estructura però no implementat;
  activar-lo produeix `NotImplementedError`.
- La captura directa requereix `ffmpeg` i dispositius compatibles amb la
  configuració del sistema; algunes opcions assumeixen Linux/ALSA/V4L2.
- El mode DEMO simula frases però no és una simulació completa de càmera ni
  d'API AINA.
- Els selectors de càmera i resolució de `SettingsModal` actualitzen l'estat i
  les etiquetes visuals de React; la captura real es configura al servidor per
  variables d'entorn com `CAMERA_DEVICE` i `VIDEO_SIZE`.
- El flux React és la interfície principal quan s'ha generat `frontend/dist`;
  les pàgines clàssica i HLS són alternatives de reserva.
- Els tags de transcripció de React són només memòria de la sessió actual. No
  es guarden després de recarregar el navegador.

Per instal·lació i arrencada, consulteu també el [README del projecte](../README.md).
