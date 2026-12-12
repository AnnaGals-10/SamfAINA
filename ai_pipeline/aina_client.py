"""Client asíncron per a l'API d'AINA Hack 2026 (compatible amb OpenAI), pensat per al directe.

Tots els models comparteixen el mateix `base_url` i la mateixa `AINA_API_KEY`:
- ASR castellà: `whisper` (multilingüe; `whisper-large-v3-ca` és per a català)
  -> POST /audio/transcriptions
- Traducció: `salamandra-ta-7b` (format de prompt estricte) i, si falla o tarda,
  `alia-40b` en mode ràpid -> POST /chat/completions
- TTS català: `matxa-tts-ca` (veus "0".."7") -> POST /audio/speech

Diferències respecte a un client normal, perquè el directe no pot esperar:
- Timeouts curts (10 s; 4 s per a Salamandra) i SENSE reintents automàtics.
- Control de la quota (60 peticions/min per equip): els subtítols parcials
  (prioritat baixa) es descarten abans que els finals i el doblatge.
- Si l'API retorna 429, fem una pausa del temps que demana (màx. 30 s).
- Els errors es mostren sense capçaleres, perquè la clau no surti als logs.
"""

from __future__ import annotations

import socket
import time
from collections import deque

import httpx

from config import resolve_matxa_voice, settings

SALAMANDRA_LANGUAGES: dict[str, str] = {
    "ca": "Catalan",
    "es": "Spanish",
    "en": "English",
}


# DNS amb memòria: el DNS de la xarxa (Tailscale) ha caigut algun cop durant minuts
# ("Temporary failure in name resolution") i totes les frases fallaven. Si la
# resolució falla, fem servir l'última adreça bona del mateix nom.
_getaddrinfo = socket.getaddrinfo
_dns_cache: dict[tuple, list] = {}


def _getaddrinfo_cached(host, port, *args, **kwargs):  # noqa: ANN001, ANN202
    key = (host, port, args, tuple(sorted(kwargs.items())))
    try:
        res = _getaddrinfo(host, port, *args, **kwargs)
    except socket.gaierror:
        if key in _dns_cache:
            print(f"[api] DNS no respon per a {host}: faig servir l'última adreça coneguda")
            return _dns_cache[key]
        raise
    _dns_cache[key] = res
    return res


socket.getaddrinfo = _getaddrinfo_cached


class RateLimited(Exception):
    """No queda quota a l'API ara mateix."""


