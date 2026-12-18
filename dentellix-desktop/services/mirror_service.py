"""Keeps the local SQLite copy of the OpenDental tables up to date (documents/05- SYNC_DATA_PLAN.txt)."""
import asyncio
import itertools
import logging
import sys
import time
from collections.abc import Awaitable
from datetime import timedelta

import aiomysql

from db.repositories import mirror_repo, opendental_repo
from db.repositories.opendental_repo import OD_TABLES, ODTable
from services import runtime
from services.sync_service import connect_od

log = logging.getLogger(__name__)

PAUSE_SECONDS = 0.05  # lets OpenDental writes waiting on the MyISAM table lock run between queries
SLOW_QUERY_MS = 200
OVERLAP = timedelta(hours=1)  # absorbs clock and daylight-saving shifts
# Catches what timestamps cannot show: a restored backup, or a column added to a model.
FULL_PASS_EVERY = timedelta(days=7)


async def _timed(t: ODTable, kind: str, lo: int, query: Awaitable[list], timings: list[float]) -> list:
    """Await one OpenDental query and record its duration, roughly how long it held the table lock."""
    start = time.perf_counter()
    result = await query
    ms = (time.perf_counter() - start) * 1000
    timings.append(ms)
    if ms > SLOW_QUERY_MS:
        log.warning("slow OpenDental query table=%s kind=%s lo=%d rows=%d ms=%.0f", t.name, kind, lo, len(result), ms)
    await asyncio.sleep(PAUSE_SECONDS)
    return result


async def mirror_table(conn: aiomysql.Connection, t: ODTable) -> None:
    """Run one pass over a table, resuming an interrupted pass from its cursor."""
    client_id = runtime.get_context().client_id
    state = await asyncio.to_thread(mirror_repo.begin_pass, t.name, await opendental_repo.server_now(conn))
    assert state.PassStartedAt is not None  # begin_pass always sets it
    full = state.LastFullPass is None or state.PassStartedAt - state.LastFullPass >= FULL_PASS_EVERY
    since = None if full or not t.changed or state.Watermark is None else state.Watermark - OVERLAP

    timings: list[float] = []
    windows = upserted = deleted = 0
    lo, last = state.Cursor, False
    while not last:
        keys = await _timed(t, "keys", lo, opendental_repo.fetch_keys(conn, t, lo), timings)
        rows = []
        if keys:
            rows = await _timed(t, "rows", lo, opendental_repo.fetch_window(conn, t, lo, keys[-1], since), timings)
        last = len(keys) < opendental_repo.WINDOW
        hi = None if last else keys[-1]
        changed, gone = await asyncio.to_thread(mirror_repo.apply_window, t, lo, hi, rows, keys, client_id)
        windows += 1
        upserted += changed
        deleted += gone
        if not last:
            lo = keys[-1]
    await asyncio.to_thread(mirror_repo.finish_pass, t.name, full)
    log.info(
        "mirror pass table=%s mode=%s windows=%d upserted=%d deleted=%d slow=%d max_ms=%.0f",
        t.name, "full" if since is None else "incremental", windows, upserted, deleted,
        sum(ms > SLOW_QUERY_MS for ms in timings), max(timings),
    )


async def mirror_once() -> None:
    """One cycle over every table. A table that fails or lacks a column does not stop the others."""
    conn = await connect_od()
    try:
        missing = await opendental_repo.missing_columns(conn)
        for t in OD_TABLES:
            if t.name in missing:
                log.error("OpenDental schema mismatch table=%s missing=%s", t.name, missing[t.name])
                continue
            try:
                await mirror_table(conn, t)
            except Exception:
                log.exception("mirror pass failed table=%s", t.name)
    finally:
        conn.close()


async def _spin() -> None:
    """Animate the terminal until cancelled. Frames end in a carriage return, so log lines overwrite them."""
    if sys.stdout is None or not sys.stdout.isatty():  # None when packaged without a console
        return
    text = "Syncing data. Please wait "
    try:
        for frame in itertools.cycle("/|\\|"):
            print(text + frame, end="\r", flush=True)
            await asyncio.sleep(0.15)
    finally:
        print(" " * (len(text) + 1), end="\r", flush=True)


async def run_mirror_loop(interval_seconds: int) -> None:
    while True:
        spinner = asyncio.create_task(_spin())
        try:
            await mirror_once()
        except Exception:
            log.exception("mirror cycle failed")
        finally:
            spinner.cancel()
        await asyncio.sleep(interval_seconds)
