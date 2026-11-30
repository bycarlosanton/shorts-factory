"""Ensamblado final: línea de tiempo, pista de voz, subtítulos, música con ducking, efectos,
escenas en paralelo y codificación 1080x1920 H.264 + AAC con loudnorm (-14 LUFS)."""
from __future__ import annotations

import json
import logging
import os
import random
import shutil
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

from . import captions, music
from . import config as C
from .motion import render_scene
from .safety import norm
from .voice import SR, read_wav, write_wav

LOG = logging.getLogger("factory.render")


def ffprobe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
                          str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def build_timeline(cfg: dict, script: dict, voice_res: dict) -> dict:
    gap = float(C.get(cfg, "voice.gap_between_scenes", 0.12))
    t = 0.0
    scenes, words = [], []
    n = len(script["scenes"])
    for i, (sc, tr) in enumerate(zip(script["scenes"], voice_res["scenes"])):
        tail = 0.55 if i == n - 1 else gap
        dur = tr["duration"] + tail
        emph = {norm(w) for w in sc.get("emphasis", [])}
        etimes = []
        for w in tr["words"]:
            key = norm("".join(ch for ch in w["text"] if ch.isalnum()))
            is_e = key in emph
            words.append({"text": w["text"], "start": round(t + w["start"], 3),
                          "end": round(t + w["end"], 3), "scene": i, "emphasis": is_e})
            if is_e:
                etimes.append(round(w["start"], 3))
        scenes.append({"index": i, "start": round(t, 3), "duration": round(dur, 3),
                       "emphasis_times": etimes})
        t += dur
    return {"scenes": scenes, "words": words, "total": round(t, 3)}


def voice_track(voice_res: dict, timeline: dict, path: Path) -> Path:
    out = np.zeros(int(SR * timeline["total"]) + SR, dtype=np.float32)
    for tr, sc in zip(voice_res["scenes"], timeline["scenes"]):
        x = read_wav(Path(tr["path"]))
        a = int(sc["start"] * SR)
        out[a:a + len(x)] += x[: len(out) - a]
    write_wav(path, out[: int(SR * timeline["total"])])
    return path


def sfx_events(script: dict, timeline: dict, assets: list[dict]) -> list[tuple[float, str]]:
    ev: list[tuple[float, str]] = []
    for sc, tl, a in zip(script["scenes"], timeline["scenes"], assets):
        if tl["index"] > 0:
            ev.append((tl["start"] - 0.12, "whoosh"))
        if a.get("char"):
            ev.append((tl["start"] + 0.06, "pop"))
        ov = (sc.get("overlay") or {}).get("type")
        if ov in ("number", "tier", "choice"):
            ev.append((tl["start"] + 0.1, "pop"))
        elif ov == "verdict":
            ev.append((tl["start"] + tl["duration"] * 0.35, "ding"))
        if sc.get("emotion") in ("happy",) and tl["emphasis_times"]:
            ev.append((tl["start"] + tl["emphasis_times"][0], "boing"))
    return ev


