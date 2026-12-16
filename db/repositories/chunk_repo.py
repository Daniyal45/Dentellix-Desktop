"""EligibilityChunk persistence in local SQLite."""
from typing import Literal

from sqlmodel import select

from db.models import ChunkStatus, EligibilityChunk, utcnow
from db.sqlite_db import get_sqlite_session

StageResult = Literal["created", "refreshed", "unchanged", "stale"]


def discard_chunk(idempotency_key: str) -> bool:
    """Delete a not-yet-sent chunk whose date no longer has appointments."""
    with get_sqlite_session() as session:
        chunk = session.exec(
            select(EligibilityChunk).where(EligibilityChunk.idempotency_key == idempotency_key)
        ).first()
        if chunk is None or chunk.status != ChunkStatus.UNPROCESSED:
            return False
        session.delete(chunk)
        session.commit()
        return True


def stage_chunk(idempotency_key: str, payload_json: str) -> tuple[int, StageResult]:
    """Insert or update the chunk for a key. Only UNPROCESSED chunks may be overwritten.

    "stale": the chunk was already submitted but OpenDental data changed since; left untouched.
    """
    with get_sqlite_session() as session:
        chunk = session.exec(
            select(EligibilityChunk).where(EligibilityChunk.idempotency_key == idempotency_key)
        ).first()
        if chunk is None:
            chunk = EligibilityChunk(idempotency_key=idempotency_key, payload_json=payload_json)
            result: StageResult = "created"
        elif chunk.payload_json == payload_json:
            return chunk.id, "unchanged"
        elif chunk.status != ChunkStatus.UNPROCESSED:
            return chunk.id, "stale"
        else:
            chunk.payload_json = payload_json
            chunk.updated_at = utcnow()
            result = "refreshed"
        session.add(chunk)
        session.commit()
        session.refresh(chunk)
        return chunk.id, result
