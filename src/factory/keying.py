"""Recorte del personaje sobre fondo liso (los prompts piden "plain pure white background").

Sin modelos ni descargas: se estima el color de fondo con los bordes, se hace un
"flood fill" desde los bordes con tolerancia (así no se borran los blancos INTERNOS del
personaje, como ojos o dientes) y se suaviza el borde. Si el resultado no es creíble
devuelve None y la escena usa la imagen completa.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter


def _grow(seed: np.ndarray, allowed: np.ndarray, max_iter: int = 2000) -> np.ndarray:
    region = seed & allowed
    for _ in range(max_iter):
        g = region.copy()
        g[1:, :] |= region[:-1, :]
        g[:-1, :] |= region[1:, :]
        g[:, 1:] |= region[:, :-1]
        g[:, :-1] |= region[:, 1:]
        g &= allowed
        if (g == region).all():
            break
        region = g
    return region


def remove_background(img: Image.Image, tolerance: float = 38.0) -> Image.Image | None:
    rgb = img.convert("RGB")
    small = rgb.copy()
    small.thumbnail((384, 384))
    a = np.asarray(small).astype(np.float32)
    h, w, _ = a.shape
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    bg = np.median(border, axis=0)
    # El borde debe ser bastante uniforme; si no, no es un fondo liso.
    if np.median(np.linalg.norm(border - bg, axis=1)) > tolerance:
        return None
    dist = np.linalg.norm(a - bg, axis=2)
    allowed = dist < tolerance
    seed = np.zeros_like(allowed)
    seed[0, :] = seed[-1, :] = seed[:, 0] = seed[:, -1] = True
    background = _grow(seed, allowed)
    fg_frac = 1 - background.mean()
    if not (0.04 <= fg_frac <= 0.85):
        return None
    mask = Image.fromarray(((~background) * 255).astype(np.uint8))
    mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
    mask = mask.resize(rgb.size, Image.BILINEAR)
    out = rgb.convert("RGBA")
    # Quitar el halo claro del borde: aclarar el alfa donde el color se parece al fondo.
    full = np.asarray(rgb).astype(np.float32)
    near = np.clip(np.linalg.norm(full - bg, axis=2) / (tolerance * 1.6), 0, 1)
    alpha = (np.asarray(mask).astype(np.float32) * np.where(np.asarray(mask) < 250, near, 1.0))
    out.putalpha(Image.fromarray(alpha.clip(0, 255).astype(np.uint8)))
    bbox = out.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    if not bbox:
        return None
    pad = 6
    bbox = (max(0, bbox[0] - pad), max(0, bbox[1] - pad), min(out.width, bbox[2] + pad),
            min(out.height, bbox[3] + pad))
    return out.crop(bbox)
