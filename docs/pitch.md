# Pitch, costos i checklist — SamfAINA

## 1. Guió de presentació (5 minuts)
1. **Problema (0:30):** Accessibilitat (persones sordes), barrera lingüística i falta d'eines barates de subtitulació/doblatge en directe en català.
2. **Solució (1:00):** Caixa autònoma amb Arduino UNO Q + Whisper + Projecte AINA (SalamandraTA-7B, Matxa TTS, ALIA-40B). El vídeo no surt de la caixa; el públic ho mira al mòbil per QR, sense instal·lar cap app.
3. **Demo en directe (2:00):** Registrar les veus abans de començar. El jurat escaneja el QR. Una persona parla en castellà i una altra en anglès (frases curtes i clares): subtítols i doblatge en català, cada persona amb la seva veu. Acabar amb el botó **Resum** i, si hi ha temps, baixar un fragment `.srt`.
4. **Cost i replicabilitat (0:45):** Maquinari assequible i codi obert (llicència MIT).
5. **Impacte (0:45):** Persones sordes, creadors de contingut, actes públics i normalització del català en totes les seves varietats.

## 2. Cost estimat del maquinari (BOM)
| Component | Cost aprox. (€) | Notes |
| --- | ---: | --- |
| Arduino UNO Q | *completar* | Servidor local + captura |
| Webcam USB | *completar* | Captura de vídeo |
| Micròfon de solapa | *completar* | Àudio net per al VAD/Whisper |
| Bateria / Powerbank + caixa | *completar* | Portabilitat i autonomia |
| **Total** | ***completar*** | |

## 3. Checklist abans de dissabte a les 12:00
- [ ] Repositori Git públic amb `LICENSE`, `README.md` i declaració d'IAs usades completa.
- [ ] Verificar que `.env` **NO** apareix a `git status` ni a l'historial de Git.
- [ ] Provar la demo amb 3-4 mòbils connectats alhora (castellà, anglès, canvi de persona i Resum).
- [ ] Gravar el **vídeo de demo de reserva** per si falla la Wi-Fi en directe.
- [ ] Provar el **Pla B local** (`USE_LOCAL_WHISPER=true`).
