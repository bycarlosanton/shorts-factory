"""Visuales por capas: fondo por escena + personaje recortado (consistente en todo el video).

Proveedores (config.visual.providers):
  cf_flux2     Cloudflare Workers AI @cf/black-forest-labs/flux-2-klein-4b
               multipart; width/height 256-1920; hasta 4 imágenes de referencia (≤512 px).
               Costo oficial: 26.05 neuronas por tile 512² de salida + 5.37 por tile de entrada.
  cf_flux1     @cf/black-forest-labs/flux-1-schnell (JSON, 1024²; 4.8/tile + 9.6/paso)
  pollinations gen.pollinations.ai con POLLINATIONS_API_KEY, o el endpoint anónimo heredado
               image.pollinations.ai (1 petición cada ~15 s, posible marca de agua)
  procedural   arte de bloques local (siempre funciona)

La mascota se genera una sola vez y se guarda en assets/generated/ para reutilizarla.
"""
from __future__ import annotations

import base64
import hashlib
import io
import logging
import math
import os
import random
import time
import urllib.parse
from pathlib import Path

from PIL import Image, ImageOps, ImageStat

from . import config as C
from . import keying, procedural, state
from .providers import BadOutput, QuotaExceeded, env, raise_for, run_chain, session

LOG = logging.getLogger("factory.visuals")

CF_BASE = "https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/"
HEADROOM = 1.18


def tiles(w: int, h: int) -> int:
    return math.ceil(w / 512) * math.ceil(h / 512)


def neurons_flux2(w: int, h: int, n_refs: int = 0) -> float:
    return 26.05 * tiles(w, h) + 5.37 * n_refs


def neurons_flux1(steps: int = 4) -> float:
    return 4.8 * tiles(1024, 1024) + 9.6 * steps


def looks_valid(img: Image.Image) -> bool:
    g = img.convert("L")
    st = ImageStat.Stat(g)
    return st.stddev[0] > 9 and 6 < st.mean[0] < 252


def _decode(b64: str) -> Image.Image:
    img = Image.open(io.BytesIO(base64.b64decode(b64)))
    img.load()
    return img.convert("RGB")


