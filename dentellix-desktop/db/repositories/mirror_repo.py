"""Local SQLite copy of the OpenDental tables. Blocking: call through asyncio.to_thread."""
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Table, bindparam, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import col

from db.models import MirrorState, utcnow
from db.repositories.opendental_repo import ODTable
from db.sqlite_db import get_sqlite_session


def begin_pass(name: str, server_now: datetime) -> MirrorState:
    """Return the table's state: the unfinished pass to resume, or a new one started at server_now."""
    with get_sqlite_session() as session:
        state = session.get(MirrorState, name) or MirrorState(TableName=name)
        if state.PassStartedAt is None:
            state.PassStartedAt = server_now
            state.Cursor = 0
            state.UpdatedAt = utcnow()
        session.add(state)
        session.commit()
        session.refresh(state)
        return state


def _clean(table: Table, row: dict) -> dict:
    """Store OpenDental's 0001-01-01 placeholder and MySQL zero dates (returned as text) as NULL."""
    clean = {}
    for name, value in row.items():
        kind = table.columns[name].type
        if isinstance(kind, (Date, DateTime)) and not (isinstance(value, date) and value.year > 1):
            value = None
        elif isinstance(kind, Boolean):
            value = bool(value)  # a tinyint may hold more than 0/1
        clean[name] = value
    return clean


def apply_window(
    t: ODTable, lo: int, hi: int | None, rows: list[dict], keys: list[int], client_id: str | None,
) -> tuple[int, int]:
    """Write one key range and move the cursor in one transaction. Returns (upserted, deleted) counts.

    `keys` are all OpenDental keys in the range; local rows missing from them are soft-deleted.
    hi=None means the range has no upper end (last window of a pass).
    client_id=None (no cloud login) keeps the ClientId that rows already have.
    """
    table = t.model.__table__
    pk = table.columns[t.pk]
    now = utcnow()
    upserted = deleted = 0
    with get_sqlite_session() as session:
        conn = session.connection()
        if rows:
            stmt = insert(table)
            # shortcut: rows copied without a login get their ClientId when they change or on the next full
            # pass (7 days); force a full pass after login before enabling the cloud push.
            data = [*t.columns] if client_id is None else [*t.columns, "ClientId"]
            stmt = stmt.on_conflict_do_update(
                index_elements=[pk],
                set_={**{c: stmt.excluded[c] for c in data}, "UpdatedAt": now, "DeletedAt": None},
                # Unchanged rows keep UpdatedAt, so the cloud push can send UpdatedAt > LastSync.
                where=or_(
                    table.c.DeletedAt.is_not(None),
                    *(table.c[c].is_distinct_from(stmt.excluded[c]) for c in data),
                ),
            )
            stamps = {"ClientId": client_id, "CreatedAt": now, "UpdatedAt": now}
            upserted = conn.execute(stmt, [{**_clean(table, row), **stamps} for row in rows]).rowcount

        local = select(pk).where(pk > lo, table.c.DeletedAt.is_(None))
        if hi is not None:
            local = local.where(pk <= hi)
        # A row created between the two OpenDental queries is in rows but not in keys.
        gone = set(conn.execute(local).scalars()) - set(keys) - {row[t.pk] for row in rows}
        if gone:
            conn.execute(
                update(table).where(pk == bindparam("gone_pk")).values(DeletedAt=now, UpdatedAt=now),
                [{"gone_pk": key} for key in gone],
            )
            deleted = len(gone)
        if hi is not None:
            conn.execute(
                update(MirrorState.__table__).where(col(MirrorState.TableName) == t.name).values(Cursor=hi, UpdatedAt=now)
            )
        session.commit()
    return upserted, deleted


def finish_pass(name: str, full: bool) -> None:
    with get_sqlite_session() as session:
        state = session.get_one(MirrorState, name)
        state.Watermark = state.PassStartedAt
        if full:
            state.LastFullPass = state.PassStartedAt
        state.PassStartedAt = None
        state.Cursor = 0
        state.UpdatedAt = utcnow()
        session.add(state)
        session.commit()
