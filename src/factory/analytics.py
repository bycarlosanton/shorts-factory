"""Analítica y retroalimentación: métricas por video → puntaje → aprendizaje.

Con YouTube Analytics (lo normal: el token ya tiene el permiso):
  puntaje = 0.35·se quedó + 0.20·retención + 0.25·alcance + 0.15·suscriptores + 0.05·interacción
  se quedó     = vistas comprometidas / vistas  (el "Stayed to watch" de YouTube Studio)
  retención    = % promedio visto / 150 (en Shorts pasa de 100 por los bucles)
  alcance      = log10(vistas + 1) / 5       (100K vistas = 1)
  suscriptores = suscriptores ganados por cada 1,000 vistas / 10
  interacción  = (likes + 2·compartidos + comentarios) / vistas · 20
Sin vistas comprometidas se usa 0.55·retención + 0.30·alcance + 0.15·interacción, y sin
YouTube Analytics 0.6·alcance + 0.4·interacción.
learn.py usa estos puntajes para decidir juego, formato, gancho y primer cuadro.
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from . import config as C
from . import learn, state, youtube

LOG = logging.getLogger("factory.analytics")


def score(m: dict) -> float:
    views = float(m.get("views", 0) or 0)
    reach = min(1.0, math.log10(views + 1) / 5)
    inter = min(1.0, (m.get("likes", 0) + 2 * m.get("shares", 0) + m.get("comments", 0))
                / max(views, 1) * 20)
    pct = m.get("averageViewPercentage")
    ret = min(1.0, float(pct) / 150) if pct is not None else None
    engaged = m.get("engagedViews")
    if engaged is not None and views > 0:
        stay = min(1.0, float(engaged) / views)
        subs = min(1.0, float(m.get("subscribersGained") or 0) / views * 1000 / 10)
        return round(0.35 * stay + 0.20 * (ret if ret is not None else stay) + 0.25 * reach
                     + 0.15 * subs + 0.05 * inter, 4)
    if ret is not None:
        return round(0.55 * ret + 0.3 * reach + 0.15 * inter, 4)
    return round(0.6 * reach + 0.4 * inter, 4)


def aggregate(history: list[dict]) -> dict:
    by = defaultdict(list)
    for h in history:
        m = h.get("metrics") or {}
        if h.get("format") and m.get("score") is not None:
            by[h["format"]].append(m)
    perf = {}
    for fmt, ms in by.items():
        perf[fmt] = {"n": len(ms), "score": round(sum(m["score"] for m in ms) / len(ms), 4),
                     "avg_views": round(sum(m.get("views", 0) for m in ms) / len(ms), 1),
                     "avg_view_pct": round(sum(m.get("averageViewPercentage", 0) or 0 for m in ms) / len(ms), 1)}
    return perf


def due(min_interval_hours: float) -> bool:
    """True si la última actualización de métricas fue hace más de min_interval_hours."""
    last = state.load_json("learning.json", {}).get("updated_at")
    if not last:
        return True
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(last)
    except ValueError:
        return True
    return age >= timedelta(hours=min_interval_hours)


def save_learning(cfg: dict, hist: list[dict]) -> dict:
    data = {"updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "summary": learn.summary(cfg, hist)}
    state.save_json("learning.json", data)
    return data


def update(cfg: dict) -> dict:
    hist = state.history()
    min_age = timedelta(hours=float(C.get(cfg, "analytics.min_age_hours", 48)))
    lookback = timedelta(days=float(C.get(cfg, "analytics.lookback_days", 60)))
    now = datetime.now(timezone.utc)
    targets = []
    for h in hist:
        if not h.get("video_id") or not h.get("uploaded_at"):
            continue
        age = now - datetime.fromisoformat(h["uploaded_at"])
        if min_age <= age <= lookback:
            targets.append(h)
    summary = {"checked": len(targets), "analytics_ok": False, "errors": []}
    if not targets:
        # Los puntajes se recalculan con la fórmula vigente aunque no haya videos nuevos.
        for h in hist:
            if (h.get("metrics") or {}).get("views") is not None:
                h["metrics"]["score"] = score(h["metrics"])
        state.save_history(hist)
        state.save_performance(aggregate(hist))
        save_learning(cfg, hist)
        return summary
    ids = [h["video_id"] for h in targets]
    stats = youtube.video_status(ids)
    adv: dict = {}
    try:
        start = min(h["uploaded_at"][:10] for h in targets)
        adv = youtube.analytics(ids, start, now.strftime("%Y-%m-%d"))
        summary["analytics_ok"] = True
    except Exception as exc:  # noqa: BLE001
        summary["errors"].append(f"YouTube Analytics: {exc}")
        LOG.warning("YouTube Analytics no disponible: %s", exc)
    for h in targets:
        vid = h["video_id"]
        st = stats.get(vid)
        if not st:
            h["status"] = "no_encontrado"
            continue
        s = st.get("statistics", {})
        m = {"views": int(s.get("viewCount", 0)), "likes": int(s.get("likeCount", 0)),
             "comments": int(s.get("commentCount", 0)), "shares": 0,
             "checked_at": now.isoformat(timespec="seconds")}
        if vid in adv:
            a = adv[vid]
            m.update({"views": int(a.get("views", m["views"])), "shares": int(a.get("shares", 0)),
                      "averageViewPercentage": a.get("averageViewPercentage"),
                      "averageViewDuration": a.get("averageViewDuration"),
                      "engagedViews": a.get("engagedViews"),
                      "subscribersGained": a.get("subscribersGained")})
        m["score"] = score(m)
        h["metrics"] = m
        h["privacy_now"] = st.get("status", {}).get("privacyStatus")
    by_id = {h["run_id"]: h for h in targets}
    hist = [by_id.get(h["run_id"], h) for h in hist]
    for h in hist:   # videos fuera de la ventana: mismo puntaje con la fórmula vigente
        if h["run_id"] not in by_id and (h.get("metrics") or {}).get("views") is not None:
            h["metrics"]["score"] = score(h["metrics"])
    state.save_history(hist)
    perf = aggregate(hist)
    state.save_performance(perf)
    summary["performance"] = perf
    summary["learning"] = save_learning(cfg, hist)["summary"]
    return summary
