"""Runtime context shared with services after startup initialization succeeds (Docs/03 §9)."""
from dataclasses import dataclass, field
from datetime import datetime

from security.settings_manager import AgentSettings


@dataclass(frozen=True)
class RuntimeContext:
    """Decrypted configuration and, if logged in, the cloud token for application services."""

    settings: AgentSettings
    # All three are None when the cloud login failed.
    token: str | None = field(repr=False)
    token_expires_at: datetime | None
    client_id: str | None  # issued by Dentellix cloud on login


_context: RuntimeContext | None = None


def set_context(context: RuntimeContext) -> None:
    global _context
    _context = context


def get_context() -> RuntimeContext:
    if _context is None:
        raise RuntimeError("Runtime context has not been initialized")
    return _context


def clear_context() -> None:
    global _context
    _context = None
