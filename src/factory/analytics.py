"""Analítica y retroalimentación: métricas por video → puntaje → rendimiento por formato.

puntaje = 0.55·retención + 0.30·alcance + 0.15·interacción   (0 a 1)
  retención   = % promedio visto (YouTube Analytics; en Shorts puede pasar de 100 por bucles) / 150
  alcance     = log10(vistas + 1) / 6
  interacción = (likes + 2·compartidos + comentarios) / vistas · 20
Sin YouTube Analytics (permiso faltante) se usa 0.6·alcance + 0.4·interacción.
El planeador usa performance.json para elegir formato (bandido UCB) y como ejemplos.
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from . import config as C
from . import state, youtube

LOG = logging.getLogger("factory.analytics")


def score(m: dict) -> float:
    views = float(m.get("views", 0) or 0)
    reach = min(1.0, math.log10(views + 1) / 6)
    inter = min(1.0, (m.get("likes", 0) + 2 * m.get("shares", 0) + m.get("comments", 0))
                / max(views, 1) * 20)
    if m.get("averageViewPercentage") is not None:
        ret = min(1.0, float(m["averageViewPercentage"]) / 150)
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
        state.save_performance(aggregate(hist))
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
    state.save_history(hist)
    perf = aggregate(hist)
    state.save_performance(perf)
    summary["performance"] = perf
    return summary
