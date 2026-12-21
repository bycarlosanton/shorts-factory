"""Orquestación de una corrida: tendencias → plan → guion → voz → visuales → render → QA →
publicación (según publish.mode) → historial. Idempotente por horario de publicación."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config as C
from . import github, planner, render, review, schedule, state, trends, visuals, voice, youtube
from . import script as scriptmod
from .log import RunLog, now_iso

LOG = logging.getLogger("factory.pipeline")

DONE = {"publicado", "programado", "programado_bloqueado", "subido_privado",
        "subido_privado_bloqueado", "en_bandeja", "esperando_aprobacion"}


def _slot_candidates(cfg: dict, now: datetime) -> list[datetime]:
    """Horarios de ayer, hoy y mañana (por día de la semana si publish.slots_by_weekday)."""
    cands = []
    for day in (-1, 0, 1, 2):
        base = now + timedelta(days=day)
        for s in schedule.times_for(cfg, base.date()):
            hh, mm = map(int, str(s).split(":"))
            cands.append(base.replace(hour=hh, minute=mm, second=0, microsecond=0))
    return sorted(cands)


def slot_for(cfg: dict, when: datetime | None = None) -> tuple[str, datetime]:
    """Siguiente horario (al menos 20 minutos en el futuro)."""
    tz = ZoneInfo(C.get(cfg, "publish.timezone", "America/Mexico_City"))
    now = (when or datetime.now(timezone.utc)).astimezone(tz)
    for t in _slot_candidates(cfg, now):
        if t > now + timedelta(minutes=20):
            return t.strftime("%Y-%m-%d_%H%M"), t
    t = youtube.next_publish_time(cfg, when)
    return t.strftime("%Y-%m-%d_%H%M"), t


def _slot_attempts(run_id: str) -> int:
    """Intentos fallidos registrados para un horario (0 si nunca se intentó)."""
    f = C.data_dir() / "runs" / run_id / "run.json"
    if not f.exists():
        return 0
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if data.get("status") != "error":
        return 0
    return int(data.get("previous_attempts", 0)) + 1


def _slot_time(cfg: dict, run_id: str) -> datetime | None:
    """Hora de publicación de un id de horario como 2026-12-21_1300 (None si no lo es)."""
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})", run_id or "")
    if not m:
        return None
    tz = ZoneInfo(C.get(cfg, "publish.timezone", "America/Mexico_City"))
    return datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:{m.group(3)}:00").replace(tzinfo=tz)


def choose_slot(cfg: dict, now: datetime | None = None) -> tuple[str, datetime] | None:
    """Elige qué horario producir ahora, tolerando los retrasos del cron de GitHub.

    1. Un horario que ya pasó hace menos de publish.late_grace_hours y quedó pendiente
       (sin video o con error) se hace ya, aunque salga tarde.
    2. Si no, el próximo horario si faltan menos de publish.lead_hours.
    3. Si no, nada (None): la corrida termina sin gastar nada.
    Así el workflow puede correr cada hora sin duplicar videos ni publicar a deshoras.
    """
    tz = ZoneInfo(C.get(cfg, "publish.timezone", "America/Mexico_City"))
    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    lead = timedelta(hours=float(C.get(cfg, "publish.lead_hours", 2.5)))
    grace = timedelta(hours=float(C.get(cfg, "publish.late_grace_hours", 4)))
    max_attempts = int(C.get(cfg, "publish.max_attempts_per_slot", 3))
    cands = _slot_candidates(cfg, now)

    def pending(t: datetime) -> bool:
        rid = t.strftime("%Y-%m-%d_%H%M")
        prev = state.find_run(rid)
        if prev and prev.get("status") in DONE:
            return False
        return _slot_attempts(rid) < max_attempts

    late = [t for t in cands if now - grace <= t <= now and pending(t)]
    if late:
        t = late[-1]
    else:
        soon = [t for t in cands if now < t <= now + lead and pending(t)]
        if not soon:
            return None
        t = soon[0]
    return t.strftime("%Y-%m-%d_%H%M"), t


def seed_for(run_id: str) -> int:
    return int(hashlib.sha1(run_id.encode()).hexdigest()[:8], 16)


def uploads_today(cfg: dict) -> int:
    tz = ZoneInfo(C.get(cfg, "publish.timezone", "America/Mexico_City"))
    today = datetime.now(timezone.utc).astimezone(tz).date()
    n = 0
    for h in state.history():
        if h.get("status") in DONE and h.get("created_at"):
            if datetime.fromisoformat(h["created_at"]).astimezone(tz).date() == today:
                n += 1
    return n


def slugify(s: str) -> str:
    from .safety import strip_accents
    return re.sub(r"[^a-z0-9]+", "-", strip_accents(s.lower())).strip("-")[:40]


def outbox_body(cfg: dict, run_id: str, script: dict, idea: dict, extra: dict) -> str:
    marker = json.dumps({"run_id": run_id, **extra}, ensure_ascii=False)
    tags = ", ".join(script.get("tags", []))
    return f"""## {script['title']}

