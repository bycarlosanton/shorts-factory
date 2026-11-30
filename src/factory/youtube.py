"""YouTube Data API v3 (subida reanudable, estado, estadísticas) y YouTube Analytics API.

Credenciales (secrets de GitHub):
  YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN  (OAuth de tu canal; ver tools/get_refresh_token.py)
  YOUTUBE_API_KEY                                   (solo lectura pública: tendencias y mercado)

Recordatorio: los proyectos de API sin auditoría creados después del 28-jul-2020 suben todo
como privado (bloqueado). Ver docs/CONFIGURACION.md, sección "Auditoría".
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from . import config as C
from .providers import AuthError, TransientError, env, raise_for, session

LOG = logging.getLogger("factory.youtube")
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
CHUNK = 8 * 1024 * 1024

_token: dict = {}


def access_token() -> str:
    if _token.get("value") and _token.get("exp", 0) > time.time() + 60:
        return _token["value"]
    r = session().post("https://oauth2.googleapis.com/token", timeout=30, data={
        "client_id": env("YT_CLIENT_ID"), "client_secret": env("YT_CLIENT_SECRET"),
        "refresh_token": env("YT_REFRESH_TOKEN"), "grant_type": "refresh_token"})
    if r.status_code in (400, 401):
        raise AuthError(f"no se pudo renovar el token de YouTube: {r.text[:200]} "
                        "(si la app OAuth está en modo 'Prueba', el refresh token caduca a los 7 días)")
    raise_for(r, "youtube_oauth")
    data = r.json()
    _token.update(value=data["access_token"], exp=time.time() + int(data.get("expires_in", 3600)))
    return _token["value"]


def _auth() -> dict:
    return {"Authorization": f"Bearer {access_token()}"}


def next_publish_time(cfg: dict, now: datetime | None = None) -> datetime:
    tz = ZoneInfo(C.get(cfg, "publish.timezone", "America/Mexico_City"))
    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    slots = sorted(C.get(cfg, "publish.publish_times_local", ["19:30"]))
    for day in range(0, 3):
        for s in slots:
            hh, mm = map(int, s.split(":"))
            cand = (now + timedelta(days=day)).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if cand > now + timedelta(minutes=20):
                return cand
    return now + timedelta(hours=1)


def build_metadata(cfg: dict, script: dict, privacy: str, publish_at: datetime | None) -> dict:
    status = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": bool(C.get(cfg, "publish.made_for_kids", False)),
        "containsSyntheticMedia": bool(C.get(cfg, "publish.contains_synthetic_media", True)),
        "embeddable": True,
    }
    if publish_at is not None:
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    lang = C.get(cfg, "niche.language", "es-MX")
    return {"snippet": {"title": script["title"][:100], "description": script["description"],
                        "tags": script.get("tags", []), "categoryId": str(C.get(cfg, "publish.category_id", "20")),
                        "defaultLanguage": lang, "defaultAudioLanguage": lang},
            "status": status}


def upload(path: Path, metadata: dict) -> dict:
    size = path.stat().st_size
    s = session()
    init = s.post(UPLOAD, params={"uploadType": "resumable", "part": "snippet,status"},
                  json=metadata, timeout=60,
                  headers={**_auth(), "X-Upload-Content-Length": str(size),
                           "X-Upload-Content-Type": "video/mp4",
                           "Content-Type": "application/json; charset=UTF-8"})
    raise_for(init, "youtube_insert")
    url = init.headers["Location"]
    sent = 0
    failures = 0
    with open(path, "rb") as fh:
        while True:
            fh.seek(sent)
            chunk = fh.read(CHUNK)
            end = sent + len(chunk) - 1
            try:
                r = s.put(url, data=chunk, timeout=300,
                          headers={**_auth(), "Content-Range": f"bytes {sent}-{end}/{size}"})
            except requests.RequestException as exc:
                r = None
                LOG.warning("subida interrumpida: %s", exc)
            if r is not None and r.status_code in (200, 201):
                return r.json()
            if r is not None and r.status_code == 308:
                rng = r.headers.get("Range")
                sent = int(rng.split("-")[1]) + 1 if rng else 0
                failures = 0
                continue
            if r is not None and r.status_code < 500 and r.status_code != 429:
                raise_for(r, "youtube_insert")
            failures += 1
            if failures > 6:
                raise TransientError("la subida falló demasiadas veces")
            time.sleep(min(60, 2 ** failures))
            # Preguntar cuánto llegó y continuar desde ahí.
            q = s.put(url, timeout=60, headers={**_auth(), "Content-Range": f"bytes */{size}"})
            if q.status_code in (200, 201):
                return q.json()
            if q.status_code == 308:
                rng = q.headers.get("Range")
                sent = int(rng.split("-")[1]) + 1 if rng else 0


def video_status(video_ids: list[str]) -> dict[str, dict]:
    out = {}
    for i in range(0, len(video_ids), 50):
        r = session().get(f"{API}/videos", timeout=30, headers=_auth(), params={
            "part": "status,statistics,snippet", "id": ",".join(video_ids[i:i + 50])})
        raise_for(r, "youtube")
        for it in r.json().get("items", []):
            out[it["id"]] = it
    return out


def channel_info() -> dict:
    r = session().get(f"{API}/channels", timeout=30, headers=_auth(),
                      params={"part": "snippet,statistics", "mine": "true"})
    raise_for(r, "youtube")
    items = r.json().get("items", [])
    return items[0] if items else {}


def analytics(video_ids: list[str], start: str, end: str) -> dict[str, dict]:
    """Métricas por video de YouTube Analytics (requiere el permiso yt-analytics.readonly)."""
    metrics = ["views", "engagedViews", "averageViewDuration", "averageViewPercentage", "likes",
               "shares", "comments", "subscribersGained"]
    out: dict[str, dict] = {}
    for i in range(0, len(video_ids), 200):
        ids = video_ids[i:i + 200]
        params = {"ids": "channel==MINE", "startDate": start, "endDate": end,
                  "metrics": ",".join(metrics), "dimensions": "video",
                  "filters": "video==" + ",".join(ids), "maxResults": len(ids), "sort": "-views"}
        r = session().get("https://youtubeanalytics.googleapis.com/v2/reports", timeout=60,
                          headers=_auth(), params=params)
        if r.status_code == 400 and "engagedViews" in r.text:
            metrics.remove("engagedViews")
            params["metrics"] = ",".join(metrics)
            r = session().get("https://youtubeanalytics.googleapis.com/v2/reports", timeout=60,
                              headers=_auth(), params=params)
        raise_for(r, "youtube_analytics")
        data = r.json()
        cols = [h["name"] for h in data.get("columnHeaders", [])]
        for row in data.get("rows", []):
            rec = dict(zip(cols, row))
            out[rec.pop("video")] = rec
    return out
