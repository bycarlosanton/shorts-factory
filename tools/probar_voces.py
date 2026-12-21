"""Genera la misma frase con varias voces es-* de Edge TTS para compararlas de oído.
No usa claves ni toca YouTube. Salida: out/voces/*.mp3 + lista.txt con las voces que existen."""
import asyncio
from pathlib import Path

import edge_tts

TEXTO = ("Este asesino te gana siempre. ¿Lo salvas o huyes? Tienes tres segundos para decidir, "
         "y mientras más lo piensas, más raro se pone el mapa. Comenta A o B.")
CANDIDATAS = ["es-MX-JorgeNeural", "es-MX-DaliaNeural", "es-MX-DaliaMultilingualNeural",
              "es-MX-JorgeMultilingualNeural", "es-US-AlonsoNeural", "es-US-PalomaNeural",
              "es-CO-GonzaloNeural", "es-AR-TomasNeural"]
OUT = Path("out/voces")


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    existentes = {v["ShortName"]: v for v in await edge_tts.list_voices()
                  if v["Locale"].startswith("es-") or "Multilingual" in v["ShortName"]}
    (OUT / "lista.txt").write_text("\n".join(
        f"{n}\t{v['Gender']}\t{v['Locale']}" for n, v in sorted(existentes.items())), encoding="utf-8")
    informe = []
    for nombre in CANDIDATAS:
        if nombre not in existentes:
            informe.append(f"{nombre}: NO existe en Edge TTS")
            continue
        for rate in ("+0%", "+8%"):
            f = OUT / f"{nombre}_{rate.strip('+%')}.mp3"
            try:
                await edge_tts.Communicate(TEXTO, nombre, rate=rate).save(str(f))
                informe.append(f"{f.name}: ok")
            except Exception as exc:  # noqa: BLE001
                informe.append(f"{nombre} {rate}: ERROR {type(exc).__name__}: {str(exc)[:120]}")
    (OUT / "informe.txt").write_text("\n".join(informe), encoding="utf-8")
    print("\n".join(informe))


asyncio.run(main())
