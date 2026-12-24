"""Renderizador de escenas por capas (sin GPU): cámara con zoom/paneo/sacudidas, personaje
con entrada animada, rebote, squash & stretch en palabras de énfasis y parallax respecto al
fondo, overlays por formato, partículas y barra de progreso. Los cuadros se envían a ffmpeg.

Se ejecuta una escena por proceso (ProcessPoolExecutor) para usar todos los núcleos.
"""
from __future__ import annotations

import math
import random
import subprocess

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

TIER_COLORS = {"S": "#FF4D4D", "A": "#FF9F1C", "B": "#FFD93D", "C": "#6BCB77", "D": "#4D96FF"}


# ------------------------------------------------------------------ curvas
def ease_out_cubic(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def ease_out_back(x: float, s: float = 1.9) -> float:
    x = min(1.0, max(0.0, x)) - 1
    return 1 + x * x * ((s + 1) * x + s)


def ease_out_bounce(x: float) -> float:
    x = min(1.0, max(0.0, x))
    n, d = 7.5625, 2.75
    if x < 1 / d:
        return n * x * x
    if x < 2 / d:
        x -= 1.5 / d
        return n * x * x + 0.75
    if x < 2.5 / d:
        x -= 2.25 / d
        return n * x * x + 0.9375
    x -= 2.625 / d
    return n * x * x + 0.984375


def pulse(t: float, times: list[float], length: float) -> float:
    """1 justo en el evento y decae a 0 en `length` segundos."""
    best = 0.0
    for te in times:
        dt = t - te
        if 0 <= dt < length:
            best = max(best, (1 - dt / length) ** 2)
    return best


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)


def _text_sprite(text: str, font_path: str, size: int, fill: str, stroke: int = 14,
                 stroke_fill: str = "#1A1A1A", shadow: bool = True) -> Image.Image:
    f = _font(font_path, size)
    bbox = f.getbbox(text, stroke_width=stroke)
    w, h = bbox[2] - bbox[0] + 40, bbox[3] - bbox[1] + 40
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if shadow:
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((20 - bbox[0] + 8, 20 - bbox[1] + 10), text, font=f,
                                fill=(0, 0, 0, 150), stroke_width=stroke, stroke_fill=(0, 0, 0, 150))
        img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(6)))
        d = ImageDraw.Draw(img)
    d.text((20 - bbox[0], 20 - bbox[1]), text, font=f, fill=fill, stroke_width=stroke,
           stroke_fill=stroke_fill)
    return img


