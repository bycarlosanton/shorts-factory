"""Arte procedural de bloques (respaldo final sin red y modo de pruebas).

Fondos con perspectiva aérea por capas y personajes de cubos con caras por emoción.
Todo es original: no imita ningún juego ni personaje existente.
"""
from __future__ import annotations

import colorsys
import random

from PIL import Image, ImageDraw, ImageFilter

SS = 2  # supersampling para bordes suaves

THEMES = {
    "day": {"sky": ("#56B8FF", "#CDEEFF"), "ground": "#5BC236", "dirt": "#9A6A3C",
            "accent": ["#FF6B6B", "#FFD93D", "#6BCB77", "#4D96FF", "#B983FF"], "sun": "#FFF2A8"},
    "sunset": {"sky": ("#3B2A6B", "#FF9A5A"), "ground": "#3E8E41", "dirt": "#6B4226",
               "accent": ["#FF7AA2", "#FFB86B", "#8E7CFF", "#5AD1FF"], "sun": "#FFD36E"},
    "night": {"sky": ("#060B2A", "#1E2D6B"), "ground": "#1F5E3A", "dirt": "#3D2A1F",
              "accent": ["#7AE7FF", "#B98CFF", "#FF7AD9", "#FFE47A"], "sun": "#E8F0FF"},
    "lava": {"sky": ("#1A0505", "#7A1E0E"), "ground": "#2B2B33", "dirt": "#1A1A20",
             "accent": ["#FF5A1F", "#FFB01F", "#FF2E2E"], "sun": "#FF8A3D", "liquid": "#FF6A13"},
    "ice": {"sky": ("#9ED8FF", "#F2FBFF"), "ground": "#E8F7FF", "dirt": "#9CC9E8",
            "accent": ["#7FD3FF", "#B5E8FF", "#5AA9E6", "#FFFFFF"], "sun": "#FFFFFF"},
    "neon": {"sky": ("#05010F", "#2A0A4A"), "ground": "#120A24", "dirt": "#0A0614",
             "accent": ["#00F0FF", "#FF2BD6", "#B6FF00", "#7A5CFF"], "sun": "#FF2BD6"},
    "spooky": {"sky": ("#0B0F14", "#33404A"), "ground": "#2C3A2E", "dirt": "#1E1A16",
               "accent": ["#A3FF7A", "#7A8A99", "#C9B27A"], "sun": "#D9F7C9"},
}

KEYWORDS = {
    "lava": ["lava", "fire", "volcano", "magma", "hell"],
    "ice": ["ice", "icy", "snow", "glacier", "frozen", "winter"],
    "night": ["night", "stars", "moon", "dark sky"],
    "neon": ["neon", "void", "cyber", "glow", "space", "invisible"],
    "spooky": ["horror", "spooky", "haunted", "abandoned", "scary", "terror", "hospital"],
    "sunset": ["sunset", "dusk", "evening", "golden hour"],
}


def pick_theme(prompt: str, rng: random.Random) -> str:
    p = (prompt or "").lower()
    for theme, kws in KEYWORDS.items():
        if any(k in p for k in kws):
            return theme
    return rng.choice(["day", "day", "sunset", "night"])


def hex2rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def shade(c, f: float):
    return tuple(max(0, min(255, int(v * f))) for v in c[:3])


def mix(a, b, t: float):
    return tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(3))


def jitter(c, rng: random.Random, amt: float = 0.08):
    h, l, s = colorsys.rgb_to_hls(*[v / 255 for v in c[:3]])
    l = min(1, max(0, l + rng.uniform(-amt, amt)))
    return tuple(int(v * 255) for v in colorsys.hls_to_rgb(h, l, s))


def cube(d: ImageDraw.ImageDraw, x: float, y: float, s: float, color, depth: float = 0.35,
         outline: bool = True):
    dx, dy = s * depth, -s * depth * 0.7
    top, side = shade(color, 1.22), shade(color, 0.72)
    line = shade(color, 0.55) if outline else None
    w = max(1, int(s * 0.04))
    d.polygon([(x, y), (x + dx, y + dy), (x + s + dx, y + dy), (x + s, y)], fill=top,
              outline=line, width=w)
    d.polygon([(x + s, y), (x + s + dx, y + dy), (x + s + dx, y + s + dy), (x + s, y + s)],
              fill=side, outline=line, width=w)
    d.rectangle([x, y, x + s, y + s], fill=color, outline=line, width=w)


