"""Alerta de fallos: abre (o comenta) un issue con el error de la última corrida.
GitHub te notifica por correo/app cuando se abre o comenta un issue de tu repo."""
from __future__ import annotations

import json

from . import config as C
from . import github


def last_run() -> dict | None:
    runs = sorted((C.data_dir() / "runs").glob("*/run.json"), key=lambda p: p.stat().st_mtime)
    if not runs:
        return None
    return json.loads(runs[-1].read_text(encoding="utf-8"))


def send(cfg: dict, title: str, body: str = "") -> str:
    lr = last_run()
    parts = [body] if body else []
    url = github.run_url() if github.available() else ""
    if url:
        parts.append(f"Corrida: {url}")
    if lr:
        parts.append(f"Último registro: `{lr.get('run_id')}` · estado **{lr.get('status')}**")
        for e in lr.get("errors", [])[-3:]:
            parts.append(f"- **{e['step']}**: {e['error']}\n```\n{e.get('trace', '')[-1500:]}\n```")
        bad = [f"{st}/{it['provider']}: {it['detail'][:120]}" for st, items in lr.get("providers", {}).items()
               for it in items if not it["ok"]]
        if bad:
            parts.append("Proveedores que fallaron:\n" + "\n".join(f"- {b}" for b in bad[-12:]))
    parts.append("Qué hacer: abre la corrida, revisa el paso en rojo y corre `doctor` desde la "
                 "pestaña Actions si sospechas de una clave o un proveedor.")
    return github.alert(title, "\n\n".join(parts))