def _choice_pill(val: str, font_path, k: float) -> Image.Image:
    letter = val[:1].upper()
    rest = val[2:].strip(" :") if len(val) > 2 else ""
    color = "#2E86FF" if letter == "A" else "#FF4D6D"
    f_txt = _text_sprite(rest.upper()[:22], font_path, int(78 * k), "#FFFFFF", stroke=int(9 * k),
                         shadow=False) if rest else None
    circle = int(150 * k)
    w = circle + (f_txt.width if f_txt else 0) + int(60 * k)
    img = Image.new("RGBA", (w, circle + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 10, w - 1, circle + 9], radius=circle // 2, fill=color,
                        outline="#1A1A1A", width=int(8 * k))
    lt = _text_sprite(letter, font_path, int(120 * k), "#FFFFFF", stroke=int(9 * k), shadow=False)
    img.alpha_composite(lt, ((circle - lt.width) // 2 + 10, (circle + 20 - lt.height) // 2))
    if f_txt:
        img.alpha_composite(f_txt, (circle, (circle + 20 - f_txt.height) // 2))
    return img


def overlay_sprite(ov: dict, font_path: str, W: int) -> tuple[Image.Image, str] | None:
    """Devuelve (sprite, posición) para el overlay del formato."""
    kind, val = ov.get("type", "none"), (ov.get("value") or "").strip()
    k = W / 1080
    if kind == "number" and val:
        return _text_sprite(val if val.startswith("#") else f"#{val}", font_path, int(250 * k),
                            "#FFE14D", stroke=int(16 * k)), "top_left"
    if kind == "tier" and val:
        letter = val[:1].upper()
        s = int(230 * k)
        img = Image.new("RGBA", (s + 30, s + 30), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([18, 22, s + 18, s + 26], radius=int(36 * k), fill=(0, 0, 0, 120))
        d.rounded_rectangle([8, 8, s + 8, s + 8], radius=int(36 * k),
                            fill=TIER_COLORS.get(letter, "#AAAAAA"), outline="#1A1A1A",
                            width=int(10 * k))
        t = _text_sprite(letter, font_path, int(190 * k), "#FFFFFF", stroke=int(12 * k), shadow=False)
        img.alpha_composite(t, ((s + 16 - t.width) // 2, (s + 16 - t.height) // 2))
        return img, "top_left"
    if kind == "verdict" and val:
        word = "MITO" if "MITO" in val.upper() else "VERDAD" if "VERD" in val.upper() else val.upper()
        color = "#FF3B3B" if word == "MITO" else "#2BD96B" if word == "VERDAD" else "#FFE14D"
        t = _text_sprite(word, font_path, int(190 * k), color, stroke=int(12 * k), shadow=False)
        pad = int(34 * k)
        img = Image.new("RGBA", (t.width + pad * 2, t.height + pad * 2), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([6, 6, img.width - 6, img.height - 6], radius=int(28 * k),
                            outline=color, width=int(16 * k), fill=(10, 10, 10, 120))
        img.alpha_composite(t, (pad, pad))
        return img.rotate(-9, expand=True, resample=Image.BICUBIC), "center_high"
    if kind == "choice" and val:
        parts = [x.strip() for x in val.split("|") if x.strip()][:2]
        pills = [_choice_pill(x, font_path, k) for x in parts]
        if len(pills) == 1:
            return pills[0], "top_center"
        gap = int(18 * k)
        img = Image.new("RGBA", (max(p.width for p in pills), sum(p.height for p in pills) + gap),
                        (0, 0, 0, 0))
        y = 0
        for p in pills:
            img.alpha_composite(p, ((img.width - p.width) // 2, y))
            y += p.height + gap
        return img, "top_center"
    return None


def _scaled(img: Image.Image, sx: float, sy: float) -> Image.Image:
    w, h = max(2, int(img.width * sx)), max(2, int(img.height * sy))
    return img.resize((w, h), Image.BILINEAR)


# ------------------------------------------------------------------ escena
def render_scene(job: dict) -> str:
    if job.get("clip"):
        return _render_clip(job)
    W, H, fps = job["W"], job["H"], job["fps"]
    n = job["frames"]
    dur = n / fps
    rng = random.Random(job["seed"])
    k = W / 1080

    bg = Image.open(job["bg"]).convert("RGB")
    min_w, min_h = int(W * 1.12), int(H * 1.12)
    if bg.width < min_w or bg.height < min_h:
        bg = ImageOps.fit(bg, (min_w, min_h), Image.LANCZOS)
    BW, BH = bg.size

    # Cámara
    motion = job.get("motion", "drift")
    max_pan = BW / 2 - W / (2 * 1.06)
    z0, z1, px0, px1 = 1.02, 1.1, 0.0, 0.0
    if motion == "push_in":
        z0, z1 = 1.0, 1.13
    elif motion == "pull_out":
        z0, z1 = 1.13, 1.0
    elif motion in ("pan_left", "pan_right"):
        z0 = z1 = 1.07
        a = max_pan * 0.75
        px0, px1 = (a, -a) if motion == "pan_left" else (-a, a)
    elif motion == "shake":
        z0, z1 = 1.06, 1.1
    emph = job.get("emphasis_times", [])
    hook = job["index"] == 0

    # Personaje
    char = None
    if job.get("char"):
        char = Image.open(job["char"]).convert("RGBA")
        target_h = H * rng.uniform(0.46, 0.56)
        sc = min(target_h / char.height, (W * 0.78) / char.width)
        char = char.resize((max(2, int(char.width * sc)), max(2, int(char.height * sc))), Image.LANCZOS)
        if rng.random() < 0.5:
            char = ImageOps.mirror(char)
        side = job.get("char_side", rng.choice([-1, 1]))
        char_x = W / 2 + side * W * rng.uniform(0.1, 0.17)
        foot_y = H * 0.9
        entrance = rng.choice(["pop", "slide", "drop", "pop"])
        shadow = Image.new("RGBA", (int(char.width * 0.9), int(70 * k)), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).ellipse([0, 0, shadow.width - 1, shadow.height - 1], fill=(0, 0, 0, 110))
        shadow = shadow.filter(ImageFilter.GaussianBlur(10 * k))
    emotion = job.get("emotion", "happy")

    # Overlay
    ov = overlay_sprite(job.get("overlay") or {}, job["font_file"], W)
    ov_t0 = job.get("overlay_time", 0.08)

    # Partículas
    parts = []
    if job.get("particles"):
        for _ in range(14):
            s = int(rng.uniform(6, 16) * k)
            spr = Image.new("RGBA", (s, s), (255, 255, 255, rng.randint(50, 120)))
            parts.append((spr, rng.uniform(0, W), rng.uniform(0, H), rng.uniform(20, 70) * k,
                          rng.uniform(0, 6.28)))

    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset",
           job.get("preset", "veryfast"), "-crf", str(job.get("crf_inter", 16)), "-pix_fmt", "yuv420p",
           "-g", str(fps * 2), "-threads", "2", job["out"]]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for fi in range(n):
            t = fi / fps
            p = t / dur if dur else 0
            e = 0.5 - 0.5 * math.cos(math.pi * p)  # ease in-out
            z = z0 + (z1 - z0) * e
            panx = px0 + (px1 - px0) * e + math.sin(t * 0.7 + job["seed"]) * BW * 0.006
            pany = math.cos(t * 0.55 + job["seed"]) * BH * 0.005
            # Golpe de entrada (corte con zoom) y golpes en énfasis.
            entry = 1 - ease_out_cubic(t / (0.28 if hook else 0.2))
            z *= 1 + (0.16 if hook else 0.09) * entry
            ep = pulse(t, emph, 0.3)
            z *= 1 + 0.045 * ep
            shake_amp = 0.0
            if hook and t < 0.45:
                shake_amp = 14 * k * (1 - t / 0.45)
            if motion == "shake":
                shake_amp = max(shake_amp, 10 * k * ep)
            sx = math.sin(fi * 2.1) * shake_amp
            sy = math.cos(fi * 2.9) * shake_amp
            theta = math.radians(0.8 * math.sin(t * 0.9 + job["seed"])) if motion == "drift" else 0.0
            # Límites para no mostrar bordes.
            c, s_ = abs(math.cos(theta)), abs(math.sin(theta))
            hw = (c * W + s_ * H) / (2 * z)
            hh = (s_ * W + c * H) / (2 * z)
            cx = min(max(BW / 2 + panx + sx / z, hw), BW - hw)
            cy = min(max(BH / 2 + pany + sy / z, hh), BH - hh)
            a_, b_ = math.cos(theta) / z, -math.sin(theta) / z
            d_, e_ = math.sin(theta) / z, math.cos(theta) / z
            frame = bg.transform((W, H), Image.AFFINE,
                                 (a_, b_, cx - a_ * W / 2 - b_ * H / 2,
                                  d_, e_, cy - d_ * W / 2 - e_ * H / 2), resample=Image.BILINEAR)

            if parts:
                for spr, x0, y0, sp, ph in parts:
                    y = (y0 - sp * t) % H
                    x = x0 + math.sin(t * 1.3 + ph) * 18 * k
                    frame.paste(spr, (int(x), int(y)), spr)

            if char is not None:
                # Parallax: el personaje (más cerca) se mueve más que el fondo.
                zrel = (z / z0) ** 1.25
                dx_par = -(panx - px0) * 0.35
                ent = t / 0.42
                cxp, fy, scx, scy, rot = char_x + dx_par, foot_y, zrel, zrel, 0.0
                if entrance == "pop":
                    sc = ease_out_back(ent) if ent < 1 else 1
                    scx *= max(0.05, sc)
                    scy *= max(0.05, sc)
                elif entrance == "slide":
                    cxp += (1 - ease_out_cubic(ent)) * (W * 0.9) * (1 if char_x > W / 2 else -1)
                elif entrance == "drop":
                    fy -= (1 - ease_out_bounce(ent)) * H * 0.7
                # Reposo según emoción
                if emotion in ("happy", "shocked"):
                    fy -= abs(math.sin(math.pi * t / 0.55)) * H * 0.012
                else:
                    fy -= math.sin(t * 2.4) * H * 0.004
                breath = 1 + 0.012 * math.sin(t * 3.1)
                scy *= breath
                if emotion in ("scared", "angry"):
                    cxp += math.sin(fi * 1.7) * 3 * k
                if emotion == "thinking":
                    rot = 3 * math.sin(t * 1.2)
                # Squash & stretch en énfasis
                if ep > 0:
                    scx *= 1 + 0.12 * ep
                    scy *= 1 - 0.09 * ep
                    rot += 6 * ep * math.sin(t * 28)
                spr = char
                if abs(scx - 1) > 0.004 or abs(scy - 1) > 0.004:
                    spr = _scaled(char, scx, scy)
                if abs(rot) > 0.3:
                    spr = spr.rotate(rot, resample=Image.BILINEAR, expand=True)
                sh = shadow
                lift = max(0.0, foot_y - fy) / (H * 0.1)
                if lift > 0.05:
                    sh = _scaled(shadow, max(0.3, 1 - lift * 0.5), 1)
                frame.paste(sh, (int(cxp - sh.width / 2), int(foot_y - sh.height / 2)), sh)
                frame.paste(spr, (int(cxp - spr.width / 2), int(fy - spr.height)), spr)

            if ov is not None and t >= ov_t0:
                spr0, pos = ov
                ot = (t - ov_t0) / 0.3
                if pos == "center_high":  # sello: entra grande y "golpea"
                    sc = 1 + 0.9 * (1 - ease_out_cubic(ot))
                else:
                    sc = max(0.05, ease_out_back(ot))
                wob = 1 + 0.03 * math.sin(t * 4)
                spr = _scaled(spr0, sc * wob, sc * wob) if abs(sc * wob - 1) > 0.004 else spr0
                if pos == "top_left":
                    xy = (int(60 * k + (spr0.width - spr.width) / 2), int(H * 0.15 + (spr0.height - spr.height) / 2))
                elif pos == "top_center":
                    xy = (int((W - spr.width) / 2), int(H * 0.2 - spr.height / 2))
                else:
                    xy = (int((W - spr.width) / 2), int(H * 0.33 - spr.height / 2))
                frame.paste(spr, xy, spr)

            if job.get("flash") and fi < 4:
                frame = Image.blend(frame, Image.new("RGB", (W, H), (255, 255, 255)), 0.5 * (1 - fi / 4))
            if hook and fi < 3:  # separación RGB breve en el gancho
                r, g, b = frame.split()
                off = int((3 - fi) * 6 * k)
                frame = Image.merge("RGB", (r.transform((W, H), Image.AFFINE, (1, 0, off, 0, 1, 0)),
                                            g, b.transform((W, H), Image.AFFINE, (1, 0, -off, 0, 1, 0))))
            if job.get("progress_bar"):
                gt = job["global_start"] + t
                dr = ImageDraw.Draw(frame)
                bar_h = max(4, int(10 * k))
                dr.rectangle([0, 0, W, bar_h], fill=(20, 20, 20))
                dr.rectangle([0, 0, int(W * min(1, gt / job["total"])), bar_h], fill=(255, 225, 77))
            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()
        code = proc.wait()
    if code != 0:
        raise RuntimeError(f"ffmpeg falló en la escena {job['index']} (código {code})")
    return job["out"]


def _render_clip(job: dict) -> str:
    W, H, fps = job["W"], job["H"], job["fps"]
    dur = job["frames"] / fps
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", job["clip"],
           "-t", f"{dur:.3f}", "-vf",
           f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={fps},setsar=1",
           "-an", "-c:v", "libx264", "-preset", job.get("preset", "veryfast"), "-crf",
           str(job.get("crf_inter", 16)), "-pix_fmt", "yuv420p", "-frames:v", str(job["frames"]),
           job["out"]]
    subprocess.run(cmd, check=True)
    return job["out"]
