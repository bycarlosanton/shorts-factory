"""Obtén el YT_REFRESH_TOKEN de tu canal (se corre UNA vez en tu computadora).

Requisitos: Python 3.10+ y `pip install requests`.
Uso:
    python tools/get_refresh_token.py --client-id XXX.apps.googleusercontent.com --client-secret YYY

Se abre el navegador, eliges la cuenta/canal de YouTube y autorizas. El script imprime el
refresh token: cópialo al secret YT_REFRESH_TOKEN de GitHub y NO lo compartas ni lo subas al repo.

El cliente OAuth debe ser de tipo "App de escritorio" (Desktop app) en Google Cloud.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import secrets
import socket
import threading
import urllib.parse
import webbrowser

import requests

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--client-id", required=True)
    ap.add_argument("--client-secret", required=True)
    args = ap.parse_args()

    port = free_port()
    redirect = f"http://127.0.0.1:{port}"
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": args.client_id, "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent",
        "code_challenge": challenge, "code_challenge_method": "S256", "state": state})

    result: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            result.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h2>Listo. Ya puedes cerrar esta pestaña.</h2>".encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", port), Handler)
    t = threading.Thread(target=srv.handle_request, daemon=True)
    t.start()
    print("Abriendo el navegador… si no se abre, visita:\n", url)
    webbrowser.open(url)
    t.join(timeout=300)
    srv.server_close()
    if result.get("state") != state or "code" not in result:
        raise SystemExit(f"Autorización cancelada o inválida: {result}")
    r = requests.post("https://oauth2.googleapis.com/token", timeout=30, data={
        "code": result["code"], "client_id": args.client_id, "client_secret": args.client_secret,
        "redirect_uri": redirect, "grant_type": "authorization_code", "code_verifier": verifier})
    r.raise_for_status()
    tok = r.json()
    if "refresh_token" not in tok:
        raise SystemExit("Google no devolvió refresh_token. Quita el acceso de la app en "
                         "myaccount.google.com/permissions y vuelve a intentarlo.")
    print("\nYT_REFRESH_TOKEN =\n" + tok["refresh_token"])
    print("\nPermisos concedidos:", tok.get("scope"))


if __name__ == "__main__":
    main()
