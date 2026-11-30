"""Investigación de mercado: ¿cuánta demanda y cuánta competencia tiene un tema?

Usa search.list (cupo propio de 100 llamadas/día según la tabla de cuotas actual) para
Shorts recientes del tema y videos.list (1 unidad) para sus vistas.
oportunidad = log(vistas medianas de los Shorts recientes) / log(cantidad de Shorts recientes)
Más alto = mucha gente lo ve y pocos lo hacen.
"""
from __future__ import annotations

import logging
import math
import os
import statistics
from datetime import datetime, timedelta, timezone

from . import config as C
from .providers import raise_for, session

LOG = logging.getLogger("factory.market")


def saturation(cfg: dict, query: str, quota=None) -> dict | None:
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key or C.is_mock():
        return None
    days = int(C.get(cfg, "market.lookback_days", 7))
    after = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    lang = C.get(cfg, "niche.language", "es-MX").split("-")[0]
    s = session()
    r = s.get("https://www.googleapis.com/youtube/v3/search", timeout=30, params={
        "part": "id", "q": query, "type": "video", "videoDuration": "short",
        "publishedAfter": after, "order": "viewCount", "maxResults": 25,
        "relevanceLanguage": lang, "regionCode": "MX", "key": key})
    raise_for(r, "youtube_search")
    if quota is not None:
        quota.add("youtube_search", 1)
    data = r.json()
    ids = [it["id"]["videoId"] for it in data.get("items", []) if it.get("id", {}).get("videoId")]
    total = int(data.get("pageInfo", {}).get("totalResults", len(ids)) or len(ids))
    views: list[int] = []
    titles: list[str] = []
    if ids:
        r2 = s.get("https://www.googleapis.com/youtube/v3/videos", timeout=30, params={
            "part": "statistics,snippet", "id": ",".join(ids), "key": key})
        raise_for(r2, "youtube")
        if quota is not None:
            quota.add("youtube", 1)
        for it in r2.json().get("items", []):
            views.append(int(it.get("statistics", {}).get("viewCount", 0) or 0))
            titles.append(it["snippet"]["title"])
    med = statistics.median(views) if views else 0
    score = math.log10(med + 10) / math.log10(total + 10)
    return {"query": query, "recent_shorts": total, "median_views": int(med),
            "top_titles": titles[:5], "opportunity": round(score, 3)}