def describe_error(exc: Exception) -> str:
    """Error en una línia, sense capçaleres (no volem la clau als logs)."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return repr(exc)


class AinaClient:
    def __init__(self) -> None:
        cfg = settings.aina
        cfg.validate()
        self._cfg = cfg
        self._client = httpx.AsyncClient(
            base_url=cfg.base_url,
            headers={"Authorization": f"Bearer {cfg.api_key}"},
            timeout=cfg.timeout_s,
        )
        self._calls: deque[float] = deque()   # hora de cada petició de l'últim minut
        self._blocked_until = 0.0              # pausa després d'un 429
        self._salamandra_off_until = 0.0       # Salamandra ha fallat: usem ALIA un minut

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> AinaClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    # ---- quota ---------------------------------------------------------------
    def _take(self, low_priority: bool, limit: int | None = None) -> None:
        now = time.time()
        while self._calls and now - self._calls[0] > 60:
            self._calls.popleft()
        if limit is None:
            limit = self._cfg.rate_low if low_priority else self._cfg.rate_high
        if now < self._blocked_until or len(self._calls) >= limit:
            raise RateLimited(f"{len(self._calls)} peticions l'últim minut")
        self._calls.append(now)

    def headroom(self) -> int:
        """Peticions que encara es poden fer aquest minut amb prioritat alta."""
        now = time.time()
        if now < self._blocked_until:
            return 0
        return self._cfg.rate_high - sum(1 for t in self._calls if now - t <= 60)

    def _check_429(self, exc: Exception) -> None:
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
            wait = min(float(exc.response.headers.get("Retry-After", 20)), 30)
            self._blocked_until = time.time() + wait
            print(f"[api] 429: pausa de {wait:.0f} s")

    async def _post(self, path: str, low: bool = False, timeout: float | None = None,
                    limit: int | None = None, **kwargs) -> httpx.Response:
        self._take(low, limit)
        try:
            r = await self._client.post(path, timeout=timeout or self._cfg.timeout_s, **kwargs)
            r.raise_for_status()
            return r
        except httpx.HTTPStatusError as exc:
            self._check_429(exc)
            raise

    # ---- models --------------------------------------------------------------
    async def list_models(self) -> list[str]:
        r = await self._client.get("/models")
        r.raise_for_status()
        return [m["id"] for m in r.json()["data"]]

    async def transcribe(self, audio_wav: bytes, language: str = "es", low: bool = False,
                         filename: str = "frase.wav", mime: str = "audio/wav") -> str:
        """Whisper. NOTA de la guia: no fer servir `verbose_json` (torna text buit)."""
        r = await self._post(
            "/audio/transcriptions", low=low,
            data={"model": self._cfg.whisper_model, "language": language, "temperature": "0"},
            files={"file": (filename, audio_wav, mime)},
        )
        return (r.json().get("text") or "").strip()

    async def transcribe_detect(self, audio: bytes, low: bool = False,
                                filename: str = "frase.wav",
                                mime: str = "audio/wav") -> tuple[str, str]:
        """Whisper sense idioma fixat: el detecta ell. Torna (text, idioma ISO, p. ex. "en").
        Amb verbose_json (mesurat: ara sí que torna el text, i triga el mateix)."""
        r = await self._post(
            "/audio/transcriptions", low=low,
            data={"model": self._cfg.whisper_model, "temperature": "0",
                  "response_format": "verbose_json"},
            files={"file": (filename, audio, mime)},
        )
        j = r.json()
        return (j.get("text") or "").strip(), (j.get("language") or "").strip().lower()

    async def _chat(self, body: dict, low: bool, timeout: float | None = None,
                    limit: int | None = None) -> str:
        r = await self._post("/chat/completions", low=low, timeout=timeout, limit=limit, json=body)
        return (r.json()["choices"][0]["message"]["content"] or "").strip()

    async def translate(self, text: str, source_lang: str = "es", target_lang: str = "ca",
                        low: bool = False) -> str:
        """SalamandraTA (especialista); si falla o tarda, ALIA-40B en mode ràpid."""
        cleaned = text.strip()
        if not cleaned:
            return ""
        if source_lang == target_lang:  # ja és en català: no cal traduir
            return cleaned
        src, dst = SALAMANDRA_LANGUAGES[source_lang], SALAMANDRA_LANGUAGES[target_lang]

        if time.time() >= self._salamandra_off_until:
            try:
                return await self._chat({
                    "model": self._cfg.salamandra_model,
                    "messages": [
                        {"role": "system", "content": ""},
                        # Format exacte requerit per SalamandraTA (espais inclosos)
                        {"role": "user", "content":
                            f"Translate the following text from {src} into {dst}.\n{src}: {cleaned} \n{dst}: "},
                    ],
                    "temperature": 0.0, "max_tokens": 512,
                }, low=low, timeout=self._cfg.mt_timeout_s)
            except RateLimited:
                raise
            except Exception as exc:  # noqa: BLE001
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                    raise
                print(f"[mt] SalamandraTA falla ({describe_error(exc)}); ALIA-40B durant 60 s")
                self._salamandra_off_until = time.time() + 60

        return await self._chat({
            "model": self._cfg.fallback_mt_model,
            "messages": [
                {"role": "system", "content":
                    "Ets un traductor automàtic de subtítols del castellà al català. "
                    "Tradueix TOT el text, literalment i complet. Si és una pregunta, "
                    "tradueix la pregunta: no la responguis mai. "
                    "Escriu només la traducció, sense cometes ni explicacions."},
                {"role": "user", "content": "Castellà: ¿Sabes qué hora es?\nCatalà:"},
                {"role": "assistant", "content": "Saps quina hora és?"},
                {"role": "user", "content": f"Castellà: {cleaned}\nCatalà:"},
            ],
            "temperature": 0.0, "max_tokens": 512,
            "chat_template_kwargs": {"enable_thinking": False},  # mode ràpid
        }, low=low)

    async def context_card(self, prompt: str) -> str:
        """Rètol de context: ALIA-40b. Quota pròpia (CONTEXT_RATE, per defecte 48/min):
        per sota dels subtítols i el doblatge (54) però per sobre dels parcials (36),
        que si no se la mengen tota mentre es parla."""
        return await self._chat({
            "model": settings.context_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1, "max_tokens": 80,
            "chat_template_kwargs": {"enable_thinking": False},  # mode ràpid
        }, low=True, timeout=settings.context_timeout_s, limit=settings.context_rate)

    async def summarize(self, prompt: str, timeout: float = 25.0) -> str:
        """Resum de la sessió amb ALIA-40b (una sola crida, prioritat normal)."""
        return await self._chat({
            "model": settings.context_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2, "max_tokens": 350,
            "chat_template_kwargs": {"enable_thinking": False},  # mode ràpid
        }, low=False, timeout=timeout)

    async def synthesize(self, text_ca: str, accent: str | None = None, speed: float = 1.0,
                         response_format: str | None = None, low: bool = False) -> bytes:
        """Matxa TTS: text en català -> àudio (el retorna directament, no un JSON)."""
        cleaned = text_ca.strip()
        if not cleaned:
            return b""
        r = await self._post("/audio/speech", low=low, json={
            "model": self._cfg.matxa_model,
            "voice": resolve_matxa_voice(accent),
            "input": cleaned,
            "response_format": response_format or self._cfg.tts_format,
            "speed": speed,
        })
        return r.content
