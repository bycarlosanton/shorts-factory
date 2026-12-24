"""Pipeline de punta a punta en modo simulado (sin red): render real con ffmpeg a baja
resolución, bandeja local, idempotencia, tope diario, aprobación, apagado y reporte."""
import json
import subprocess

import pytest

from factory import analytics, config as C, pipeline, report, state


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
                          str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_corrida_completa_e_idempotente(aislado):
    cfg = C.load()
    res = pipeline.run(cfg, slot="2026-12-01_1430")
    assert res["status"] == "en_bandeja"
    info = probe(res["video"])
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (int(v["width"]), int(v["height"])) == (360, 640)
    assert v["codec_name"] == "h264" and a["codec_name"] == "aac"
    assert 25 < float(info["format"]["duration"]) < 60
    box = aislado / "bandeja" / "video-2026-12-01_1430"
    assert (box / "short.mp4").exists() and "factory:" in (box / "LEEME.md").read_text(encoding="utf-8")
    hist = state.history()
    assert hist[-1]["status"] == "en_bandeja" and hist[-1]["format"]
    run = json.loads((aislado / "data" / "runs" / "2026-12-01_1430" / "run.json").read_text())
    assert run["status"] == "ok" and all(s["status"] == "ok" for s in run["steps"])
    again = pipeline.run(cfg, slot="2026-12-01_1430")
    assert again["status"] == "skipped"


def test_reintento_reutiliza_guion(aislado, monkeypatch):
    cfg = C.load()
    from factory import planner, render

    original = render.render

    def falla(*a, **k):
        raise RuntimeError("ffmpeg murió")

    monkeypatch.setattr(render, "render", falla)
    with pytest.raises(RuntimeError):
        pipeline.run(cfg, slot="r1")
    assert state.find_run("r1")["status"] == "error"
    monkeypatch.setattr(render, "render", original)
    monkeypatch.setattr(planner, "plan", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no debe replanear")))
    assert pipeline.run(cfg, slot="r1")["status"] == "en_bandeja"


def test_dry_run_y_apagado(aislado, monkeypatch):
    cfg = C.load()
    assert pipeline.run(cfg, slot="d1", dry_run=True)["status"] == "dry_run"
    monkeypatch.setenv("FACTORY_DISABLED", "1")
    assert pipeline.run(C.load(), slot="d2")["status"] == "disabled"


def test_tope_diario(aislado, monkeypatch):
    monkeypatch.setattr(pipeline, "uploads_today", lambda cfg: 2)
    monkeypatch.setattr(pipeline, "choose_slot", lambda cfg: pipeline.slot_for(cfg))
    cfg = C.load()
    cfg["publish"]["window_mode"] = False
    res = pipeline.run(cfg)
    assert res == {"status": "skipped", "run_id": res["run_id"], "reason": "tope diario"}


def test_modo_aprobacion(aislado, monkeypatch):
    monkeypatch.setenv("FACTORY_SET", "visual.width=360;visual.height=640;render.fps=15;publish.mode=approval")
    res = pipeline.run(C.load(), slot="ap1")
    assert res["status"] == "esperando_aprobacion"
    issues = (aislado / "bandeja" / "issues.md").read_text(encoding="utf-8")
    assert "Aprobar" in issues and '"run_id": "ap1"' in issues


def test_puntaje_y_rendimiento():
    m = {"views": 10000, "likes": 500, "shares": 50, "comments": 40, "averageViewPercentage": 90}
    s = analytics.score(m)
    assert 0.5 < s < 1
    hist = [{"format": "top", "metrics": {"score": 0.6, "views": 100}},
            {"format": "top", "metrics": {"score": 0.4, "views": 300}},
            {"format": "mito", "metrics": {"score": 0.9, "views": 50}}]
    perf = analytics.aggregate(hist)
    assert perf["top"]["n"] == 2 and perf["top"]["score"] == 0.5 and perf["mito"]["score"] == 0.9


def test_reporte_semanal(aislado):
    pipeline.run(C.load(), slot="rep1")
    md = report.build(C.load())
    assert "Reporte semanal" in md and "Pendientes de publicar" in md and "video-rep1" in md


def test_clip_hibrido_como_gancho(aislado, monkeypatch):
    clips = aislado / "clips"
    clips.mkdir()
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=640x360:rate=24:duration=2", "-pix_fmt", "yuv420p",
                    str(clips / "gancho.mp4")], check=True)
    monkeypatch.setenv("FACTORY_SET", "visual.width=360;visual.height=640;render.fps=15;"
                       f"visual.hybrid_clips.dir={clips}")
    res = pipeline.run(C.load(), slot="clip1")
    assert res["status"] == "en_bandeja"
    run = json.loads((aislado / "data" / "runs" / "clip1" / "run.json").read_text())
    assert run["visual_providers"][0] == {"clip": "gancho.mp4"}


