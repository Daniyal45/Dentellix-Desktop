"""Cloud authentication service: reuse a saved JWT or log in via FastAPI (Docs/03 §7-8)."""
import asyncio
import logging
from datetime import datetime, timezone

from db.repositories import session_repo
from net.http_client import CloudAuthError, client_login
from security.settings_manager import AgentSettings

log = logging.getLogger(__name__)


class AuthenticationError(Exception):
    """Startup cloud authentication failed (sanitized message)."""


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def ensure_token(settings: AgentSettings) -> tuple[str, datetime, str]:
    """Return a valid JWT, its expiry in UTC and the ClientId, reusing the stored session when possible."""
    saved = await asyncio.to_thread(session_repo.get_valid_session)
    if saved is not None and saved.ClientId is not None:
        expires_at = _as_utc(saved.ExpiresAt)
        log.info("reusing saved JWT session expires_at=%s", expires_at.isoformat())
        return saved.Token, expires_at, saved.ClientId

    try:
        token, expires_at, client_id = await client_login(
            base_url=settings.base_url,
            email=settings.user_email,
            password=settings.user_password,
            client_key=settings.client_key,
        )
    except CloudAuthError as exc:
        raise AuthenticationError(str(exc)) from exc

    await asyncio.to_thread(session_repo.save_session, token, expires_at, client_id)
    log.info("stored new JWT session expires_at=%s", expires_at.isoformat())
    return token, expires_at, client_id
