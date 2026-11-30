"""Tendencias actuales. Cada fuente falla en silencio y se registra en el log de la corrida.

Fuentes (config.trends.sources):
  youtube_popular   YouTube Data API videos.list chart=mostPopular (Gaming)   1 unidad
  google_trends_rss https://trends.google.com/trending/rss?geo=XX              sin clave
  roblox_explore    apis.roblox.com/explore-api (NO documentada; puede cambiar) sin clave
  steam_top         store.steampowered.com/api/featuredcategories             sin clave

Reddit se descartó: desde mayo de 2026 sus .json sin autenticación devuelven 403 y la API
requiere aprobación; además bloquea IPs de centros de datos como las de Actions.
"""
from __future__ import annotations

import logging
import os
import uuid
import xml.etree.ElementTree as ET

from . import config as C
from . import mock
from .providers import AuthError, raise_for, session

LOG = logging.getLogger("factory.trends")


def youtube_popular(cfg: dict) -> list[dict]:
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        raise AuthError("sin YOUTUBE_API_KEY")
    out = []
    for region in C.get(cfg, "trends.regions", ["MX"]):
        r = session().get("https://www.googleapis.com/youtube/v3/videos", timeout=30, params={
            "part": "snippet,statistics", "chart": "mostPopular", "videoCategoryId": "20",
            "regionCode": region, "maxResults": 25, "key": key})
        raise_for(r, "youtube")
        for it in r.json().get("items", []):
            views = int(it.get("statistics", {}).get("viewCount", 0) or 0)
            out.append({"source": "youtube_popular", "region": region,
                        "title": it["snippet"]["title"], "views": views,
                        "tags": it["snippet"].get("tags", [])[:8]})
    if out:
        top = max(x["views"] for x in out) or 1
        for x in out:
            x["score"] = round(x["views"] / top, 3)
    return out


def google_trends_rss(cfg: dict) -> list[dict]:
    out = []
    for region in C.get(cfg, "trends.regions", ["MX"]):
        r = session().get("https://trends.google.com/trending/rss", params={"geo": region},
                          timeout=30)
        raise_for(r, "google_trends")
        root = ET.fromstring(r.content)
        ns = {"ht": "https://trends.google.com/trending/rss"}
        for i, item in enumerate(root.iter("item")):
            title = (item.findtext("title") or "").strip()
            traffic = item.findtext("ht:approx_traffic", default="", namespaces=ns) or ""
            if title:
                out.append({"source": "google_trends_rss", "region": region, "title": title,
                            "traffic": traffic, "score": round(1 - i / 50, 3)})
    return out


def roblox_explore(cfg: dict) -> list[dict]:
    sid = str(uuid.uuid4())
    s = session()
    r = s.get("https://apis.roblox.com/explore-api/v1/get-sorts", timeout=30,
              params={"sessionId": sid, "device": "computer", "country": "all"})
    raise_for(r, "roblox")
    data = r.json()
    out = []
    for sort in data.get("sorts", [])[:6]:
        sort_name = sort.get("topic") or sort.get("sortDisplayName") or sort.get("sortId", "")
        for j, game in enumerate(sort.get("games", [])[:10]):
            name = game.get("name")
            if not name:
                continue
            out.append({"source": "roblox_explore", "region": "global", "title": name,
                        "sort": sort_name, "players": game.get("playerCount", 0),
                        "score": round(1 - j / 12, 3)})
    return out


def steam_top(cfg: dict) -> list[dict]:
    r = session().get("https://store.steampowered.com/api/featuredcategories",
                      params={"cc": "mx", "l": "spanish"}, timeout=30)
    raise_for(r, "steam")
    out = []
    for key in ("top_sellers", "new_releases"):
        for j, it in enumerate(r.json().get(key, {}).get("items", [])[:10]):
            if it.get("name"):
                out.append({"source": "steam_top", "region": "MX", "title": it["name"],
                            "score": round(0.6 - j / 30, 3)})
    return out


SOURCES = {"youtube_popular": youtube_popular, "google_trends_rss": google_trends_rss,
           "roblox_explore": roblox_explore, "steam_top": steam_top}


def relevant(item: dict, keywords: list[str]) -> bool:
    if item["source"] in ("roblox_explore",):
        return True
    t = (item["title"] + " " + " ".join(item.get("tags", []))).lower()
    return any(k.lower() in t for k in keywords)


def collect(cfg: dict, runlog=None) -> list[dict]:
    if C.is_mock():
        return [dict(x) for x in mock.TRENDS]
    items: list[dict] = []
    for name in C.get(cfg, "trends.sources", []):
        fn = SOURCES.get(name)
        if not fn:
            continue
        try:
            got = fn(cfg)
            items += got
            if runlog:
                runlog.provider("tendencias", name, bool(got), f"{len(got)} elementos")
        except Exception as exc:  # noqa: BLE001
            LOG.warning("tendencias/%s falló: %s", name, exc)
            if runlog:
                runlog.provider("tendencias", name, False, str(exc))
    kw = C.get(cfg, "niche.trend_keywords", [])
    niche = [x for x in items if relevant(x, kw)]
    general = [x for x in items if not relevant(x, kw)]
    niche.sort(key=lambda x: x.get("score", 0), reverse=True)
    general.sort(key=lambda x: x.get("score", 0), reverse=True)
    limit = int(C.get(cfg, "trends.max_items", 40))
    # Mayoría del nicho y algunas generales (para ganchos de actualidad).
    return niche[: int(limit * 0.8)] + general[: limit - min(len(niche), int(limit * 0.8))]