@pytest.mark.parametrize("privacy,got,audited,expected", [
    ("public", "private", False, "subido_privado_bloqueado"),
    ("public", "public", True, "publicado"),
    ("private", "private", False, "subido_privado"),
])
def test_estado_tras_subir(monkeypatch, tmp_path, privacy, got, audited, expected):
    from factory import youtube, script as S, mock
    from factory.log import RunLog
    cfg = C.load()
    cfg["youtube"]["audited"] = audited
    s = S.normalize(cfg, mock._script_for("top"), "top")
    sent = {}

    def fake_upload(path, meta):
        sent.update(meta)
        return {"id": "VID", "status": {"privacyStatus": got}}

    monkeypatch.setattr(youtube, "upload", fake_upload)
    monkeypatch.setattr(youtube, "video_status", lambda ids: {"VID": {"status": {"privacyStatus": got}}})
    v = tmp_path / "v.mp4"
    v.write_bytes(b"x")
    entry = pipeline._do_upload(cfg, s, v, privacy, RunLog("t", tmp_path / "r"), state.Quota())
    assert entry["status"] == expected and entry["video_url"].endswith("/VID")
    assert sent["status"]["privacyStatus"] == privacy
    assert state.Quota().used("youtube_insert") == 1


def test_pedido_manual_usa_el_tema_sin_tendencias_ni_tope(aislado, monkeypatch):
    cfg = C.load()
    from factory import llm, trends
    vistos = {}
    orig = llm.complete_json

    def espia(cfg_, system, prompt, purpose, **kw):
        if purpose == "ideas":
            vistos["prompt"] = prompt
        return orig(cfg_, system, prompt, purpose, **kw)

    monkeypatch.setattr(llm, "complete_json", espia)
    monkeypatch.setattr(trends, "collect", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("un pedido manual no debe consultar tendencias")))
    # el tope diario no aplica a pedidos manuales
    monkeypatch.setattr(pipeline, "uploads_today", lambda cfg_: 99)
    res = pipeline.run(cfg, tema="los 3 peores trucos para cocinar arroz", formato="top")
    assert res["status"] == "en_bandeja" and res["run_id"].startswith("manual-")
    assert "los 3 peores trucos para cocinar arroz" in vistos["prompt"]
    idea = json.loads((aislado / "data" / "runs" / res["run_id"] / "idea.json").read_text("utf-8"))
    assert idea["format"] == "top" and idea["_manual"] is True


def test_pedido_manual_rechaza_temas_prohibidos_y_formatos_malos(aislado):
    cfg = C.load()
    from factory import planner
    with pytest.raises(ValueError):
        planner.plan_manual(cfg, "", None, [], {}, 1)
    with pytest.raises(ValueError):
        planner.plan_manual(cfg, "consejos para apuestas y casinos en línea", None, [], {}, 1)
    with pytest.raises(ValueError):
        planner.plan_manual(cfg, "los mejores obbys", "formato_inventado", [], {}, 1)


def _guion_base(cfg):
    from factory import mock, script as scriptmod
    return scriptmod.normalize(cfg, mock._script_for("top", 5, "number"), "top")


def test_revisor_corrige_erratas_sin_reescribir(aislado):
    from factory import review
    cfg = C.load()
    s = _guion_base(cfg)
    orig = s["scenes"][1]["narration"]
    reply = {"scenes": [{"index": 1, "narration": orig + " Así de fácil."}], "changes": ["x"]}
    new, changes = review.apply(cfg, s, reply)
    assert changes and new["scenes"][1]["narration"].endswith("Así de fácil.")
    assert new["scenes"][0]["narration"] == s["scenes"][0]["narration"]
    assert s["scenes"][1]["narration"] == orig  # el original no se toca


def test_revisor_descarta_reescrituras_y_respuestas_malas(aislado):
    from factory import review
    cfg = C.load()
    s = _guion_base(cfg)
    reescrita = {"scenes": [{"index": 2, "narration": "algo completamente distinto sin relación alguna aquí"}]}
    assert review.apply(cfg, s, reescrita)[0] is s
    for basura in (None, {"ok": True}, {"scenes": "no"}, {"scenes": [{"index": 9, "narration": "x"}]}):
        assert review.apply(cfg, s, basura)[0] is s
    con_jerga = {"scenes": [{"index": 1, "narration": s["scenes"][1]["narration"] + " hubo mucho lag"}]}
    assert review.apply(cfg, s, con_jerga)[0] is s


