"""Aprendizaje: con las métricas de cada video decide qué probar en el siguiente.

Cada video guarda sus "decisiones" (juego, formato, estilo de gancho, primer cuadro y horario).
Cuando la analítica trae sus métricas, cada decisión recibe el puntaje del video. Para el
siguiente video, cada dimensión se elige con un bandido (muestreo de Thompson):

  valor = media reciente (con olvido: vale más lo de las últimas semanas, y con pocos videos
          se acerca al punto de partida) + ruido que es mayor para lo poco probado

Así el canal explota lo que funciona (hoy, Dandy's World y los dilemas) sin encerrarse en un
solo tipo de video: lo poco probado y lo nuevo de las tendencias siguen apareciendo.
Lo que se elige y por qué queda en idea["decision"] y en el historial.
"""
from __future__ import annotations

import math
import random
import re
from datetime import datetime, timezone

from . import config as C
from .safety import norm

DIMENSIONS = ("format", "game", "hook_style", "opening", "slot")
FREE_GAME = "libre"     # "brazo" para dejar que el planeador elija juego según tendencias

HOOK_STYLES = {
    "pregunta": "una pregunta directa que el espectador quiera contestar ("
                "¿Lo salvas o huyes?)",
    "giro": "una afirmación sorprendente o polémica que suene a error (Este rol es el peor "
            "del juego.)",
    "reto": "un reto al espectador (Apuesto a que no pasas el número uno.)",
    "peligro": "algo a punto de salir mal, en presente (Te quedan 3 segundos y viene el asesino.)",
    "secreto": "algo que casi nadie sabe del juego, sin prometer nada falso (Casi nadie ve este "
               "detalle.)",
}

OPENINGS = {
    # Primer cuadro del video: lo que se ve antes de que alguien decida deslizar.
    "accion": "Bloky en plena acción dentro de la escena (corriendo, saltando, escapando), "
              "nunca parado de frente",
    "reaccion": "Bloky en primer plano con cara de sorpresa o miedo, reaccionando a algo",
    "escena": "la escena del juego sola, en el momento más tenso, sin personaje",
}


def _game_key(name: str) -> str:
    return " ".join(re.findall(r"[a-z0-9ñ]+", norm(name or "").replace("'", "")))


def game_of_entry(cfg: dict, h: dict) -> str | None:
    """Juego de un video del historial (campo game, o deducido del título/tema)."""
    from .planner import game_of  # import tardío: planner importa este módulo
    if h.get("game"):
        return h["game"]
    # Videos viejos sin campo "game": solo se reconocen los juegos de la lista (el tema libre
    # suele ser una frase, no un juego, y ensuciaría el aprendizaje).
    return game_of(cfg, f"{h.get('title', '')} {h.get('topic', '')}")


def value_of(cfg: dict, h: dict, dim: str):
    if dim == "game":
        return game_of_entry(cfg, h)
    if dim == "slot":
        m = re.search(r"_(\d{2})(\d{2})$", h.get("run_id", ""))
        return f"{m.group(1)}:{m.group(2)}" if m else None
    return h.get(dim)


def stats(cfg: dict, history: list[dict], dim: str, now: datetime | None = None) -> dict:
    """{valor: {"n", "mean", "w"}} con olvido exponencial por antigüedad."""
    now = now or datetime.now(timezone.utc)
    half_life = float(C.get(cfg, "learning.half_life_days", 21))
    out: dict = {}
    for h in history:
        m = h.get("metrics") or {}
        if m.get("score") is None:
            continue
        v = value_of(cfg, h, dim)
        if not v:
            continue
        if dim == "game":
            v = canonical_game(cfg, v)
        w = 1.0
        when = h.get("uploaded_at") or h.get("created_at")
        if when:
            try:
                age = (now - datetime.fromisoformat(when)).total_seconds() / 86400
                w = 0.5 ** (max(age, 0) / half_life)
            except ValueError:
                pass
        e = out.setdefault(v, {"n": 0, "w": 0.0, "sum": 0.0})
        e["n"] += 1
        e["w"] += w
        e["sum"] += w * float(m["score"])
    for e in out.values():
        e["mean"] = round(e["sum"] / e["w"], 4) if e["w"] else 0.0
        e["w"] = round(e["w"], 3)
        del e["sum"]
    return out


def canonical_game(cfg: dict, name: str) -> str:
    """Une variantes del mismo juego (Dandys World / Dandy's World) bajo un nombre."""
    from .planner import game_of
    return game_of(cfg, name) or name.strip()


