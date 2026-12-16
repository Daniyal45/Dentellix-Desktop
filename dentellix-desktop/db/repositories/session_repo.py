"""JWT session persistence in local SQLite (Docs/03 §8)."""
from datetime import datetime, timezone

from sqlalchemy import delete
from sqlmodel import select

from db.models import ClientSession, utcnow
from db.sqlite_db import get_sqlite_session


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def get_valid_session(now: datetime | None = None) -> ClientSession | None:
    """Return the latest saved session if it is still unexpired, otherwise None."""
    current = _ensure_utc(now or utcnow())
    with get_sqlite_session() as session:
        row = session.exec(
            select(ClientSession).order_by(ClientSession.created_at.desc(), ClientSession.id.desc())
        ).first()
        if row is None or _ensure_utc(row.expires_at) <= current:
            return None
        return row


def save_session(token: str, expires_at: datetime) -> ClientSession:
    """Persist the latest JWT session, replacing any previous session."""
    with get_sqlite_session() as session:
        session.exec(delete(ClientSession))
        row = ClientSession(token=token, expires_at=_ensure_utc(expires_at))
        session.add(row)
        session.commit()
        session.refresh(row)
        return row