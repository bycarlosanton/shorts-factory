"""Reporte semanal en Markdown: producción, métricas, rendimiento por formato,
videos pendientes de publicar (bandeja), salud de proveedores y cuotas."""
from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config as C
from . import github, state

LOG = logging.getLogger("factory.report")


def _runs_since(days: int) -> list[dict]:
    out = []
    since = datetime.now(timezone.utc) - timedelta(days=days)
    for f in (C.data_dir() / "runs").glob("*/run.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if datetime.fromisoformat(d.get("started", "1970-01-01T00:00:00+00:00")) >= since:
            out.append(d)
    return sorted(out, key=lambda d: d["started"])


def build(cfg: dict, days: int = 7) -> str:
    now = datetime.now(timezone.utc)
    week = now.strftime("%G-W%V")
    hist = state.history()
    since = now - timedelta(days=days)
    recent = [h for h in hist if h.get("created_at") and datetime.fromisoformat(h["created_at"]) >= since]
    runs = _runs_since(days)
    perf = state.performance()
    lines = [f"# Reporte semanal · {week}", "",
             f"Generado {now.strftime('%Y-%m-%d %H:%M UTC')}. Modo de publicación: "
             f"**{C.get(cfg, 'publish.mode')}**; proyecto auditado: **{'sí' if C.get(cfg, 'youtube.audited') else 'no'}**.", ""]
    st = Counter(h.get("status") for h in recent)
    lines += ["## Producción", "",
              f"- Corridas: {len(runs)} ({sum(1 for r in runs if r['status'] == 'ok')} ok, "
              f"{sum(1 for r in runs if r['status'] == 'error')} con error, "
              f"{sum(1 for r in runs if r['status'] == 'skipped')} omitidas)",
              f"- Videos producidos: {len(recent)} · estados: " +
              (", ".join(f"{k}: {v}" for k, v in st.items()) or "ninguno"), ""]
    locked = [h for h in recent if h.get("privacy_now") == "private"
              or h.get("status") == "subido_privado_bloqueado"]
    if not C.get(cfg, "youtube.audited") and locked:
        lines += [f"> ⚠️ {len(locked)} video(s) de esta semana quedaron **privados**: YouTube "
                  "bloquea lo subido por API en proyectos no auditados. Publícalos a mano desde "
                  "la bandeja (abajo) o solicita la auditoría (docs/CONFIGURACION.md).", ""]

    lines += ["## Pendientes de publicar (bandeja)", ""]
    try:
        pend = github.outbox_list()
    except Exception as exc:  # noqa: BLE001
        pend = []
        lines.append(f"_No pude leer la bandeja: {exc}_")
    if pend:
        lines += [f"- [{p['name']}]({p['url']})" for p in pend[:30]]
    else:
        lines.append("- (vacía)")
    lines.append("")

    with_m = [h for h in hist if (h.get("metrics") or {}).get("score") is not None]
    if with_m:
        lines += ["## Métricas (últimos videos con datos)", "",
                  "| Título | Formato | Vistas | % visto | Likes | Puntaje |", "|---|---|---|---|---|---|"]
        for h in sorted(with_m, key=lambda h: h.get("uploaded_at", ""), reverse=True)[:15]:
            m = h["metrics"]
            pct = m.get("averageViewPercentage")
            lines.append(f"| {h.get('title', '')[:60]} | {h.get('format')} | {m.get('views', 0)} | "
                         f"{'' if pct is None else round(float(pct), 1)} | {m.get('likes', 0)} | {m['score']:.3f} |")
        lines.append("")
    if perf:
        lines += ["## Rendimiento por formato", "", "| Formato | Videos | Puntaje medio | Vistas medias | % visto medio |",
                  "|---|---|---|---|---|"]
        for fmt, p in sorted(perf.items(), key=lambda kv: kv[1]["score"], reverse=True):
            lines.append(f"| {fmt} | {p['n']} | {p['score']:.3f} | {p['avg_views']} | {p['avg_view_pct']} |")
        lines.append("")

    from . import learn
    learned = learn.summary(cfg, hist)
    names = {"game": "Juego", "format": "Formato", "hook_style": "Estilo de gancho",
             "opening": "Primer cuadro", "slot": "Horario"}
    if any(learned.values()):
        lines += ["## Qué está aprendiendo el canal", "",
                  "Puntaje por video: 35 % se quedó a ver, 20 % retención, 25 % vistas, 15 % "
                  "suscriptores, 5 % interacción. Pesa más lo reciente.", "",
                  "| Dimensión | Lo mejor (puntaje · videos) |", "|---|---|"]
        for dim, label in names.items():
            top = learned.get(dim) or []
            if top:
                cells = ", ".join(f"{t['value']} ({t['mean']:.2f} · {t['n']})" for t in top)
                lines.append(f"| {label} | {cells} |")
        lines.append("")

    from . import schedule
    rows = schedule.summary(cfg, hist)
    if rows:
        lines += ["## Mejores horas por día (hora de CDMX)", "",
                  "| Día | Mejores horas probadas (puntaje · videos) |", "|---|---|"]
        for r in rows:
            lines.append(f"| {r['day']} | " + ", ".join(f"{hh} ({sc:.2f} · {n})" for hh, sc, n in r["best"]) + " |")
        lines.append("")

    health = defaultdict(lambda: [0, 0])
    for r in runs:
        for stage, items in r.get("providers", {}).items():
            for it in items:
                key = f"{stage.split(':')[0]} / {it['provider']}"
                health[key][0 if it["ok"] else 1] += 1
    if health:
        lines += ["## Salud de proveedores (éxitos / fallos)", "", "| Etapa / proveedor | ✅ | ❌ |", "|---|---|---|"]
        for k in sorted(health):
            lines.append(f"| {k} | {health[k][0]} | {health[k][1]} |")
        lines.append("")
    q = state.Quota().data
    if q:
        lines += ["## Cuotas (último día registrado)", "", "| Proveedor | Día | Uso | Llamadas | Agotado |",
                  "|---|---|---|---|---|"]
        for k, v in sorted(q.items()):
            lines.append(f"| {k} | {v.get('day')} | {v.get('used')} | {v.get('calls')} | {'sí' if v.get('exhausted') else 'no'} |")
        lines.append("")
    errs = [(r["run_id"], e["step"], e["error"]) for r in runs for e in r.get("errors", [])]
    if errs:
        lines += ["## Errores de la semana", ""] + [f"- `{a}` · {b}: {c[:200]}" for a, b, c in errs[-10:]] + [""]
    warns = [w for r in runs for w in r.get("warnings", [])]
    if warns:
        lines += ["## Avisos", ""] + [f"- {w}" for w, _ in Counter(warns).most_common(10)] + [""]
    return "\n".join(lines)


def publish(cfg: dict) -> Path:
    md = build(cfg)
    week = datetime.now(timezone.utc).strftime("%G-W%V")
    out = C.resolve(cfg, f"reports/semana-{week}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    try:
        github.create_issue(f"📊 Reporte semanal {week}", md, ["factory-reporte"])
    except Exception as exc:  # noqa: BLE001
        LOG.warning("no pude abrir el issue del reporte: %s", exc)
    return out
