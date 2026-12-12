"""Rètols de context en directe (lower thirds): ALIA-40b tria una persona, lloc,
organització o esdeveniment poc conegut dels últims fragments traduïts.

- Worker asíncron propi: mai bloqueja els subtítols ni el doblatge. La crida a
  l'LLM té timeout (8 s) i va amb prioritat baixa a la quota de l'API.
- Cada rètol porta l'hora d'inici del fragment on surt el nom: s'envia amb el
  mateix mecanisme que els subtítols (inici + retard del vídeo + offset), de
  manera que apareix quan l'espectador sent la menció, no abans.
- Regles: no repeteix entitats (normalitzades), cooldown entre rètols, llista
  d'exclosos i descart si arriba més de 10 s tard.
- Cada crida queda registrada (latència, resposta i si s'ha mostrat o no).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Awaitable, Callable

from ai_pipeline.aina_client import RateLimited, describe_error
from config import settings

PROMPT = '''Ets un assistent que crea rètols informatius per a un directe de notícies en català.
Fragment de transcripció:
"""{transcripcio}"""
Ja mostrats (no repeteixis): {ja_mostrats}
Tria com a màxim UNA persona, lloc, organització o esdeveniment del fragment que un espectador català potser no conegui.
- Ignora coses molt conegudes (Espanya, Europa, Barcelona...).
- Descripció neutral, sense opinió, de menys de 8 paraules.
- Fes servir dades atemporals (ex: "fundador de SpaceX", no "CEO actual de...").
- Si no n'estàs segur o no hi ha res rellevant, no en tornis cap.
Respon NOMÉS amb JSON: {{"nom": "...", "descripcio": "..."}} o, si no n'hi ha cap: {{}}'''

MAX_DESC_WORDS = 12
# Paraules que no compten per trobar el nom dins del fragment
_STOP = {"el", "la", "els", "les", "l", "de", "del", "dels", "d", "i", "a", "en", "per"}


def normalize(text: str) -> str:
    """Minúscules, sense accents ni puntuació (per comparar entitats)."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w ]+", " ", text)).strip()


def _key_words(name: str) -> list[str]:
    return [w for w in normalize(name).split() if w not in _STOP and len(w) > 1]


def _is_proper_noun(nom: str, text: str) -> bool:
    """L'LLM l'escriu amb majúscula (nom propi) o surt en majúscula al fragment:
    descarta coses genèriques com "experts" o "app" (Whisper a vegades no posa
    majúscules als noms, per això n'hi ha prou amb una de les dues)."""
    words = re.findall(r"\w+", nom)
    if any(w[:1].isupper() for w in words):
        return True
    names = {w.lower() for w in words}
    return any(t[:1].isupper() and t.lower() in names for t in re.findall(r"\w+", text)[1:])


def extract_json(text: str) -> dict | None:
    """Primer objecte JSON del text (tolera text o ```json``` al voltant)."""
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


@dataclass
class Fragment:
    text_ca: str
    start_ts: float      # hora UNIX d'inici de la frase (àudio)
    phrase_id: int


@dataclass
class ContextCard:
    nom: str
    descripcio: str
    start_ts: float      # inici del fragment on surt el nom
    phrase_id: int
    card_id: int


CardCallback = Callable[[ContextCard], Awaitable[None]]