def test_revisor_nunca_detiene_la_produccion(aislado, monkeypatch):
    from factory import llm, review
    cfg = C.load()
    s = _guion_base(cfg)
    monkeypatch.setattr(C, "is_mock", lambda: False)
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("caído")))
    assert review.review(cfg, s, {"topic": "t"}) is s
    cfg["review"]["enabled"] = False
    assert review.review(cfg, s, {"topic": "t"}) is s


def test_fuera_de_ventana_no_produce(aislado, monkeypatch):
    monkeypatch.setattr(pipeline, "choose_slot", lambda cfg: None)
    assert pipeline.run(C.load()) == {"status": "skipped", "reason": "fuera de ventana"}


def test_ventana_elige_horario(aislado):
    from datetime import datetime, timezone
    cfg = C.load()
    cfg["publish"]["publish_times_local"] = ["14:30", "19:30"]
    cfg["publish"]["slots_by_weekday"] = {}
    cfg["publish"]["lead_hours"] = 2.5
    # 11:00 CDMX: faltan 3.5 h para las 14:30 → todavía no toca.
    assert pipeline.choose_slot(cfg, datetime(2026, 12, 21, 17, 0, tzinfo=timezone.utc)) is None
    # 12:30 CDMX: faltan 2 h → toca el de las 14:30.
    rid, _ = pipeline.choose_slot(cfg, datetime(2026, 12, 21, 18, 30, tzinfo=timezone.utc))
    assert rid == "2026-12-21_1430"
    # 17:00 CDMX con el de las 14:30 pendiente → se hace tarde en vez de perderse.
    rid, _ = pipeline.choose_slot(cfg, datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc))
    assert rid == "2026-12-21_1430"
    # Si ya está publicado, pasa al de las 19:30 (faltan 2.5 h).
    from factory import state
    state.upsert_run({"run_id": "2026-12-21_1430", "status": "publicado"})
    rid, _ = pipeline.choose_slot(cfg, datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc))
    assert rid == "2026-12-21_1930"
    # 23:50 CDMX: el de las 19:30 pasó hace más de 4 h (fuera de gracia) y el siguiente
    # (14:30 de mañana) está lejos → nada.
    state.upsert_run({"run_id": "2026-12-21_1930", "status": "error"})
    assert pipeline.choose_slot(cfg, datetime(2026, 12, 22, 5, 50, tzinfo=timezone.utc)) is None


def test_manual_fuera_de_ventana_hace_el_siguiente(aislado, monkeypatch):
    monkeypatch.setattr(pipeline, "choose_slot", lambda cfg: None)
    res = pipeline.run(C.load(), dry_run=False, manual=True)
    assert res["status"] != "skipped"


def _fake_upload(monkeypatch, seen, privacy_after="private"):
    from factory import youtube

    def upload(path, meta):
        seen.append(meta)
        return {"id": "vid123", "status": {"privacyStatus": meta["status"]["privacyStatus"]}}
    monkeypatch.setattr(youtube, "upload", upload)
    monkeypatch.setattr(youtube, "video_status",
                        lambda ids: {i: {"status": {"privacyStatus": privacy_after}} for i in ids})


class _Log:
    def warn(self, msg):
        pass