def contact_sheet(video: Path, total: float, out: Path, n: int = 8) -> Path:
    tmp = out.parent / "qa_frames"
    tmp.mkdir(exist_ok=True)
    frames = []
    for i in range(n):
        t = total * (i + 0.5) / n
        f = tmp / f"f{i:02d}.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video),
                        "-frames:v", "1", "-vf", "scale=360:-2", str(f)], check=True)
        frames.append(Image.open(f).convert("RGB"))
    w, h = frames[0].size
    cols = 4
    sheet = Image.new("RGB", (w * cols, h * ((n + cols - 1) // cols)), (0, 0, 0))
    for i, fr in enumerate(frames):
        sheet.paste(fr, ((i % cols) * w, (i // cols) * h))
    sheet.save(out, quality=85)
    return out


def fix_loudness(video: Path, target: float = -14.0) -> float | None:
    """Segunda pasada de loudnorm (solo audio; el video se copia) si quedó lejos del objetivo."""
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-af",
           f"loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"]
    err = subprocess.run(cmd, capture_output=True, text=True).stderr
    try:
        m = json.loads(err[err.rindex("{"): err.rindex("}") + 1])
    except ValueError:
        return None
    measured = float(m["input_i"])
    if abs(measured - target) <= 0.8:
        return measured
    tmp = video.with_name("tmp_loud.mp4")
    af = (f"loudnorm=I={target}:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:"
          f"linear=true,aresample={SR}")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-c:v", "copy", "-af", af,
                    "-c:a", "aac", "-b:a", "192k", "-ar", str(SR), "-ac", "2", "-movflags", "+faststart",
                    str(tmp)], check=True)
    tmp.replace(video)
    return measured


def qa_checks(video: Path, info: dict, timeline: dict, W: int, H: int) -> list[str]:
    issues = []
    vs = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    aus = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    if not vs or int(vs["width"]) != W or int(vs["height"]) != H:
        issues.append("resolución incorrecta")
    if not aus:
        issues.append("sin pista de audio")
    dur = float(info["format"]["duration"])
    if abs(dur - timeline["total"]) > 0.6:
        issues.append(f"duración {dur:.2f}s no coincide con la línea de tiempo {timeline['total']:.2f}s")
    # Cuadros negros: medir brillo en 5 puntos.
    for frac in (0.1, 0.3, 0.5, 0.7, 0.9):
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{dur * frac:.2f}", "-i",
                              str(video), "-frames:v", "1", "-vf", "scale=32:56,format=gray",
                              "-f", "rawvideo", "-"], capture_output=True).stdout
        if raw and np.frombuffer(raw, np.uint8).mean() < 8:
            issues.append(f"cuadro negro cerca de {dur * frac:.1f}s")
    return issues


def render(cfg: dict, script: dict, voice_res: dict, assets: list[dict], workdir: Path,
           seed: int, runlog=None) -> dict:
    W, H = int(C.get(cfg, "visual.width", 1080)), int(C.get(cfg, "visual.height", 1920))
    fps = int(C.get(cfg, "render.fps", 30))
    rc = C.get(cfg, "render", {})
    timeline = build_timeline(cfg, script, voice_res)
    total = timeline["total"]
    if total > float(rc.get("max_duration", 58)) and runlog:
        runlog.warn(f"el video dura {total:.1f}s (más que render.max_duration)")

    vpath = voice_track(voice_res, timeline, workdir / "voz.wav")
    font_file = str(C.resolve(cfg, rc.get("captions", {}).get("font_file", "assets/fonts/LilitaOne-Regular.ttf")))
    fonts_dir = workdir / "fonts"
    fonts_dir.mkdir(exist_ok=True)
    font_name = rc.get("captions", {}).get("font", "Lilita One")
    if os.path.exists(font_file):
        shutil.copy(font_file, fonts_dir / Path(font_file).name)
    else:
        font_name = "DejaVu Sans"
    captions.build(timeline["words"], rc.get("captions", {}), (W, H), workdir / "subs.ass",
                   hook_text=script.get("hook_text", ""), font_name=font_name)
    mpath, mlabel = music.music_track(rc.get("music", {}), Path(cfg["_root"]), total, seed,
                                      workdir / "musica.wav")
    spath = music.build_sfx(sfx_events(script, timeline, assets) if rc.get("sfx", True) else [],
                            total, workdir / "sfx.wav")

    # Escenas en paralelo. Los límites se calculan en cuadros globales para no acumular desfase.
    jobs = []
    rng = random.Random(seed)
    side = rng.choice([-1, 1])
    fmt = script.get("format", "")
    for sc, tl, a in zip(script["scenes"], timeline["scenes"], assets):
        f0 = round(tl["start"] * fps)
        f1 = round((tl["start"] + tl["duration"]) * fps)
        side = -side
        jobs.append({
            "index": tl["index"], "W": W, "H": H, "fps": fps, "frames": f1 - f0,
            "bg": a.get("bg"), "char": a.get("char"), "clip": a.get("clip"),
            "motion": sc.get("motion", "drift"), "emotion": sc.get("emotion", "happy"),
            "overlay": sc.get("overlay"), "emphasis_times": tl["emphasis_times"],
            "overlay_time": tl["duration"] * 0.35 if (sc.get("overlay") or {}).get("type") == "verdict" else 0.08,
            "seed": (seed + tl["index"] * 101) % (1 << 30), "char_side": side,
            "global_start": tl["start"], "total": total,
            "progress_bar": rc.get("progress_bar", True), "particles": rc.get("particles", True),
            "flash": fmt in ("top", "tier") and tl["index"] > 0,
            "font_file": font_file, "preset": rc.get("preset", "veryfast"), "crf_inter": 16,
            "out": str(workdir / f"escena_{tl['index']:02d}.mp4"),
        })
    workers = max(1, min(len(jobs), os.cpu_count() or 2))
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            outs = list(ex.map(render_scene, jobs))
    else:
        outs = [render_scene(j) for j in jobs]
    lst = workdir / "escenas.txt"
    lst.write_text("".join(f"file '{Path(o).name}'\n" for o in outs), encoding="utf-8")

    final = workdir / "short.mp4"
    music_db = float(rc.get("music", {}).get("volume_db", -17))
    loop = ["-stream_loop", "-1"] if mlabel.startswith("archivo") else []
    fc = (f"[0:v]ass=subs.ass:fontsdir=fonts,vignette=angle=PI/5,eq=saturation=1.06[v];"
          f"[1:a]aresample={SR},asplit=2[vo][vs];"
          f"[2:a]aresample={SR},aformat=channel_layouts=mono,volume={music_db}dB,atrim=0:{total:.3f}[mu];"
          f"[mu][vs]sidechaincompress=threshold=0.03:ratio=6:attack=15:release=350[md];"
          f"[3:a]aresample={SR}[fx];"
          f"[vo][md][fx]amix=inputs=3:duration=first:normalize=0,"
          f"loudnorm=I=-14:TP=-1.5:LRA=11,aresample={SR}[a]")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst.name,
           "-i", Path(vpath).name, *loop, "-i", str(Path(mpath).resolve()), "-i", Path(spath).name,
           "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
           "-c:v", "libx264", "-preset", rc.get("preset", "veryfast"), "-crf", str(rc.get("crf", 20)),
           "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(fps),
           "-c:a", "aac", "-b:a", "192k", "-ar", str(SR), "-ac", "2", "-movflags", "+faststart",
           final.name]
    subprocess.run(cmd, check=True, cwd=workdir)
    loud_before = fix_loudness(final)
    info = ffprobe(final)
    issues = qa_checks(final, info, timeline, W, H)
    sheet = contact_sheet(final, total, workdir / "hoja_de_contacto.jpg")
    for i in issues:
        if runlog:
            runlog.warn(f"QA: {i}")
    return {"path": str(final), "duration": float(info["format"]["duration"]),
            "size_mb": round(final.stat().st_size / 1e6, 2), "music": mlabel,
            "contact_sheet": str(sheet), "qa_issues": issues, "timeline": timeline,
            "loudness_first_pass": loud_before}