class Images:
    def __init__(self, cfg: dict, quota: state.Quota | None, runlog=None):
        self.cfg = cfg
        self.quota = quota
        self.runlog = runlog
        self.cache = C.cache_dir() / "images"
        self.cache.mkdir(parents=True, exist_ok=True)
        self._last_poll = 0.0

    # ---------------------------------------------------------- proveedores
    def _cf_budget(self, cost: float) -> None:
        if self.quota is None:
            return
        limit = float(C.get(self.cfg, "quotas.cloudflare_neurons_per_day", 9500))
        if self.quota.used("cloudflare") + cost > limit:
            raise QuotaExceeded(f"presupuesto diario de neuronas ({limit}) alcanzado")

    def cf_flux2(self, prompt: str, w: int, h: int, seed: int,
                 refs: list[Image.Image] | None = None) -> Image.Image:
        acct, tok = env("CLOUDFLARE_ACCOUNT_ID"), env("CLOUDFLARE_API_TOKEN")
        w, h = min(1920, w - w % 16), min(1920, h - h % 16)
        refs = refs or []
        cost = neurons_flux2(w, h, len(refs))
        self._cf_budget(cost)
        files: dict = {"prompt": (None, prompt), "width": (None, str(w)),
                       "height": (None, str(h)), "seed": (None, str(seed % 2_147_483_647))}
        for i, ref in enumerate(refs[:4]):
            r = ref.copy()
            r.thumbnail((512, 512))
            buf = io.BytesIO()
            r.convert("RGB").save(buf, "PNG")
            files[f"input_image_{i}"] = (f"ref{i}.png", buf.getvalue(), "image/png")
        url = CF_BASE.format(acct=acct) + "@cf/black-forest-labs/flux-2-klein-4b"
        resp = session().post(url, files=files, headers={"Authorization": f"Bearer {tok}"},
                              timeout=180)
        raise_for(resp, "cloudflare")
        data = resp.json()
        if self.quota is not None:
            self.quota.add("cloudflare", cost)
        b64 = (data.get("result") or {}).get("image")
        if not b64:
            raise BadOutput(f"cf_flux2 sin imagen: {str(data)[:200]}")
        return _decode(b64)

    def cf_flux1(self, prompt: str, w: int, h: int, seed: int, refs=None) -> Image.Image:
        acct, tok = env("CLOUDFLARE_ACCOUNT_ID"), env("CLOUDFLARE_API_TOKEN")
        cost = neurons_flux1(4)
        self._cf_budget(cost)
        url = CF_BASE.format(acct=acct) + "@cf/black-forest-labs/flux-1-schnell"
        resp = session().post(url, json={"prompt": prompt[:2048], "steps": 4,
                                         "seed": seed % 2_147_483_647},
                              headers={"Authorization": f"Bearer {tok}"}, timeout=180)
        raise_for(resp, "cloudflare")
        if self.quota is not None:
            self.quota.add("cloudflare", cost)
        b64 = (resp.json().get("result") or {}).get("image")
        if not b64:
            raise BadOutput("cf_flux1 sin imagen")
        return _decode(b64)

    def pollinations(self, prompt: str, w: int, h: int, seed: int, refs=None) -> Image.Image:
        if self.quota is not None:
            if self.quota.used("pollinations") >= float(C.get(self.cfg, "quotas.pollinations_per_day", 150)):
                raise QuotaExceeded("tope diario propio de pollinations")
        key = os.environ.get("POLLINATIONS_API_KEY", "").strip()
        params = {"width": w, "height": h, "seed": seed % 2_147_483_647, "nologo": "true",
                  "model": "flux", "safe": "true"}
        q = urllib.parse.quote(prompt[:1500], safe="")
        headers = {}
        if key:
            url = f"https://gen.pollinations.ai/image/{q}"
            headers["Authorization"] = f"Bearer {key}"
        else:
            wait = 16 - (time.time() - self._last_poll)
            if wait > 0:
                time.sleep(wait)
            url = f"https://image.pollinations.ai/prompt/{q}"
        resp = session().get(url, params=params, headers=headers, timeout=180)
        self._last_poll = time.time()
        raise_for(resp, "pollinations")
        if self.quota is not None:
            self.quota.add("pollinations", 1)
        if not resp.headers.get("content-type", "").startswith("image"):
            raise BadOutput(f"pollinations devolvió {resp.headers.get('content-type')}")
        img = Image.open(io.BytesIO(resp.content))
        img.load()
        return img.convert("RGB")

    # ---------------------------------------------------------- orquestación
    def _cached(self, kind: str, names: list[str], prompt: str, w: int, h: int, seed: int,
                refs=None, emotion: str = "happy", palette: dict | None = None):
        key = hashlib.sha1(f"{kind}|{prompt}|{w}x{h}|{seed}|{len(refs or [])}".encode()).hexdigest()[:16]
        hit = next(iter(self.cache.glob(f"{key}__*.png")), None)
        if hit:
            return hit.name.split("__")[1].rsplit(".", 1)[0], Image.open(hit).convert("RGB")

        def wrap(fn):
            def call():
                img = fn(prompt, w, h, seed, refs=refs)
                if not looks_valid(img):
                    raise BadOutput("imagen vacía o filtrada (negra/uniforme)")
                return img
            return call

        impls = {"cf_flux2": wrap(self.cf_flux2), "cf_flux1": wrap(self.cf_flux1),
                 "pollinations": wrap(self.pollinations)}
        if kind == "character":
            impls["procedural"] = lambda: _procedural_char_on_white(seed, emotion, palette)
        else:
            impls["procedural"] = lambda: procedural.background(prompt, seed, (w, h))
        if C.is_mock():
            names = ["procedural"]
        name, img = run_chain(f"imagen:{kind}", names, impls, quota=self.quota,
                              runlog=self.runlog, retries=1)
        if name != "procedural":
            img.save(self.cache / f"{key}__{name}.png")
        return name, img


def _procedural_char_on_white(seed: int, emotion: str, palette: dict | None) -> Image.Image:
    c = procedural.character(seed, emotion, palette)
    canvas = Image.new("RGB", (c.width + 120, c.height + 120), (255, 255, 255))
    canvas.paste(c, (60, 60), c)
    return canvas


def fit_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    return ImageOps.fit(img, (w, h), Image.LANCZOS, centering=(0.5, 0.45))


def _clips(cfg: dict) -> list[Path]:
    if not C.get(cfg, "visual.hybrid_clips.enabled"):
        return []
    d = C.resolve(cfg, C.get(cfg, "visual.hybrid_clips.dir", "assets/clips"))
    used = set(state.used_clips())
    return sorted(p for p in d.glob("*") if p.suffix.lower() in (".mp4", ".mov", ".webm")
                  and p.name not in used)


