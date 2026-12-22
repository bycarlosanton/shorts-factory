"""Forma de las peticiones y lectura de respuestas de cada proveedor, con HTTP simulado.
Verifica nuestro código; NO prueba que el servicio real responda igual (ver docs/NO_VERIFICADO.md)."""
import base64
import io

import pytest
from PIL import Image

from factory import config as C
from factory import llm, state, visuals, youtube
from factory.providers import QuotaExceeded

from conftest import FakeResponse


def png_b64(color=(200, 50, 50), size=(64, 64)) -> str:
    img = Image.new("RGB", size, color)
    for x in range(0, size[0], 8):
        for y in range(size[1]):
            img.putpixel((x, y), (20, 20, 20))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def _next(self, method, url, **kw):
        self.calls.append((method, url, kw))
        r = self.responses.pop(0)
        return r(method, url, kw) if callable(r) else r

    def post(self, url, **kw):
        return self._next("POST", url, **kw)

    def get(self, url, **kw):
        return self._next("GET", url, **kw)

    def put(self, url, **kw):
        return self._next("PUT", url, **kw)


def test_cloudflare_flux2_multipart_y_neuronas(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    fs = FakeSession([FakeResponse(200, {"result": {"image": png_b64()}, "success": True})])
    monkeypatch.setattr(visuals, "session", lambda: fs)
    q = state.Quota()
    imgs = visuals.Images(C.load(), q)
    ref = Image.new("RGBA", (900, 900), (255, 0, 0, 255))
    out = imgs.cf_flux2("a blocky castle", 768, 1344, 7, refs=[ref])
    assert out.size == (64, 64)
    method, url, kw = fs.calls[0]
    assert url.endswith("/accounts/acc/ai/run/@cf/black-forest-labs/flux-2-klein-4b")
    files = kw["files"]
    assert files["width"] == (None, "768") and files["height"] == (None, "1344")
    name, data, ctype = files["input_image_0"]
    assert ctype == "image/png" and max(Image.open(io.BytesIO(data)).size) <= 512
    assert kw["headers"]["Authorization"] == "Bearer tok"
    # 2x3 tiles de salida * 26.05 + 1 imagen de referencia * 5.37
    assert q.used("cloudflare") == pytest.approx(6 * 26.05 + 5.37, abs=0.01)


def test_cloudflare_presupuesto_diario(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    q = state.Quota()
    q.add("cloudflare", 9490)
    with pytest.raises(QuotaExceeded):
        visuals.Images(C.load(), q).cf_flux2("x", 768, 1344, 1)


def test_imagen_negra_se_rechaza(monkeypatch):
    img = Image.open(io.BytesIO(base64.b64decode(png_b64()))).convert("RGB")
    assert visuals.looks_valid(img)
    assert not visuals.looks_valid(Image.new("RGB", (64, 64), (0, 0, 0)))


def test_gemini_ignora_pensamientos(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    data = {"candidates": [{"content": {"parts": [{"text": "pensando…", "thought": True},
                                                  {"text": '{"ok": true}'}]}}]}
    fs = FakeSession([FakeResponse(200, data)])
    monkeypatch.setattr(llm, "session", lambda: fs)
    out = llm._call_provider("gemini", ["gemini-flash-latest"],
                             [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}], 0.5)
    assert out["json"] == {"ok": True}
    _, url, kw = fs.calls[0]
    assert "gemini-flash-latest:generateContent" in url
    assert kw["json"]["generationConfig"]["responseMimeType"] == "application/json"
    assert kw["headers"]["x-goog-api-key"] == "k"


def test_gemini_cambia_de_modelo_si_se_agota(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    fs = FakeSession([FakeResponse(429, text="Quota exceeded: requests per day"),
                      FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": '{"m": 2}'}]}}]})])
    monkeypatch.setattr(llm, "session", lambda: fs)
    out = llm._call_provider("gemini", ["m1", "m2"], [{"role": "user", "content": "u"}], 0.5)
    assert out == {"model": "m2", "json": {"m": 2}}


def test_openai_compatible_reintenta_sin_response_format(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    fs = FakeSession([FakeResponse(400, text="response_format not supported"),
                      FakeResponse(200, {"choices": [{"message": {"content": '{"x": 1}'}}]})])
    monkeypatch.setattr(llm, "session", lambda: fs)
    out = llm._call_provider("groq", ["openai/gpt-oss-120b"], [{"role": "user", "content": "u"}], 0.7)
    assert out["json"] == {"x": 1}
    assert "response_format" in fs.calls[0][2]["json"] and "response_format" not in fs.calls[1][2]["json"]


def test_github_models_usa_github_token(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_x")
    fs = FakeSession([FakeResponse(200, {"choices": [{"message": {"content": '{"y": 2}'}}]})])
    monkeypatch.setattr(llm, "session", lambda: fs)
    llm._call_provider("github", ["openai/gpt-4.1-mini"], [{"role": "user", "content": "u"}], 0.7)
    _, url, kw = fs.calls[0]
    assert url == "https://models.github.ai/inference/chat/completions"
    assert kw["headers"]["Authorization"] == "Bearer ghs_x"


def test_youtube_subida_reanudable_con_corte(monkeypatch, tmp_path):
    monkeypatch.setenv("YT_CLIENT_ID", "id")
    monkeypatch.setenv("YT_CLIENT_SECRET", "sec")
    monkeypatch.setenv("YT_REFRESH_TOKEN", "ref")
    monkeypatch.setattr(youtube, "CHUNK", 10)
    monkeypatch.setattr("time.sleep", lambda s: None)
    youtube._token.clear()
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x" * 25)
    import requests

    def boom(m, u, kw):
        raise requests.ConnectionError("corte")

    fs = FakeSession([
        FakeResponse(200, {"access_token": "AT", "expires_in": 3600}),           # token
        FakeResponse(200, {}, headers={"Location": "https://upload/session"}),   # init
        FakeResponse(308, headers={"Range": "bytes=0-9"}),                       # 0-9
        boom,                                                                   # 10-19 se corta
        FakeResponse(308, headers={"Range": "bytes=0-19"}),                      # consulta: llegó hasta 19
        FakeResponse(201, {"id": "VID123", "status": {"privacyStatus": "private"}}),  # 20-24
    ])
    monkeypatch.setattr(youtube, "session", lambda: fs)
    res = youtube.upload(video, {"snippet": {"title": "t"}, "status": {"privacyStatus": "public"}})
    assert res["id"] == "VID123"
    ranges = [kw["headers"].get("Content-Range") for m, u, kw in fs.calls if m == "PUT"]
    assert ranges == ["bytes 0-9/25", "bytes 10-19/25", "bytes */25", "bytes 20-24/25"]
    init = fs.calls[1]
    assert init[2]["params"]["uploadType"] == "resumable"
    assert init[2]["headers"]["X-Upload-Content-Length"] == "25"


def test_mercado_calcula_oportunidad(monkeypatch):
    from factory import market
    monkeypatch.delenv("FACTORY_MOCK")
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")
    fs = FakeSession([
        FakeResponse(200, {"items": [{"id": {"videoId": "a"}}, {"id": {"videoId": "b"}}],
                           "pageInfo": {"totalResults": 40}}),
        FakeResponse(200, {"items": [{"statistics": {"viewCount": "1000"}, "snippet": {"title": "A"}},
                                     {"statistics": {"viewCount": "3000"}, "snippet": {"title": "B"}}]}),
    ])
    monkeypatch.setattr(market, "session", lambda: fs)
    out = market.saturation(C.load(), "obby roblox", quota=state.Quota())
    assert out["recent_shorts"] == 40 and out["median_views"] == 2000 and out["opportunity"] > 1
    assert fs.calls[0][2]["params"]["videoDuration"] == "short"


def test_visuales_ia_recorta_personaje_y_guarda_mascota(monkeypatch, tmp_path):
    """Ruta con proveedores IA (simulados): personaje sobre blanco → recorte → capas;
    una escena con referencia de imagen; la mascota queda guardada para la siguiente vez."""
    from factory import procedural, script as S, mock
    monkeypatch.delenv("FACTORY_MOCK")
    cfg = C.load()
    cfg["_root"] = str(tmp_path)
    calls = []

    def fake_flux2(self, prompt, w, h, seed, refs=None):
        calls.append(("flux2", bool(refs), w, h))
        if "white background" in prompt:
            c = procedural.character(3, "happy")
            img = Image.new("RGB", (w, h), (255, 255, 255))
            c.thumbnail((w - 100, h - 100))
            img.paste(c, (50, 50), c)
            return img
        return procedural.background(prompt, seed, (w, h))

    monkeypatch.setattr(visuals.Images, "cf_flux2", fake_flux2)
    s = S.normalize(cfg, mock._script_for("top"), "top")
    out = visuals.generate(cfg, s, tmp_path / "img", seed=1, quota=state.Quota())
    assert calls[0][:2] == ("flux2", False)              # personaje
    assert sum(1 for c in calls if c[1]) == 1             # una escena con referencia
    assert out[0]["providers"].get("scene") == "cf_flux2" and out[0]["char"] is None
    layered = [o for o in out if o["char"]]
    assert layered and all(o["providers"]["character"] == "cf_flux2" for o in layered)
    sprite = Image.open(layered[0]["char"])
    assert sprite.mode == "RGBA" and sprite.getpixel((1, 1))[3] < 40
    assert (tmp_path / "assets" / "generated" / "mascota.png").exists()
    bg = Image.open(out[1]["bg"])
    assert bg.size == (round(360 * visuals.HEADROOM), round(640 * visuals.HEADROOM))


def test_bandeja_en_github_releases(monkeypatch, tmp_path):
    from factory import github
    monkeypatch.delenv("FACTORY_MOCK")
    monkeypatch.setenv("GITHUB_TOKEN", "ghs")
    monkeypatch.setenv("GITHUB_REPOSITORY", "carlos/shorts")
    f = tmp_path / "short.mp4"
    f.write_bytes(b"video")
    fs = FakeSession([
        FakeResponse(201, {"id": 9, "html_url": "https://github.com/carlos/shorts/releases/tag/x",
                           "upload_url": "https://uploads.github.com/repos/carlos/shorts/releases/9/assets{?name,label}"}),
        FakeResponse(201, {"id": 77, "name": "short.mp4"}),
    ])
    monkeypatch.setattr(github, "session", lambda: fs)
    box = github.outbox_put("video-x", "x", "cuerpo", [f])
    assert box == {"url": "https://github.com/carlos/shorts/releases/tag/x", "id": 9, "assets": [77]}
    rel = fs.calls[0]
    assert rel[1].endswith("/repos/carlos/shorts/releases") and rel[2]["json"]["draft"] is True
    up = fs.calls[1]
    assert up[1] == "https://uploads.github.com/repos/carlos/shorts/releases/9/assets"
    assert up[2]["params"] == {"name": "short.mp4"} and up[2]["headers"]["Content-Type"] == "video/mp4"


def test_voz_gemini_arma_la_peticion_y_lee_el_audio(tmp_path, monkeypatch):
    import base64
    import numpy as np
    from factory import voice

    src = tmp_path / "src.wav"
    voice.write_wav(src, 0.2 * np.ones(24000, dtype=np.float32), 24000)
    sent = {}

    class Resp:
        status_code = 200

        def json(self):
            data = base64.b64encode(src.read_bytes()).decode()
            return {"steps": [{"content": [{"type": "audio", "data": data}]}]}

    class Sess:
        def post(self, url, json=None, **kw):
            sent.update(url=url, body=json)
            return Resp()

    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(voice, "session", lambda: Sess())
    cfg = {"voice": {"whisper_align": "off", "gemini": {"voice": "Puck"}}}
    words = voice.GeminiVoice(cfg).synth("Hola mundo", tmp_path / "out.wav")
    assert [w["text"] for w in words] == ["Hola", "mundo"]
    assert sent["url"].endswith("/v1beta/interactions")
    assert sent["body"]["generation_config"]["speech_config"] == [{"voice": "Puck"}]
