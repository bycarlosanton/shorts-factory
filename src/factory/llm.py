"""LLM con cadena de proveedores gratuitos y salida JSON obligatoria.

Orden por defecto (config.llm.providers):
  gemini      → API de Gemini (AI Studio), modelos por alias *-latest y Gemma 4
  groq        → OpenAI-compatible
  github      → GitHub Models; dentro de Actions usa el GITHUB_TOKEN (permiso models: read)
  mistral     → La Plateforme, modo gratuito
  openrouter  → modelos :free (50 req/día sin compra previa)
  cloudflare  → Workers AI (último recurso: gasta neuronas que preferimos para imágenes)
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

import requests

from . import config as C
from . import mock
from .providers import (AuthError, BadOutput, ProviderError, QuotaExceeded, TransientError, env,
                        raise_for, run_chain, session)

LOG = logging.getLogger("factory.llm")

OPENAI_COMPAT = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "github": ("https://models.github.ai/inference", "GITHUB_TOKEN"),
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
}

# Espera máxima por llamada (llm.timeout_seconds). Antes era fija en 60 s y Gemini saturado
# hacía perder minutos en cada corrida.
_TIMEOUT = {"value": 35.0}

# Si GITHUB_MODELS_TOKEN existe (PAT con models:read) se usa en vez del GITHUB_TOKEN.
GITHUB_TOKEN_VARS = ("GITHUB_MODELS_TOKEN", "GITHUB_TOKEN")


def extract_json(text: str) -> Any:
    """Extrae el primer objeto/arreglo JSON válido de un texto (tolera ```json y prosa)."""
    if text is None:
        raise BadOutput("respuesta vacía")
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I | re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start = t.find(opener)
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(t)):
                ch = t[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(t[start:i + 1])
                        except json.JSONDecodeError:
                            break
            start = t.find(opener, start + 1)
    raise BadOutput(f"no encontré JSON válido en: {t[:200]}")


# ------------------------------------------------------------------ proveedores
def _gemini(messages: list[dict], model: str, temperature: float) -> str:
    key = env("GEMINI_API_KEY")
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    contents = [{"role": "user" if m["role"] == "user" else "model",
                 "parts": [{"text": m["content"]}]} for m in messages if m["role"] != "system"]
    body: dict = {"contents": contents,
                  "generationConfig": {"temperature": temperature,
                                       "responseMimeType": "application/json"}}
    if system:
        if model.startswith("gemma"):
            # Gemma no acepta systemInstruction: se antepone al primer mensaje.
            contents[0]["parts"][0]["text"] = system + "\n\n" + contents[0]["parts"][0]["text"]
            body["generationConfig"].pop("responseMimeType")
        else:
            body["systemInstruction"] = {"parts": [{"text": system}]}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    r = session().post(url, json=body, headers={"x-goog-api-key": key},
                         timeout=_TIMEOUT["value"])
    raise_for(r, "gemini")
    try:
        data = r.json()
    except ValueError as exc:
        raise BadOutput(f"gemini HTTP {r.status_code} sin JSON: {r.text[:200]!r}") from exc
    try:
        parts = data["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError) as exc:
        raise BadOutput(f"gemini sin candidatos: {str(data)[:200]}") from exc
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def _openai_compat(provider: str, messages: list[dict], model: str, temperature: float) -> str:
    base, key_var = OPENAI_COMPAT[provider]
    if provider == "github":
        key = next((os.environ[v] for v in GITHUB_TOKEN_VARS if os.environ.get(v)), "")
        if not key:
            raise AuthError("falta GITHUB_TOKEN (permiso models: read)")
    else:
        key = env(key_var)
    headers = {"Authorization": f"Bearer {key}"}
    if provider == "openrouter":
        headers["X-Title"] = "shorts-factory"
    body = {"model": model, "messages": messages, "temperature": temperature,
            "response_format": {"type": "json_object"}}
    s = session()
    r = s.post(f"{base}/chat/completions", json=body, headers=headers, timeout=_TIMEOUT["value"])
    if r.status_code == 400 and "response_format" in r.text:
        body = {k: v for k, v in body.items() if k != "response_format"}
        r = s.post(f"{base}/chat/completions", json=body, headers=headers, timeout=_TIMEOUT["value"])
    raise_for(r, provider)
    try:
        data = r.json()
    except ValueError as exc:
        raise BadOutput(f"{provider} HTTP {r.status_code} sin JSON: {r.text[:200]!r}") from exc
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError) as exc:
        raise BadOutput(f"{provider} sin choices: {str(data)[:200]}") from exc


def _cloudflare(messages: list[dict], model: str, temperature: float) -> str:
    acct, tok = env("CLOUDFLARE_ACCOUNT_ID"), env("CLOUDFLARE_API_TOKEN")
    url = f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/v1/chat/completions"
    body = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": 2500}
    r = session().post(url, json=body, headers={"Authorization": f"Bearer {tok}"}, timeout=120)
    raise_for(r, "cloudflare")
    data = r.json()
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError) as exc:
        raise BadOutput(f"cloudflare sin choices: {str(data)[:200]}") from exc


def _call_provider(provider: str, models: list[str], messages: list[dict], temperature: float):
    last: Exception | None = None
    quota_hits = 0
    for model in models:
        try:
            if provider == "gemini":
                text = _gemini(messages, model, temperature)
            elif provider == "cloudflare":
                text = _cloudflare(messages, model, temperature)
            else:
                text = _openai_compat(provider, messages, model, temperature)
            try:
                return {"model": model, "json": extract_json(text)}
            except BadOutput:
                fix = messages + [{"role": "assistant", "content": text[:4000]},
                                  {"role": "user", "content": "Tu respuesta no fue JSON válido. "
                                   "Devuelve SOLO el JSON, sin texto adicional."}]
                if provider == "gemini":
                    text = _gemini(fix, model, temperature)
                elif provider == "cloudflare":
                    text = _cloudflare(fix, model, temperature)
                else:
                    text = _openai_compat(provider, fix, model, temperature)
                return {"model": model, "json": extract_json(text)}
        except (TransientError, requests.Timeout, requests.ConnectionError) as exc:
            # Gemini saturado (503 / sin respuesta): la capacidad es por modelo, así que se
            # prueba el siguiente modelo antes de rendirse con el proveedor.
            if provider == "gemini" and model != models[-1]:
                LOG.warning("gemini: %s saturado (%s), pruebo el siguiente modelo", model,
                            str(exc)[:80])
                last = exc
                continue
            raise
        except QuotaExceeded as exc:
            # El cupo suele ser por modelo (p. ej. Gemini): probar el siguiente modelo.
            LOG.warning("%s: cupo agotado en %s, pruebo el siguiente modelo", provider, model)
            quota_hits += 1
            last = exc
            continue
        except ProviderError as exc:
            # Modelo inexistente o retirado: probar el siguiente modelo del mismo proveedor.
            msg = str(exc).lower()
            if any(s in msg for s in ("not found", "404", "does not exist", "decommissioned",
                                       "model_not_found", "invalid model", "no endpoints")):
                LOG.warning("%s: modelo %s no disponible, pruebo el siguiente", provider, model)
                last = exc
                continue
            raise
    if models and quota_hits == len(models):
        raise QuotaExceeded(f"{provider}: todos los modelos sin cupo ({last})")
    raise last or BadOutput(f"{provider}: sin modelos")


# Último proveedor/modelo que respondió ("proveedor/modelo"). El guion lo usa para no
# volver a pedirle al mismo modelo un guion que ya le salió mal.
LAST: dict[str, str | None] = {"used": None}


def _filter_models(names: list[str], models: dict, avoid: set[str] | None):
    """Quita los modelos a evitar. Si eso deja la cadena vacía, no evita nada."""
    if not avoid:
        return names, models
    kept = {n: [m for m in models.get(n, []) if f"{n}/{m}" not in avoid] for n in names}
    left = [n for n in names if kept[n] or not models.get(n)]
    if not any(kept[n] for n in left):
        return names, models
    return left, {**models, **kept}


def complete_json(cfg: dict, system: str, user: str, purpose: str, runlog=None,
                  quota=None, avoid: set[str] | None = None) -> Any:
    """Pide JSON al primer proveedor disponible. purpose sirve para el modo simulado.

    avoid: claves "proveedor/modelo" que no deben usarse en esta llamada."""
    if C.is_mock():
        LAST["used"] = "mock/mock"
        return mock.llm_response(purpose, user)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    names = list(C.get(cfg, "llm.providers", []))
    models = C.get(cfg, "llm.models", {})
    names, models = _filter_models(names, models, avoid)
    temperature = float(C.get(cfg, "llm.temperature", 0.9))
    _TIMEOUT["value"] = float(C.get(cfg, "llm.timeout_seconds", 35))
    impls = {n: (lambda n=n: _call_provider(n, models.get(n, []), messages, temperature))
             for n in names}
    name, result = run_chain(f"llm:{purpose}", names, impls, quota=quota, runlog=runlog,
                             retries=1)
    if quota is not None:
        quota.add(name)
    LAST["used"] = f"{name}/{result['model']}"
    LOG.info("LLM %s → %s / %s", purpose, name, result["model"])
    return result["json"]
