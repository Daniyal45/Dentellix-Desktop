"""Settings persistence in local SQLite (single-row upsert)."""
from sqlalchemy import delete
from sqlmodel import select

from db.models import AgentSettingsRow
from db.sqlite_db import get_sqlite_session


def upsert(row: AgentSettingsRow) -> None:
    """Replace the single settings row."""
    with get_sqlite_session() as session:
        session.exec(delete(AgentSettingsRow))
        session.add(row)
        session.commit()


def fetch() -> AgentSettingsRow | None:
    """Return the stored settings row, or None if the table is empty."""
    with get_sqlite_session() as session:
        return session.exec(select(AgentSettingsRow)).first()