def test_programa_a_la_hora_del_horario(aislado, monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone
    from factory import state
    cfg = C.load()
    seen = []
    _fake_upload(monkeypatch, seen)
    slot = datetime.now(timezone.utc) + timedelta(hours=5)
    entry = pipeline._do_upload(cfg, {"title": "t", "description": "d", "tags": []},
                                tmp_path / "v.mp4", "public", _Log(), state.Quota(), slot_time=slot)
    assert entry["status"] == "programado"
    assert seen[0]["status"]["privacyStatus"] == "private" and "publishAt" in seen[0]["status"]
    # Si el horario ya pasó, se publica al momento.
    seen.clear()
    _fake_upload(monkeypatch, seen, privacy_after="public")
    late = datetime.now(timezone.utc) - timedelta(hours=1)
    entry = pipeline._do_upload(cfg, {"title": "t", "description": "d", "tags": []},
                                tmp_path / "v.mp4", "public", _Log(), state.Quota(), slot_time=late)
    assert entry["status"] == "publicado" and "publishAt" not in seen[0]["status"]


def test_si_youtube_no_publica_lo_programado_vuelve_a_publicar_al_subir(aislado, monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone
    from factory import state
    past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    state.upsert_run({"run_id": "2026-12-21_1300", "status": "programado", "video_id": "v1",
                      "publish_at": past})
    seen = []
    _fake_upload(monkeypatch, seen, privacy_after="private")
    pipeline.check_scheduled(C.load())
    assert state.find_run("2026-12-21_1300")["status"] == "programado_bloqueado"
    assert pipeline.publish_at_blocked()
    slot = datetime.now(timezone.utc) + timedelta(hours=5)
    pipeline._do_upload(C.load(), {"title": "t", "description": "d", "tags": []},
                        tmp_path / "v.mp4", "public", _Log(), state.Quota(), slot_time=slot)
    assert "publishAt" not in seen[0]["status"]


# ---------------------------------------------------------------- dilema v2 (el narrador no elige)
def _dilema(cfg):
    from factory import mock, script as scriptmod
    s = mock._script_for("que_harias", 6, "choice")
    return s, scriptmod


def test_dilema_v2_marca_version_y_junta_a_y_b_al_final(aislado):
    cfg = C.load()
    s, scriptmod = _dilema(cfg)
    out = scriptmod.normalize(cfg, s, "que_harias")
    assert out["format_version"] == 2
    ov = out["scenes"][-1]["overlay"]
    assert ov["type"] == "choice" and ov["value"].startswith("A:") and "| B:" in ov["value"]
    top = scriptmod.normalize(cfg, mock_top(), "top")
    assert top["format_version"] == 1


def mock_top():
    from factory import mock
    return mock._script_for("top", 5, "number")


def test_dilema_v2_rechaza_y_repara_cuando_el_narrador_elige(aislado):
    cfg = C.load()
    s, scriptmod = _dilema(cfg)
    s["scenes"][2]["narration"] = "Esto es durísimo. Yo elegiría la A sin dudar. Tú dime."
    errs = scriptmod.validate(cfg, s, "que_harias")
    assert any(e.startswith("el narrador elige") for e in errs)
    assert all(e.startswith(scriptmod.SOFT_PREFIXES) for e in errs)  # no tira la corrida
    s["format"] = "que_harias"
    fixed = scriptmod.repair(cfg, s)
    assert "elegiría" not in fixed["scenes"][2]["narration"]
    assert "durísimo" in fixed["scenes"][2]["narration"]
    # en otros formatos la misma frase es válida
    top = mock_top()
    top["scenes"][2]["narration"] = "Yo elegiría el primero."
    assert not any(e.startswith("el narrador elige") for e in scriptmod.validate(cfg, top, "top"))


def test_dilema_v2_el_prompt_pide_no_elegir(aislado):
    cfg = C.load()
    s, scriptmod = _dilema(cfg)
    p = scriptmod._prompt(cfg, {"format": "que_harias", "topic": "t"}, None)
    assert "NO elige" in p and "REGLA RARA" in p
    p2 = scriptmod._prompt(cfg, {"format": "top", "topic": "t"}, None)
    assert "NO elige" not in p2


def test_overlay_choice_apila_dos_opciones(aislado):
    from factory import motion
    cfg = C.load()
    font = C.get(cfg, "render.captions.font_file")
    spr = motion._overlay_sprite if hasattr(motion, "_overlay_sprite") else None
    one = motion._choice_pill("A: SALTAR", font, 1.0)
    two_h = motion._choice_pill("B: ESPERAR", font, 1.0).height
    assert one.height > 0 and two_h > 0


def test_repair_no_quita_la_opinion_en_otros_formatos(aislado):
    """En top/tier elegir ES la opinión: la reparación del dilema no debe tocarla."""
    cfg = C.load()
    from factory import script as scriptmod
    top = mock_top()
    top["format"] = "top"
    top["scenes"][2]["narration"] = "Este es raro. Yo elegiría el primero sin pensarlo."
    fixed = scriptmod.repair(cfg, top)
    assert "Yo elegiría el primero" in fixed["scenes"][2]["narration"]


def test_dilema_v2_no_reinserta_una_opinion_que_elige(aislado):
    cfg = C.load()
    s, scriptmod = _dilema(cfg)
    s["format"] = "que_harias"
    s["opinion"] = "Yo me quedo con la B porque es más segura"
    fixed = scriptmod.repair(cfg, s)
    assert not any(scriptmod.CHOOSES.search(sc.get("narration", "")) for sc in fixed["scenes"])
