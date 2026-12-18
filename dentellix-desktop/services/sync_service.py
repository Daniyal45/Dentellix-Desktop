"""Eligibility sync. Phase 1: extract OpenDental appointments and stage them as date-wise chunks.

On hold until Dentellix Cloud is ready: main.py does not start run_extraction_loop.
"""
import asyncio
import json
import logging
from collections import Counter
from datetime import date, timedelta

import aiomysql

from db.repositories import chunk_repo, opendental_repo
from services import runtime

log = logging.getLogger(__name__)


async def connect_od() -> aiomysql.Connection:
    """Open an OpenDental connection. Autocommit, so a long pass holds no snapshot or metadata lock."""
    s = runtime.get_context().settings
    return await aiomysql.connect(
        host=s.db_host, port=s.db_port, db=s.db_name,
        user=s.db_user, password=s.db_password, connect_timeout=5, autocommit=True,
    )


async def read_appointments(today: date, lookahead_days: int) -> dict[date, list[dict]]:
    """Read the lookahead window from OpenDental over a fresh connection."""
    conn = await connect_od()
    try:
        return await opendental_repo.fetch_appointments(conn, today, today + timedelta(days=lookahead_days))
    finally:
        conn.close()


def extract_once(by_day: dict[date, list[dict]], today: date, lookahead_days: int) -> Counter:
    """Stage one chunk per appointment date in [today, today + lookahead_days]. Blocking."""
    client_id = runtime.get_context().client_id
    if client_id is None:
        raise RuntimeError("staging cloud uploads requires a cloud login")
    results: Counter = Counter()
    for offset in range(lookahead_days + 1):
        day = today + timedelta(days=offset)
        appointments = by_day.get(day)
        if not appointments:
            if chunk_repo.discard_chunk(f"appt-date:{day.isoformat()}"):
                results["discarded"] += 1
            continue
        payload = json.dumps({"AppointmentDate": day.isoformat(), "Appointments": appointments}, sort_keys=True)
        chunk_id, result = chunk_repo.stage_chunk(f"appt-date:{day.isoformat()}", payload, client_id)
        results[result] += 1
        # No PHI: ids, date, count and outcome only.
        log_fn = log.warning if result == "stale" else log.info
        log_fn("chunk_id=%s date=%s appointments=%d result=%s", chunk_id, day, len(appointments), result)
    return results


async def run_extraction_loop(lookahead_days: int, interval_seconds: int) -> None:
    while True:
        try:
            today = date.today()
            by_day = await read_appointments(today, lookahead_days)
            results = await asyncio.to_thread(extract_once, by_day, today, lookahead_days)
            log.info("extraction cycle done %s", dict(results))
        except Exception:
            log.exception("extraction cycle failed")
        await asyncio.sleep(interval_seconds)
