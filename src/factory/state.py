"""Estado persistente en data/ (se hace commit al repo al final de cada corrida).

- history.json      : un registro por video (idea, formato, estado, id de YouTube, métricas)
- performance.json  : rendimiento agregado por formato (lo usa el planeador)
- quota.json        : consumo diario por proveedor, con el reinicio de cada uno
- used_clips.json   : clips híbridos ya usados
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config as C

# Zona horaria en la que cada proveedor reinicia su cupo diario.
RESET_TZ = {
    "youtube": "America/Los_Angeles",
    "youtube_insert": "America/Los_Angeles",
    "youtube_search": "America/Los_Angeles",
    "gemini": "America/Los_Angeles",
    "cloudflare": "UTC",
    "openrouter": "UTC",
}


def _path(name: str) -> Path:
    d = C.data_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / name


def load_json(name: str, default):
    p = _path(name)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        bak = p.with_suffix(".corrupt.json")
        p.replace(bak)
        return default


def save_json(name: str, value) -> None:
    p = _path(name)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


# ---------------------------------------------------------------- historial
def history() -> list[dict]:
    return load_json("history.json", [])


def save_history(items: list[dict]) -> None:
    save_json("history.json", items)


def find_run(run_id: str) -> dict | None:
    for item in history():
        if item.get("run_id") == run_id:
            return item
    return None


def upsert_run(entry: dict) -> None:
    items = history()
    for i, item in enumerate(items):
        if item.get("run_id") == entry["run_id"]:
            items[i] = {**item, **entry}
            break
    else:
        items.append(entry)
    save_history(items)


def performance() -> dict:
    return load_json("performance.json", {})


def save_performance(perf: dict) -> None:
    save_json("performance.json", perf)


# ---------------------------------------------------------------- cuotas
def _day_key(provider: str, now: datetime | None = None) -> str:
    tz = ZoneInfo(RESET_TZ.get(provider, "UTC"))
    return (now or datetime.now(timezone.utc)).astimezone(tz).strftime("%Y-%m-%d")


class Quota:
    """Contador diario por proveedor. Se reinicia solo cuando cambia el día del proveedor."""

    def __init__(self):
        self.data = load_json("quota.json", {})

    def _entry(self, provider: str) -> dict:
        day = _day_key(provider)
        e = self.data.get(provider)
        if not e or e.get("day") != day:
            e = {"day": day, "used": 0.0, "calls": 0, "exhausted": False}
            self.data[provider] = e
        return e

    def used(self, provider: str) -> float:
        return self._entry(provider)["used"]

    def add(self, provider: str, amount: float = 1.0) -> None:
        e = self._entry(provider)
        e["used"] = round(e["used"] + amount, 3)
        e["calls"] += 1
        self.save()

    def exhausted(self, provider: str) -> bool:
        return self._entry(provider)["exhausted"]

    def mark_exhausted(self, provider: str, reason: str = "") -> None:
        e = self._entry(provider)
        e["exhausted"] = True
        e["reason"] = reason[:200]
        self.save()

    def remaining(self, provider: str, limit: float) -> float:
        return max(0.0, limit - self.used(provider))

    def save(self) -> None:
        save_json("quota.json", self.data)


# ---------------------------------------------------------------- clips híbridos
def used_clips() -> list[str]:
    return load_json("used_clips.json", [])


def mark_clip_used(name: str) -> None:
    items = used_clips()
    if name not in items:
        items.append(name)
        save_json("used_clips.json", items)
