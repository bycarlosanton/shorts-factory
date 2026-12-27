"""Guion: JSON con escenas (narración es-MX + prompt visual en inglés), validado y saneado."""
from __future__ import annotations

import json
import logging
import re

from . import config as C
from . import learn, llm
from .safety import find_banned, find_sensitive, norm, sanitize_prompt, tokens_overlap

LOG = logging.getLogger("factory.script")

OVERLAYS = {"none", "number", "verdict", "choice", "tier"}
MOTIONS = {"push_in", "pull_out", "pan_left", "pan_right", "shake", "drift"}
EMOTIONS = {"happy", "shocked", "angry", "sad", "cool", "scared", "thinking"}

SYSTEM = ("Eres guionista de YouTube Shorts en español de México con voz propia. "
          "Escribes para ser narrado en voz alta: frases cortas, ritmo rápido, cero relleno. "
          "Respondes SOLO con JSON válido.")


# Errores que, si son lo único que queda tras los reintentos, se arreglan solos en vez de tirar
# toda la corrida (antes un solo "la opinión no aparece" dejaba un horario sin video).
SOFT_PREFIXES = ("el narrador elige", "la opinión no aparece", "la escena 1 tiene", "la primera frase",
                 "la narración se queda un poco corta")
# Frases con las que el narrador elige una opción (prohibido en los dilemas v2).
CHOOSES = re.compile(r"\b(yo (elegir[ií]a|escoger[ií]a|har[ií]a|me quedo|voy con|tomar[ií]a|prefiero|"
                     r"elijo|escojo)|mi elecci[oó]n|la mejor opci[oó]n es|sin duda (la )?(a|b)\b|"
                     r"yo (iría|ir[ií]a) por)", re.I)
BAD_OPENERS = ("hola", "hoy te", "hoy les", "en este video", "en este short", "bienvenid",
               "qué onda", "que onda", "hey", "sabías que hoy")


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text or ""))


_SHORT_RE = re.compile(r"narración total debe tener \d+-\d+ palabras \(tiene (\d+)\)")


def _missing_words(cfg: dict, errors: list[str]) -> int:
    """Cuántas palabras le faltaron al intento anterior (0 si no fue por corto)."""
    lo_w = int(C.get(cfg, "script.min_words", 85))
    for e in errors:
        m = _SHORT_RE.search(e)
        if m and int(m.group(1)) < lo_w:
            return lo_w + 10 - int(m.group(1))
    return 0


