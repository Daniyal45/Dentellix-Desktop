"""Temporary test server — NOT for production (see documents/TEMPORARY_WORK.txt).

Four routes:
  GET /                   → static/index.html
  GET /assets/<filename>  → static/assets/
  GET /api/patients       → patients from the MySQL db in SQLite settings
  GET /get/appointments   → appointments from the same db
                            (both: after= PatNum/AptNum cursor; response has next_after)

Run standalone:  python -m web.bottle_app
"""
import asyncio
import json
from pathlib import Path

import aiomysql
from bottle import Bottle, static_file, response, request

import config
from db.repositories.opendental_repo import PAGE_SIZE, get_appointments, get_patients
from db.sqlite_db import init_sqlite
from security.settings_manager import load_settings

app = Bottle()

_STATIC = Path(__file__).resolve().parent.parent / "static"

async def _fetch(query, s, after: int):
    """`s` is the settings row the desktop agent uses (client.db `settings` table)."""
    conn = await aiomysql.connect(
        host=s.db_host, port=s.db_port, db=s.db_name,
        user=s.db_user, password=s.db_password, connect_timeout=5,
    )
    try:
        return await query(conn, after)
    finally:
        conn.close()


def _db_page(query, key: str, id_field: str) -> str:
    try:
        # FormsDict has no stubs; Bottle types query as DictProperty.
        after = max(0, int(getattr(request.query, "after", "") or "0"))
    except ValueError:
        after = 0
    s = load_settings()
    if s is None:
        response.status = 503
        return json.dumps({"error": "no settings row in local SQLite; run the agent setup first"})
    rows = asyncio.run(_fetch(query, s, after))
    response.content_type = "application/json"
    return json.dumps({  # "source" shows which database answered; no credentials
        "source": f"{s.db_host}:{s.db_port}/{s.db_name}",
        "after": after,
        "page_size": PAGE_SIZE,
        "next_after": getattr(rows[-1], id_field) if rows else None,
        key: [r.model_dump(mode="json") for r in rows],
    })


@app.route("/")
def index():
    return static_file("index.html", root=str(_STATIC))


@app.route("/assets/<filename>")
def assets(filename):
    return static_file(filename, root=str(_STATIC / "assets"))


@app.route("/api/patients")
def api_patients():
    return _db_page(get_patients, "patients", "PatNum")


@app.route("/get/appointments")
def api_appointments():
    return _db_page(get_appointments, "appointments", "AptNum")


if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5050
    init_sqlite(config.SQLITE_PATH)  # load_settings() needs the SQLite engine
    print(f"Test server -> http://localhost:{port}/")
    app.run(host="localhost", port=port, debug=True)  # no reloader: bottle relaunches "-m web", not this module
