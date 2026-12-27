import json
"""Pruebas de lógica pura: configuración, JSON, cadena de respaldo, saneamiento, planeación,
validación de guion, tiempos de voz, subtítulos, recorte, cuotas y metadatos."""
import random
from datetime import datetime, timezone

import numpy as np
import pytest
from PIL import Image

from factory import captions, config as C, keying, llm, mock, planner, procedural, state, youtube
from factory import script as S
from factory.providers import (AllFailed, AuthError, QuotaExceeded, RateLimited, TransientError,
                               raise_for, run_chain)
from factory.safety import find_banned, find_sensitive, sanitize_prompt
from factory.voice import _align_edge_words, estimate_words, SR


def test_config_overrides(monkeypatch):
    monkeypatch.setenv("FACTORY_SET", "publish.mode=outbox;render.fps=24")
    cfg = C.load()
    assert cfg["publish"]["mode"] == "outbox"
    assert cfg["render"]["fps"] == 24
    monkeypatch.setenv("FACTORY_DISABLED", "1")
    assert C.load()["enabled"] is False


@pytest.mark.parametrize("text", [
    '{"a": 1}', '```json\n{"a": 1}\n```', 'Claro, aquí está: {"a": 1} ¡listo!',
    'texto {"a": 1, "b": "llave } dentro"} más',
])
def test_extract_json(text):
    assert llm.extract_json(text)["a"] == 1


def test_run_chain_salta_proveedor_agotado():
    q = state.Quota()
    calls = []

    def agotado():
        calls.append("a")
        raise QuotaExceeded("sin cupo")

    def sin_clave():
        raise AuthError("falta clave")

    def ok():
        return 42

    name, res = run_chain("t", ["a", "b", "c"], {"a": agotado, "b": sin_clave, "c": ok}, quota=q)
    assert (name, res) == ("c", 42)
    assert q.exhausted("a") and not q.exhausted("c")
    # En la siguiente llamada "a" ya no se intenta.
    run_chain("t", ["a", "c"], {"a": agotado, "c": ok}, quota=q)
    assert calls == ["a"]


def test_run_chain_todos_fallan(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)

    def roto():
        raise TransientError("500")

    with pytest.raises(AllFailed):
        run_chain("t", ["x"], {"x": roto}, retries=1)


def test_clasificacion_http(fake_response):
    with pytest.raises(QuotaExceeded):
        raise_for(fake_response(429, text="Rate limit: requests per day exceeded"), "p")
    with pytest.raises(RateLimited):
        raise_for(fake_response(429, text="too many requests per minute"), "p")
    with pytest.raises(AuthError):
        raise_for(fake_response(401, text="invalid api key"), "p")
    with pytest.raises(TransientError):
        raise_for(fake_response(503, text="unavailable"), "p")
    raise_for(fake_response(200), "p")


def test_saneamiento_de_prompts():
    banned = C.load()["visual"]["banned_prompt_words"]
    p = sanitize_prompt("Roblox noob with Robux and a logo on a Minecraft hill", banned, "STYLE", "SUFFIX")
    low = p.lower()
    for w in ("roblox", "minecraft", "robux", "noob", "logo"):
        assert w not in low.split(", ")[0]
    assert p.endswith("STYLE, SUFFIX")
    assert find_banned("Consigue ROBUX GRATIS hoy", ["robux gratis"]) == ["robux gratis"]
    assert find_sensitive("habla de inversión", ["inversión"]) == ["inversión"]


def test_similitud_y_repetidos():
    prev = ["3 obbys que casi nadie termina en Roblox"]
    assert planner.too_similar("3 obbys que casi NADIE termina", prev, 0.55)
    assert not planner.too_similar("Tier list de mascotas de simuladores", prev, 0.55)


def test_bandido_no_repite_formato():
    cfg = C.load()
    hist = [{"format": "top"}]
    for seed in range(30):
        assert planner.choose_format(cfg, hist, {}, random.Random(seed)) != "top"
    perf = {f: {"n": 5, "score": 0.1} for f in cfg["formats"]}
    perf["mito"] = {"n": 5, "score": 0.9}
    cfg["planner"]["explore_rate"] = 0.0
    assert planner.choose_format(cfg, [{"format": "pov"}], perf, random.Random(1)) == "mito"


