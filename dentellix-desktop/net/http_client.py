"""Async cloud HTTP helpers using httpx (Docs/03 §7, checklist 04).

Never logs credentials, request bodies, or JWTs; error messages are sanitized.
"""
import logging
from datetime import datetime, timezone

import httpx

log = logging.getLogger(__name__)

LOGIN_ENDPOINT = "/api/client_login"
DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)


class CloudAuthError(Exception):
    """Sanitized cloud authentication failure (no credentials or JWTs)."""


def _parse_expiry(raw: object) -> datetime:
    if isinstance(raw, (int, float)) and raw > 0:
        return datetime.fromtimestamp(raw, tz=timezone.utc)
    if not isinstance(raw, str) or not raw.strip():
        raise CloudAuthError("login response missing expires_at")
    try:
        parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise CloudAuthError("login response has invalid expires_at") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


async def client_login(
    base_url: str,
    email: str,
    password: str,
    client_key: str,
    timeout: httpx.Timeout | float = DEFAULT_TIMEOUT,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, datetime]:
    """Authenticate the desktop client and return ``(token, expires_at_utc)``."""
    url = f"{base_url.rstrip('/')}{LOGIN_ENDPOINT}"
    payload = {"email": email, "password": password, "client_key": client_key}
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            response = await client.post(url, json=payload)
    except httpx.TimeoutException as exc:
        raise CloudAuthError("cloud login timed out") from exc
    except httpx.HTTPError as exc:
        raise CloudAuthError("cloud login request failed") from exc
    if response.status_code != httpx.codes.OK:
        log.warning("cloud login failed status=%s", response.status_code)
        raise CloudAuthError(f"cloud login failed with status {response.status_code}")
    try:
        body = response.json()
    except ValueError as exc:
        raise CloudAuthError("cloud login returned invalid JSON") from exc
    if not isinstance(body, dict):
        raise CloudAuthError("cloud login returned unexpected payload")
    token = body.get("token")
    if not isinstance(token, str) or not token.strip():
        raise CloudAuthError("cloud login response missing token")
    expires_at = _parse_expiry(body.get("expires_at"))
    log.info("cloud login succeeded expires_at=%s", expires_at.isoformat())
    return token, expires_at

