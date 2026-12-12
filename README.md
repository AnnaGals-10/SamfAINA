# SamfAINA

**Font Directa**: una caixa amb **Arduino UNO Q**, càmera i micro que subtitula i dobla al català, en directe, el que diu una persona en **castellà o anglès**. El públic ho mira al mòbil escanejant un QR, sense instal·lar res. Fa servir els models del **Projecte AINA** (SalamandraTA, Matxa TTS i ALIA-40B) i Whisper.

## Funcionalitats principals
- **Subtitulació i doblatge en directe** des d'una webcam i micròfons de solapa: subtítols bilingües (original + català) i veu en català.
- **Detecció d'idioma** (`SOURCE_LANG=auto`): Whisper reconeix si parlen en castellà, anglès o català; el castellà i l'anglès es tradueixen, el català es mostra tal qual. Als Ajustes es pot fixar l'idioma («Idioma de qui parla»).
- **Vídeo, veu i subtítols sincronitzats**: vídeo HLS (H.264) amb la pista de doblatge al mateix flux i un retard fix (`VIDEO_DELAY_SECONDS=12`); la durada de cada doblatge s'ajusta a la de la frase original.
- **Qui parla**: empremta de veu (CAM++, a la placa) per distingir persones, registre de veu des de l'app i una veu de Matxa diferent per a cada persona. Botó per reiniciar el registre de persones.
- **Resum** (`POST /api/summary`): ALIA-40B resumeix l'entrevista en català (títol + 3-5 punts) amb un botó al Registre.
- **Accés multi-dispositiu sense instal·lar res**: qualsevol mòbil es connecta per QR a la web local de la UNO Q.
- **Exportació de fragments amb subtítols en `.srt`** per a creadors de contingut.
- **Rètols de context** (`CONTEXT_CARDS=true`, apagat a la demo): ALIA-40B posa un rètol tipus TV quan es menciona una persona, lloc o entitat poc coneguda; per a OBS, `GET /overlay`.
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
4. Arrenca el servidor (a la UNO Q cal `ffmpeg` del sistema per a càmera i micro). Configuració de la demo:
   ```bash
   HLS_ENABLED=true DIARIZATION=true python -m server.main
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
Webcam ──ffmpeg──► buffer amb retard (VIDEO_DELAY_SECONDS) ──┐
Micro ──ffmpeg──► VAD per energia ──► qui parla (CAM++)      │
   └─► Whisper (es/en/ca) ─► SalamandraTA-7B (→ca, ALIA-40B si falla) ─► Matxa TTS (veu per persona)
        ├─► mesclador de doblatge ──────────────────────────────┴─► ffmpeg HLS (vídeo + doblatge) ─► mòbils
        └─► WS /ws: subtítols {"type":"subtitle","id","final","text_ca","text_es","lang","speaker",...}
```

- **El vídeo no surt de la caixa**: només l'àudio va a l'API d'Aina.
- **Un sol lector** de càmera i de micro per a tots els mòbils.
- **Subtítols parcials** (`final:false`) mentre es parla; el definitiu els substitueix.
- **Robustesa davant l'API**: Whisper en paral·lel (`ASR_PARALLEL`) amb fins a 3 intents escalonats; si un doblatge arribaria més d'1 s tard al vídeo, no sona (el subtítol sí); DNS amb memòria; gestor de quota per sota del límit de 120 peticions/min.
- Proves sense micro: `curl -X POST :8000/api/test-subtitle -H 'Content-Type: application/json' -d '{"text_ca":"Hola","dub":true}'`
- Estat: `GET /health` (clients, accents actius, càmera i micro).
- Rètols: `{"type":"context_card","id","nom","descripcio","start_abs","duration"}` pel mateix WS, alliberats a `inici + retard`; log JSONL de cada crida a `context_cards.log`; `POST /api/reset-context` oblida els ja mostrats.

## Impacte i cost del maquinari
Vegeu el detall de costos, casos d'ús (persones sordes, creadors de contingut, normalització lingüística del català) i guió de presentació a [`docs/pitch.md`](docs/pitch.md).

## Declaració d'IAs usades
- **Models d'IA en producció** (servei d'inferència de l'Aina Hack):
  - **Whisper** (`whisper`): transcripció de veu a text i detecció d'idioma (castellà, anglès, català).
  - **SalamandraTA-7B** (Projecte AINA): traducció automàtica al català.
  - **ALIA-40B** (Projecte AINA): traducció de reserva i resum de l'entrevista (i rètols de context, opcionals).
  - **Matxa TTS** (`matxa-tts-ca`, Projecte AINA): síntesi de veu en català, una veu per persona.
  - **CAM++** (empremta de veu, sherpa-onnx, local a la placa): identificació de qui parla.
- **Assistents de desenvolupament:**
  - **Claude (Anthropic), via Claude Code:** disseny i codi del servidor (HLS, sincronització, pipeline en paral·lel, resum, detecció d'idioma), revisió de codi, depuració a la placa, documentació i presentació.
  - *Resta de l'equip: completar amb les eines usades (p. ex. Gemini / Antigravity) i per a què.*

## Llicència
Aquest projecte es distribueix sota llicència MIT. Consulteu [`LICENSE`](LICENSE).
