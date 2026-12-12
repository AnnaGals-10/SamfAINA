# SamfAINA

Subtitulació i doblatge en directe al català d'entrevistes en **castellà o anglès**, executat sobre **Arduino UNO Q** i impulsat pels models del **Projecte AINA** (Whisper, SalamandraTA, Matxa TTS i ALIA-40B).

## Funcionalitats principals
- **Subtitulació i doblatge en temps real** des d'una webcam i un micròfon de solapa: vídeo, veu catalana i subtítols sincronitzats al mòbil (HLS, 12 s de retard).
- **Castellà i anglès → català**: Whisper detecta l'idioma de cada frase (si algú parla en català, surt tal qual). Es pot fixar a l'app: *Ajustos > Idioma de qui parla* (Automàtic / Castellà / Anglès).
- **Qui parla** (`DIARIZATION=true`): empremta de veu a la placa (CAM++, sense API). Cada persona té una veu de Matxa diferent; si dues veus parlen a la mateixa frase, es parteix. Abans de començar es pot **registrar cada veu** (*Ajustos > Registrar una veu*: uns 10 s parlant sol, a prop del micro).
- **Resum de la conversa**: botó *Resum* al panell *Registre*; ALIA-40B en fa un títol i 3-5 punts en català (`POST /api/summary`).
- **Selector d'accent català** en directe: central, nord-occidental, valencià i balear (Matxa TTS).
- **Accés multi-dispositiu sense instal·lar res**: qualsevol mòbil es connecta al navegador local de la UNO Q.
- **Sincronització vídeo-subtítol** amb retard controlat del flux de vídeo.
- **Exportació de subtítols en `.srt`** per a creadors de contingut (també només els fragments marcats).
- **Rètols de context** (`CONTEXT_CARDS=true`): ALIA-40b posa un rètol tipus TV ("Nom · descripció") quan es menciona una persona, lloc o entitat poc coneguda, sincronitzat amb el vídeo. Toggle als ajustos de l'app; per a OBS, `GET /overlay` (fons transparent). Prova: `scripts/test_context_cards.py`.
- **Resistent a una API lenta**: Whisper amb fins a 3 peticions esglaonades, frases en paral·lel, DNS amb memòria i, si un doblatge ja no quadraria amb els llavis, no sona (el subtítol surt igualment).
- **Pla B local** amb un model Whisper petit (`USE_LOCAL_WHISPER=true`) en cas de caiguda de xarxa o API.

## Estructura del repositori

```text
SamfAINA/
├── .env.example          # Plantilla de configuració (copiar a .env)
├── .gitignore            # Protegeix .env i fitxers temporals
├── config.py             # Configuració única (API key, URL base Aina, models, accents)
├── requirements.txt      # Dependències Python
├── LICENSE               # Llicència MIT
├── ai_pipeline/          # Client Aina, VAD, cua asíncrona (Whisper en paral·lel), diarització, rètols
├── server/               # Servidor UNO Q: càmera i micro, retard de vídeo, HLS, WebSocket i API
├── frontend/             # App mòbil (React): vídeo HLS, subtítols, registre, resum, ajustos
├── models/               # Model d'empremta de veu (CAM++, no es puja a Git)
├── scripts/              # Full de QR per a la demo, proves de rètols
├── docs/                 # Pitch, explicació del codi i notes de demo
└── Presentacio_FontDirecta.pptx  # Presentació de l'AinaHack
```

Per entendre l'arquitectura i el codi per mòduls, consulteu la [guia explicativa del codi](docs/explicacio-codi.md).

## Posada en marxa ràpida

1. Crea l'entorn virtual i instal·la dependències:
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate  |  Linux/UNO Q: source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. Configura les claus sense pujar-les a Git:
   ```bash
   cp .env.example .env
   # Edita .env amb AINA_API_KEY i AINA_BASE_URL
   ```
3. Compila l'app del mòbil (React; el servidor la serveix a `/` si existeix `frontend/dist`):
   ```bash
   cd frontend && npm ci && npm run build && cd ..
   ```
4. Arrenca el servidor (a la UNO Q cal `ffmpeg` del sistema per a càmera i micro). A la demo
   el fem córrer dins d'un `tmux` perquè no s'aturi si es talla la connexió:
   ```bash
   tmux new-session -d -s ainahack "VIDEO_DELAY_SECONDS=12 AINA_RATE_HIGH=100 AINA_RATE_LOW=60 \
     HLS_ENABLED=true DIARIZATION=true .venv/bin/python -u -m server.main 2>&1 | tee -a server.log"
   # o bé, en primer pla: HLS_ENABLED=true DIARIZATION=true python -m server.main
   ```
   Només hi pot haver **una** instància (la càmera i el micro només admeten un lector).
   En arrencar imprimeix la URL local i un QR al terminal (`GET /qr` el dona en PNG).
   Per a la demo, `python scripts/qr_sheet.py` crea `tmp/qr_demo.html`, un full imprimible amb
   dos QR (1. Wi-Fi, 2. web); cal omplir `WIFI_SSID`, `WIFI_PASSWORD` i `BOARD_IP` al `.env`.