def test_validacion_de_guion():
    cfg = C.load()
    good = mock._script_for("top")
    assert S.validate(cfg, good, "top") == []
    bad = mock._script_for("top")
    bad["scenes"] = bad["scenes"][:2]
    bad["opinion"] = ""
    errs = " ".join(S.validate(cfg, bad, "top"))
    assert "escenas" in errs and "opinión" in errs
    spam = mock._script_for("top")
    spam["title"] = "ROBUX GRATIS en 2026"
    assert any("prohibidas" in e for e in S.validate(cfg, spam, "top"))
    no_ov = mock._script_for("historia")
    assert any("overlays" in e for e in S.validate(cfg, no_ov, "top"))


def test_normalizacion_de_guion():
    cfg = C.load()
    s = S.normalize(cfg, mock._script_for("top"), "top")
    assert "vuelve a ver" in s["scenes"][-1]["narration"]
    assert all("roblox" not in sc["background_prompt"].split(",")[0].lower() for sc in s["scenes"])
    assert all(sc["motion"] in S.MOTIONS for sc in s["scenes"])
    assert "IA" in s["description"]
    assert len(s["hook_text"].split()) <= 6


def test_tiempos_estimados_de_palabras():
    t = np.arange(int(SR * 2.0)) / SR
    x = (0.3 * np.sin(2 * np.pi * 200 * t) * ((t > 0.2) & (t < 1.8))).astype(np.float32)
    words = estimate_words("Hola, esto es una prueba larga.", x)
    assert len(words) == 6
    assert abs(words[0]["start"] - 0.2) < 0.05 and words[-1]["end"] <= 1.85
    assert all(a["end"] <= b["start"] + 1e-6 for a, b in zip(words, words[1:]))


def test_alineacion_de_edge_recupera_puntuacion():
    edge = [{"text": "Hola", "start": 0.1, "end": 0.3}, {"text": "mundo", "start": 0.35, "end": 0.6}]
    out = _align_edge_words("¡Hola, mundo!", edge)
    assert [w["text"] for w in out] == ["¡Hola,", "mundo!"]


def test_subtitulos(tmp_path):
    words = [{"text": w, "start": i * 0.4, "end": i * 0.4 + 0.35, "scene": 0 if i < 4 else 1,
              "emphasis": w == "{raro}"} for i, w in enumerate("uno dos tres cuatro cinco {raro}".split())]
    out = captions.build(words, {"words_per_line": 3}, (1080, 1920), tmp_path / "s.ass", hook_text="GANCHO")
    txt = out.read_text(encoding="utf-8")
    assert "Style: Cap" in txt and "GANCHO" in txt
    assert txt.count("Dialogue: 0") == 6
    assert "{raro}" not in txt and "(RARO)" in txt
    chunks = captions.chunk_words(words, 3)
    assert [len(c) for c in chunks] == [3, 1, 2]  # corta en cambio de escena


def test_recorte_de_personaje():
    c = procedural.character(5, "happy")
    canvas = Image.new("RGB", (c.width + 200, c.height + 200), (252, 252, 250))
    canvas.paste(c, (100, 100), c)
    cut = keying.remove_background(canvas)
    assert cut is not None
    assert abs(cut.width - c.width) < 30 and abs(cut.height - c.height) < 30
    assert cut.getpixel((2, 2))[3] < 30
    noisy = Image.fromarray(np.random.default_rng(0).integers(0, 255, (300, 300, 3), dtype=np.uint8))
    assert keying.remove_background(noisy) is None


def test_cuota_se_reinicia_por_dia(monkeypatch):
    q = state.Quota()
    monkeypatch.setattr(state, "_day_key", lambda p, now=None: "2026-01-01")
    q.add("cloudflare", 100)
    q.mark_exhausted("cloudflare")
    assert q.used("cloudflare") == 100 and q.exhausted("cloudflare")
    monkeypatch.setattr(state, "_day_key", lambda p, now=None: "2026-01-02")
    assert q.used("cloudflare") == 0 and not q.exhausted("cloudflare")


