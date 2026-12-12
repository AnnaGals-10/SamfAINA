# SamfAINA

Subtitulació i doblatge en directe al català amb selecció d'accent, executat sobre **Arduino UNO Q** i impulsat pels models del **Projecte AINA** (Whisper, SalamandraTA i Matxa TTS).

## Funcionalitats principals
- **Subtitulació i doblatge en temps real** des d'una webcam i un micròfon de solapa.
- **Selector d'accent català** en directe: central, nord-occidental, valencià i balear (Matxa TTS).
- **Accés multi-dispositiu sense instal·lar res**: qualsevol mòbil es connecta al navegador local de la UNO Q.
- **Sincronització vídeo-subtítol** amb retard controlat del flux de vídeo.
- **Exportació de subtítols en `.srt`** per a creadors de contingut.
- **Rètols de context** (`CONTEXT_CARDS=true`): ALIA-40b posa un rètol tipus TV ("Nom · descripció") quan es menciona una persona, lloc o entitat poc coneguda, sincronitzat amb el vídeo. Toggle als ajustos de l'app; per a OBS, `GET /overlay` (fons transparent). Prova: `scripts/test_context_cards.py`.
- **Pla B local** amb un model Whisper petit al portàtil en cas de caiguda de xarxa o API.

## Estructura del repositori

```text
SamfAINA/
├── .env.example          # Plantilla de configuració (copiar a .env)
├── .gitignore            # Protegeix .env i fitxers temporals
├── config.py             # Configuració única (API key, URL base Aina, models, accents)
├── requirements.txt      # Dependències Python
├── LICENSE               # Llicència MIT
├── ai_pipeline/          # Bloc 1: Client Aina, VAD (2-4s), cua asíncrona i Pla B local
├── server/               # Bloc 2: Servidor UNO Q (vídeo MJPEG amb retard + WebSocket)
├── frontend/             # Bloc 3: Web mòbil responsive (vídeo, subtítols, accent, .srt)
└── docs/                 # Bloc 4: Pitch, costos de maquinari i notes de demo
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
4. Arrenca el servidor (a la UNO Q cal `ffmpeg` del sistema per a càmera i micro):
   ```bash
   HLS_ENABLED=true python -m server.main
   # o bé: uvicorn server.main:app --host 0.0.0.0 --port 8000
   ```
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
   └─► Whisper (es) ─► SalamandraTA (es→ca, ALIA-40B si falla) ─► Matxa TTS (accent de cada mòbil)
        └─► WS /ws: {"type":"subtitle","id","final","text_ca","text_es","audio_b64",...}
```

- **Un sol lector** de càmera i de micro per a tots els mòbils.
- **Subtítols parcials** (`final:false`) mentre es parla; el definitiu els substitueix.
- **Quota de l'API** (60/min): els parcials es descarten abans que els finals i el doblatge;
  després d'un 429 es fa una pausa. Frases de més de 15 s d'antiguitat se salten.
- Proves sense micro: `curl -X POST :8000/api/test-subtitle -H 'Content-Type: application/json' -d '{"text_ca":"Hola","dub":true}'`
- Estat: `GET /health` (clients, accents actius, càmera i micro).
- Rètols: `{"type":"context_card","id","nom","descripcio","start_abs","duration"}` pel mateix WS, alliberats a `inici + retard`; log JSONL de cada crida a `context_cards.log`; `POST /api/reset-context` oblida els ja mostrats.

## Impacte i cost del maquinari
Vegeu el detall de costos, casos d'ús (persones sordes, creadors de contingut, normalització lingüística del català) i guió de presentació a [`docs/pitch.md`](docs/pitch.md).

## Declaració d'IAs usades
- **Models d'IA en producció (Projecte AINA):**
  - **Whisper (castellà):** transcripció de veu a text (ASR).
  - **SalamandraTA:** traducció automàtica del castellà al català.
  - **Matxa TTS:** síntesi de veu en català amb selecció dialectal (central, nord-occidental, valencià i balear).
- **Assistents de desenvolupament:**
  - *Completar amb les eines usades durant la hackathon (ex. Claude Pro, Gemini / Antigravity) i per a quines tasques (arquitectura, codi, documentació).*

## Llicència
Aquest projecte es distribueix sota llicència MIT. Consulteu [`LICENSE`](LICENSE).