**Para publicar a mano:** descarga `short.mp4` → app de YouTube → **Crear → Subir video** →
pega título y descripción → en "Contenido alterado o sintético" marca **Sí**.

**Título**
```
{script['title']}
```
**Descripción**
```
{script['description']}
```
**Etiquetas:** {tags}

| Campo | Valor |
|---|---|
| Formato | {script.get('format')} |
| Idea | {idea.get('title_idea', '')} |
| Opinión | {script.get('opinion', '')} |
| Duración | {extra.get('duration', '')} s |
| Voz | {extra.get('voice', '')} |
| Hora sugerida | {extra.get('publish_at', '')} |

<!-- factory:{marker} -->
"""


def publish_at_blocked() -> bool:
    """True si YouTube ya dejó en privado un video programado: se vuelve a publicar al subir."""
    return bool(state.load_json("publish_state.json", {}).get("publish_at_blocked"))


def check_scheduled(cfg: dict, runlog=None) -> list[dict]:
    """Revisa los videos programados cuya hora ya pasó: ¿YouTube los hizo públicos?

    Si alguno sigue privado, YouTube no respeta la programación para este proyecto de API:
    se marca y las siguientes subidas vuelven a ser públicas al momento (como antes)."""
    now = datetime.now(timezone.utc)
    hist = state.history()
    due = [h for h in hist if h.get("status") == "programado" and h.get("publish_at") and h.get("video_id")
           and datetime.fromisoformat(h["publish_at"]) < now - timedelta(minutes=30)]
    if not due:
        return []
    try:
        st = youtube.video_status([h["video_id"] for h in due])
    except Exception as exc:  # noqa: BLE001
        LOG.warning("no pude revisar los videos programados: %s", exc)
        return []
    changed = []
    for h in due:
        priv = (st.get(h["video_id"], {}).get("status") or {}).get("privacyStatus")
        if priv in ("public", "unlisted"):
            state.upsert_run({"run_id": h["run_id"], "status": "publicado", "privacy": priv})
        elif priv == "private":
            state.upsert_run({"run_id": h["run_id"], "status": "programado_bloqueado", "privacy": priv})
            state.save_json("publish_state.json", {
                "publish_at_blocked": True, "since": now.isoformat(timespec="seconds"),
                "video_id": h["video_id"]})
            msg = (f"YouTube dejó en privado el video programado {h['video_id']}: publícalo a mano en "
                   "YouTube Studio. Las siguientes subidas serán públicas al momento.")
            LOG.warning(msg)
            if runlog:
                runlog.warn(msg)
        changed.append({"run_id": h["run_id"], "privacy": priv})
    return changed


def _do_upload(cfg: dict, script: dict, video: Path, privacy: str, runlog, quota,
               slot_time: datetime | None = None) -> dict:
    publish_at = None
    min_ahead = timedelta(minutes=float(C.get(cfg, "publish.min_schedule_minutes", 20)))
    if (C.get(cfg, "publish.schedule_publish_at") and privacy == "public" and not publish_at_blocked()
            and slot_time is not None and slot_time > datetime.now(timezone.utc) + min_ahead):
        # Se sube ya, privado, y YouTube lo hace público justo a la hora del horario: así los
        # retrasos del cron de GitHub no cambian la hora de publicación.
        publish_at = slot_time
    meta = youtube.build_metadata(cfg, script, privacy, publish_at)
    res = youtube.upload(video, meta)
    quota.add("youtube_insert", 1)
    vid = res["id"]
    got = res.get("status", {}).get("privacyStatus")
    try:
        got = youtube.video_status([vid]).get(vid, {}).get("status", {}).get("privacyStatus", got)
        quota.add("youtube", 1)
    except Exception as exc:  # noqa: BLE001
        runlog.warn(f"no pude verificar el estado del video: {exc}")
    if publish_at is not None:
        status = "programado"
    elif privacy in ("public", "unlisted") and got == "private":
        status = "subido_privado_bloqueado"
        runlog.warn("YouTube dejó el video en privado: el proyecto de API no está auditado.")
    elif got in ("public", "unlisted"):
        status = "publicado"
    else:
        status = "subido_privado"
    return {"video_id": vid, "video_url": f"https://youtube.com/shorts/{vid}", "status": status,
            "privacy": got, "uploaded_at": now_iso(),
            "publish_at": publish_at.isoformat() if publish_at else None}


def run(cfg: dict, slot: str | None = None, dry_run: bool = False, force: bool = False,
        tema: str | None = None, formato: str | None = None, manual: bool = False) -> dict:
    if not cfg.get("enabled", True):
        LOG.info("pipeline apagado (enabled: false o FACTORY_DISABLED=1)")
        return {"status": "disabled"}
    tema = (tema or "").strip() or None
    if tema:
        # Pedido manual: corrida propia (no consume ni repite el horario programado) y sin tope diario.
        tz = ZoneInfo(C.get(cfg, "publish.timezone", "America/Mexico_City"))
        run_id, publish_time = slot or "manual-" + datetime.now(tz).strftime("%Y-%m-%d_%H%M%S"), None
    else:
        if slot:
            run_id, publish_time = slot, _slot_time(cfg, slot)
        elif C.get(cfg, "publish.window_mode", True):
            if not C.is_mock() and all(os.environ.get(v) for v in
                                       ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")):
                check_scheduled(cfg)
            chosen = choose_slot(cfg)
            if chosen is None and not (force or dry_run or manual):
                LOG.info("ningún horario dentro de la ventana; nada que hacer")
                return {"status": "skipped", "reason": "fuera de ventana"}
            run_id, publish_time = chosen or slot_for(cfg)
        else:
            run_id, publish_time = slot_for(cfg)
    prev = state.find_run(run_id)
    if prev and prev.get("status") in DONE and not force:
        LOG.info("la corrida %s ya terminó (%s); nada que hacer", run_id, prev["status"])
        return {"status": "skipped", "run_id": run_id, "reason": "ya hecho"}
    # En modo ventana los horarios ya limitan a 2 videos por día; el tope solo aplica sin ella.
    if (not tema and not force and not dry_run and not C.get(cfg, "publish.window_mode", True)
            and uploads_today(cfg) >= int(C.get(cfg, "publish.max_uploads_per_day", 2))):
        LOG.info("tope diario de videos alcanzado")
        return {"status": "skipped", "run_id": run_id, "reason": "tope diario"}

    run_dir = C.data_dir() / "runs" / run_id
    runlog = RunLog(run_id, run_dir)
    quota = state.Quota()
    seed = seed_for(run_id)
    work = Path(os.environ.get("FACTORY_WORK_DIR", C.ROOT / "work")) / run_id
    work.mkdir(parents=True, exist_ok=True)
    result: dict = {"run_id": run_id}
    try:
        script_file, idea_file = run_dir / "script.json", run_dir / "idea.json"
        if script_file.exists() and idea_file.exists():
            script = json.loads(script_file.read_text(encoding="utf-8"))
            idea = json.loads(idea_file.read_text(encoding="utf-8"))
            runlog.warn("reintento: reutilizo el guion guardado de este horario")
        else:
            tr = []
            if not tema:
                with runlog.step("tendencias"):
                    tr = trends.collect(cfg, runlog)
                    runlog.data["trends_count"] = len(tr)
            with runlog.step("planeación"):
                if tema:
                    idea = planner.plan_manual(cfg, tema, formato, state.history(),
                                               state.performance(), seed, runlog, quota)
                else:
                    idea = planner.plan(cfg, tr, state.history(), state.performance(), seed,
                                        runlog, quota)
                idea_file.write_text(json.dumps(idea, ensure_ascii=False, indent=2), encoding="utf-8")
            with runlog.step("guion"):
                script = scriptmod.write(cfg, idea, runlog, quota)
                script = review.review(cfg, script, idea, runlog, quota)
                scriptmod.ensure_series_title(script)
                script_file.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
        runlog.data["title"] = script["title"]
        state.upsert_run({"run_id": run_id, "title": script["title"], "topic": idea.get("topic", ""),
                          "format": script["format"], "format_version": script.get("format_version", 1),
                          "status": "guion", "created_at": now_iso(),
                          "series": idea.get("series"), "game": idea.get("game"),
                          "hook_style": idea.get("hook_style"),
                          "opening": script.get("opening") or idea.get("opening"),
                          "decision": idea.get("decision")})
        with runlog.step("voz"):
            vres = voice.synthesize(cfg, script["scenes"], work / "voz", runlog)
        with runlog.step("visuales"):
            assets = visuals.generate(cfg, script, work / "img", seed, quota, runlog)
        with runlog.step("render"):
            out = render.render(cfg, script, vres, assets, work, seed, runlog)
        video = Path(out["path"])
        runlog.data.update(duration=out["duration"], voice=vres["provider"], music=out["music"],
                           visual_providers=[a["providers"] for a in assets])
        if out["qa_issues"]:
            raise RuntimeError(f"el control de calidad falló: {out['qa_issues']}")
        state.upsert_run({"run_id": run_id, "status": "renderizado", "duration": out["duration"],
                          "voice": vres["provider"]})
        if dry_run:
            runlog.finish("ok", dry_run=True)
            return {**result, "status": "dry_run", "video": str(video), "sheet": out["contact_sheet"]}

        mode = C.get(cfg, "publish.mode", "auto")
        audited = bool(C.get(cfg, "youtube.audited", False))
        policy = C.get(cfg, "publish.outbox", "si_no_auditado")
        has_yt = all(os.environ.get(v) for v in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))
        entry: dict = {"run_id": run_id}
        with runlog.step("publicación"):
            if mode in ("auto", "private") and has_yt and not C.is_mock():
                if quota.used("youtube_insert") >= int(C.get(cfg, "youtube.max_insert_per_day", 100)):
                    raise RuntimeError("cupo diario de videos.insert agotado")
                privacy = "private" if mode == "private" else C.get(cfg, "publish.privacy", "public")
                entry.update(_do_upload(cfg, script, video, privacy, runlog, quota,
                                        slot_time=publish_time))
            elif mode in ("auto", "private"):
                runlog.warn("faltan credenciales de YouTube (YT_*): el video queda en la bandeja")
            uploaded = bool(entry.get("video_id"))
            # Si no se subió, el video SIEMPRE va a la bandeja para no perderlo.
            want_box = (not uploaded or mode in ("outbox", "approval")
                        or (policy == "siempre")
                        or (policy == "si_no_auditado" and not audited))
            if want_box:
                pt = (publish_time or youtube.next_publish_time(cfg)).strftime("%Y-%m-%d %H:%M")
                body = outbox_body(cfg, run_id, script, idea, {
                    "duration": round(out["duration"], 1), "voice": vres["provider"], "publish_at": pt})
                files = [video, Path(out["contact_sheet"])]
                box = github.outbox_put(f"video-{run_id}", f"{run_id} · {script['title']}", body, files)
                entry["outbox_url"] = box["url"]
                entry["outbox_release_id"] = box.get("id")
                entry["outbox_assets"] = box.get("assets", [])
                if not entry.get("video_id"):
                    entry["status"] = "en_bandeja"
            if mode == "approval":
                marker = json.dumps({"run_id": run_id, "release_id": entry.get("outbox_release_id"),
                                     "asset_id": (entry.get("outbox_assets") or [None])[0]})
                issue = github.create_issue(
                    f"✅ Aprobar: {script['title']}",
                    f"Video listo: {entry.get('outbox_url')}\n\nRevisa la hoja de contacto y el video. "
                    f"Para publicarlo, ponle la etiqueta **aprobado** a este issue; para descartarlo, "
                    f"ciérralo.\n\n<!-- factory:{marker} -->", ["factory-aprobacion"])
                entry["approval_issue"] = issue.get("number")
                entry["status"] = "esperando_aprobacion"
        state.upsert_run(entry)
        runlog.finish("ok", video_url=entry.get("video_url"), outbox_url=entry.get("outbox_url"),
                      final_status=entry.get("status"))
        return {**result, **entry, "video": str(video), "sheet": out["contact_sheet"]}
    except Exception as exc:
        state.upsert_run({"run_id": run_id, "status": "error", "error": str(exc)[:500]})
        runlog.finish("error")
        raise


def publish_approved(cfg: dict, issue_number: int) -> dict:
    issue = github.get_issue(issue_number)
    if issue.get("user", {}).get("login") != "github-actions[bot]":
        raise PermissionError("el issue no lo creó el pipeline; no se publica nada")
    if "aprobado" not in [lb["name"] for lb in issue.get("labels", [])]:
        raise PermissionError("el issue no tiene la etiqueta 'aprobado'")
    m = re.search(r"<!-- factory:(\{.*?\}) -->", issue.get("body") or "")
    if not m:
        raise ValueError("el issue no tiene el marcador del pipeline")
    info = json.loads(m.group(1))
    run_id = info["run_id"]
    script = json.loads((C.data_dir() / "runs" / run_id / "script.json").read_text(encoding="utf-8"))
    work = C.ROOT / "work" / run_id
    work.mkdir(parents=True, exist_ok=True)
    video = github.download_asset(int(info["asset_id"]), work / "short.mp4")
    runlog = RunLog(run_id, C.data_dir() / "runs" / run_id)
    quota = state.Quota()
    privacy = C.get(cfg, "publish.privacy", "public")
    entry = {"run_id": run_id, **_do_upload(cfg, script, video, privacy, runlog, quota)}
    state.upsert_run(entry)
    github.comment(issue_number, f"Subido: {entry['video_url']} (estado: {entry['status']})")
    github.close_issue(issue_number)
    runlog.finish("ok", video_url=entry["video_url"], final_status=entry["status"])
    return entry
