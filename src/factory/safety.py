"""Saneamiento de prompts de imagen y revisión de texto (marcas, temas sensibles)."""
from __future__ import annotations

import re
import unicodedata

# Reemplazos para que los visuales evoquen la estética sin copiar marcas ni personajes.
GENERIC = {
    "roblox": "blocky toy-like",
    "minecraft": "voxel",
    "fortnite": "cartoon battle",
    "noob": "beginner blocky character",
    "bacon hair": "messy-haired blocky character",
    "robux": "shiny coins",
}


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def norm(s: str) -> str:
    return strip_accents(s.lower())


def sanitize_prompt(prompt: str, banned: list[str], style: str = "", suffix: str = "") -> str:
    p = " " + (prompt or "") + " "
    for word in sorted(banned, key=len, reverse=True):
        repl = GENERIC.get(word.lower(), "")
        p = re.sub(rf"(?i)\b{re.escape(word)}('?s)?\b", repl, p)
    # Sin texto ni marcas en la imagen.
    p = re.sub(r"(?i)\b(text|caption|title|letters|logo|watermark|signature)\b", "", p)
    p = re.sub(r"\s{2,}", " ", p).strip(" ,.")
    parts = [x for x in (p, style.strip(), suffix.strip()) if x]
    return ", ".join(parts)


_STOP = set("de la el los las un una unos unas que en y a por para con del al lo se su sus es "
            "mas tu te mi como este esta esto porque pero muy".split())


def content_tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9ñ]+", norm(s)) if len(w) > 2 and w not in _STOP}


def tokens_overlap(a: str, b: str) -> float:
    """Fracción de las palabras con contenido de `a` que aparecen en `b`."""
    ta, tb = content_tokens(a), content_tokens(b)
    return len(ta & tb) / len(ta) if ta else 0.0


def find_banned(text: str, banned: list[str]) -> list[str]:
    t = norm(text)
    return [w for w in banned if re.search(rf"\b{re.escape(norm(w))}\b", t)]


def find_sensitive(text: str, topics: list[str]) -> list[str]:
    t = norm(text)
    return [w for w in topics if re.search(rf"\b{re.escape(norm(w))}", t)]