def _gradient(w: int, h: int, top, bottom) -> Image.Image:
    grad = Image.new("RGB", (1, 256))
    for i in range(256):
        grad.putpixel((0, i), mix(top, bottom, i / 255))
    return grad.resize((w, h), Image.BICUBIC)


def background(prompt: str, seed: int, size=(1080, 1920)) -> Image.Image:
    rng = random.Random(seed)
    theme_name = pick_theme(prompt, rng)
    th = THEMES[theme_name]
    W, H = size[0] * SS, size[1] * SS
    sky_top, sky_bot = hex2rgb(th["sky"][0]), hex2rgb(th["sky"][1])
    img = _gradient(W, H, sky_top, sky_bot)
    d = ImageDraw.Draw(img)

    # Estrellas o sol/luna
    if theme_name in ("night", "neon", "spooky"):
        for _ in range(160):
            x, y, r = rng.randrange(W), rng.randrange(int(H * 0.6)), rng.choice([2, 2, 3, 4]) * SS
            d.rectangle([x, y, x + r, y + r], fill=mix((255, 255, 255), sky_top, rng.random() * 0.5))
    sun = hex2rgb(th["sun"])
    sx, sy, sr = rng.uniform(0.15, 0.85) * W, rng.uniform(0.1, 0.25) * H, W * rng.uniform(0.07, 0.11)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rectangle([sx - sr * 2.2, sy - sr * 2.2, sx + sr * 2.2, sy + sr * 2.2], fill=sun + (70,))
    glow = glow.filter(ImageFilter.GaussianBlur(sr * 0.9))
    img.paste(glow, (0, 0), glow)
    d = ImageDraw.Draw(img)
    d.rectangle([sx - sr, sy - sr, sx + sr, sy + sr], fill=sun)

    # Nubes de bloques
    if theme_name in ("day", "sunset", "ice"):
        for _ in range(rng.randint(3, 6)):
            cx, cy, s = rng.uniform(-0.1, 1.0) * W, rng.uniform(0.05, 0.4) * H, W * rng.uniform(0.04, 0.07)
            col = mix((255, 255, 255), sky_bot, 0.15 if theme_name != "sunset" else 0.4)
            for k in range(rng.randint(3, 6)):
                ox, oy = k * s * 0.9, rng.choice([0, 0, -s * 0.6])
                d.rectangle([cx + ox, cy + oy, cx + ox + s * 1.1, cy + oy + s * 0.8], fill=col)

    ground_y = H * rng.uniform(0.74, 0.8)
    accents = [hex2rgb(a) for a in th["accent"]]
    haze = sky_bot

    # Capa lejana: colinas/torres de bloques desaturadas
    for layer, (scale, fade, base) in enumerate([(0.05, 0.6, 0.62), (0.075, 0.35, 0.7)]):
        s = W * scale
        x = -s
        while x < W + s:
            hgt = rng.randint(2, 9 if theme_name in ("neon", "spooky") else 6)
            col = mix(jitter(hex2rgb(th["ground"]) if layer == 0 else rng.choice(accents), rng),
                      haze, fade)
            for k in range(hgt):
                cube(d, x, H * base + s * 2 - k * s, s, col, outline=False)
            if theme_name in ("night", "neon", "spooky") and hgt > 3:
                for k in range(1, hgt, 2):
                    if rng.random() < 0.5:
                        wy = H * base + s * 2 - k * s
                        d.rectangle([x + s * 0.3, wy + s * 0.3, x + s * 0.6, wy + s * 0.6],
                                    fill=rng.choice(accents))
            x += s * rng.uniform(0.9, 1.6)

    # Plataformas flotantes (estilo pista de obstáculos)
    for _ in range(rng.randint(3, 6)):
        s = W * rng.uniform(0.045, 0.07)
        px, py = rng.uniform(0, 0.85) * W, rng.uniform(0.32, 0.62) * H
        col = rng.choice(accents)
        for k in range(rng.randint(2, 4)):
            cube(d, px + k * s, py, s, jitter(col, rng, 0.05))

    # Suelo cercano
    s = W * 0.1
    gcol, dcol = hex2rgb(th["ground"]), hex2rgb(th["dirt"])
    if th.get("liquid"):
        liq = hex2rgb(th["liquid"])
        d.rectangle([0, ground_y + s * 0.6, W, H], fill=liq)
        lg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(lg).rectangle([0, ground_y, W, ground_y + s * 1.2], fill=liq + (150,))
        lg = lg.filter(ImageFilter.GaussianBlur(s * 0.6))
        img.paste(lg, (0, 0), lg)
        d = ImageDraw.Draw(img)
        x = -s * 0.3
        while x < W:  # islas de obsidiana
            if rng.random() < 0.55:
                cube(d, x, ground_y, s, jitter(gcol, rng, 0.04))
            x += s
    else:
        y = ground_y
        row = 0
        while y < H:
            x = -s * 0.3 - (row % 2) * s * 0.15
            while x < W + s:
                c = gcol if row == 0 else dcol
                cube(d, x, y, s, jitter(c, rng, 0.04), depth=0.25 if row else 0.35)
                x += s
            y += s
            row += 1
        # Detalles: flores/cristales/calabazas en la primera fila
        for _ in range(rng.randint(3, 7)):
            ds = s * rng.uniform(0.25, 0.4)
            dx_ = rng.uniform(0, W - ds)
            cube(d, dx_, ground_y - ds * 0.95, ds, rng.choice(accents))

    img = img.resize(size, Image.LANCZOS)
    return img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=40))


