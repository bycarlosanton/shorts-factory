"""Cadena de proveedores con respaldo, clasificación de errores HTTP y cortacircuitos.

Regla: un proveedor que responde "cupo agotado" se marca como agotado por el resto
del día (según su propio horario de reinicio) y la cadena salta al siguiente.
Errores temporales (5xx, timeouts) se reintentan con espera exponencial.
"""
from __future__ import annotations

import logging
import os
import random
import time
from typing import Any, Callable, Iterable

import requests

LOG = logging.getLogger("factory.providers")

UA = "shorts-factory/1.0 (+https://github.com)"


class ProviderError(Exception):
    pass


class QuotaExceeded(ProviderError):
    """Cupo diario o de plan agotado: no reintentar hoy."""


class RateLimited(ProviderError):
    """Límite por minuto: esperar un poco y reintentar."""


class AuthError(ProviderError):
    """Clave ausente o inválida: saltar proveedor."""


class TransientError(ProviderError):
    pass


class BadOutput(ProviderError):
    """Respuesta inválida (JSON roto, imagen negra, audio vacío)."""


class AllFailed(ProviderError):
    pass


_DAILY_HINTS = ("per day", "daily", "per_day", "quota", "free allocation", "exhausted",
                "insufficient", "credits", "limit reached", "used up", "resource_exhausted")


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


def raise_for(resp: requests.Response, provider: str) -> None:
    """Convierte respuestas HTTP en excepciones tipadas."""
    if resp.status_code < 400:
        return
    body = (resp.text or "")[:500]
    low = body.lower()
    code = resp.status_code
    if code in (401, 403):
        if any(h in low for h in _DAILY_HINTS) and "permission" not in low:
            raise QuotaExceeded(f"{provider} {code}: {body}")
        raise AuthError(f"{provider} {code}: {body}")
    if code == 402:
        raise QuotaExceeded(f"{provider} 402: {body}")
    if code == 429:
        if any(h in low for h in ("per day", "daily", "per_day", "free allocation",
                                  "requests per day", "rpd", "free-models-per-day")):
            raise QuotaExceeded(f"{provider} 429 diario: {body}")
        raise RateLimited(f"{provider} 429: {body}")
    if code >= 500:
        raise TransientError(f"{provider} {code}: {body}")
    raise ProviderError(f"{provider} {code}: {body}")


def env(name: str) -> str:
    v = os.environ.get(name, "").strip()
    if not v:
        raise AuthError(f"falta la variable {name}")
    return v


def run_chain(stage: str, names: Iterable[str], impls: dict[str, Callable[..., Any]],
              *args, quota=None, runlog=None, retries: int = 2, **kwargs) -> tuple[str, Any]:
    """Prueba cada proveedor en orden. Devuelve (nombre, resultado)."""
    errors = []
    for name in names:
        fn = impls.get(name)
        if fn is None:
            errors.append(f"{name}: desconocido")
            continue
        if quota is not None and quota.exhausted(name):
            errors.append(f"{name}: agotado hoy")
            continue
        for attempt in range(retries + 1):
            try:
                result = fn(*args, **kwargs)
                if runlog:
                    runlog.provider(stage, name, True)
                return name, result
            except QuotaExceeded as exc:
                if quota is not None:
                    quota.mark_exhausted(name, str(exc))
                errors.append(f"{name}: cupo agotado")
                if runlog:
                    runlog.provider(stage, name, False, f"cupo: {exc}")
                break
            except AuthError as exc:
                errors.append(f"{name}: sin credenciales")
                if runlog:
                    runlog.provider(stage, name, False, f"auth: {exc}")
                break
            except (RateLimited, TransientError, requests.RequestException) as exc:
                wait = min(30, (2 ** attempt) * 3 + random.random() * 2)
                LOG.warning("%s/%s intento %d falló (%s); espero %.0fs", stage, name, attempt + 1,
                            str(exc)[:160], wait)
                if attempt == retries:
                    errors.append(f"{name}: {str(exc)[:120]}")
                    if runlog:
                        runlog.provider(stage, name, False, str(exc))
                else:
                    time.sleep(wait)
            except Exception as exc:  # noqa: BLE001  BadOutput, ProviderError, bugs de proveedor
                errors.append(f"{name}: {type(exc).__name__}: {str(exc)[:160]}")
                if runlog:
                    runlog.provider(stage, name, False, f"{type(exc).__name__}: {exc}")
                break
    raise AllFailed(f"{stage}: todos los proveedores fallaron → " + " | ".join(errors))
