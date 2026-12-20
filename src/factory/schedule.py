"""Horarios por día de la semana, ajustados con los resultados.

Cada día tiene dos turnos ("mediodia" y "tarde") con una hora inicial en config
(publish.slots_by_weekday) y varias horas posibles (publish.slot_options). Para cada fecha se
elige una hora por turno con muestreo de Thompson sobre el puntaje de los videos publicados en
ese día y hora; con pocos datos, la hora inicial del día lleva ventaja y lo que funciona a esa
hora en otros días sirve de punto de partida. La elección se guarda en data/schedule_plan.json
para que todas las corridas de ese día usen las mismas horas.

Todas las horas son de Ciudad de México. Argentina va 3 horas adelante y Colombia 1.
"""
from __future__ import annotations

import math
import random
import re
from datetime import date, datetime, timedelta, timezone

from . import config as C
from . import state

WEEKDAYS = ["lun", "mar", "mie", "jue", "vie", "sab", "dom"]
PLAN_FILE = "schedule_plan.json"


def weekday_key(d: date) -> str:
    return WEEKDAYS[d.weekday()]


def enabled(cfg: dict) -> bool:
    return bool(C.get(cfg, "publish.slots_by_weekday"))


def _hhmm(t: str) -> str:
    hh, mm = map(int, str(t).split(":"))
    return f"{hh:02d}:{mm:02d}"


def _slot_stats(cfg: dict, history: list[dict], now: datetime) -> dict:
    """{(día, "HH:MM"): {"w", "mean", "n"}} y {"HH:MM": {...}} con olvido exponencial."""
    half_life = float(C.get(cfg, "learning.half_life_days", 21))
    by_day: dict = {}
    by_hour: dict = {}
    for h in history:
        m = h.get("metrics") or {}
        if m.get("score") is None:
            continue
        mt = re.fullmatch(r"(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})", h.get("run_id", ""))
        if not mt:
            continue
        d = date.fromisoformat(mt.group(1))
        hh = f"{mt.group(2)}:{mt.group(3)}"
        when = h.get("uploaded_at") or h.get("created_at")
        w = 1.0
        if when:
            try:
                age = (now - datetime.fromisoformat(when)).total_seconds() / 86400
                w = 0.5 ** (max(age, 0) / half_life)
            except ValueError:
                pass
        for key, table in (((weekday_key(d), hh), by_day), (hh, by_hour)):
            e = table.setdefault(key, {"w": 0.0, "sum": 0.0, "n": 0})
            e["w"] += w
            e["sum"] += w * float(m["score"])
            e["n"] += 1
    for table in (by_day, by_hour):
        for e in table.values():
            e["mean"] = e["sum"] / e["w"] if e["w"] else 0.0
    return {"day": by_day, "hour": by_hour}


def _choose(cfg: dict, wd: str, turn: str, default: str, options: list[str], st: dict,
            rng: random.Random) -> tuple[str, str]:
    if not C.get(cfg, "publish.learn_slots", True) or len(options) <= 1:
        return default, "hora inicial del día"
    base = float(C.get(cfg, "learning.default_mean", 0.3))
    home = float(C.get(cfg, "publish.default_slot_bonus", 0.05))
    k = float(C.get(cfg, "learning.prior_strength", 2))
    c = float(C.get(cfg, "learning.ucb_c", 0.25))
    if rng.random() < float(C.get(cfg, "publish.slot_explore_rate", 0.15)):
        ch = min(options, key=lambda o: (st["day"].get((wd, o), {}).get("n", 0), rng.random()))
        return ch, "exploración: hora poco probada este día"

    if not any((wd, o) in st["day"] for o in options):
        # Sin ningún video medido este día: se respeta la hora inicial de la tabla.
        return default, "hora inicial del día (todavía sin datos)"

    def val(o: str) -> float:
        hour = st["hour"].get(o)
        prior = (hour["mean"] if hour else base) + (home if o == default else 0.0)
        e = st["day"].get((wd, o), {})
        w = e.get("w", 0.0)
        mean = (w * e.get("mean", prior) + k * prior) / (w + k)
        return mean + rng.gauss(0.0, c / math.sqrt(w + 1))

    ch = max(options, key=val)
    e = st["day"].get((wd, ch))
    if e:
        why = f"mejor resultado a esta hora en {wd} (puntaje {e['mean']:.2f} en {e['n']} videos)"
    elif ch == default:
        why = "hora inicial del día (todavía sin datos)"
    else:
        why = "prometedora en otros días: toca probarla aquí"
    return ch, why


def plan_for(cfg: dict, d: date, history: list[dict] | None = None, save: bool = True) -> dict:
    """Horas de publicación de una fecha: {"mediodia": "HH:MM", "tarde": "HH:MM", "why": {...}}."""
    plan = state.load_json(PLAN_FILE, {})
    key = d.isoformat()
    if key in plan:
        return plan[key]
    wd = weekday_key(d)
    table = C.get(cfg, "publish.slots_by_weekday", {}) or {}
    options = C.get(cfg, "publish.slot_options", {}) or {}
    defaults = table.get(wd) or {}
    hist = state.history() if history is None else history
    st = _slot_stats(cfg, hist, datetime.now(timezone.utc))
    rng = random.Random(f"horario-{key}")
    out: dict = {"why": {}}
    for turn, default in defaults.items():
        default = _hhmm(default)
        opts = sorted({_hhmm(o) for o in options.get(turn, [])} | {default})
        out[turn], out["why"][turn] = _choose(cfg, wd, turn, default, opts, st, rng)
    # Separación mínima entre los dos videos del día.
    gap = float(C.get(cfg, "publish.min_gap_hours", 4))
    times = sorted(t for t2, t in out.items() if t2 != "why")
    if len(times) == 2:
        t1, t2 = (datetime.strptime(x, "%H:%M") for x in times)
        if (t2 - t1).total_seconds() / 3600 < gap:
            for turn, default in defaults.items():
                out[turn] = _hhmm(default)
                out["why"][turn] = "hora inicial (las elegidas quedaban muy juntas)"
    if save:
        plan[key] = out
        # Solo se guardan las últimas 3 semanas de planes.
        cutoff = (d - timedelta(days=21)).isoformat()
        plan = {k: v for k, v in plan.items() if k >= cutoff}
        state.save_json(PLAN_FILE, plan)
    return out


def times_for(cfg: dict, d: date) -> list[str]:
    """Horas "HH:MM" de publicación de una fecha, en orden."""
    if not enabled(cfg):
        return sorted(_hhmm(t) for t in C.get(cfg, "publish.publish_times_local", ["19:30"]))
    p = plan_for(cfg, d)
    return sorted(v for k, v in p.items() if k != "why")


def summary(cfg: dict, history: list[dict]) -> list[dict]:
    """Mejor hora probada por día de la semana, para el reporte."""
    st = _slot_stats(cfg, history, datetime.now(timezone.utc))
    rows = []
    for wd in WEEKDAYS:
        cells = sorted(((hh, e) for (d, hh), e in st["day"].items() if d == wd),
                       key=lambda kv: kv[1]["mean"], reverse=True)
        if cells:
            rows.append({"day": wd, "best": [(hh, round(e["mean"], 3), e["n"]) for hh, e in cells[:3]]})
    return rows
