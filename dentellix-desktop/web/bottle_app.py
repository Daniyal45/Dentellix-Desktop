"""Temporary test server — NOT for production (see documents/04- TEMPORARY_WORK.txt).

Serves the local SQLite mirror (od_* tables kept by services/mirror_service.py), not OpenDental.
Routes:
  GET /                         → static/index.html
  GET /assets/<filename>        → static/assets/
  GET /assets/font/<filename>   → static/assets/font/ (Hanken Grotesk)
  GET /api/patients             → patients         (?after=PatNum cursor)
  GET /get/appointments         → appointments     (?after=AptNum cursor)
  GET /get/inssubs              → insurance subscribers (?after=InsSubNum)
  GET /get/insplans             → insurance plans  (?after=PlanNum)
  GET /get/providers            → providers        (?after=ProvNum)
  GET /get/carriers             → carriers         (?after=CarrierNum)
                                  (all: response has NextAfter; soft-deleted rows are skipped)

Run standalone:  python -m web.bottle_app
"""
import json
from pathlib import Path

from bottle import Bottle, static_file, response, request
from sqlmodel import col, select

import config
from db.repositories.opendental_repo import (
    APPOINTMENT, CARRIER, INSPLAN, INSSUB, PAGE_SIZE, PATIENT, PROVIDER, ODTable,
)
from db.sqlite_db import get_sqlite_session, init_sqlite

app = Bottle()

_STATIC = Path(__file__).resolve().parent.parent / "static"


def _local_page(t: ODTable, key: str) -> str:
    try:
        # FormsDict has no stubs; Bottle types query as DictProperty.
        after = max(0, int(getattr(request.query, "after", "") or "0"))
    except ValueError:
        after = 0
    pk = getattr(t.model, t.pk)
    stmt = select(t.model).where(pk > after, col(t.model.DeletedAt).is_(None)).order_by(pk).limit(PAGE_SIZE)
    try:
        with get_sqlite_session() as session:
            rows = session.exec(stmt).all()
    except RuntimeError:  # init_sqlite() has not run; get_sqlite_session raises this
        response.status = 503
        return json.dumps({"Error": "local SQLite is not initialized; start the server with python -m web.bottle_app"})
    response.content_type = "application/json"
    return json.dumps({
        "Source": "local SQLite (client.db)",
        "After": after,
        "PageSize": PAGE_SIZE,
        "NextAfter": getattr(rows[-1], t.pk) if rows else None,
        # warnings=False: enum fields hold plain strings from the mirror; the values are correct.
        key: [r.model_dump(mode="json", warnings=False) for r in rows],
    })


@app.route("/")
def index():
    return static_file("index.html", root=str(_STATIC))


@app.route("/assets/<filename>")
def assets(filename):
    return static_file(filename, root=str(_STATIC / "assets"))


@app.route("/assets/font/<filename>")
def fonts(filename):
    # explicit type: the Windows mimetypes registry may not know .ttf/.otf
    return static_file(filename, root=str(_STATIC / "assets" / "font"), mimetype="font/" + filename.rsplit(".", 1)[-1])


@app.route("/api/patients")
def api_patients():
    return _local_page(PATIENT, "Patients")


@app.route("/get/appointments")
def api_appointments():
    return _local_page(APPOINTMENT, "Appointments")


@app.route("/get/inssubs")
def api_inssubs():
    return _local_page(INSSUB, "InsSubs")


@app.route("/get/insplans")
def api_insplans():
    return _local_page(INSPLAN, "InsPlans")


@app.route("/get/providers")
def api_providers():
    return _local_page(PROVIDER, "Providers")


@app.route("/get/carriers")
def api_carriers():
    return _local_page(CARRIER, "Carriers")


if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5050
    init_sqlite(config.SQLITE_PATH)  # the routes read through the SQLite engine
    print(f"Test server -> http://localhost:{port}/")
    app.run(host="localhost", port=port, debug=True)  # no reloader: bottle relaunches "-m web", not this module
