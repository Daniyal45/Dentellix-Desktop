"""Local SQLite engine and session factory (SQLCipher page-level encryption)."""
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import sqlcipher3.dbapi2 as _sqlcipher
from sqlalchemy import Engine, event, inspect
from sqlmodel import Session, SQLModel, create_engine

import config
from db import models  # noqa: F401  (registers tables on SQLModel.metadata)

_engine: Engine | None = None


def _open_encrypted(path: Path, key: str):
    """Open or create a SQLCipher-encrypted database file.

    PRAGMA key MUST be the first statement on every new connection.
    """
    if "'" in key:
        raise ValueError("encryption key must not contain a single quote")
    conn = _sqlcipher.connect(str(path), check_same_thread=False, timeout=30)  # type: ignore[attr-defined]
    conn.execute(f"PRAGMA key='{key}'")
    return conn


def init_sqlite(path: Path, key: str | None = None) -> Engine:
    global _engine
    _key = key or config.ENCRYPTION_KEY
    _engine = create_engine(
        "sqlite://",  # SQLite dialect; creator supplies all actual connections
        creator=lambda: _open_encrypted(path, _key),
        hide_parameters=True,  # keep payload (PHI) out of exception messages/logs
    )

    @event.listens_for(_engine, "connect")
    def _on_connect(dbapi_conn, _record) -> None:
        dbapi_conn.execute("PRAGMA journal_mode=WAL")

    _rename_snake_columns(_engine)
    _drop_stale_sessions(_engine)
    SQLModel.metadata.create_all(_engine)
    _add_missing_columns(_engine)
    return _engine


def _rename_snake_columns(engine: Engine) -> None:
    """Migrate pre-v0.5 snake_case columns (created_at) to PascalCase (CreatedAt) in place."""
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            for old in (c["name"] for c in inspector.get_columns(table.name)):
                new = "".join(part.capitalize() for part in old.split("_"))
                if new != old and new in table.columns:
                    conn.exec_driver_sql(f'ALTER TABLE "{table.name}" RENAME COLUMN "{old}" TO "{new}"')


def _add_missing_columns(engine: Engine) -> None:
    """create_all never alters tables; add new nullable columns to existing ones (keeps data)."""
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            have = {c["name"] for c in inspector.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have and col.nullable:
                    conn.exec_driver_sql(
                        f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" '
                        f"{col.type.compile(engine.dialect)}"
                    )
                    if col.index:
                        conn.exec_driver_sql(
                            f'CREATE INDEX IF NOT EXISTS "ix_{table.name}_{col.name}" '
                            f'ON "{table.name}" ("{col.name}")'
                        )


def _drop_stale_sessions(engine: Engine) -> None:
    """create_all never alters tables; sessions only caches a JWT, so rebuild it if outdated."""
    table = models.ClientSession.__table__
    inspector = inspect(engine)
    if inspector.has_table(table.name):
        have = {c["name"] for c in inspector.get_columns(table.name)}
        if not set(table.columns.keys()) <= have:
            table.drop(engine)


@contextmanager
def get_sqlite_session() -> Iterator[Session]:
    if _engine is None:
        raise RuntimeError("init_sqlite() has not been called")
    with Session(_engine) as session:
        yield session
