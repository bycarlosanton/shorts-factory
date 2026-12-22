"""Voz: una pista por escena con duración exacta y tiempos por palabra.

Cadena (config.voice.providers): gemini → kokoro → piper. Se usa el MISMO proveedor para
todas las escenas de un video (si uno falla a medias se rehace todo con el siguiente),
así la voz no cambia a mitad del Short.

- gemini : Gemini TTS (API oficial, cupo gratis bajo).
- aura   : Deepgram Aura-2 en Cloudflare (opcional, fuera de la cadena por defecto).
- edge   : Microsoft Edge TTS vía edge-tts (API no oficial; puede dar 403 desde IPs de nube).
           Da tiempos por palabra exactos (WordBoundary).
- kokoro : Kokoro-82M ONNX en CPU. Pesos desde los releases de GitHub de kokoro-onnx.
- piper  : Piper (OHF-Voice/piper1-gpl) en CPU. Voz es_MX desde Hugging Face.
Para voces locales los tiempos por palabra se estiman por sílabas o, si está instalado
faster-whisper y voice.whisper_align no es "off", se alinean con Whisper.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import re
import subprocess
import time
import wave
from pathlib import Path

import numpy as np

from . import config as C
from .providers import BadOutput, TransientError, env, raise_for, run_chain, session
from .safety import norm

LOG = logging.getLogger("factory.voice")
SR = 48000

KOKORO_FILES = {
    "kokoro-v1.0.int8.onnx": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
                             "model-files-v1.0/kokoro-v1.0.int8.onnx",
    "voices-v1.0.bin": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
                       "model-files-v1.0/voices-v1.0.bin",
}
PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_MX"


# ------------------------------------------------------------------ utilidades de audio
def to_wav(src: Path, dst: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar",
                    str(SR), "-sample_fmt", "s16", str(dst)], check=True)


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
        return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def write_wav(path: Path, samples: np.ndarray, sr: int = SR) -> None:
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def speech_bounds(x: np.ndarray, sr: int = SR) -> tuple[float, float]:
    """Inicio y fin de la voz (energía por ventanas de 20 ms)."""
    win = int(sr * 0.02)
    if len(x) < win * 2:
        return 0.0, len(x) / sr
    frames = x[: len(x) // win * win].reshape(-1, win)
    rms = np.sqrt((frames ** 2).mean(axis=1))
    thr = max(rms.max() * 0.08, 1e-4)
    idx = np.where(rms > thr)[0]
    if not len(idx):
        return 0.0, len(x) / sr
    return idx[0] * win / sr, (idx[-1] + 1) * win / sr


def syllables(word: str) -> float:
    w = norm(word)
    if re.search(r"\d", w):
        return 1.5 * len(re.sub(r"\D", "", w))
    groups = re.findall(r"[aeiouy]+", w)
    return float(max(1, len(groups)))


def estimate_words(text: str, x: np.ndarray, sr: int = SR) -> list[dict]:
    words = re.findall(r"\S+", text)
    if not words:
        return []
    start, end = speech_bounds(x, sr)
    weights, pauses = [], []
    for w in words:
        weights.append(syllables(w))
        pauses.append(0.9 if re.search(r"[.!?…]$", w) else 0.45 if re.search(r"[,;:]$", w) else 0)
    total = sum(weights) + sum(pauses[:-1])
    unit = (end - start) / total if total else 0
    out, t = [], start
    for w, wt, ps in zip(words, weights, pauses):
        d = wt * unit
        out.append({"text": w, "start": round(t, 3), "end": round(t + d, 3)})
        t += d + ps * unit
    return out


def align_with_whisper(text: str, wav: Path, model_cache: dict) -> list[dict] | None:
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError:
        return None
    if "m" not in model_cache:
        model_cache["m"] = WhisperModel("base", device="cpu", compute_type="int8",
                                        download_root=str(C.cache_dir() / "whisper"))
    segments, _ = model_cache["m"].transcribe(str(wav), language="es", word_timestamps=True,
                                              vad_filter=False, beam_size=1)
    heard = [{"w": norm(re.sub(r"[^\w]", "", w.word)), "start": w.start, "end": w.end}
             for seg in segments for w in (seg.words or [])]
    script = re.findall(r"\S+", text)
    keys = [norm(re.sub(r"[^\w]", "", w)) for w in script]
    if not heard or not script:
        return None
    from difflib import SequenceMatcher
    sm = SequenceMatcher(None, keys, [h["w"] for h in heard], autojunk=False)
    times: list[tuple[float, float] | None] = [None] * len(script)
    for a, b, size in sm.get_matching_blocks():
        for k in range(size):
            times[a + k] = (heard[b + k]["start"], heard[b + k]["end"])
    matched = sum(1 for t in times if t)
    if matched < len(script) * 0.5:
        return None
    # Interpolar las palabras no reconocidas entre sus vecinas.
    for i in range(len(times)):
        if times[i] is None:
            prev = next((times[j][1] for j in range(i - 1, -1, -1) if times[j]), 0.0)
            nxt_i = next((j for j in range(i + 1, len(times)) if times[j]), None)
            nxt = times[nxt_i][0] if nxt_i is not None else prev + 0.3
            gap_n = (nxt_i - i) if nxt_i is not None else 1
            d = max(0.05, (nxt - prev) / (gap_n + 0))
            times[i] = (prev, prev + d)
    return [{"text": w, "start": round(s, 3), "end": round(e, 3)}
            for w, (s, e) in zip(script, times)]


def _download(url: str, dst: Path) -> Path:
    if dst.exists() and dst.stat().st_size > 1000:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    LOG.info("descargando %s", url)
    with session().get(url, stream=True, timeout=600) as r:
        if r.status_code >= 400:
            raise TransientError(f"descarga {url}: HTTP {r.status_code}")
        tmp = dst.with_suffix(".part")
        with open(tmp, "wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
        tmp.replace(dst)
    return dst


# ------------------------------------------------------------------ proveedores
class EdgeVoice:
    name = "edge"

    def __init__(self, cfg: dict):
        import edge_tts  # noqa: F401  (falla temprano si no está instalado)
        self.cfg = C.get(cfg, "voice.edge", {})

    async def _one(self, text: str, mp3: Path) -> list[dict]:
        import edge_tts
        comm = edge_tts.Communicate(text, self.cfg.get("voice", "es-MX-JorgeNeural"),
                                    rate=self.cfg.get("rate", "+0%"),
                                    pitch=self.cfg.get("pitch", "+0Hz"),
                                    boundary="WordBoundary")
        audio = bytearray()
        words = []
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                audio += chunk["data"]
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 1e7
                words.append({"text": chunk["text"], "start": round(s, 3),
                              "end": round(s + chunk["duration"] / 1e7, 3)})
        if len(audio) < 1000:
            raise BadOutput("edge-tts no devolvió audio")
        mp3.write_bytes(bytes(audio))
        return words

    def synth(self, text: str, out_wav: Path) -> list[dict]:
        mp3 = out_wav.with_suffix(".mp3")
        try:
            words = asyncio.run(self._one(text, mp3))
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "403" in msg:
                raise TransientError(f"edge-tts 403 (bloqueo/límite): {msg[:120]}") from exc
            raise
        to_wav(mp3, out_wav)
        time.sleep(0.6)  # espaciar peticiones reduce los 403
        return _align_edge_words(text, words)


def _align_edge_words(text: str, words: list[dict]) -> list[dict]:
    """Edge devuelve palabras sin puntuación; se recupera la forma del guion."""
    script = re.findall(r"\S+", text)
    out, j = [], 0
    for w in words:
        key = norm(re.sub(r"[^\w]", "", w["text"]))
        for k in range(j, min(j + 4, len(script))):
            if norm(re.sub(r"[^\w]", "", script[k])) == key:
                for m in range(j, k):  # palabras saltadas: pegarlas a la actual
                    out.append({"text": script[m], "start": w["start"], "end": w["start"]})
                out.append({**w, "text": script[k]})
                j = k + 1
                break
        else:
            out.append(w)
    for m in range(j, len(script)):
        t = out[-1]["end"] if out else 0
        out.append({"text": script[m], "start": t, "end": t})
    return out


class KokoroVoice:
    name = "kokoro"

    def __init__(self, cfg: dict):
        from kokoro_onnx import Kokoro  # type: ignore
        d = C.cache_dir() / "kokoro"
        files = {n: _download(u, d / n) for n, u in KOKORO_FILES.items()}
        self.k = Kokoro(str(files["kokoro-v1.0.int8.onnx"]), str(files["voices-v1.0.bin"]))
        self.cfg = C.get(cfg, "voice.kokoro", {})
        self.align = C.get(cfg, "voice.whisper_align", "auto")
        self._wm: dict = {}

    def synth(self, text: str, out_wav: Path) -> list[dict]:
        samples, sr = self.k.create(text, voice=self.cfg.get("voice", "em_alex"),
                                    speed=float(self.cfg.get("speed", 1.0)),
                                    lang=self.cfg.get("lang", "es-419"))
        if samples is None or len(samples) < sr * 0.3:
            raise BadOutput("kokoro devolvió audio vacío")
        tmp = out_wav.with_suffix(".raw.wav")
        write_wav(tmp, np.asarray(samples, dtype=np.float32), sr)
        to_wav(tmp, out_wav)
        return _local_words(text, out_wav, self.align, self._wm)


class GeminiVoice:
    """Gemini TTS (Interactions API). Cupo gratis bajo: si falla, se rehace con el siguiente."""
    name = "gemini"

    def __init__(self, cfg: dict):
        self.key = env("GEMINI_API_KEY")
        self.cfg = C.get(cfg, "voice.gemini", {})
        self.align = C.get(cfg, "voice.whisper_align", "auto")
        self._wm: dict = {}

    def synth(self, text: str, out_wav: Path) -> list[dict]:
        content = {"type": "text", "text": text}
        if self.cfg.get("style"):
            content["annotations"] = [{"type": "speech_metadata", "style": self.cfg["style"]}]
        body = {"model": self.cfg.get("model", "gemini-3.8-flash-tts"),
                "input": [{"type": "user_input", "content": [content]}],
                "response_format": {"type": "audio"},
                "generation_config": {"speech_config": [{"voice": self.cfg.get("voice", "Puck")}]}}
        r = session().post("https://generativelanguage.googleapis.com/v1beta/interactions",
                           json=body, headers={"x-goog-api-key": self.key}, timeout=120)
        raise_for(r, "gemini-tts")
        try:
            data = next(c["data"] for s in r.json()["steps"] for c in s.get("content", [])
                        if c.get("data"))
            audio = base64.b64decode(data)
        except (KeyError, ValueError, StopIteration, TypeError) as exc:
            raise BadOutput("gemini-tts sin audio en la respuesta") from exc
        tmp = out_wav.with_suffix(".raw.wav")
        tmp.write_bytes(audio)
        to_wav(tmp, out_wav)
        return _local_words(text, out_wav, self.align, self._wm)


class AuraVoice:
    """Deepgram Aura-2 es en Cloudflare Workers AI. Gasta neuronas (compite con las imágenes)."""
    name = "aura"

    def __init__(self, cfg: dict):
        self.acct, self.tok = env("CLOUDFLARE_ACCOUNT_ID"), env("CLOUDFLARE_API_TOKEN")
        self.cfg = C.get(cfg, "voice.aura", {})
        self.align = C.get(cfg, "voice.whisper_align", "auto")
        self._wm: dict = {}

    def synth(self, text: str, out_wav: Path) -> list[dict]:
        url = (f"https://api.cloudflare.com/client/v4/accounts/{self.acct}"
               "/ai/run/@cf/deepgram/aura-2-es")
        body = {"text": text, "speaker": self.cfg.get("speaker", "javier"), "encoding": "mp3"}
        r = session().post(url, json=body, headers={"Authorization": f"Bearer {self.tok}"},
                           timeout=120)
        raise_for(r, "aura")
        if len(r.content) < 1000 or "json" in r.headers.get("content-type", ""):
            raise BadOutput("aura no devolvió audio")
        mp3 = out_wav.with_suffix(".mp3")
        mp3.write_bytes(r.content)
        to_wav(mp3, out_wav)
        return _local_words(text, out_wav, self.align, self._wm)


class PiperVoice:
    name = "piper"

    def __init__(self, cfg: dict):
        from piper import PiperVoice as PV  # type: ignore
        voice = C.get(cfg, "voice.piper.voice", "es_MX-ald-medium")
        _, speaker, quality = voice.split("-", 2)
        d = C.cache_dir() / "piper"
        model = _download(f"{PIPER_BASE}/{speaker}/{quality}/{voice}.onnx", d / f"{voice}.onnx")
        _download(f"{PIPER_BASE}/{speaker}/{quality}/{voice}.onnx.json", d / f"{voice}.onnx.json")
        self.v = PV.load(str(model))
        self.align = C.get(cfg, "voice.whisper_align", "auto")
        self._wm: dict = {}

    def synth(self, text: str, out_wav: Path) -> list[dict]:
        tmp = out_wav.with_suffix(".raw.wav")
        with wave.open(str(tmp), "wb") as wf:
            self.v.synthesize_wav(text, wf)
        to_wav(tmp, out_wav)
        return _local_words(text, out_wav, self.align, self._wm)


class MockVoice:
    name = "mock"

    def __init__(self, cfg: dict):
        pass

    def synth(self, text: str, out_wav: Path) -> list[dict]:
        n = len(re.findall(r"\S+", text))
        dur = 0.15 + n * 0.33
        t = np.arange(int(SR * dur)) / SR
        env = 0.5 + 0.5 * np.sin(2 * np.pi * 3.1 * t) ** 2
        x = 0.25 * env * np.sin(2 * np.pi * 180 * t) * (t > 0.08)
        write_wav(out_wav, x.astype(np.float32))
        return estimate_words(text, x)


def _local_words(text: str, wav: Path, align: str, cache: dict) -> list[dict]:
    if align != "off":
        try:
            got = align_with_whisper(text, wav, cache)
            if got:
                return got
        except Exception as exc:  # noqa: BLE001
            LOG.warning("alineación con Whisper falló, uso estimación: %s", exc)
    return estimate_words(text, read_wav(wav))


PROVIDERS = {"edge": EdgeVoice, "kokoro": KokoroVoice, "piper": PiperVoice,
             "gemini": GeminiVoice, "aura": AuraVoice, "mock": MockVoice}


def synthesize(cfg: dict, scenes: list[dict], workdir: Path, runlog=None) -> dict:
    workdir.mkdir(parents=True, exist_ok=True)
    names = ["mock"] if C.is_mock() and not C.get(cfg, "voice.allow_real_in_mock") else \
        C.get(cfg, "voice.providers", ["gemini", "kokoro"])

    def make(name: str):
        def run():
            engine = PROVIDERS[name](cfg)
            out = []
            for i, sc in enumerate(scenes):
                wav = workdir / f"voz_{i:02d}.wav"
                words = engine.synth(sc["narration"], wav)
                x = read_wav(wav)
                dur = len(x) / SR
                if dur < 0.4:
                    raise BadOutput(f"escena {i + 1}: audio demasiado corto")
                out.append({"path": str(wav), "duration": round(dur, 3), "words": words})
            return out
        return run

    impls = {n: make(n) for n in names if n in PROVIDERS}
    name, tracks = run_chain("voz", names, impls, runlog=runlog, retries=1)
    LOG.info("voz: %s, %.1f s en total", name, sum(t["duration"] for t in tracks))
    return {"provider": name, "scenes": tracks}
