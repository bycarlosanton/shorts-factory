"""CLI de Shorts Factory.

  python -m factory run [--slot ID] [--dry-run] [--force]   producir (y publicar según config)
  python -m factory analytics                                actualizar métricas y rendimiento
  python -m factory report                                   reporte semanal (archivo + issue)
  python -m factory doctor [--full]                          diagnóstico del primer día
  python -m factory alert --title T --body B                 abrir/comentar issue de alerta
  python -m factory publish-approved --issue N               subir un video aprobado
  python -m factory outbox                                   listar la bandeja
  python -m factory extras                                   paquetes opcionales a instalar
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback

from . import config as C
from . import log


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="factory")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--slot")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--force", action="store_true")
    r.add_argument("--manual", action="store_true",
                   help="corrida lanzada a mano: si no hay horario en ventana, hace el siguiente")
    r.add_argument("--tema", default="", help="pedido libre: de qué quieres el video")
    r.add_argument("--formato", default="auto", help="auto, top, historia, mito, que_harias, tier, pov")
    an = sub.add_parser("analytics")
    an.add_argument("--if-older-hours", type=float, default=0,
                    help="solo actualiza si la última vez fue hace más de estas horas")
    sub.add_parser("report")
    d = sub.add_parser("doctor")
    d.add_argument("--full", action="store_true")
    a = sub.add_parser("alert")
    a.add_argument("--title", default="🚨 Falla en Shorts Factory")
    a.add_argument("--body", default="")
    p = sub.add_parser("publish-approved")
    p.add_argument("--issue", type=int, required=True)
    sub.add_parser("outbox")
    sub.add_parser("extras")
    args = ap.parse_args(argv)

    if args.cmd == "extras":
        print(__import__("factory.doctor", fromlist=["extras"]).extras(C.load()))
        return 0
    log.setup()
    cfg = C.load()
    if args.cmd == "run":
        from . import pipeline
        res = pipeline.run(cfg, slot=args.slot, dry_run=args.dry_run, force=args.force,
                           tema=args.tema, formato=args.formato, manual=args.manual)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "analytics":
        from . import analytics
        if args.if_older_hours and not analytics.due(args.if_older_hours):
            print(json.dumps({"status": "skipped", "reason": "métricas recientes"}))
            return 0
        print(json.dumps(analytics.update(cfg), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "report":
        from . import report
        print(report.publish(cfg))
        return 0
    if args.cmd == "doctor":
        from . import doctor
        print(doctor.run(cfg, full=args.full))
        return 0
    if args.cmd == "alert":
        from . import alerts
        print(alerts.send(cfg, args.title, args.body))
        return 0
    if args.cmd == "publish-approved":
        from . import pipeline
        print(json.dumps(pipeline.publish_approved(cfg, args.issue), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "outbox":
        from . import github
        for item in github.outbox_list():
            print(f"- {item['name']}: {item['url']}")
        return 0
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
