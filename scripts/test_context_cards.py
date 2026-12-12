"""Prova dels rètols de context amb ALIA-40b real (no cal servidor ni càmera).

Simula una entrevista ja traduïda al català, amb una frase cada 5 s i una crida
a l'LLM cada 15 s (amb els 3 últims fragments), amb un rellotge simulat.
Comprova que surten rètols per a Elon Musk, la guerra d'Ucraïna i el Bundestag,
que Barcelona s'ignora i que no es repeteix cap entitat.

    .venv/bin/python scripts/test_context_cards.py [rondes]
"""

from __future__ import annotations

import asyncio
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai_pipeline.aina_client import AinaClient  # noqa: E402
from ai_pipeline.context_cards import ContextCardWorker, normalize  # noqa: E402

DELAY = 8.5  # retard del vídeo + offset (com al servidor)
STEP = 5.0   # una frase cada 5 s
BLOCKS = [
    ["Bon dia a tothom i benvinguts al programa.",
     "Avui parlarem d'Elon Musk, que ha presentat un coet nou.",
     "Diu que vol arribar a Mart en menys de deu anys."],
    ["La guerra d'Ucraïna ja fa més de tres anys que dura.",
     "Els preus de l'energia han pujat molt.",
     "Molta gent està preocupada per l'hivern."],
    ["Ara anem a Alemanya.",
     "El Bundestag va aprovar ahir una llei nova sobre energia.",
     "La votació va ser molt ajustada."],
    ["Després vam passar uns dies a Barcelona.",
     "La ciutat estava plena de turistes.",
     "Ens va agradar molt."],
    ["Tornant a Elon Musk, ara vol comprar més empreses.",
     "Ho va dir en una entrevista.",
     "I la guerra d'Ucraïna continua."],
]
EXPECT = {"musk": "Elon Musk", "ucra": "guerra d'Ucraïna", "bundestag": "Bundestag"}


async def run_round(client: AinaClient) -> tuple[bool, list[float]]:
    now = [0.0]
    cards = []

    async def on_card(card):
        cards.append(card)

    w = ContextCardWorker(lambda: client, on_card, clock=lambda: now[0], video_delay=DELAY)
    pid = 0
    for block in BLOCKS:
        for text in block:
            w.add_fragment(text, now[0], pid)
            pid += 1
            now[0] += STEP
        await w.process_once()   # crida cada 15 s simulats

    lat = [c["latencia_s"] for c in w.calls]
    names = [normalize(c.nom) for c in cards]
    ok = True
    print()
    for c in cards:
        print(f"  RÈTOL  {c.nom} · {c.descripcio}  (fragment #{c.phrase_id}, "
              f"es mostra a +{c.start_ts + DELAY:.1f} s)")
    for key, label in EXPECT.items():
        n = sum(key in x for x in names)
        good = n == 1
        ok &= good
        print(f"  [{'OK' if good else 'FALLA'}] {label}: {n} rètol(s)")
    bcn = sum("barcelona" in x for x in names)
    ok &= bcn == 0
    print(f"  [{'OK' if bcn == 0 else 'FALLA'}] Barcelona ignorada ({bcn} rètols)")
    dup = len(names) != len(set(names))
    ok &= not dup
    print(f"  [{'OK' if not dup else 'FALLA'}] sense repeticions")
    return ok, lat


async def main() -> None:
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    lats: list[float] = []
    passed = 0
    async with AinaClient() as client:
        for i in range(rounds):
            print(f"\n=== Ronda {i + 1}/{rounds} ===")
            ok, lat = await run_round(client)
            passed += ok
            lats += lat
    print(f"\nRondes correctes: {passed}/{rounds}")
    print(f"Latència ALIA-40b: mitjana {statistics.mean(lats):.2f} s, "
          f"mediana {statistics.median(lats):.2f} s, màx {max(lats):.2f} s ({len(lats)} crides)")
    sys.exit(0 if passed == rounds else 1)


if __name__ == "__main__":
    asyncio.run(main())
