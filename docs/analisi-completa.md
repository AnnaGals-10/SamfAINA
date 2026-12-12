# Anàlisi completa de SamfAINA

SamfAINA és una aplicació distribuïda de subtitulació i doblatge en català pensada per executar-se sobre una placa Arduino UNO Q, encara que també pot funcionar des d'un ordinador o servidor.

El sistema combina:

- Captura de vídeo i àudio amb `ffmpeg`.
- Detecció de veu mitjançant VAD.
- Whisper per transcriure.
- SalamandraTA o ALIA-40b per traduir.
- Matxa TTS per generar la veu catalana.
- FastAPI per servir vídeo, API i WebSockets.
- React i TypeScript per oferir la interfície mòbil.
- MJPEG o HLS per distribuir el vídeo.
- Diarització opcional i rètols de context opcionals.

## Índex

1. [Flux general](#1-flux-general)
2. [Configuració i arrencada](#2-configuració-i-arrencada)
3. [Captura de vídeo i àudio](#3-captura-de-vídeo-i-àudio)
4. [Detecció de veu](#4-detecció-de-veu)
5. [Pipeline d'IA](#5-pipeline-dia)
6. [Client HTTP d'AINA](#6-client-http-daina)
7. [HLS](#7-hls)
8. [Servidor FastAPI](#8-servidor-fastapi)
9. [Endpoints i WebSocket](#9-endpoints-i-websocket)
10. [Resums i rètols de context](#10-resums-i-rètols-de-context)
11. [Frontend React](#11-frontend-react)
12. [Hook principal del frontend](#12-hook-principal-del-frontend)
13. [Serveis del frontend](#13-serveis-del-frontend)
14. [Components React](#14-components-react)
15. [Clients HTML alternatius](#15-clients-html-alternatius)
16. [Fitxers auxiliars i Pla B](#16-fitxers-auxiliars-i-pla-b)
17. [Mapa final del projecte](#17-mapa-final-del-projecte)

---

## 1. Flux general

```text
Càmera
  → ffmpeg MJPEG
  → CameraReader
  → buffer amb retard
  → /video MJPEG o multiplexador HLS

Micròfon
  → ffmpeg PCM 16 kHz
  → VadChunker
  → fragments de veu
  → Whisper
  → idioma detectat
  → traducció SalamandraTA / ALIA
  → Matxa TTS
  → WebSocket /ws

Navegador
  → mostra subtítols
  → conserva l'historial
  → reprodueix el doblatge
  → genera resums i fitxers SRT
```

Hi ha dues estratègies de sincronització:

- **MJPEG:** el vídeo va amb retard i el servidor envia separadament els subtítols i l'àudio en base64.
- **HLS:** el vídeo i el doblatge formen un únic flux sincronitzat; els subtítols encara arriben per WebSocket i es retenen fins al moment corresponent.

---

## 2. Configuració i arrencada

### `config.py`

[`config.py`](../config.py) és el centre de configuració del projecte.

Llegeix el fitxer `.env` i construeix dos objectes principals:

- `AinaConfig`: API, URL, models i límits.
- `Settings`: maquinari, captura, VAD, HLS, sincronització i opcions avançades.

L'aplicació defineix quatre accents:

- `central`
- `nord-occidental`
- `valencia`
- `balear`

Els relaciona amb les veus 0, 2, 4 i 6 de Matxa:

```python
ACCENT_TO_MATXA_VOICE = {
    "central": "0",
    "nord-occidental": "2",
    "valencia": "4",
    "balear": "6",
}
```

També proporciona:

- `_get_bool()`: interpreta `true`, `yes`, `on`, `1`, etc.
- `_default_camera()`: cerca una ruta estable de webcam.
- `resolve_matxa_voice()`: accepta un accent o una veu directa de 0 a 7.

### Grups de configuració més importants

- Clau i URL d'AINA.
- Models Whisper, SalamandraTA, ALIA i Matxa.
- Retard del vídeo.
- Durades mínimes i màximes dels fragments.
- Dispositius de càmera i micro.
- Llindar de silenci i soroll.
- Accent i doblatge.
- HLS i segments.
- Diarització.
- Rètols de context.
- Idioma d'origen.
- Límit de peticions per minut.

### `.env.example`

[`.env.example`](../.env.example) és la plantilla de configuració.

Entre les opcions més importants hi ha:

- `AINA_API_KEY`: clau de l'API.
- `AINA_BASE_URL`: servidor d'AINA.
- `VIDEO_DELAY_SECONDS`: retard del vídeo.
- `SYNC_OFFSET_SECONDS`: correcció fina de sincronia.
- `CAMERA_DEVICE` i `MIC_DEVICE`.
- `SILENCE_END_MS`.
- `MIN_RMS`.
- `PARTIALS`.
- `DUBBING`.
- `HLS_ENABLED`.
- `DIARIZATION`.
- `CONTEXT_CARDS`.

El fitxer `.env` real no s'ha de pujar a Git.

---

## 3. Captura de vídeo i àudio

### `server/video_stream.py`

[`server/video_stream.py`](../server/video_stream.py) gestiona la càmera i el retard del vídeo.

#### `DelayedVideoBuffer`

És un buffer circular amb fotogrames JPEG i timestamps.

- Desa els frames entrants.
- Conserva els suficients per cobrir el retard i dos segons més.
- Permet consultar el fotograma que correspon a una hora determinada.
- No elimina el frame quan el llegeix: tots els navegadors poden rebre'l.

#### `CameraReader`

Executa un únic procés:

```text
ffmpeg
  → V4L2 o una font MJPEG
  → MJPEG sense recodificar
  → pipe:1
```

No converteix el vídeo amb H264: copia els JPEG de la webcam perquè gasti poca CPU.

Llegeix el flux de 64 KB i localitza els marcadors JPEG:

- `FFD8`: inici d'un frame.
- `FFD9`: final d'un frame.

Cada frame detectat s'envia a `DelayedVideoBuffer`.

Si ffmpeg surt o la càmera es desconnecta:

- mata el procés si encara està viu;
- espera dos segons;
- torna a intentar l'obertura.

#### `mjpeg_generator()`

Converteix els frames en una resposta `multipart/x-mixed-replace`.

Cada fragment té el format:

```text
--frame
Content-Type: image/jpeg
Content-Length: ...
```

El navegador pot mostrar-lo en una etiqueta `<img>`.

### `server/audio_capture.py`

[`server/audio_capture.py`](../server/audio_capture.py) gestiona el micròfon.

ffmpeg:

- llegeix el micro amb ALSA;
- el transforma a mono;
- el remostra a 16 kHz;
- escriu PCM s16le a `pipe:1`.

La classe `AudioCapture`:

1. Executa ffmpeg.
2. Llegible exactament en blocs corresponents a 20 ms.
3. Envia cada bloc al `VadChunker`.
4. Reenvia els fragments detectats al pipeline.
5. Torna a obrir el micro si es talla.

---

## 4. Detecció de veu

### `ai_pipeline/audio_vad.py`

[`ai_pipeline/audio_vad.py`](../ai_pipeline/audio_vad.py) transforma l'àudio continu en frases.

#### `AudioChunk`

Conté:

- `wav_bytes`: àudio en format WAV.
- `start_ts`: inici real.
- `end_ts`: final real.
- `phrase_id`: identificador estable.
- `final`: si és definitiu o parcial.
- `tail_s`: silenci final inclòs.

#### `rms()`

Calcula l'amplitud de cada bloc de 20 ms.

L'algoritme comença amb:

- nivell mínim de soroll;
- llindar normal;
- adaptació al soroll de fons;
- histèresi per evitar tallar paraules.

#### Histèresi

Quan no hi ha una frase activa, la veu necessita superar el llindar normal.

Quan ja s'està parlant:

- el llindar baixa amb `vad_hold_ratio`;
- els sons fluixos també compten;
- una paraula no es talla tan fàcilment.

#### Pre-roll i silenci final

El VAD conserva uns 300 ms anteriors.

D'aquesta manera, quan detecta l'inici de la veu:

- ja té les síl·labes inicials;
- no comença el tall exactament quan el so supera el llindar.

També guarda el silenci final durant uns 500 ms abans de considerar la frase completada.

#### Parcials

Quan passa `partial_every_ms`, genera una “fotografia” de la frase actual.

El resultat porta `final = False`.

El frontend el mostra provisionalment, però no el desa a l'historial.

#### Límit màxim

Una frase no pot ser arbitràriament llarga. Per defecte es tanca als quatre segons.

La frase finalitza per:

- silenci prolongat;
- longitud màxima;
- final de captura;
- preparació d'una nova frase.

---

## 5. Pipeline d'IA

### `ai_pipeline/pipeline.py`

[`ai_pipeline/pipeline.py`](../ai_pipeline/pipeline.py) és el nucli de processament.

La classe `TranslationPipeline` té quatre tasques principals:

- cua d'àudio;
- processament de Whisper i traducció;
- cua de sortida;
- generació de Matxa TTS.

### Cues

```text
Cua d'àudio
  finalitzar frases
  → dispatcher
  → tasques ASR en paral·lel
  → cua ordenada
  → traducció
  → cua de sortida
  → doblatge
  → callback del servidor
```

Pot haver-hi diverses frases transcrivint alhora, però els finals surten en ordre.

### Límit de frase antiga

Una frase que arriba al pipeline després de 15 segons s'omet.

Serveix per evitar que el sistema continuï parlant d'una cosa que ja ha passat en el vídeo.

### Subtítols parcials

Els parcials:

- no es processen si ja hi ha finals pendents;
- criden Whisper;
- criden traducció;
- no generen TTS;
- utilitzen baixa prioritat de quota;
- es poden descartar durant un 429;
- s'assignen el mateix ID que el final.

### Finalització

El final pot passar per:

1. Whisper.
2. Detecció o selecció d'idioma.
3. Traducció.
4. Diarització.
5. Matxa.
6. Sincronització.
7. WebSocket.

### Detecció d'idioma

El valor pot ser:

- `auto`
- `es`
- `en`

Si `auto` detecta un idioma desconegut:

- torna a provar amb l'idioma anterior;
- evita que un idioma desconegut trenqui el pipeline.

Les frases curtes reutilitzen l'idioma anterior, perquè Whisper sovint les detecta malament.

### Hallucinacions de Whisper

El pipeline descarta textos coneguts com:

- `amara.org`
- `subtítulos realizados`
- `gracias por ver el vídeo`
- `thank you for watching`
- `subscríbete al canal`

També descarta texts massa curts si són exactament soroll o falsos finals.

### Diarització

[`ai_pipeline/diarization.py`](../ai_pipeline/diarization.py) no està activada per defecte.

Utilitza el model CAM++ de 3D-Speaker amb `sherpa-onnx`.

El procés:

1. Calcula una empremta de 512 valors per a la veu.
2. Compara l'empremta amb els centroides coneguts.
3. Si s'assembla, assigna Persona 1, Persona 2, etc.
4. Si no s'assembla i no excedeix el límit, pot crear una persona nova.

També pot detectar que una mateixa frase conté dues persones:

- separa els dos segments;
- transcriu cadascun;
- assigna un parlant diferent;
- exigeix prou quota abans de fer la separació.

Les persones registrades manualment es mantenen fixes.

Les persones descobertes automàticament:

- es van aprendint a mesura que apareixen;
- poden confondre's en converses ràpides;
- s'obliden quan reinicia el servidor.

#### `/api/enroll-speaker`

Permet que una persona registri la seva veu durant uns quatre segons útils.

El servidor espera a la cua d'enregistrament i envia un número:

```json
{
  "speaker": 1,
  "people": 1
}
```

### Doblatge

La generació de TTS només es fa per als accents que:

- tenen un mòbil connectat amb el so activat;
- o formen part del flux HLS.

El text al català es sintetitza amb Matxa.

Després:

- es converteix a base64;
- s'inclou al missatge WebSocket;
- o s'afegeix a la pista HLS.

Si una frase arriba tard:

- amb MJPEG es pot enviar igualment;
- amb HLS es pot descartar el doblatge si quedaria massa tard;
- els subtítols sempre surten independentment.

---

## 6. Client HTTP d'AINA

### `ai_pipeline/aina_client.py`

[`ai_pipeline/aina_client.py`](../ai_pipeline/aina_client.py) és compatible amb una API d'estil OpenAI.

Utilitza `httpx.AsyncClient` i el token:

```text
Authorization: Bearer <AINA_API_KEY>
```

#### `/audio/transcriptions`

Crida Whisper.

La petició conté:

- model;
- idioma;
- temperatura 0;
- fitxer d'àudio.

En autodetecció, demana `response_format = verbose_json`.

#### `/chat/completions`

Serveix per:

- traduir;
- generar resums;
- generar rètols de context.

#### Traducció

Primer intenta SalamandraTA amb el format:

```text
Translate the following text from Spanish into Catalan.
Spanish: ...
Catalan:
```

Si falla:

- passa temporalment a ALIA-40b;
- desactiva Salamandra durant 60 segons;
- conserva una sortida curta i ràpida.

#### `/audio/speech`

Crida Matxa amb:

- text;
- veu;
- format;
- velocitat.

#### Control de quota

El client registra totes les peticions del darrer minut.

Té dos límits:

- `rate_high`: operacions normals.
- `rate_low`: parcials i rètols.

Un 429:

- activa una pausa;
- respecta `Retry-After`;
- no supera 30 segons;
- evita reintents automàtics interminables.

Els errors als logs no inclouen els encapçalaments HTTP.

---

## 7. HLS

### `server/hls.py`

[`server/hls.py`](../server/hls.py) integra vídeo i àudio català en un mateix flux.

L'objectiu és evitar que:

- el vídeo i l'àudio viatgin per camins diferents;
- el navegador els desincronitzi;
- cada mòbil tingui un retard diferent.

El multiplexador executa ffmpeg amb:

- entrada MJPEG;
- entrada PCM 24 kHz;
- vídeo H264;
- àudio AAC;
- segments `.ts`;
- llista `live.m3u8`.

### Vídeo

Escriu exactament els fotogrames que toca segons el temps real.

Cada fotograma prové del buffer retardat.

### Àudio

Manté una línia de temps amb mostres de 24 kHz.

Quan arriba una frase:

1. Descodifica el MP3.
2. Retalla el silenci inicial.
3. Retalla el silenci final.
4. Calcula la posició exacta.
5. Ajusta la durada si cal.
6. Escriu les mostres a la pista.

### Ajust de durada

Amb WSOLA, la veu es pot:

- accelerar;
- alentir lleugerament;
- conservar el to aproximadament.

La durada es limita:

- per defecte entre `0.8` i `1.4`;
- amb una velocitat màxima configurable.

### Evitar àudios superposats

El multiplexador no deixa que un doblatge:

- se superposi amb l'anterior;
- torni a l'hora passat;
- afecti la frase següent.

Si arribaria més d'un segon tard:

- descarta el doblatge;
- conserva el subtítol.

---

## 8. Servidor FastAPI

### `server/main.py`

[`server/main.py`](../server/main.py) uneix tots els components.

#### `lifespan`

En arrencar:

1. Crea el lector de càmera.
2. Crea la captura d'àudio.
3. Arrenca el pipeline.
4. Arrenca la tasca de càmera.
5. Arrenca el micro, si no és `none`.
6. Arrenca HLS, si està habilitat.
7. Arrenca els rètols de context.
8. Imprimeix la URL i el QR.

En aturar:

- atura micròfon i càmera;
- para HLS;
- para context cards;
- cancela tasques;
- tanca el client HTTP d'AINA.

### `ConnectionManager`

Cada navegador connectat té el seu propi estat:

- WebSocket.
- Accent.
- Si vol doblatge.
- Si es mostra en una pista comuna.

El servidor activa TTS només pels accents que realment estan sent utilitzats.

### Sincronització dels resultats

Per a un `PipelineResult`, calcula:

```text
hora d'enviament =
  inici real de la frase
  + retard del vídeo
  + offset de sincronització
```

Si el resultat ja és tard:

- envia el subtítol immediatament.

Si encara té marge:

- programa el missatge amb `asyncio.sleep`.

Els parcials:

- només es mostren si ja han passat la seva hora;
- el final substitueix el parcial.

---

## 9. Endpoints i WebSocket

### Pàgines

- `GET /`: React compilada; HLS o MJPEG si no hi ha build.
- `GET /classic`: client MJPEG antic.
- `GET /hls`: client HLS senzill.
- `/overlay`: només rètols de context, útil en OBS.

### Vídeo

- `GET /video`: MJPEG retardat.
- `GET /stream`: MJPEG sense retard.

### Estat

`GET /health` retorna:

- estat;
- hora d'inici;
- clients connectats;
- accents actius;
- retard;
- HLS;
- diarització;
- rètols;
- correcció HLS;
- build React;
- idioma actual;
- càmera i micro.

També permet que el frontend detecti una actualització de l'aplicació i la recarregui.

### WebSocket

`WS /ws`:

- envia preferències;
- rep subtítols;
- rep rètols de context;
- rep àudio base64.

Exemple de missatge:

```json
{
  "type": "subtitle",
  "id": 42,
  "final": true,
  "text_ca": "Bon dia.",
  "text_es": "Buenos días.",
  "speaker": 1,
  "lang": "es",
  "start_ts": 12.3,
  "end_ts": 15.1,
  "start_abs": 1765520000.3,
  "audio_b64": "...",
  "audio_format": "mp3"
}
```

### Altres endpoints

- `POST /api/test-subtitle`: prova sense micro.
- `POST /api/test-audio`: envia WAV directament.
- `POST /api/reset-speakers`.
- `POST /api/enroll-speaker`.
- `POST /api/reset-transcript`.
- `POST /api/reset-context`.
- `POST /api/source-lang`.
- `POST /api/summary`.
- `GET /api/accents`.
- `GET /qr`.

---

## 10. Resums i rètols de context

### Resums

`POST /api/summary`:

- necessita almenys cinc frases;
- agafa les últimes frases;
- limita el contingut a 6000 caràcters;
- inclou els parlants si estan disponibles;
- envia la transcripció a ALIA-40b;
- parseja el format amb un títol i punts.

El frontend mostra el resum en un modal i permet copiar-lo.

### Rètols de context

[`ai_pipeline/context_cards.py`](../ai_pipeline/context_cards.py) és un treballador independent.

Afega les frases traduïdes a una cua curta i, cada `CONTEXT_INTERVAL_S`, examina les últimes tres.

AL​​IA pot retornar:

```json
{
  "nom": "Elon Musk",
  "descripcio": "empresari i fundador de SpaceX"
}
```

El sistema descarta:

- entitats excloses;
- entitats ja mostrades;
- noms que no apareixen realment al fragment;
- descripcions massa llargues;
- 429 i timeouts;
- rètols que no van a temps.

Cada anàlisi queda registrada al JSONL configurat.

---

## 11. Frontend React

### Entrada de l'aplicació

[`frontend/index.html`](../frontend/index.html) és la plantilla HTML.

Conté:

- viewport mòbil;
- colors PWA;
- meta per a iOS;
- manifest;
- favicon;
- tres fonts Google;
- el `<div id="root">`;
- la càrrega de `/src/main.tsx`.

### `frontend/src/main.tsx`

[`main.tsx`](../frontend/src/main.tsx) munta React amb `StrictMode`.

### `frontend/src/App.tsx`

[`App.tsx`](../frontend/src/App.tsx) manté l'estat global de la pantalla.

Gestiona:

- mode demo o live;
- host de la placa;
- dialecte;
- doblatge;
- rètols;
- scroll;
- mida dels subtítols;
- historial;
- modal de configuració;
- modal del registre;
- pantalla completa;
- tags d'exportació;
- còpia i exportació SRT;
- toasts.

### Pantalla completa

La app intenta:

1. `requestFullscreen`.
2. `webkitRequestFullscreen`.
3. Una pantalla completa pseudo-fixa si no existeixen les API natives.

Els modals i toasts es mantenen dins del contenidor del reproductor perquè també siguin visibles en pantalla completa.

---

## 12. Hook principal del frontend

### `useStreamSession.ts`

[`useStreamSession.ts`](../frontend/src/hooks/useStreamSession.ts) és el controlador principal dels darrers.

#### Mode demo

Si el mode és `mock`:

- no connecta al servidor;
- avança una frase cada 310 ms;
- mostra paraula per paraula;
- crea entrades simulades;
- permet canviar l'estat `connected/searching`.

#### Mode live

Obre `/ws`.

Al connectar envia:

```json
{
  "type": "preferences",
  "accent": "central",
  "dubbing": true
}
```

Els missatges parcials:

- actualitzen el subtítol actual;
- no s'afegeixen a l'historial.

Els finals:

- creen una `TranscriptEntry`;
- substitueixen una entrada amb el mateix ID;
- afegeixen el text català;
- afegeixen el text original;
- enregistren el parlant;
- enregistren el temps.

#### Sincronització HLS

Amb HLS:

- desa els missatges pendents;
- consulta el rellotge real de `hls.js`;
- allibera una frase quan el vídeo ha arribat a l'hora corresponent;
- substitueix un parcial pel final.

#### Àudio MJPEG

Sense HLS:

- posa l'àudio MP3 o WAV en una cua;
- només en reprodueix un a la vegada;
- continua amb el següent quan acaba;
- permet desbloquejar el navegador amb un toc.

#### Reconnexió

Si el WebSocket cau:

- passa a `searching`;
- intenta tornar a connectar després de 2,5 segons.

---

## 13. Serveis del frontend

### `serverConfig.ts`

[`serverConfig.ts`](../frontend/src/services/serverConfig.ts) consulta `/health`:

- immediatament;
- cada 15 segons.

Obté:

- HLS;
- retard;
- offset;
- correcció PDT.

També compara el nom del JS compilat.

Si detecta un build nou:

- recarrega la pàgina;
- evita repetir la recàrrega durant 30 segons.

### `streamService.ts`

[`streamService.ts`](../frontend/src/services/streamService.ts) construeix les URL:

- `/video`;
- `/hls/live.m3u8`;
- `ws://host/ws`;
- `/health`;
- endpoints externs.

També genera:

- timestamps de rellotge;
- timestamps SRT;
- transcripció plana;
- fitxer SRT.

### `playbackClock.ts`

[`playbackClock.ts`](../frontend/src/services/playbackClock.ts) comparteix l'hora actual del vídeo.

HLS registra una font i el hook consulta aquest rellotge per alliberar subtítols.

---

## 14. Components React

### `TopBar.tsx`

[`TopBar.tsx`](../frontend/src/components/TopBar.tsx) mostra:

- marca SamfAINA;
- DEMO o LIVE;
- estat `connected/searching`;
- accés als ajustos.

### `VideoStage.tsx`

[`VideoStage.tsx`](../frontend/src/components/VideoStage.tsx) és el reproductor principal.

Fa:

- mostrar HLS;
- mostrar MJPEG;
- mostrar una vista d'espera;
- mostrar el subtítol original;
- mostrar el català;
- mostrar el parlant;
- mostrar rètols de context;
- activar o desactivar subtítols;
- activar el doblatge;
- obrir el registre;
- pantalla completa;
- ajustar la lletra;
- copiar o descarregar;
- netejar el historial.

Si el navegador bloqueja el so, mostra `Toca per activar el doblatge`.

### `HlsVideo.tsx`

[`HlsVideo.tsx`](../frontend/src/components/HlsVideo.tsx):

- utilitza `hls.js` en Chrome i Android;
- usa HLS natiu en Safari;
- conserva uns tres segons de marge;
- accelera lleugerament si va endarrerit;
- torna a carregar si queda encallat més de 8 segons;
- recupera errors de xarxa i multimèdia;
- publica el rellotge del vídeo.

### `TranscriptPanel.tsx`

[`TranscriptPanel.tsx`](../frontend/src/components/TranscriptPanel.tsx) té dos modes:

- frases recents;
- historial complet.

També inclou:

- subtítol actual;
- parlant;
- timestamps;
- tags;
- scroll opcional;
- exportació de fragments;
- resum.

### `ExportRangesModal.tsx`

[`ExportRangesModal.tsx`](../frontend/src/components/ExportRangesModal.tsx) permet:

- triar inici i final per cada tag;
- detectar rangs invertits;
- excloure intervals incomplets;
- fusionar rangs superposats;
- evitar duplicar frases;
- descarregar un fitxer SRT.

### `SummaryModal.tsx`

[`SummaryModal.tsx`](../frontend/src/components/SummaryModal.tsx) crida `/api/summary` i permet:

- mostrar el loading;
- mostrar errors;
- repetir la petició;
- copiar el resultat;
- veure quantes frases s'han resumit i quant ha trigat ALIA.

### `SettingsModal.tsx`

[`SettingsModal.tsx`](../frontend/src/components/SettingsModal.tsx) inclou:

- demo/live;
- URL del servidor;
- resolució;
- càmera;
- accent;
- doblatge;
- rètols;
- scroll;
- idioma d'origen;
- registre de parlants;
- reinici de diarització.

---

## 15. Clients HTML alternatius

### `classic.html` i `app.js`

[`classic.html`](../frontend/classic.html) i [`app.js`](../frontend/app.js) formen la versió antiga de MJPEG.

- mostra `<img src="/video">`;
- connecta al WebSocket;
- manté un historial SRT;
- reprodueix l'àudio base64;
- permet seleccionar accent;
- permet controlar el so;
- té mida de lletra.

És més simple que l'aplicació React.

### `hls.html` i `hls-app.js`

[`hls.html`](../frontend/hls.html) i [`hls-app.js`](../frontend/hls-app.js) formen la versió HLS mínima.

- utilitza `<video>`;
- carrega `/hls/live.m3u8`;
- utilitza `hls.js`;
- HLS natiu a Safari;
- reté els subtítols;
- usa el rellotge del flux;
- descarrega SRT.

### `mobile-preview.html`

[`mobile-preview.html`](../mobile-preview.html) és només una prova visual estàtica.

No està connectada al backend i no genera dades reals.

Serveix per:

- presentar el disseny;
- provar el drawer;
- provar pantalla completa;
- provar botons i estils.

### PWA i Capacitor

[`manifest.webmanifest`](../frontend/public/manifest.webmanifest) defineix:

- nom;
- orientació vertical;
- mode standalone;
- colors;
- icona;
- URL inicial.

[`capacitor.config.ts`](../frontend/capacitor.config.ts) prepara una futura app nativa amb:

- app ID;
- directori `dist`;
- esquemes HTTPS;
- color de fons.

---

## 16. Fitxers auxiliars i Pla B

### `ai_pipeline/local_fallback.py`

[`local_fallback.py`](../ai_pipeline/local_fallback.py) és la base prevista per a un Whisper local.

Ara mateix està incomplet:

- no instal·la `faster-whisper`;
- no carrega el model;
- no fa la transcripció;
- genera `NotImplementedError`.

Per tant, activar `USE_LOCAL_WHISPER=true` encara no funciona sense implementar-lo.

### `scripts/qr_sheet.py`

[`qr_sheet.py`](../scripts/qr_sheet.py) genera un full A4 amb dos QR:

1. connexió al Wi-Fi;
2. URL web de SamfAINA.

No guarda la contrasenya en Git si el resultat va a `tmp/`.

### `scripts/test_context_cards.py`

[`test_context_cards.py`](../scripts/test_context_cards.py) prova els rètols sense càmera ni servidor.

Comprova:

- Elon Musk;
- guerra d'Ucraïna;
- Bundestag;
- que Barcelona s'ignora;
- que no es repeteixen rètols.

---

## 17. Mapa final del projecte

```text
config.py
  configura tota l'aplicació

server/audio_capture.py
  captura el micròfon

server/video_stream.py
  captura i retard la càmera

server/hls.py
  combina vídeo i doblatge

server/main.py
  API, WebSocket i coordinació

ai_pipeline/audio_vad.py
  detecta frases

ai_pipeline/pipeline.py
  coordina ASR, traducció i TTS

ai_pipeline/aina_client.py
  parla amb Whisper, Salamandra, ALIA i Matxa

ai_pipeline/diarization.py
  identifica parlants

ai_pipeline/context_cards.py
  genera rètols de context

frontend/src/App.tsx
  estat global i composició UI

frontend/src/hooks/useStreamSession.ts
  WebSocket i dades en directe

frontend/src/components/
  reproductor, registre, ajustos i modals
```

En conjunt, el programa és un sistema semidinàmic en temps real: la càmera és contínua, el micro es segmenta en frases, la frase es processa de forma asíncrona i el resultat retorna al navegador amb un retard deliberat perquè aparegui quan correspon al vídeo.
