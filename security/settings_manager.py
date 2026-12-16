"""Persistent settings management backed by local SQLite (replaces settings.xml).

Handles interactive first-time initialization, reuse/change prompts on later startups,
and encryption of sensitive values via ``security.crypto``.
"""
import getpass
import logging
import os
import sys
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlparse

from db.models import AgentSettingsRow, utcnow
from db.repositories import settings_repo
from security.crypto import DecryptionError, EncryptionError, decrypt, encrypt

log = logging.getLogger(__name__)

AskFn = Callable[[str], str]

BANNER = ">> DentalXChange Client Started ✓"
REUSE_PROMPT = ">> Do you wish continue with the same config as previous session? Y/N"

DB_HOST_PROMPT = "DB IP address [127.0.0.1]: "
DB_NAME_PROMPT = "DB name (case sensitive): "
DB_USER_PROMPT = "DB login user: "
DB_PASSWORD_PROMPT = "DB login password: "
DB_PORT_PROMPT = "DB port [3306]: "
CLIENT_KEY_PROMPT = "Client key: "
USER_EMAIL_PROMPT = "Account email: "
USER_PASSWORD_PROMPT = "Account password: "
BASE_URL_PROMPT = "FastAPI Base URL: "
PORT_ERROR = "  Port must be an integer between 1 and 65535."
REQUIRED_ERROR = "  This field is required."
BASE_URL_ERROR = "  Base URL must start with http:// or https://."


class SettingsError(Exception):
    """Raised when settings cannot be loaded or persisted."""


@dataclass(frozen=True)
class AgentSettings:
    """Decrypted application settings held in memory after startup."""

    db_host: str
    db_name: str
    db_user: str
    db_password: str = field(repr=False)
    db_port: int
    client_key: str = field(repr=False)
    user_email: str
    user_password: str = field(repr=False)
    base_url: str

    def __post_init__(self) -> None:
        if not 1 <= self.db_port <= 65535:
            raise ValueError("db_port must be between 1 and 65535")


def print_banner() -> None:
    try:
        print(BANNER)
    except UnicodeEncodeError:
        print(">> DentalXChange Client Started [OK]")


def masked_input(prompt: str) -> str:
    """Read a secret, echoing ``*`` per character on an interactive Windows console."""
    has_console = (
        os.name == "nt"
        and sys.stdin is not None
        and sys.stdout is not None
        and sys.stdin.isatty()
        and sys.stdout.isatty()
    )
    if not has_console:
        return getpass.getpass(prompt)

    import msvcrt

    sys.stdout.write(prompt)
    sys.stdout.flush()
    chars: list[str] = []
    try:
        while True:
            ch = msvcrt.getwch()
            if ch in ("\r", "\n"):
                break
            if ch == "\x03":
                raise KeyboardInterrupt
            if ch == "\x1a":
                raise EOFError
            if ch in ("\x08", "\x7f"):
                if chars:
                    chars.pop()
                    sys.stdout.write("\b \b")
                    sys.stdout.flush()
                continue
            if ch in ("\x00", "\xe0"):
                msvcrt.getwch()
                continue
            if not ch.isprintable():
                continue
            chars.append(ch)
            sys.stdout.write("*")
            sys.stdout.flush()
    finally:
        sys.stdout.write("\n")
        sys.stdout.flush()
    return "".join(chars)


def _prompt_text(label: str, ask: AskFn, *, secret: bool = False) -> str:
    while True:
        raw = ask(label)
        if not isinstance(raw, str) or not raw.strip():
            print(REQUIRED_ERROR)
            continue
        return raw if secret else raw.strip()


def _prompt_port(ask: AskFn) -> int:
    while True:
        raw = ask(DB_PORT_PROMPT).strip()
        if not raw:
            return 3306
        try:
            port = int(raw)
        except ValueError:
            print(PORT_ERROR)
            continue
        if not 1 <= port <= 65535:
            print(PORT_ERROR)
            continue
        return port


def _prompt_host(ask: AskFn) -> str:
    raw = ask(DB_HOST_PROMPT).strip()
    return raw or "127.0.0.1"


