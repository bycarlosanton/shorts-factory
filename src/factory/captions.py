"""Subtítulos ASS: 2-4 palabras por línea, palabra activa resaltada con "pop",
palabras de énfasis en otro color y texto gancho arriba durante los primeros segundos."""
from __future__ import annotations

import re
from pathlib import Path


def ass_color(hex_color: str, alpha: int = 0) -> str:
    h = hex_color.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def ts(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def clean(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")")


def chunk_words(words: list[dict], per_line: int = 3, max_chars: int = 18) -> list[list[dict]]:
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    for w in words:
        if cur and (len(cur) >= per_line or w["scene"] != cur[-1]["scene"]
                    or len(" ".join(x["text"] for x in cur + [w])) > max_chars
                    or re.search(r"[.!?…:]$", cur[-1]["text"])):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def build(words: list[dict], cfg_cap: dict, size: tuple[int, int], out: Path,
          hook_text: str = "", hook_until: float = 2.6, font_name: str = "Lilita One") -> Path:
    W, H = size
    scale = W / 1080
    fs = int(cfg_cap.get("size", 92) * scale)
    outline = max(2, int(cfg_cap.get("outline", 7) * scale))
    white = ass_color(cfg_cap.get("color", "#FFFFFF"))
    hl = ass_color(cfg_cap.get("highlight", "#FFE14D"))
    emph = ass_color(cfg_cap.get("emphasis_color", "#FF5A5F"))
    y = int(H * float(cfg_cap.get("y_ratio", 0.66)))
    upper = cfg_cap.get("uppercase", True)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font_name},{fs},{white},{white},&H00000000,&H80000000,0,0,0,0,100,100,1,0,1,{outline},{max(1, int(3 * scale))},5,{int(70 * scale)},{int(70 * scale)},0,1
Style: Hook,{font_name},{int(fs * 1.15)},{hl},{hl},&H00000000,&HA0000000,0,0,0,0,100,100,1,-2,1,{outline + 2},{max(1, int(4 * scale))},8,{int(60 * scale)},{int(60 * scale)},{int(H * 0.11)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    if hook_text:
        lines.append(f"Dialogue: 1,{ts(0.05)},{ts(hook_until)},Hook,,0,0,0,,"
                     f"{{\\fad(60,220)\\fscx80\\fscy80\\t(0,140,\\fscx108\\fscy108)"
                     f"\\t(140,260,\\fscx100\\fscy100)}}{clean(hook_text)}")
    chunks = chunk_words(words, int(cfg_cap.get("words_per_line", 3)))
    for ci, ch in enumerate(chunks):
        nxt_start = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else ch[-1]["end"] + 0.4
        chunk_end = min(ch[-1]["end"] + 0.25, nxt_start)
        for wi, w in enumerate(ch):
            start = w["start"]
            end = ch[wi + 1]["start"] if wi + 1 < len(ch) else chunk_end
            if end - start < 0.04:
                continue
            parts = []
            for k, x in enumerate(ch):
                txt = clean(x["text"].upper() if upper else x["text"])
                if k == wi:
                    col = emph if x.get("emphasis") else hl
                    pop = 128 if x.get("emphasis") else 116
                    parts.append(f"{{\\c{col}\\fscx{pop}\\fscy{pop}\\t(0,90,\\fscx104\\fscy104)}}"
                                 f"{txt}{{\\c{white}\\fscx100\\fscy100}}")
                else:
                    parts.append(txt)
            lines.append(f"Dialogue: 0,{ts(start)},{ts(end)},Cap,,0,0,0,,"
                         f"{{\\pos({W // 2},{y})}}" + " ".join(parts))
    out.write_text(head + "\n".join(lines) + "\n", encoding="utf-8")
    return out