def test_horario_y_metadatos():
    cfg = C.load()
    cfg["publish"]["publish_times_local"] = ["14:30", "19:30"]
    cfg["publish"]["slots_by_weekday"] = {}
    now = datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc)  # 12:00 CDMX
    t = youtube.next_publish_time(cfg, now)
    assert (t.hour, t.minute) == (14, 30)
    t2 = youtube.next_publish_time(cfg, datetime(2026, 11, 30, 2, 0, tzinfo=timezone.utc))  # 20:00
    assert (t2.day, t2.hour) == (30, 14)
    s = S.normalize(cfg, mock._script_for("top"), "top")
    meta = youtube.build_metadata(cfg, s, "public", t)
    assert meta["status"]["privacyStatus"] == "private" and meta["status"]["publishAt"].endswith("Z")
    assert meta["status"]["containsSyntheticMedia"] is True
    assert meta["snippet"]["categoryId"] == "20"


def test_disyuntor_salta_llm_caido_en_la_misma_corrida(monkeypatch):
    from factory import providers
    from factory.providers import TransientError, run_chain
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    llamadas = {"a": 0}

    def lento(*a, **k):
        llamadas["a"] += 1
        raise TransientError("503 alta demanda")

    name, _ = run_chain("llm:ideas", ["a", "b"], {"a": lento, "b": lambda *a, **k: "ok"})
    assert name == "b" and llamadas["a"] == 3          # 1 intento + 2 reintentos
    name, _ = run_chain("llm:script", ["a", "b"], {"a": lento, "b": lambda *a, **k: "ok"})
    assert name == "b" and llamadas["a"] == 3          # no volvió a intentar con "a"
    # un proveedor de otra etapa (imágenes) no se ve afectado
    with __import__("pytest").raises(Exception):
        run_chain("imagen:scene", ["a"], {"a": lento})
    assert llamadas["a"] == 6


def test_juegos_prioritarios_y_series():
    from factory import planner
    cfg = C.load()
    assert planner.game_of(cfg, "Top 3 bichos de Dandy's World") == "Dandy's World"
    assert planner.game_of(cfg, "tipos de jugador en mm2") == "Murder Mystery 2"
    assert planner.game_of(cfg, "Tier list de Brookhaven") is None
    hist = [{"title": "Top 3 bichos de Dandy's World", "status": "publicado"},
            {"title": "¿Salvar al random en Dandys World?", "status": "publicado"},
            {"title": "Otro de Dandy's World", "status": "error"}]
    assert planner.series_part(cfg, "Dandy's World", hist) == 3


def test_planner_no_falla_si_todo_se_parece(monkeypatch):
    from factory import llm, planner
    cfg = C.load()
    hist = [{"title": f"Top 3 obbys imposibles {i}", "topic": "obbys"} for i in range(3)]
    ideas = {"ideas": [{"topic": "obbys", "title_idea": "Top 3 obbys imposibles 9",
                        "format": "top"},
                       {"topic": "obbys", "title_idea": "Los 3 obbys más difíciles de Roblox",
                        "format": "top"}]}
    calls = []
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: calls.append(1) or ideas)
    monkeypatch.setitem(cfg["market"], "enabled", False)
    best = planner.plan(cfg, [], hist, {}, seed=1)
    assert len(calls) == 2              # pidió una segunda tanda antes de rendirse
    assert best["title_idea"]           # y aun así eligió una idea


def test_planner_marca_serie(monkeypatch):
    from factory import llm, planner
    cfg = C.load()
    hist = [{"title": "Tipos de jugador en Murder Mystery 2", "status": "publicado"}]
    ideas = {"ideas": [{"topic": "Murder Mystery 2", "title_idea": "El sheriff que nunca dispara",
                        "format": "top"}]}
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: ideas)
    monkeypatch.setitem(cfg["market"], "enabled", False)
    best = planner.plan(cfg, [], hist, {}, seed=3)
    assert best["series"] == {"name": "Murder Mystery 2", "part": 2}