def generate(cfg: dict, script: dict, workdir: Path, seed: int, quota=None, runlog=None) -> list[dict]:
    """Devuelve por escena: {bg, char (RGBA png o None), clip, providers}."""
    workdir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    imgs = Images(cfg, quota, runlog)
    W, H = int(C.get(cfg, "visual.width", 1080)), int(C.get(cfg, "visual.height", 1920))
    prov = C.get(cfg, "visual.providers", {})
    ch = script.get("character", {})
    mascot = C.get(cfg, "channel.mascot", {})
    use_mascot = ch.get("use_mascot") and mascot.get("enabled")

    # --- personaje (uno por video; la mascota se reutiliza entre videos)
    char_rgba: dict[str, Image.Image] = {}
    char_provider = None
    char_ref: Image.Image | None = None
    gen_dir = C.resolve(cfg, "assets/generated")
    gen_dir.mkdir(parents=True, exist_ok=True)
    mascot_file = gen_dir / "mascota.png"
    if use_mascot and mascot_file.exists() and not C.is_mock():
        char_ref = Image.open(mascot_file).convert("RGBA")
        char_provider = "mascota_guardada"
    else:
        prompt = ch.get("visual_prompt") or ""
        cseed = int(mascot.get("seed", 4242)) if use_mascot else rng.randrange(1 << 30)
        if use_mascot:
            from .safety import sanitize_prompt
            prompt = sanitize_prompt(mascot.get("prompt", ""), C.get(cfg, "visual.banned_prompt_words", []),
                                     C.get(cfg, "visual.style", ""), C.get(cfg, "visual.suffix", ""))
        pal = procedural.mascot_palette() if use_mascot else None
        char_provider, raw = imgs._cached("character", prov.get("character", ["procedural"]), prompt,
                                          768, 1152, cseed, emotion="happy", palette=pal)
        if char_provider == "procedural":
            char_ref = procedural.character(cseed, "happy", pal)
        else:
            char_ref = keying.remove_background(raw)
            if char_ref is None:
                if runlog:
                    runlog.warn("no se pudo recortar el personaje IA; uso personaje procedural")
                char_provider = "procedural"
                char_ref = procedural.character(cseed, "happy", pal)
        if use_mascot and char_provider not in ("procedural",) and not C.is_mock():
            char_ref.save(mascot_file)
    char_ref.save(workdir / "personaje.png")

    # --- clips híbridos (escena gancho)
    clips = _clips(cfg)[: int(C.get(cfg, "visual.hybrid_clips.max_per_video", 1))]

    # --- fondos por escena
    out = []
    n_ref = int(C.get(cfg, "visual.reference_scenes", 1))
    bw, bh = 768, 1344  # 9:16 nativo; el render lo escala con nitidez
    for i, sc in enumerate(script["scenes"]):
        item: dict = {"index": i, "clip": None, "char": None, "bg": None, "providers": {}}
        if i == 0 and clips:
            item["clip"] = str(clips[0])
            item["providers"]["clip"] = clips[0].name
            out.append(item)
            continue
        sseed = (seed * 1000 + i * 7919) % (1 << 30)
        wants_char = sc.get("character_action", "none") != "none"
        use_ref = (wants_char and n_ref > 0 and char_provider not in ("procedural",)
                   and "cf_flux2" in prov.get("background", []) and not C.is_mock())
        bg_img = None
        if use_ref:
            # Escena con el personaje integrado (consistencia por referencia de imagen).
            prompt = (f"the character from image 0 {sc['character_action']}, in this scene: "
                      f"{sc['background_prompt']}")
            try:
                pname, bg_img = imgs._cached("scene", ["cf_flux2"], prompt, bw, bh, sseed,
                                             refs=[char_ref])
                item["providers"]["scene"] = pname
                n_ref -= 1
                wants_char = False
            except Exception as exc:  # noqa: BLE001
                LOG.warning("escena con referencia falló, sigo por capas: %s", exc)
                bg_img = None
        if bg_img is None:
            pname, bg_img = imgs._cached("background", prov.get("background", ["procedural"]),
                                         sc["background_prompt"], bw, bh, sseed)
            item["providers"]["background"] = pname
        bg_path = workdir / f"fondo_{i:02d}.jpg"
        # Se guarda con margen (HEADROOM) para que la cámara pueda moverse sin bordes.
        fit_cover(bg_img, round(W * HEADROOM), round(H * HEADROOM)).save(bg_path, quality=93)
        item["bg"] = str(bg_path)
        if wants_char:
            emo = sc.get("emotion", "happy")
            if char_provider == "procedural":
                pal = procedural.mascot_palette() if use_mascot else None
                cseed = int(mascot.get("seed", 4242)) if use_mascot else seed
                sprite = char_rgba.get(emo) or procedural.character(cseed, emo, pal)
                char_rgba[emo] = sprite
            else:
                sprite = char_ref
            cp = workdir / f"personaje_{i:02d}.png"
            sprite.save(cp)
            item["char"] = str(cp)
            item["providers"]["character"] = char_provider
        out.append(item)
    for c in clips:
        if not C.is_mock():
            state.mark_clip_used(c.name)
    return out
