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
            select(EligibilityChunk).where(EligibilityChunk.IdempotencyKey == idempotency_key)
        ).first()
        if chunk is None or chunk.Status != ChunkStatus.UNPROCESSED:
            return False
        session.delete(chunk)
        session.commit()
        return True


def stage_chunk(idempotency_key: str, payload_json: str, client_id: str) -> tuple[int | None, StageResult]:
    """Insert or update the chunk for a key. Only UNPROCESSED chunks may be overwritten.

    "stale": the chunk was already submitted but OpenDental data changed since; left untouched.
    """
    with get_sqlite_session() as session:
        chunk = session.exec(
            select(EligibilityChunk).where(EligibilityChunk.IdempotencyKey == idempotency_key)
        ).first()
        if chunk is None:
            chunk = EligibilityChunk(IdempotencyKey=idempotency_key, PayloadJson=payload_json, ClientId=client_id)
            result: StageResult = "created"
        elif chunk.PayloadJson == payload_json and (
            chunk.ClientId == client_id or chunk.Status != ChunkStatus.UNPROCESSED
        ):
            return chunk.Id, "unchanged"
        elif chunk.Status != ChunkStatus.UNPROCESSED:
            return chunk.Id, "stale"
        else:
            chunk.PayloadJson = payload_json
            chunk.ClientId = client_id
            chunk.UpdatedAt = utcnow()
            result = "refreshed"
        session.add(chunk)
        session.commit()
        session.refresh(chunk)
        return chunk.Id, result