5. Obre `http://<IP-DE-LA-UNO-Q>:8000` des de qualsevol mòbil connectat a la mateixa xarxa.
   El botó vermell activa el so del doblatge (requisit dels navegadors mòbils).
   Altres pàgines: `/hls` (versió HLS senzilla) i `/classic` (MJPEG, sense HLS).

Amb `HLS_ENABLED=true` el vídeo surt en HLS (H.264 + pista de doblatge al mateix flux) i
l'app retén cada subtítol fins que el vídeo arriba al seu instant (`start_abs` + retard).

## Com funciona

```text
Webcam ──ffmpeg -c copy──► buffer amb retard (VIDEO_DELAY_SECONDS) ──► GET /video (MJPEG)
Micro de solapa ──ffmpeg──► VAD per energia (frases + parcials cada 1,5 s)
   ├─► empremta de veu (CAM++, a la placa) ─► qui parla (Persona 1, 2...)
   └─► Whisper (detecta es/en/ca) ─► SalamandraTA (→ca, ALIA-40B si falla) ─► Matxa TTS (una veu per persona)
        ├─► pista d'àudio del flux HLS, al seu instant (GET /hls/live.m3u8)
        └─► WS /ws: {"type":"subtitle","id","final","text_ca","text_es","lang","speaker","start_abs",...}
```

- **Un sol lector** de càmera i de micro per a tots els mòbils.
- **Subtítols parcials** (`final:false`) mentre es parla; el definitiu els substitueix.
- **Quota de l'API**: els parcials es descarten abans que els finals i el doblatge;
  després d'un 429 es fa una pausa.
- **Whisper lent**: fins a `ASR_PARALLEL` frases alhora i, si una no respon en `ASR_HEDGE_S`,
  s'envia una altra petició igual (fins a `ASR_MAX_TRIES`); surten en ordre. Si falla del tot,
  es fa servir l'últim subtítol parcial de la frase.
- **Sincronia del doblatge**: si arribaria més de `HLS_DUB_MAX_LATE_S` tard, no sona.
- Proves sense micro: `curl -X POST :8000/api/test-subtitle -H 'Content-Type: application/json' -d '{"text_ca":"Hola","dub":true}'`
  o un WAV de 16 kHz com si fos una frase dita al micro: `curl -X POST --data-binary @frase.wav :8000/api/test-audio`.
  Per provar canvis sense tocar el directe: `PORT=8001 MIC_DEVICE=none HLS_ENABLED=false CAMERA_DEVICE=http://127.0.0.1:8000/stream python -m server.main`.
- Estat: `GET /health` (clients, accents actius, idioma, retard, càmera i micro).
- Veus: `POST /api/enroll-speaker` (registra qui parla ara), `POST /api/reset-speakers`.
- Idioma: `GET|POST /api/source-lang` (`{"lang":"auto"|"es"|"en"}`).
- Resum: `POST /api/summary` → `{"title","points","phrases","latency"}`; `POST /api/reset-transcript` el torna a començar.
- Rètols: `{"type":"context_card","id","nom","descripcio","start_abs","duration"}` pel mateix WS, alliberats a `inici + retard`; log JSONL de cada crida a `context_cards.log`; `POST /api/reset-context` oblida els ja mostrats.

## Impacte i cost del maquinari
Vegeu el detall de costos, casos d'ús (persones sordes, creadors de contingut, normalització lingüística del català) i guió de presentació a [`docs/pitch.md`](docs/pitch.md).

## Declaració d'IAs usades
- **Models d'IA en producció (Projecte AINA):**
  - **Whisper:** transcripció de veu a text (ASR) i detecció de l'idioma (castellà, anglès o català).
  - **SalamandraTA (salamandra-ta-7b):** traducció automàtica del castellà i de l'anglès al català.
  - **ALIA-40B:** traducció de reserva, resum de la conversa i rètols de context.
  - **Matxa TTS:** síntesi de veu en català amb selecció dialectal (central, nord-occidental, valencià i balear) i una veu per persona.
- **Model local a la placa:** CAM++ (3D-Speaker, via sherpa-onnx) per a l'empremta de veu (qui parla).
- **Assistents de desenvolupament:**
  - **Claude (Claude Code):** codi del servidor i del pipeline, depuració amb els logs de la placa (sincronia, Whisper lent, diarització), documentació i presentació.
  - *Completar amb la resta d'eines usades durant la hackathon i per a quines tasques.*

## Llicència
Aquest projecte es distribueix sota llicència MIT. Consulteu [`LICENSE`](LICENSE).
