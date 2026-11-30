"""Respuestas simuladas para FACTORY_MOCK=1 (pruebas sin red)."""
from __future__ import annotations

import copy
import re

TRENDS = [
    {"source": "mock", "title": "Obby imposible de 1000 niveles", "score": 0.9, "region": "MX"},
    {"source": "mock", "title": "Nuevo evento de Halloween en Roblox", "score": 0.8, "region": "US"},
    {"source": "mock", "title": "Tycoon de pizzas récord mundial", "score": 0.6, "region": "MX"},
    {"source": "mock", "title": "Juego de terror en el hospital abandonado", "score": 0.5,
     "region": "US"},
]

IDEAS = {"ideas": [
    {"topic": "obbys imposibles", "format": "top",
     "title_idea": "3 obbys que nadie ha terminado en Roblox",
     "angle": "el más difícil no es el más largo", "opinion": "el nivel de hielo es injusto",
     "hook": "Esto es casi imposible", "keywords": ["obby", "difícil"]},
    {"topic": "mito de la cuenta borrada", "format": "mito",
     "title_idea": "¿Te pueden borrar la cuenta por saltar mucho?",
     "angle": "mito viral", "opinion": "es pura leyenda", "hook": "¿Mito o verdad?",
     "keywords": ["mito"]},
    {"topic": "tipos de jugadores en un tycoon", "format": "tier",
     "title_idea": "Tier list de jugadores en un tycoon",
     "angle": "el que ahorra todo es el peor", "opinion": "el ahorrador es aburrido",
     "hook": "¿Cuál eres tú?", "keywords": ["tycoon"]},
]}

SCRIPT_TOP = {
    "title": "3 obbys que casi NADIE termina en Roblox 😳",
    "description": "Los obbys más injustos que he visto. ¿Cuál has terminado tú? "
                   "#roblox #shorts #obby",
    "tags": ["roblox", "obby", "roblox español", "shorts", "gaming"],
    "hook_text": "CASI NADIE LO LOGRA",
    "character": {"name": "Bloky", "use_mascot": True,
                  "visual": "original cute blocky toy character, orange hoodie"},
    "opinion": "Para mí el obby de hielo es el más injusto porque no depende de tu habilidad",
    "scenes": [
        {"narration": "Hay obbys tan difíciles que casi nadie ha llegado al final. "
                      "Y el número uno me hizo apagar la compu.",
         "background": "giant floating obstacle course in the sky above clouds, colorful "
                       "platforms, dramatic sunset",
         "character_action": "looking shocked with hands on head", "emotion": "shocked",
         "emphasis": ["difíciles", "número", "uno"],
         "overlay": {"type": "none", "value": ""}, "motion": "push_in"},
        {"narration": "Número tres: la torre de lava. Cada piso sube la lava más rápido "
                      "y un error te regresa al inicio.",
         "background": "tall tower of blocky platforms surrounded by rising glowing lava, "
                       "orange light",
         "character_action": "jumping nervously", "emotion": "scared",
         "emphasis": ["lava", "inicio"],
         "overlay": {"type": "number", "value": "#3"}, "motion": "pan_left"},
        {"narration": "Número dos: el obby invisible. Las plataformas solo aparecen "
                      "medio segundo, así que tienes que memorizar todo.",
         "background": "dark void with faint glowing translucent platforms, neon blue mist",
         "character_action": "thinking with hand on chin", "emotion": "thinking",
         "emphasis": ["invisible", "memorizar"],
         "overlay": {"type": "number", "value": "#2"}, "motion": "drift"},
        {"narration": "Y el número uno: el obby de hielo. Todo resbala, hasta los botones, "
                      "y el último salto es pura suerte.",
         "background": "icy blocky glacier obstacle course, slippery blue ice platforms, "
                       "snow particles",
         "character_action": "slipping and falling comically", "emotion": "angry",
         "emphasis": ["hielo", "suerte"],
         "overlay": {"type": "number", "value": "#1"}, "motion": "shake"},
        {"narration": "Para mí el obby de hielo es el más injusto porque no depende de tu "
                      "habilidad. ¿Tú cuál ya terminaste? Te leo en comentarios.",
         "background": "cozy blocky game lobby with trophies and spawn point, warm lights",
         "character_action": "pointing at the camera smiling", "emotion": "happy",
         "emphasis": ["injusto", "comentarios"],
         "overlay": {"type": "none", "value": ""}, "motion": "pull_out"},
    ],
    "loop_line": "Y si crees que es fácil, vuelve a ver el número uno.",
}


EXTRA_SCENE = {
    "narration": "Y ojo, porque este casi nadie lo nota: hay un atajo escondido detrás de la cascada.",
    "background": "hidden waterfall cave with glowing blocky crystals, mysterious light",
    "character_action": "peeking curiously", "emotion": "thinking",
    "emphasis": ["atajo", "cascada"], "overlay": {"type": "none", "value": ""}, "motion": "pan_right",
}
OVERLAY_VALUES = {"number": ["#3", "#2", "#1", "#0"], "tier": ["S", "A", "B", "C", "D"],
                  "choice": ["A: Saltar la lava", "B: Esperar el puente"], "verdict": ["MITO"]}


def _script_for(fmt: str, n_scenes: int = 5, overlay: str | None = None) -> dict:
    """Guion simulado que cumple la estructura pedida (escenas y overlays del formato)."""
    s = copy.deepcopy(SCRIPT_TOP)
    overlay = overlay or {"top": "number", "mito": "verdict", "tier": "tier",
                          "que_harias": "choice"}.get(fmt, "none")
    while len(s["scenes"]) < n_scenes:
        s["scenes"].insert(-1, copy.deepcopy(EXTRA_SCENE))
    for sc in s["scenes"]:
        sc["overlay"] = {"type": "none", "value": ""}
    middle = s["scenes"][1:-1]
    if overlay == "verdict":
        middle[-1]["overlay"] = {"type": "verdict", "value": "MITO"}
        s["hook_text"] = "¿MITO O VERDAD?"
        s["title"] = "¿Te borran la cuenta por saltar mucho en Roblox?"
    elif overlay in OVERLAY_VALUES:
        for sc, val in zip(middle, OVERLAY_VALUES[overlay]):
            sc["overlay"] = {"type": overlay, "value": val}
    return s


def llm_response(purpose: str, prompt: str):
    if purpose == "ideas":
        return copy.deepcopy(IDEAS)
    if purpose == "script":
        fmt = re.search(r"FORMATO:\s*(\w+)", prompt)
        rng = re.search(r"Entre (\d+) y (\d+) escenas", prompt)
        ov = re.search(r'para este formato usa "(\w+)"', prompt)
        return _script_for(fmt.group(1) if fmt else "top", int(rng.group(1)) if rng else 5,
                           ov.group(1) if ov else None)
    return {"ok": True}
