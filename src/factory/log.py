"""Registro de cada ejecución: pasos, proveedores usados, tiempos y errores.

Se guarda en data/runs/<run_id>/run.json y, en GitHub Actions, se escribe un
resumen en $GITHUB_STEP_SUMMARY para verlo en la página de la corrida.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

LOG = logging.getLogger("factory")


def setup(level: str | None = None) -> None:
    lvl = getattr(logging, (level or os.environ.get("FACTORY_LOG", "INFO")).upper(), logging.INFO)
    logging.basicConfig(level=lvl, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    for noisy in ("urllib3", "PIL", "asyncio", "matplotlib"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RunLog:
    def __init__(self, run_id: str, run_dir: Path):
        self.run_id = run_id
        self.dir = run_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.data = {"run_id": run_id, "started": now_iso(), "status": "running",
                     "steps": [], "providers": {}, "warnings": [], "errors": []}
        self._load_previous()

    def _load_previous(self) -> None:
        f = self.dir / "run.json"
        if f.exists():
            try:
                prev = json.loads(f.read_text(encoding="utf-8"))
                self.data["previous_attempts"] = prev.get("previous_attempts", 0) + 1
            except Exception:  # noqa: BLE001
                pass

    @contextlib.contextmanager
    def step(self, name: str):
        t0 = time.time()
        entry = {"step": name, "status": "running"}
        self.data["steps"].append(entry)
        LOG.info("▶ %s", name)
        try:
            yield entry
            entry["status"] = "ok"
        except Exception as exc:  # noqa: BLE001
            entry["status"] = "error"
            entry["error"] = f"{type(exc).__name__}: {exc}"
            self.data["errors"].append({"step": name, "error": entry["error"],
                                        "trace": traceback.format_exc()[-3000:]})
            raise
        finally:
            entry["seconds"] = round(time.time() - t0, 2)
            self.save()

    def provider(self, stage: str, name: str, ok: bool, detail: str = "") -> None:
        self.data["providers"].setdefault(stage, []).append(
            {"provider": name, "ok": ok, "detail": detail[:300], "at": now_iso()})

    def warn(self, msg: str) -> None:
        LOG.warning(msg)
        self.data["warnings"].append(msg)

    def finish(self, status: str, **extra) -> None:
        self.data["status"] = status
        self.data["finished"] = now_iso()
        self.data.update(extra)
        self.save()
        self.write_summary()

    def save(self) -> None:
        tmp = self.dir / "run.json.tmp"
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.dir / "run.json")

    def write_summary(self) -> None:
        path = os.environ.get("GITHUB_STEP_SUMMARY")
        if not path:
            return
        d = self.data
        lines = [f"## Shorts Factory · {d['run_id']} · **{d['status']}**", ""]
        if d.get("title"):
            lines.append(f"**Título:** {d['title']}  ")
        if d.get("video_url"):
            lines.append(f"**Video:** {d['video_url']}  ")
        if d.get("outbox_url"):
            lines.append(f"**Bandeja:** {d['outbox_url']}  ")
        lines += ["", "| Paso | Estado | s |", "|---|---|---|"]
        for s in d["steps"]:
            lines.append(f"| {s['step']} | {s['status']} | {s.get('seconds', '')} |")
        lines += ["", "| Etapa | Proveedor | OK | Detalle |", "|---|---|---|---|"]
        for stage, items in d["providers"].items():
            for it in items:
                lines.append(f"| {stage} | {it['provider']} | {'✅' if it['ok'] else '❌'} | "
                             f"{it['detail'].replace('|', '/')[:120]} |")
        for w in d["warnings"]:
            lines.append(f"\n> ⚠️ {w}")
        for e in d["errors"]:
            lines.append(f"\n> ❌ {e['step']}: {e['error']}")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