SKINS = ["#FFD27F", "#F1C27D", "#E0AC69", "#C68642", "#8D5524", "#FFE0BD"]


def character(seed: int, emotion: str = "happy", palette: dict | None = None,
              size=(600, 900)) -> Image.Image:
    """Personaje de cubos con fondo transparente."""
    rng = random.Random(seed)
    pal = palette or {}
    skin = hex2rgb(pal.get("skin") or rng.choice(SKINS))
    shirt = hex2rgb(pal.get("shirt") or rng.choice(["#FF7A1A", "#2E86FF", "#E63946", "#2BB673",
                                                     "#8A5CFF", "#FFC300", "#14B8A6"]))
    pants = hex2rgb(pal.get("pants") or rng.choice(["#2B2D42", "#3A506B", "#1D3557", "#4A4E69"]))
    hair = hex2rgb(pal.get("hair") or rng.choice(["#3B2416", "#111111", "#C68B59", "#F2D16B",
                                                   "#7A2E1F"]))
    accessory = pal.get("accessory") or rng.choice(["cap", "headphones", "hair", "hair", "crown",
                                                    "none"])
    W, H = size[0] * SS, size[1] * SS
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    u = W / 10  # unidad
    cx = W * 0.46

    def box(x, y, w, h, color, depth=0.38):
        dx, dy = w * 0.0 + u * depth, -u * depth * 0.7
        top, side, line = shade(color, 1.2), shade(color, 0.7), shade(color, 0.45)
        lw = max(2, int(u * 0.06))
        d.polygon([(x, y), (x + dx, y + dy), (x + w + dx, y + dy), (x + w, y)], fill=top,
                  outline=line, width=lw)
        d.polygon([(x + w, y), (x + w + dx, y + dy), (x + w + dx, y + h + dy), (x + w, y + h)],
                  fill=side, outline=line, width=lw)
        d.rectangle([x, y, x + w, y + h], fill=color, outline=line, width=lw)

    foot = H * 0.97
    leg_h, leg_w = u * 2.6, u * 1.25
    torso_w, torso_h = u * 2.7, u * 2.7
    torso_y = foot - leg_h - torso_h
    # piernas
    box(cx - leg_w - u * 0.05, foot - leg_h, leg_w, leg_h, pants)
    box(cx + u * 0.05, foot - leg_h, leg_w, leg_h, shade(pants, 0.92))
    # brazos según emoción
    arm_w, arm_h = u * 1.15, u * 2.6
    lx, rx = cx - torso_w / 2 - arm_w, cx + torso_w / 2
    pose = {"happy": "wave", "shocked": "up", "scared": "up", "angry": "down", "sad": "down",
            "cool": "down", "thinking": "chin"}.get(emotion, "down")
    sleeve = shirt
    if pose == "up":
        box(lx - u * 0.2, torso_y - arm_h * 0.75, arm_w, arm_h, sleeve)
        box(rx + u * 0.2, torso_y - arm_h * 0.75, arm_w, arm_h, sleeve)
        box(lx - u * 0.2, torso_y - arm_h * 0.75 - u * 0.6, arm_w, u * 0.7, skin)
        box(rx + u * 0.2, torso_y - arm_h * 0.75 - u * 0.6, arm_w, u * 0.7, skin)
    else:
        box(lx, torso_y + u * 0.1, arm_w, arm_h, sleeve)
        box(lx, torso_y + arm_h - u * 0.4, arm_w, u * 0.7, skin)
        if pose == "wave":
            box(rx + u * 0.15, torso_y - arm_h * 0.7, arm_w, arm_h, sleeve)
            box(rx + u * 0.15, torso_y - arm_h * 0.7 - u * 0.6, arm_w, u * 0.7, skin)
        else:
            box(rx, torso_y + u * 0.1, arm_w, arm_h, sleeve)
            box(rx, torso_y + arm_h - u * 0.4, arm_w, u * 0.7, skin)
    # torso con emblema geométrico simple
    box(cx - torso_w / 2, torso_y, torso_w, torso_h, shirt)
    em = rng.choice(["stripe", "dot", "zigzag", "none"])
    ec = shade(shirt, 1.45) if sum(shirt) < 400 else shade(shirt, 0.65)
    if em == "stripe":
        d.rectangle([cx - torso_w / 2, torso_y + torso_h * 0.42, cx + torso_w / 2,
                     torso_y + torso_h * 0.58], fill=ec)
    elif em == "dot":
        r = torso_w * 0.16
        d.ellipse([cx - r, torso_y + torso_h * 0.45 - r, cx + r, torso_y + torso_h * 0.45 + r],
                  fill=ec)
    elif em == "zigzag":
        pts = [(cx - torso_w / 2 + k * torso_w / 6, torso_y + torso_h * (0.4 if k % 2 else 0.55))
               for k in range(7)]
        d.line(pts, fill=ec, width=int(u * 0.25), joint="curve")
    # cabeza
    hs = u * 3.3
    hx, hy = cx - hs / 2, torso_y - hs - u * 0.15
    box(hx, hy, hs, hs, skin, depth=0.55)
    if accessory == "hair":
        box(hx - u * 0.05, hy - u * 0.45, hs + u * 0.1, u * 0.9, hair, depth=0.6)
        d.rectangle([hx, hy, hx + hs * 0.3, hy + hs * 0.18], fill=hair)
    elif accessory == "cap":
        cap = hex2rgb(rng.choice(["#E63946", "#1D3557", "#2BB673", "#FFC300"]))
        box(hx - u * 0.05, hy - u * 0.5, hs + u * 0.1, u * 0.9, cap, depth=0.6)
        d.rectangle([hx - u * 0.6, hy + u * 0.2, hx + hs * 0.55, hy + u * 0.45], fill=shade(cap, 0.8))
    elif accessory == "headphones":
        hp = hex2rgb(rng.choice(["#111111", "#FF2BD6", "#00B4D8"]))
        d.arc([hx - u * 0.3, hy - u * 1.3, hx + hs + u * 0.3, hy + hs * 0.8], 180, 360, fill=hp,
              width=int(u * 0.35))
        d.rectangle([hx - u * 0.45, hy + hs * 0.3, hx + u * 0.15, hy + hs * 0.7], fill=hp)
    elif accessory == "crown":
        gold = (255, 200, 40)
        base_y = hy - u * 0.15
        pts = [(hx + u * 0.3, base_y), (hx + u * 0.3, base_y - u * 0.9), (hx + hs * 0.3, base_y - u * 0.4),
               (hx + hs * 0.5, base_y - u * 1.1), (hx + hs * 0.7, base_y - u * 0.4),
               (hx + hs - u * 0.3, base_y - u * 0.9), (hx + hs - u * 0.3, base_y)]
        d.polygon(pts, fill=gold, outline=shade(gold, 0.6), width=int(u * 0.06))
    # cara
    ey = hy + hs * 0.38
    ew, eh = hs * 0.16, hs * 0.22
    big = emotion in ("shocked", "scared")
    for ex in (hx + hs * 0.27, hx + hs * 0.6):
        if emotion == "cool":
            d.rectangle([ex - ew * 0.25, ey, ex + ew * 1.35, ey + eh * 0.55], fill=(20, 20, 25))
            continue
        k = 1.25 if big else 1.0
        d.ellipse([ex, ey - eh * (k - 1), ex + ew * k, ey + eh * k], fill=(255, 255, 255),
                  outline=(30, 30, 30), width=int(u * 0.05))
        pr = ew * (0.3 if big else 0.42)
        pxx, pyy = ex + ew * k * 0.5, ey + eh * k * (0.45 if emotion != "thinking" else 0.3)
        d.ellipse([pxx - pr, pyy - pr, pxx + pr, pyy + pr], fill=(25, 25, 30))
        d.ellipse([pxx - pr * 0.2, pyy - pr * 0.75, pxx + pr * 0.35, pyy - pr * 0.25],
                  fill=(255, 255, 255))
    if emotion == "cool":
        d.line([(hx + hs * 0.43, ey + eh * 0.2), (hx + hs * 0.6, ey + eh * 0.2)], fill=(20, 20, 25),
               width=int(u * 0.12))
    brow = int(u * 0.14)
    if emotion == "angry":
        d.line([(hx + hs * 0.22, ey - eh * 0.45), (hx + hs * 0.45, ey - eh * 0.1)], fill=(30, 20, 20), width=brow)
        d.line([(hx + hs * 0.82, ey - eh * 0.45), (hx + hs * 0.58, ey - eh * 0.1)], fill=(30, 20, 20), width=brow)
    elif emotion in ("sad", "scared"):
        d.line([(hx + hs * 0.22, ey - eh * 0.1), (hx + hs * 0.45, ey - eh * 0.45)], fill=(30, 20, 20), width=brow)
        d.line([(hx + hs * 0.82, ey - eh * 0.1), (hx + hs * 0.58, ey - eh * 0.45)], fill=(30, 20, 20), width=brow)
    my = hy + hs * 0.75
    mx0, mx1 = hx + hs * 0.33, hx + hs * 0.72
    mouth = (60, 20, 25)
    if emotion in ("shocked", "scared"):
        d.ellipse([hx + hs * 0.44, my - hs * 0.08, hx + hs * 0.6, my + hs * 0.1], fill=mouth)
    elif emotion in ("sad", "angry"):
        d.arc([mx0, my, mx1, my + hs * 0.25], 200, 340, fill=mouth, width=int(u * 0.16))
    elif emotion == "thinking":
        d.line([(mx0 + hs * 0.05, my + hs * 0.02), (mx1, my - hs * 0.03)], fill=mouth, width=int(u * 0.14))
    else:
        d.chord([mx0, my - hs * 0.14, mx1, my + hs * 0.1], 10, 170, fill=mouth)
        d.chord([mx0 + hs * 0.08, my - hs * 0.02, mx1 - hs * 0.08, my + hs * 0.06], 20, 160,
                fill=(240, 120, 130))
    img = img.resize(size, Image.LANCZOS)
    return img.crop(img.getbbox() or (0, 0, *size))


def mascot_palette() -> dict:
    return {"shirt": "#FF7A1A", "pants": "#2B2D42", "skin": "#FFD27F", "hair": "#3B2416",
            "accessory": "hair"}