class ContextCardWorker:
    def __init__(self, get_client: Callable[[], object | None], on_card: CardCallback,
                 clock: Callable[[], float] = time.time,
                 video_delay: float | None = None) -> None:
        self._get_client = get_client
        self._on_card = on_card
        self._clock = clock
        self._delay = (settings.video_delay_seconds + settings.sync_offset_seconds
                       if video_delay is None else video_delay)
        self._fragments: list[Fragment] = []
        self._new = asyncio.Event()
        self._last_call = 0.0
        self._last_card_at = -1e9     # instant (al vídeo) de l'últim rètol mostrat
        self._last_sent_id = -1       # últim fragment ja enviat a l'LLM
        self.shown: set[str] = set()  # entitats ja mostrades (minúscules)
        self._shown_names: list[str] = []  # tal com s'han mostrat (per al prompt)
        self.exclude = {normalize(x) for x in settings.context_exclude}
        self._task: asyncio.Task[None] | None = None
        self._ids = 0
        self.calls: list[dict] = []   # registre de crides (també per a les proves)

    # ---- entrada -------------------------------------------------------------
    def add_fragment(self, text_ca: str, start_ts: float, phrase_id: int) -> None:
        if not text_ca.strip():
            return
        self._fragments.append(Fragment(text_ca.strip(), start_ts, phrase_id))
        del self._fragments[:-10]
        self._new.set()

    def reset(self) -> None:
        self.shown.clear()
        self._shown_names.clear()
        self._fragments.clear()
        self._last_card_at = -1e9

    # ---- worker --------------------------------------------------------------
    def start(self) -> None:
        self._task = asyncio.create_task(self._run())
        print(f"[rètol] actiu ({settings.context_model}, cada {settings.context_interval_s:.0f} s, "
              f"cooldown {settings.context_cooldown_s:.0f} s)")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _run(self) -> None:
        while True:
            await self._new.wait()
            # Com a molt una crida cada CONTEXT_INTERVAL_S; just quan arriben fragments nous
            wait = self._last_call + settings.context_interval_s - self._clock()
            if wait > 0:
                await asyncio.sleep(wait)
            self._new.clear()
            try:
                await self.process_once()
            except Exception as exc:  # noqa: BLE001 — mai tombem el worker
                print(f"[rètol] error inesperat: {describe_error(exc)}")

    async def process_once(self) -> ContextCard | None:
        """Una passada: últims fragments -> ALIA -> filtres -> rètol (o res)."""
        frags = self._fragments[-settings.context_window:]
        if not frags or frags[-1].phrase_id == self._last_sent_id:
            return None
        self._last_sent_id = frags[-1].phrase_id
        client = self._get_client()
        if client is None:
            return None

        transcripcio = " ".join(f.text_ca for f in frags)
        ja = ", ".join(self._shown_names) or "cap"
        self._last_call = self._clock()
        t0 = time.perf_counter()
        raw, error = "", ""
        try:
            raw = await asyncio.wait_for(
                client.context_card(PROMPT.format(transcripcio=transcripcio, ja_mostrats=ja)),
                timeout=settings.context_timeout_s + 0.5)
        except RateLimited:
            error = "sense quota"
        except asyncio.TimeoutError:
            error = "timeout"
        except Exception as exc:  # noqa: BLE001
            error = describe_error(exc)
        latency = time.perf_counter() - t0

        card, verdict = None, error or ""
        if not error:
            card, verdict = self._decide(raw, frags)
        self._log(transcripcio, raw, latency, verdict, card)
        if card:
            await self._on_card(card)
        return card

    def _decide(self, raw: str, frags: list[Fragment]) -> tuple[ContextCard | None, str]:
        obj = extract_json(raw)
        if obj is None:
            return None, "descartat: JSON no vàlid"
        nom = str(obj.get("nom") or "").strip()
        desc = str(obj.get("descripcio") or obj.get("descripció") or "").strip()
        if not nom or not desc:
            return None, "res rellevant"
        if len(desc.split()) > MAX_DESC_WORDS:
            return None, "descartat: descripció massa llarga"
        key = normalize(nom)
        words = _key_words(nom)
        if key in self.exclude or any(normalize(x) == " ".join(words) for x in self.exclude):
            return None, "descartat: exclòs"
        if key in self.shown or " ".join(words) in {" ".join(_key_words(s)) for s in self.shown}:
            return None, "descartat: ja mostrat"
        # El nom ha de sortir al fragment (si no, l'LLM s'ho ha inventat)
        frag = next((f for f in reversed(frags)
                     if words and all(w in normalize(f.text_ca).split() for w in words)), None)
        if frag is None:
            frag = next((f for f in reversed(frags)
                         if words and any(w in normalize(f.text_ca).split() for w in words)), None)
        if frag is None:
            return None, "descartat: no surt al fragment"
        if not _is_proper_noun(nom, frag.text_ca):
            return None, "descartat: no és un nom propi"

        # Sincronia: es mostra quan el vídeo retardat arriba a la menció
        due = frag.start_ts + self._delay
        due = max(due, self._last_card_at + settings.context_cooldown_s)  # cooldown
        late = self._clock() - (frag.start_ts + self._delay)
        if self._clock() - due > settings.context_max_late_s or late > settings.context_max_late_s:
            return None, f"descartat: arriba {late:.1f} s tard"
        if due - (frag.start_ts + self._delay) > settings.context_max_late_s:
            return None, "descartat: cooldown"
        self._ids += 1
        self.shown.add(nom.lower())
        self._shown_names.append(nom)
        self._last_card_at = due
        card = ContextCard(nom=nom, descripcio=desc, start_ts=due - self._delay,
                           phrase_id=frag.phrase_id, card_id=self._ids)
        return card, f"mostrat ({'a temps' if late <= 0 else f'{late:.1f} s tard'})"

    def _log(self, transcripcio: str, raw: str, latency: float, verdict: str,
             card: ContextCard | None) -> None:
        entry = {"t": round(time.time(), 2), "latencia_s": round(latency, 2),
                 "fragment": transcripcio, "resposta": raw, "resultat": verdict,
                 "rotol": f"{card.nom} · {card.descripcio}" if card else None}
        self.calls.append(entry)
        print(f"[rètol] ALIA {latency:.2f} s -> {raw[:120]!r} => {verdict}")
        try:
            with open(settings.context_log, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass
