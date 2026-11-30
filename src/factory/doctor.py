"""Diagnóstico del primer día: verifica herramientas, secrets y cada proveedor con llamadas
mínimas. Nunca imprime valores de claves. Uso: python -m factory doctor [--full]"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config as C
from . import github, llm, trends, youtube
from .providers import session

SECRETS = ["GEMINI_API_KEY", "GROQ_API_KEY", "MISTRAL_API_KEY", "OPENROUTER_API_KEY",
           "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "POLLINATIONS_API_KEY",
           "YOUTUBE_API_KEY", "YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN", "GITHUB_TOKEN"]


def _check(rows: list, name: str, fn) -> None:
    t0 = time.time()
    try:
        detail = fn()
        rows.append((name, "✅", str(detail)[:140], round(time.time() - t0, 1)))
    except Exception as exc:  # noqa: BLE001
        rows.append((name, "❌", f"{type(exc).__name__}: {str(exc)[:200]}", round(time.time() - t0, 1)))


def run(cfg: dict, full: bool = False) -> str:
    rows: list = []
    _check(rows, "ffmpeg (libx264, libass)", lambda: _ffmpeg())
    _check(rows, "fuente de subtítulos", lambda: _exists(C.resolve(cfg, C.get(cfg, "render.captions.font_file"))))
    for s in SECRETS:
        rows.append((f"secret {s}", "✅" if os.environ.get(s) else "⚪", "presente" if os.environ.get(s)
                     else "no configurado", 0))
    models = C.get(cfg, "llm.models", {})
    for p in C.get(cfg, "llm.providers", []):
        _check(rows, f"LLM {p}", lambda p=p: llm._call_provider(
            p, models.get(p, [])[:2], [{"role": "user", "content": 'Responde solo {"ok": true}'}], 0.0)["model"])
    _check(rows, "Cloudflare token", _cf_verify)
    if full:
        from .visuals import Images
        _check(rows, "imagen cf_flux1 (≈58 neuronas)",
               lambda: Images(cfg, None).cf_flux1("blocky toy cube on a table", 1024, 1024, 1).size)
        _check(rows, "imagen cf_flux2 (≈52 neuronas)",
               lambda: Images(cfg, None).cf_flux2("blocky toy cube on a table", 512, 768, 1).size)
        _check(rows, "imagen pollinations",
               lambda: Images(cfg, None).pollinations("blocky toy cube", 512, 896, 1).size)
    for v in C.get(cfg, "voice.providers", []):
        _check(rows, f"voz {v}", lambda v=v: _voice(cfg, v))
    for src in C.get(cfg, "trends.sources", []):
        _check(rows, f"tendencias {src}", lambda src=src: f"{len(trends.SOURCES[src](cfg))} elementos")
    _check(rows, "YouTube OAuth (canal)", lambda: youtube.channel_info().get("snippet", {}).get("title", "?"))
    _check(rows, "YouTube Analytics", _yta)
    if github.available():
        _check(rows, "GitHub bandeja (Releases)", lambda: f"{len(github.outbox_list())} borradores")
    out = ["# Diagnóstico de Shorts Factory", "",
           f"Modo: **{C.get(cfg, 'publish.mode')}** · auditado: **{C.get(cfg, 'youtube.audited')}** · "
           f"encendido: **{cfg.get('enabled')}**", "",
           "| Prueba | Estado | Detalle | s |", "|---|---|---|---|"]
    out += [f"| {a} | {b} | {c.replace('|', '/')} | {d} |" for a, b, c, d in rows]
    md = "\n".join(out)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(md + "\n")
    return md


def _ffmpeg() -> str:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg no está instalado")
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    fil = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    miss = [n for n, ok in (("libx264", "libx264" in enc), ("ass", " ass " in fil)) if not ok]
    if miss:
        raise RuntimeError(f"faltan: {miss}")
    return subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.split("\n")[0]


def _exists(p: Path) -> str:
    if not p.exists():
        raise FileNotFoundError(str(p))
    return p.name


def _cf_verify() -> str:
    tok = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not tok:
        raise RuntimeError("sin CLOUDFLARE_API_TOKEN")
    r = session().get("https://api.cloudflare.com/client/v4/user/tokens/verify",
                      headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    data = r.json()
    if not data.get("success"):
        # Los tokens de cuenta se verifican en otra ruta.
        acct = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
        r = session().get(f"https://api.cloudflare.com/client/v4/accounts/{acct}/tokens/verify",
                          headers={"Authorization": f"Bearer {tok}"}, timeout=30)
        data = r.json()
    if not data.get("success"):
        raise RuntimeError(str(data.get("errors"))[:200])
    return data.get("result", {}).get("status", "ok")


def _voice(cfg: dict, name: str) -> str:
    from . import voice
    engine = voice.PROVIDERS[name](cfg)
    with tempfile.TemporaryDirectory() as d:
        words = engine.synth("Hola, esto es una prueba de voz.", Path(d) / "t.wav")
        dur = len(voice.read_wav(Path(d) / "t.wav")) / voice.SR
    return f"{dur:.1f}s, {len(words)} palabras con tiempo"


def _yta() -> str:
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=7)
    r = session().get("https://youtubeanalytics.googleapis.com/v2/reports", timeout=30,
                      headers={"Authorization": f"Bearer {youtube.access_token()}"},
                      params={"ids": "channel==MINE", "startDate": start.strftime("%Y-%m-%d"),
                              "endDate": end.strftime("%Y-%m-%d"), "metrics": "views"})
    if r.status_code >= 400:
        raise RuntimeError(f"{r.status_code}: {r.text[:160]}")
    rows = r.json().get("rows") or [[0]]
    return f"{rows[0][0]} vistas en 7 días"


def extras(cfg: dict) -> str:
    """Paquetes opcionales según la configuración (para pip install en el workflow)."""
    pk = []
    v = C.get(cfg, "voice.providers", [])
    if "edge" in v:
        pk.append("edge-tts>=7.2")
    if "kokoro" in v:
        pk.append("kokoro-onnx>=0.4")
    if "piper" in v:
        pk.append("piper-tts>=1.3")
    if C.get(cfg, "voice.whisper_align", "auto") == "on":
        pk.append("faster-whisper>=1.1")
    return " ".join(pk)