def _prompt(cfg: dict, idea: dict, errors: list[str] | None) -> str:
    fmt = idea["format"]
    spec = C.get(cfg, f"formats.{fmt}", {})
    lo, hi = spec.get("scenes", [5, 8])
    mascot = C.get(cfg, "channel.mascot", {})
    mascot_txt = (f"Puedes usar a la mascota del canal, {mascot.get('name')}, como protagonista "
                  f"(pon use_mascot=true)." if mascot.get("enabled") else "")
    series = idea.get("series") or {}
    series_txt = ""
    if series.get("name") and series.get("part"):
        series_txt = (f"\n- Es la PARTE {series['part']} de la serie de {series['name']}: el título termina "
                      f"con \" | Parte {series['part']}\" y la última escena invita en pocas palabras a "
                      f"seguir el canal para la parte {int(series['part']) + 1}, sin romper el bucle.")
    hook_words = int(C.get(cfg, "script.max_hook_words", 12))
    style = idea.get("hook_style")
    if style in learn.HOOK_STYLES:
        series_txt += f"\n- Estilo del gancho: {learn.HOOK_STYLES[style]}."
    opening = idea.get("opening")
    if opening in learn.OPENINGS:
        series_txt += (f"\n- Primer cuadro (escena 1): {learn.OPENINGS[opening]}. Es lo que se ve "
                       f"antes de que alguien decida deslizar.")
    if spec.get("opinion_mode") == "dilema":
        opinion_rule = ("- Incluye la OPINIÓN propia del narrador en alguna escena, pero SOBRE LO DIFÍCIL del "
                        "dilema (por qué es injusto, qué tiene de tramposo cada opción). El narrador NO elige "
                        "A ni B, no dice qué haría ni cuál es mejor: la decisión es del espectador.")
    else:
        opinion_rule = "- Incluye la OPINIÓN propia del narrador de forma explícita en alguna escena."
    fix = ""
    if errors:
        fix = "\nTU INTENTO ANTERIOR FALLÓ ESTAS VALIDACIONES, CORRÍGELAS:\n- " + "\n- ".join(errors)
        faltan = _missing_words(cfg, errors)
        if faltan:
            fix += (f"\n- Te faltaron unas {faltan} palabras: agrega una frase completa a cada escena "
                    f"desde la 2 (la escena 1 sigue corta). Cuenta las palabras antes de responder.")
    lo_w = int(C.get(cfg, "script.min_words", 85))
    per_scene = max(12, -(-(lo_w + 10 - hook_words) // max(1, lo - 1)))
    return f"""FORMATO: {fmt}
ESTRUCTURA: {spec.get('instructions', '').strip()}
IDEA: {json.dumps({k: v for k, v in idea.items() if not k.startswith('_') and k != 'decision'}, ensure_ascii=False)}
PERSONALIDAD: {C.get(cfg, 'channel.persona', '').strip()}
{mascot_txt}

Escribe el guion de un Short vertical de 35 a 55 segundos.
- Entre {lo} y {hi} escenas. Total de {C.get(cfg, 'script.min_words')} a {C.get(cfg, 'script.max_words')} palabras
  de narración; máximo {C.get(cfg, 'script.max_words_per_scene')} palabras por escena.
  Las escenas 2 en adelante llevan al menos {per_scene} palabras cada una (dos frases completas);
  si te quedas corto el video no se publica.
- GANCHO (lo más importante: la mayoría desliza en el primer segundo): la escena 1 tiene
  máximo {hook_words} palabras y su primera frase (máximo 7 palabras) entra directo al conflicto,
  la pregunta o el giro. Prohibido saludar, presentarte o decir "hoy te voy a", "en este video".
  Ejemplos del tono: "Este asesino te gana siempre.", "¿Lo salvas o huyes?".{series_txt}
{opinion_rule}
- Termina con una frase que conecte con el inicio para que el video se vea en bucle.
- Español de México natural, sin groserías, apto para todo público adolescente.
- No afirmes datos que no sean seguros; si es rumor, dilo como rumor.
- "background": prompt EN INGLÉS de un escenario de bloques SIN personajes ni texto.
- "character_action": acción del personaje en inglés (o "none" si la escena no lo lleva).
- "overlay": tipo uno de {sorted(OVERLAYS)}; para este formato usa "{spec.get('overlay', 'none')}"
  donde aplique (number → "#3"; verdict → "MITO" o "VERDAD"; tier → "S","A","B","C";
  choice → "A: texto corto" o "B: texto corto").
- "motion": uno de {sorted(MOTIONS)}. "emotion": uno de {sorted(EMOTIONS)}.
- "emphasis": 1 a 3 palabras EXACTAS de la narración de esa escena para remarcar.
{fix}
JSON exacto:
{{"title": "máx 80 caracteres, puede nombrar el juego", "description": "2 frases + 3 hashtags",
  "tags": ["..."], "hook_text": "2 a 5 palabras en mayúsculas", "opinion": "...",
  "character": {{"name": "...", "use_mascot": true, "visual": "descripción visual en inglés"}},
  "scenes": [{{"narration": "...", "background": "...", "character_action": "...",
     "emotion": "...", "emphasis": ["..."], "overlay": {{"type": "...", "value": "..."}},
     "motion": "..."}}],
  "loop_line": "..."}}"""


def validate(cfg: dict, s: dict, fmt: str) -> list[str]:
    errs: list[str] = []
    spec = C.get(cfg, f"formats.{fmt}", {})
    lo, hi = spec.get("scenes", [5, 8])
    scenes = s.get("scenes") or []
    if not (lo <= len(scenes) <= hi):
        errs.append(f"debe tener entre {lo} y {hi} escenas (tiene {len(scenes)})")
    total = sum(word_count(sc.get("narration", "")) for sc in scenes)
    lo_w = int(C.get(cfg, "script.min_words", 85))
    slack = int(C.get(cfg, "script.short_words_slack", 15))
    if lo_w - slack <= total < lo_w:
        # Un Short de 30-35 s también sirve: si es lo único que falla, se acepta.
        errs.append(f"la narración se queda un poco corta ({total} palabras; ideal {lo_w}+)")
    elif not (lo_w <= total <= C.get(cfg, "script.max_words", 150)):
        errs.append(f"la narración total debe tener {C.get(cfg, 'script.min_words')}-"
                    f"{C.get(cfg, 'script.max_words')} palabras (tiene {total})")
    mx = C.get(cfg, "script.max_words_per_scene", 32)
    for i, sc in enumerate(scenes):
        n = word_count(sc.get("narration", ""))
        if n == 0:
            errs.append(f"escena {i + 1} sin narración")
        elif n > mx:
            errs.append(f"escena {i + 1} tiene {n} palabras (máximo {mx})")
        if not sc.get("background"):
            errs.append(f"escena {i + 1} sin background")
    if not s.get("title"):
        errs.append("falta title")
    if len(s.get("title", "")) > 95:
        errs.append("title demasiado largo")
    text = " ".join([s.get("title", ""), s.get("description", "")] +
                    [sc.get("narration", "") for sc in scenes])
    banned = find_banned(text, C.get(cfg, "script.banned_words", []))
    if banned:
        errs.append(f"contiene palabras prohibidas: {banned}")
    sens = find_sensitive(text, C.get(cfg, "script.sensitive_topics", []))
    if sens:
        errs.append(f"toca temas sensibles: {sens}")
    opinion = s.get("opinion", "")
    if word_count(opinion) < 5:
        errs.append("falta una opinión propia concreta (campo opinion)")
    elif not any(tokens_overlap(opinion, sc.get("narration", "")) >= 0.35 for sc in scenes):
        errs.append("la opinión no aparece en la narración")
    if scenes:
        first = (scenes[0].get("narration") or "").strip()
        n1 = word_count(first)
        mx_hook = int(C.get(cfg, "script.max_hook_words", 12))
        if n1 > mx_hook:
            errs.append(f"la escena 1 tiene {n1} palabras (máximo {mx_hook} para el gancho)")
        low = norm(first)
        if any(low.startswith(norm(b)) for b in BAD_OPENERS):
            errs.append("la primera frase saluda o presenta en vez de entrar directo al gancho")
    if spec.get("opinion_mode") == "dilema":
        elige = [sc.get("narration", "") for sc in scenes if CHOOSES.search(sc.get("narration", ""))]
        if elige:
            errs.append("el narrador elige una opción; en el dilema debe dejar la decisión al espectador")
    want = spec.get("overlay", "none")
    if want != "none" and not any((sc.get("overlay") or {}).get("type") == want for sc in scenes):
        errs.append(f"el formato {fmt} requiere overlays de tipo {want}")
    return errs


def normalize(cfg: dict, s: dict, fmt: str) -> dict:
    banned_visual = C.get(cfg, "visual.banned_prompt_words", [])
    style = C.get(cfg, "visual.style", "").strip()
    suffix = C.get(cfg, "visual.suffix", "")
    scenes = s["scenes"]
    loop = (s.get("loop_line") or "").strip()
    last = scenes[-1]
    if loop and loop.lower()[:20] not in last["narration"].lower():
        candidate = last["narration"].rstrip() + " " + loop
        if word_count(candidate) <= C.get(cfg, "script.max_words_per_scene", 32) + 8:
            last["narration"] = candidate
    for i, sc in enumerate(scenes):
        sc["narration"] = re.sub(r"\s+", " ", sc["narration"]).strip()
        sc["background_prompt"] = sanitize_prompt(
            sc.get("background", "") + ", empty scene, no characters, no people", banned_visual,
            style, suffix)
        act = (sc.get("character_action") or "none").strip()
        sc["character_action"] = "none" if act.lower() in ("", "none", "no", "ninguno") else act
        ov = sc.get("overlay") or {}
        if not isinstance(ov, dict):
            ov = {"type": "none", "value": str(ov)}
        ov["type"] = ov.get("type", "none") if ov.get("type") in OVERLAYS else "none"
        ov["value"] = str(ov.get("value", ""))[:28]
        sc["overlay"] = ov
        sc["motion"] = sc.get("motion") if sc.get("motion") in MOTIONS else "drift"
        sc["emotion"] = sc.get("emotion") if sc.get("emotion") in EMOTIONS else "happy"
        words = set(re.findall(r"\w+", sc["narration"].lower()))
        sc["emphasis"] = [w for w in (sc.get("emphasis") or []) if str(w).lower() in words][:3]
        sc["index"] = i
    hook = re.sub(r"\s+", " ", s.get("hook_text", "")).strip().upper()
    s["hook_text"] = " ".join(hook.split()[:6])
    s["title"] = s["title"].strip()[:95]
    s["series"] = s.pop("_series", None) or None
    ensure_series_title(s)
    apply_opening(cfg, s, s.pop("_opening", None))
    desc = s.get("description", "").strip()
    if "IA" not in desc:
        desc += "\n\nVideo hecho con ayuda de herramientas de IA."
    s["description"] = desc[:4500]
    tags, total = [], 0
    for t in s.get("tags", []):
        t = str(t).strip().lstrip("#")[:60]
        if t and total + len(t) < 450:
            tags.append(t)
            total += len(t) + 1
    s["tags"] = tags
    ch = s.get("character") or {}
    ch["use_mascot"] = bool(ch.get("use_mascot")) and bool(C.get(cfg, "channel.mascot.enabled"))
    ch["visual_prompt"] = sanitize_prompt(
        (ch.get("visual") or "original cute blocky toy character") +
        ", full body, standing, front view, centered, plain pure white background, "
        "no shadow on background", banned_visual, style, suffix)
    s["character"] = ch
    s["format"] = fmt
    spec = C.get(cfg, f"formats.{fmt}", {})
    s["format_version"] = spec.get("version", 1)
    if spec.get("opinion_mode") == "dilema":
        close_dilemma(s)
    return s


def write(cfg: dict, idea: dict, runlog=None, quota=None) -> dict:
    fmt = idea["format"]
    errors: list[str] | None = None
    last_errors: list[str] = []
    best_soft: dict | None = None
    # Modelos que ya dieron un guion inválido en esta corrida: el siguiente intento va a otro.
    # (dic 2026: con gemini-flash-latest saturado, flash-lite dio 3 guiones de ~57 palabras
    # seguidos y se perdió el Short de la tarde.)
    avoid: set[str] = set()
    for attempt in range(int(C.get(cfg, "script.max_retries", 3))):
        data = llm.complete_json(cfg, SYSTEM, _prompt(cfg, idea, errors), "script",
                                 runlog=runlog, quota=quota, avoid=set(avoid))
        used = llm.LAST.get("used")
        if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
            errors = ["la respuesta no tiene la forma pedida (falta scenes)"]
            if used and not used.startswith("mock/"):
                avoid.add(used)
            continue
        data["scenes"] = [sc for sc in data["scenes"] if isinstance(sc, dict)]
        data["_series"] = idea.get("series")
        data["_opening"] = idea.get("opening")
        errors = validate(cfg, data, fmt)
        if not errors:
            return normalize(cfg, data, fmt)
        if all(e.startswith(SOFT_PREFIXES) for e in errors):
            best_soft = data
        elif used and not used.startswith("mock/"):
            avoid.add(used)
        last_errors = errors
        LOG.warning("guion inválido (intento %d, %s): %s", attempt + 1, used, errors)
    if best_soft is not None:
        LOG.warning("acepto el guion con detalles menores corregidos: %s", last_errors)
        if runlog:
            runlog.warn(f"guion aceptado con ajustes: {last_errors}")
        return normalize(cfg, repair(cfg, best_soft), fmt)
    raise RuntimeError(f"no se obtuvo un guion válido: {last_errors}")


OPENING_ACTION = "running toward the camera escaping from danger, dynamic action pose, motion blur"
OPENING_REACTION = "close-up of the face with a shocked scared expression, leaning toward the camera"


def apply_opening(cfg: dict, s: dict, opening: str | None) -> dict:
    """Ajusta la escena 1 según el primer cuadro elegido (para medir cuál retiene más)."""
    if not opening or not s.get("scenes"):
        return s
    first = s["scenes"][0]
    mascot_on = bool(C.get(cfg, "channel.mascot.enabled"))
    if opening in ("accion", "reaccion") and mascot_on:
        act = (first.get("character_action") or "none").strip()
        if opening == "reaccion":
            first["character_action"] = OPENING_REACTION
            first["emotion"] = first.get("emotion") if first.get("emotion") in ("shocked", "scared") else "shocked"
            first["motion"] = "push_in"
        else:
            if act == "none" or any(w in act.lower() for w in ("standing", "front view", "posing")):
                first["character_action"] = OPENING_ACTION
            first["motion"] = "shake"
        s.setdefault("character", {})["use_mascot"] = True
    elif opening == "escena":
        first["character_action"] = "none"
        first["motion"] = "push_in"
    s["opening"] = opening
    return s


def ensure_series_title(s: dict) -> dict:
    """Si el video es parte de una serie, el título termina en " | Parte N"."""
    series = s.get("series") or {}
    part = series.get("part")
    if part and f"parte {part}" not in (s.get("title") or "").lower():
        tag = f" | Parte {part}"
        s["title"] = (s.get("title") or "").strip()[:95 - len(tag)].rstrip(" |-–") + tag
    return s


def close_dilemma(s: dict) -> dict:
    """Pone las dos opciones juntas (A y B) en la última escena, para votar en comentarios."""
    opts: dict[str, str] = {}
    for sc in s["scenes"]:
        ov = sc.get("overlay") or {}
        val = str(ov.get("value", "")).strip()
        if ov.get("type") == "choice" and val[:1].upper() in ("A", "B"):
            opts.setdefault(val[:1].upper(), val[2:].strip(" :")[:22])
    if len(opts) == 2:
        s["scenes"][-1]["overlay"] = {"type": "choice",
                                      "value": f"A: {opts['A']} | B: {opts['B']}"}
    return s


def repair(cfg: dict, s: dict) -> dict:
    """Arregla los errores menores: mete la opinión en la narración y recorta el gancho."""
    scenes = s["scenes"]
    # Solo en los dilemas: en los demás formatos elegir ("yo me quedo con…") ES la opinión.
    dilema = C.get(cfg, f"formats.{s.get('format') or ''}.opinion_mode") == "dilema"
    if dilema:
        for sc in scenes:  # quita las frases en las que el narrador elige
            parts = re.split(r"(?<=[.!?])\s+", sc.get("narration", ""))
            kept = [x for x in parts if not CHOOSES.search(x)]
            if kept and len(kept) < len(parts):
                sc["narration"] = " ".join(kept)
    opinion = (s.get("opinion") or "").strip()
    if dilema and CHOOSES.search(opinion):
        opinion = ""  # no volver a meter una elección por la puerta de la opinión
    if opinion and not any(tokens_overlap(opinion, sc.get("narration", "")) >= 0.35 for sc in scenes):
        target = scenes[-2] if len(scenes) > 2 else scenes[-1]
        target["narration"] = (target.get("narration", "").rstrip() + " " + opinion).strip()
    first = scenes[0]
    words = (first.get("narration") or "").split()
    mx = int(C.get(cfg, "script.max_hook_words", 12))
    if len(words) > mx:
        # Lo que sobra del gancho pasa a la escena 2 para no perder información.
        cut = " ".join(words[:mx]).rstrip(",;") + "."
        rest = " ".join(words[mx:])
        first["narration"] = cut
        if len(scenes) > 1:
            scenes[1]["narration"] = (rest + " " + scenes[1].get("narration", "")).strip()
    low = norm(first.get("narration", ""))
    for b in BAD_OPENERS:
        if low.startswith(norm(b)):
            parts = re.split(r"(?<=[.!?¡¿])\s+", first["narration"], maxsplit=1)
            if len(parts) == 2 and parts[1].strip():
                first["narration"] = parts[1].strip()
            break
    return s
