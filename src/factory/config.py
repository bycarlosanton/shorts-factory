"""Carga de configuración: config.yaml + sobrescrituras por entorno.

Sobrescrituras:
  FACTORY_CONFIG=ruta/a/otro.yaml        archivo alternativo
  FACTORY_SET="render.fps=24;publish.mode=outbox"   valores puntuales (YAML por valor)
  FACTORY_DISABLED=1                     apaga el pipeline sin tocar el repo
  FACTORY_MOCK=1                         sin red: proveedores simulados (pruebas)
"""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    return Path(os.environ.get("FACTORY_DATA_DIR", ROOT / "data"))


def cache_dir() -> Path:
    p = Path(os.environ.get("FACTORY_CACHE_DIR", Path.home() / ".cache" / "shorts-factory"))
    p.mkdir(parents=True, exist_ok=True)
    return p


def is_mock() -> bool:
    return os.environ.get("FACTORY_MOCK", "") == "1"


def _set_dotted(cfg: dict, dotted: str, value: Any) -> None:
    keys = dotted.split(".")
    cur = cfg
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    cur[keys[-1]] = value


def get(cfg: dict, dotted: str, default: Any = None) -> Any:
    cur: Any = cfg
    for k in dotted.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def load(path: str | os.PathLike | None = None, overrides: dict | None = None) -> dict:
    path = Path(path or os.environ.get("FACTORY_CONFIG", ROOT / "config.yaml"))
    with open(path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    cfg = copy.deepcopy(cfg)
    for item in filter(None, os.environ.get("FACTORY_SET", "").split(";")):
        if "=" in item:
            k, v = item.split("=", 1)
            _set_dotted(cfg, k.strip(), yaml.safe_load(v))
    for k, v in (overrides or {}).items():
        _set_dotted(cfg, k, v)
    if os.environ.get("FACTORY_DISABLED", "") in ("1", "true", "yes"):
        cfg["enabled"] = False
    cfg["_root"] = str(ROOT)
    return cfg


def resolve(cfg: dict, rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else Path(cfg.get("_root", ROOT)) / p
