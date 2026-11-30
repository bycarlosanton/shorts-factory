"""API de GitHub con el GITHUB_TOKEN de Actions: bandeja de salida (Releases en borrador),
issues de alerta, aprobación y reporte semanal.

Sin GITHUB_TOKEN/GITHUB_REPOSITORY (ejecución local) todo se escribe en ./bandeja_local/.
Los Releases en BORRADOR solo los ven quienes tienen permiso de escritura en el repo,
aunque el repo sea público.
"""
from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from . import config as C
from .providers import raise_for, session

LOG = logging.getLogger("factory.github")


def available() -> bool:
    return bool(os.environ.get("GITHUB_TOKEN") and os.environ.get("GITHUB_REPOSITORY")) and not C.is_mock()


def _api() -> str:
    return os.environ.get("GITHUB_API_URL", "https://api.github.com")


def _repo() -> str:
    return os.environ["GITHUB_REPOSITORY"]


def _h(extra: dict | None = None) -> dict:
    h = {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
         "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    return {**h, **(extra or {})}


def run_url() -> str:
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    rid = os.environ.get("GITHUB_RUN_ID")
    return f"{server}/{_repo()}/actions/runs/{rid}" if rid and os.environ.get("GITHUB_REPOSITORY") else ""


def local_outbox() -> Path:
    p = Path(os.environ.get("FACTORY_LOCAL_OUTBOX", C.ROOT / "bandeja_local"))
    p.mkdir(parents=True, exist_ok=True)
    return p


# ------------------------------------------------------------------ bandeja (Releases)
def outbox_put(tag: str, name: str, body: str, files: list[Path]) -> dict:
    if not available():
        d = local_outbox() / tag
        d.mkdir(parents=True, exist_ok=True)
        for f in files:
            shutil.copy(f, d / f.name)
        (d / "LEEME.md").write_text(body, encoding="utf-8")
        return {"url": str(d), "id": None, "local": True}
    s = session()
    r = s.post(f"{_api()}/repos/{_repo()}/releases", headers=_h(), timeout=30,
               json={"tag_name": tag, "name": name[:120], "body": body[:120000], "draft": True,
                     "prerelease": True})
    raise_for(r, "github")
    rel = r.json()
    upload = rel["upload_url"].split("{")[0]
    assets = []
    for f in files:
        with open(f, "rb") as fh:
            ctype = "video/mp4" if f.suffix == ".mp4" else "image/jpeg" if f.suffix == ".jpg" else "application/octet-stream"
            ra = s.post(upload, params={"name": f.name}, data=fh, timeout=600,
                        headers=_h({"Content-Type": ctype}))
        raise_for(ra, "github")
        assets.append(ra.json())
    return {"url": rel["html_url"], "id": rel["id"], "assets": [a["id"] for a in assets]}


def outbox_list() -> list[dict]:
    if not available():
        return [{"name": p.name, "url": str(p), "draft": True} for p in sorted(local_outbox().iterdir())
                if p.is_dir()]
    r = session().get(f"{_api()}/repos/{_repo()}/releases", headers=_h(), timeout=30,
                      params={"per_page": 100})
    raise_for(r, "github")
    return [{"name": x["name"], "url": x["html_url"], "draft": x["draft"], "id": x["id"],
             "tag": x["tag_name"], "created_at": x["created_at"],
             "assets": [{"id": a["id"], "name": a["name"]} for a in x.get("assets", [])]}
            for x in r.json() if x.get("draft")]


def download_asset(asset_id: int, dst: Path) -> Path:
    with session().get(f"{_api()}/repos/{_repo()}/releases/assets/{asset_id}", stream=True,
                       timeout=600, headers=_h({"Accept": "application/octet-stream"})) as r:
        raise_for(r, "github")
        with open(dst, "wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
    return dst


# ------------------------------------------------------------------ issues
def ensure_label(name: str, color: str = "d73a4a") -> None:
    s = session()
    r = s.get(f"{_api()}/repos/{_repo()}/labels/{name}", headers=_h(), timeout=30)
    if r.status_code == 404:
        s.post(f"{_api()}/repos/{_repo()}/labels", headers=_h(), timeout=30,
               json={"name": name, "color": color})


def find_open_issue(label: str) -> dict | None:
    r = session().get(f"{_api()}/repos/{_repo()}/issues", headers=_h(), timeout=30,
                      params={"state": "open", "labels": label, "per_page": 5})
    raise_for(r, "github")
    items = [i for i in r.json() if "pull_request" not in i]
    return items[0] if items else None


def create_issue(title: str, body: str, labels: list[str]) -> dict:
    if not available():
        f = local_outbox() / "issues.md"
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(f"\n\n# {title}\n{body}\n")
        return {"html_url": str(f), "number": 0}
    for lb in labels:
        ensure_label(lb)
    r = session().post(f"{_api()}/repos/{_repo()}/issues", headers=_h(), timeout=30,
                       json={"title": title[:250], "body": body[:65000], "labels": labels})
    raise_for(r, "github")
    return r.json()


def comment(number: int, body: str) -> None:
    if not available():
        return
    r = session().post(f"{_api()}/repos/{_repo()}/issues/{number}/comments", headers=_h(),
                       timeout=30, json={"body": body[:65000]})
    raise_for(r, "github")


def get_issue(number: int) -> dict:
    r = session().get(f"{_api()}/repos/{_repo()}/issues/{number}", headers=_h(), timeout=30)
    raise_for(r, "github")
    return r.json()


def close_issue(number: int) -> None:
    r = session().patch(f"{_api()}/repos/{_repo()}/issues/{number}", headers=_h(), timeout=30,
                        json={"state": "closed"})
    raise_for(r, "github")


def alert(title: str, body: str, label: str = "factory-alerta") -> str:
    """Abre un issue de alerta o comenta en el que ya esté abierto (sin duplicar)."""
    if not available():
        LOG.error("ALERTA: %s\n%s", title, body)
        create_issue(title, body, [label])
        return ""
    existing = find_open_issue(label)
    if existing:
        comment(existing["number"], f"### {title}\n\n{body}")
        return existing["html_url"]
    return create_issue(title, body, [label])["html_url"]