def _prompt_base_url(ask: AskFn) -> str:
    while True:
        value = _prompt_text(BASE_URL_PROMPT, ask).rstrip("/")
        parsed = urlparse(value)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return value
        print(BASE_URL_ERROR)


def collect_settings(ask: AskFn = input, ask_secret: AskFn = masked_input) -> AgentSettings:
    """Prompt for every setting; sensitive values use ``ask_secret``."""
    db_host = _prompt_host(ask)
    db_name = _prompt_text(DB_NAME_PROMPT, ask)
    db_user = _prompt_text(DB_USER_PROMPT, ask)
    db_password = _prompt_text(DB_PASSWORD_PROMPT, ask_secret, secret=True)
    db_port = _prompt_port(ask)
    client_key = _prompt_text(CLIENT_KEY_PROMPT, ask_secret, secret=True)
    user_email = _prompt_text(USER_EMAIL_PROMPT, ask)
    user_password = _prompt_text(USER_PASSWORD_PROMPT, ask_secret, secret=True)
    base_url = _prompt_base_url(ask)
    return AgentSettings(
        db_host=db_host,
        db_name=db_name,
        db_user=db_user,
        db_password=db_password,
        db_port=db_port,
        client_key=client_key,
        user_email=user_email,
        user_password=user_password,
        base_url=base_url,
    )


def _encrypt_setting(plaintext: str, label: str) -> str:
    try:
        return encrypt(plaintext)
    except EncryptionError as exc:
        raise SettingsError(f"could not encrypt setting: {label}") from exc


def _decrypt_setting(ciphertext: str, label: str) -> str:
    try:
        plaintext = decrypt(ciphertext)
    except DecryptionError as exc:
        raise SettingsError(f"could not decrypt setting: {label}") from exc
    if not plaintext:
        raise SettingsError(f"decrypted setting is empty: {label}")
    return plaintext


def save_settings(settings: AgentSettings) -> None:
    """Encrypt sensitive fields and upsert into the settings table."""
    try:
        row = AgentSettingsRow(
            db_host=settings.db_host,
            db_name=settings.db_name,
            db_user=settings.db_user,
            db_password=_encrypt_setting(settings.db_password, "db_password"),
            db_port=settings.db_port,
            client_key=_encrypt_setting(settings.client_key, "client_key"),
            user_email=settings.user_email,
            user_password=_encrypt_setting(settings.user_password, "user_password"),
            base_url=settings.base_url,
            updated_at=utcnow(),
        )
        settings_repo.upsert(row)
    except SettingsError:
        raise
    except Exception as exc:
        raise SettingsError("failed to save settings") from exc


def load_settings() -> AgentSettings | None:
    """Return decrypted settings from SQLite, or None if no row exists."""
    try:
        row = settings_repo.fetch()
    except Exception as exc:
        raise SettingsError("failed to read settings from database") from exc
    if row is None:
        return None
    return AgentSettings(
        db_host=row.db_host,
        db_name=row.db_name,
        db_user=row.db_user,
        db_password=_decrypt_setting(row.db_password, "db_password"),
        db_port=row.db_port,
        client_key=_decrypt_setting(row.client_key, "client_key"),
        user_email=row.user_email,
        user_password=_decrypt_setting(row.user_password, "user_password"),
        base_url=row.base_url,
    )


def _confirm_reuse(ask: AskFn) -> bool:
    while True:
        answer = ask(f"{REUSE_PROMPT} ")
        if isinstance(answer, str):
            normalized = answer.strip().lower()
            if normalized == "y":
                return True
            if normalized == "n":
                return False
        print("Please answer Y or N.")


def ensure_settings(ask: AskFn = input, ask_secret: AskFn = masked_input) -> AgentSettings:
    """Load existing settings or collect new ones; never returns partial configuration."""
    try:
        existing = load_settings()
    except SettingsError as exc:
        log.warning("existing settings are unusable (%s); re-collecting", exc)
        print(f"Existing settings are unusable: {exc}")
        existing = None

    if existing is not None:
        if _confirm_reuse(ask):
            log.info("using existing settings")
            return existing

    settings = collect_settings(ask, ask_secret)
    save_settings(settings)
    log.info("saved settings to database")
    return settings