def pick(cfg: dict, dim: str, candidates: list[str], st: dict, rng: random.Random,
         prior: dict | None = None) -> tuple[str, str]:
    """Bandido (muestreo de Thompson). Devuelve (elegido, motivo legible)."""
    if not candidates:
        raise ValueError(f"sin candidatos para {dim}")
    prior = prior or {}
    explore = float(C.get(cfg, "learning.explore_rate", 0.2))
    c = float(C.get(cfg, "learning.ucb_c", 0.25))
    if rng.random() < explore:
        # Exploración pura: lo menos probado (desempate al azar).
        ch = min(candidates, key=lambda v: (st.get(v, {}).get("n", 0), rng.random()))
        return ch, "exploración (se ha probado poco)"
    base = float(C.get(cfg, "learning.default_mean", 0.3))

    k = float(C.get(cfg, "learning.prior_strength", 2))

    def ucb(v: str) -> float:
        e = st.get(v, {})
        w = e.get("w", 0.0)
        p = prior.get(v, base)
        # Con pocos videos la media se acerca al punto de partida: un solo video con suerte
        # (o con mala suerte) no decide todo.
        mean = (w * e.get("mean", p) + k * p) / (w + k)
        # Muestreo de Thompson (aproximado con una normal): cuanto menos se ha probado algo,
        # más varía su valor de una corrida a otra, así que lo prometedor se repite seguido
        # pero lo demás también aparece.
        return mean + rng.gauss(0.0, c / math.sqrt(w + 1))

    ch = max(candidates, key=ucb)
    e = st.get(ch)
    if e:
        why = f"mejor resultado reciente (puntaje {e['mean']:.2f} en {e['n']} videos)"
    else:
        why = "todavía sin datos: toca probarlo"
    return ch, why


def game_candidates(cfg: dict, history: list[dict], st: dict) -> tuple[list[str], dict]:
    from .planner import priority_games
    max_games = int(C.get(cfg, "learning.max_games", 6))
    ranked = sorted(st, key=lambda g: st[g]["mean"], reverse=True)[:max_games]
    cands = list(dict.fromkeys([g["name"] for g in priority_games(cfg)] + ranked))
    cands.append(FREE_GAME)
    # Los juegos prioritarios arrancan con una media optimista hasta tener datos propios.
    prior = {g["name"]: float(C.get(cfg, "learning.priority_prior", 0.45))
             for g in priority_games(cfg)}
    return cands, prior


def decide(cfg: dict, history: list[dict], rng: random.Random, formats: list[str],
           last_format: str | None = None) -> dict:
    """Decide juego, formato, estilo de gancho y primer cuadro del próximo video."""
    decision: dict = {"why": {}}
    if not C.get(cfg, "learning.enabled", True):
        return decision
    # formato (sin repetir el último)
    fst = stats(cfg, history, "format")
    fc = [f for f in formats if f != last_format] or formats
    decision["format"], decision["why"]["format"] = pick(cfg, "format", fc, fst, rng)
    # juego
    gst = stats(cfg, history, "game")
    gc, prior = game_candidates(cfg, history, gst)
    g, why = pick(cfg, "game", gc, gst, rng, prior)
    decision["game"] = None if g == FREE_GAME else g
    decision["why"]["game"] = why if g != FREE_GAME else "juego libre según tendencias (exploración)"
    # gancho
    styles = [s for s in C.get(cfg, "learning.hook_styles", list(HOOK_STYLES)) if s in HOOK_STYLES]
    hst = stats(cfg, history, "hook_style")
    decision["hook_style"], decision["why"]["hook_style"] = pick(cfg, "hook_style", styles, hst, rng)
    # primer cuadro
    opens = [o for o in C.get(cfg, "learning.openings", list(OPENINGS)) if o in OPENINGS]
    ost = stats(cfg, history, "opening")
    decision["opening"], decision["why"]["opening"] = pick(cfg, "opening", opens, ost, rng)
    return decision


def summary(cfg: dict, history: list[dict], top: int = 3) -> dict:
    """Lo mejor y lo peor por dimensión, para el reporte semanal."""
    out = {}
    for dim in DIMENSIONS:
        st = stats(cfg, history, dim)
        ranked = sorted(st.items(), key=lambda kv: kv[1]["mean"], reverse=True)
        out[dim] = [{"value": k, **v} for k, v in ranked[:top]]
    return out