def test_guion_gancho_y_reparacion():
    from factory import script as sm
    cfg = C.load()
    s = {"title": "Tier list de MM2", "description": "x", "opinion": "el sheriff es el peor rol del juego",
         "scenes": [{"narration": "Hola amigos, hoy te voy a contar algo muy loco sobre el juego que "
                                  "todos aman jugar", "background": "b"},
                    {"narration": "Segunda escena con texto suficiente para contar.", "background": "b"},
                    {"narration": "Tercera escena final del video.", "background": "b"}]}
    errs = sm.validate(cfg, s, "historia")
    assert any(e.startswith("la escena 1 tiene") for e in errs)
    assert any(e.startswith("la primera frase") for e in errs)
    fixed = sm.repair(cfg, s)
    assert sm.word_count(fixed["scenes"][0]["narration"]) <= 12
    assert "sheriff" in fixed["scenes"][1]["narration"] or "sheriff" in fixed["scenes"][-1]["narration"]
    t = sm.ensure_series_title({"title": "Tier list de asesinos", "series": {"name": "MM2", "part": 4}})
    assert t["title"].endswith("| Parte 4")


def test_aprendizaje_explota_y_explora():
    from datetime import timedelta
    from factory import analytics, learn
    cfg = C.load()
    cfg["learning"]["explore_rate"] = 0.0
    now = datetime.now(timezone.utc)
    hist = []
    for i in range(6):
        good = i % 2 == 0
        m = {"views": 1000 if good else 50, "engagedViews": 600 if good else 10,
             "averageViewPercentage": 80 if good else 20, "subscribersGained": 5 if good else 0,
             "likes": 10, "comments": 1, "shares": 0}
        m["score"] = analytics.score(m)
        hist.append({"run_id": f"r{i}", "format": "que_harias" if good else "mito",
                     "game": "Dandy's World" if good else "Brookhaven",
                     "hook_style": "pregunta" if good else "secreto", "opening": "accion" if good else "escena",
                     "uploaded_at": (now - timedelta(days=i)).isoformat(), "metrics": m})
    st = learn.stats(cfg, hist, "hook_style")
    assert st["pregunta"]["mean"] > st["secreto"]["mean"]
    d = learn.decide(cfg, hist, random.Random(0), ["que_harias", "mito"], last_format="mito")
    assert d["format"] == "que_harias"
    assert d["hook_style"] in ("pregunta", "giro", "reto", "peligro")   # nunca el peor probado
    # Con exploración total prueba lo que nunca se ha usado.
    cfg["learning"]["explore_rate"] = 1.0
    d2 = learn.decide(cfg, hist, random.Random(1), ["que_harias", "mito"])
    assert d2["opening"] == "reaccion"


def test_puntaje_premia_que_se_queden():
    from factory import analytics
    base = {"views": 1000, "averageViewPercentage": 60, "subscribersGained": 2, "likes": 10,
            "comments": 1, "shares": 0}
    assert analytics.score({**base, "engagedViews": 700}) > analytics.score({**base, "engagedViews": 200})


def test_primer_cuadro_en_accion():
    cfg = C.load()
    s = mock._script_for("top")
    s["scenes"][0]["character_action"] = "none"
    s["_opening"] = "accion"
    out = S.normalize(cfg, s, "top")
    assert out["opening"] == "accion"
    assert out["scenes"][0]["character_action"] != "none"
    assert out["character"]["use_mascot"] is True


def test_horarios_por_dia_y_aprendizaje():
    from datetime import date, timedelta
    from factory import schedule
    cfg = C.load()
    cfg["publish"]["slot_explore_rate"] = 0.0
    # Sin datos: la hora inicial de cada día.
    assert schedule.times_for(cfg, date(2026, 12, 21)) == ["12:00", "18:00"]   # lunes
    assert schedule.times_for(cfg, date(2026, 12, 26)) == ["11:00", "17:00"]   # sábado
    # El plan del día queda fijo aunque cambie el historial.
    assert schedule.times_for(cfg, date(2026, 12, 21)) == ["12:00", "18:00"]
    # Con resultados claros, el sábado se mueve a la hora que mejor funcionó.
    now = datetime.now(timezone.utc)
    hist = []
    for i, d in enumerate([date(2026, 11, 28), date(2026, 12, 5), date(2026, 12, 12)]):
        for hh, sc in (("1100", 0.1), ("1400", 0.9), ("1900", 0.5)):
            hist.append({"run_id": f"{d.isoformat()}_{hh}", "metrics": {"score": sc},
                         "uploaded_at": (now - timedelta(days=3 + i)).isoformat()})
    p = schedule.plan_for(cfg, date(2027, 1, 2), history=hist, save=False)
    assert p["mediodia"] == "14:00"
    assert "puntaje" in p["why"]["mediodia"]


def test_guion_un_poco_corto_se_acepta(monkeypatch):
    from factory import llm
    cfg = C.load()
    corto = mock._script_for("top")
    total = sum(S.word_count(sc["narration"]) for sc in corto["scenes"])
    # Quita palabras de la última escena hasta quedar entre 70 y 84.
    while total >= 80:
        last = corto["scenes"][-1]
        last["narration"] = " ".join(last["narration"].split()[:-1])
        total = sum(S.word_count(sc["narration"]) for sc in corto["scenes"])
    assert 70 <= total < 85
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: json.loads(json.dumps(corto)))
    out = S.write(cfg, {"format": "top", "title_idea": "x", "topic": "x"})
    assert out["scenes"]


def test_guion_cambia_de_modelo_tras_guion_corto(monkeypatch):
    """Si un modelo da un guion demasiado corto, el siguiente intento lo evita."""
    from factory import llm
    cfg = C.load()
    bueno = mock._script_for("top")
    corto = json.loads(json.dumps(bueno))
    for sc in corto["scenes"]:
        sc["narration"] = " ".join(sc["narration"].split()[:6])
    vistos = []

    def falso(cfg_, system, user, purpose, runlog=None, quota=None, avoid=None):
        vistos.append(set(avoid or ()))
        if "gemini/flash-lite" in (avoid or set()):
            llm.LAST["used"] = "groq/llama"
            return json.loads(json.dumps(bueno))
        llm.LAST["used"] = "gemini/flash-lite"
        return json.loads(json.dumps(corto))

    monkeypatch.setattr(llm, "complete_json", falso)
    out = S.write(cfg, {"format": "top", "title_idea": "x", "topic": "x"})
    assert out["scenes"]
    assert vistos[0] == set() and "gemini/flash-lite" in vistos[1]


def test_llm_filtra_modelos_a_evitar():
    from factory import llm
    names = ["gemini", "groq"]
    models = {"gemini": ["flash", "flash-lite"], "groq": ["llama"]}
    n, m = llm._filter_models(names, models, {"gemini/flash-lite"})
    assert n == ["gemini", "groq"] and m["gemini"] == ["flash"]
    n, m = llm._filter_models(names, models, {"gemini/flash", "gemini/flash-lite"})
    assert n == ["groq"]
    # Si se evitaría todo, no se evita nada.
    n, m = llm._filter_models(names, models, {"gemini/flash", "gemini/flash-lite", "groq/llama"})
    assert n == names and m == models


def test_guion_sale_aunque_gemini_este_saturado(monkeypatch):
    """Caso real del 23 dic: flash saturado y flash-lite da guiones cortos. Debe acabar en otro."""
    from factory import llm, providers
    cfg = C.load()
    monkeypatch.setattr(C, "is_mock", lambda: False)
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    providers._DOWN.clear()
    bueno = mock._script_for("top")
    corto = json.loads(json.dumps(bueno))
    for sc in corto["scenes"]:
        sc["narration"] = " ".join(sc["narration"].split()[:6])
    llamados = []

    def proveedor(provider, models, messages, temperature):
        llamados.append((provider, tuple(models)))
        if provider == "gemini":
            for m in models:
                if m == "gemini-flash-latest":
                    continue  # saturado
                return {"model": m, "json": json.loads(json.dumps(corto))}
            raise TransientError("gemini 503")
        return {"model": models[0], "json": json.loads(json.dumps(bueno))}

    monkeypatch.setattr(llm, "_call_provider", proveedor)
    out = S.write(cfg, {"format": "top", "title_idea": "x", "topic": "x"})
    assert out["scenes"]
    assert llm.LAST["used"].split("/")[0] != "gemini"


def test_prompt_pide_escenas_largas_y_dice_cuanto_falto():
    cfg = C.load()
    idea = {"format": "historia", "title_idea": "x", "topic": "x"}
    base = S._prompt(cfg, idea, None)
    assert "al menos" in base and "palabras cada una" in base
    errs = ["la narración total debe tener 85-150 palabras (tiene 67)"]
    assert S._missing_words(cfg, errs) == 28
    assert "Te faltaron unas 28 palabras" in S._prompt(cfg, idea, errs)
    assert S._missing_words(cfg, ["la narración total debe tener 85-150 palabras (tiene 160)"]) == 0
