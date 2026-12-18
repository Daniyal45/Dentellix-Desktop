"""Runtime paths and settings (Docs/02 §7, Docs/03 §2).

Runtime data lives under the application directory: the ``desktop-agent`` project root in
development and the directory containing the executable when packaged with PyInstaller.
"""
import json
import os
import sys
from dataclasses import dataclass, fields
from pathlib import Path


def _install_dir() -> Path:
    if env := os.environ.get("DXAGENT_HOME"):  # dev/test override
        return Path(env)
    if getattr(sys, "frozen", False):  # packaged main.exe
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


APP_DIR = _install_dir()
INSTALL_DIR = APP_DIR  # backwards-compatible alias
DATA_DIR = APP_DIR / "data"
LOGS_DIR = APP_DIR / "logs"
SQLITE_PATH = DATA_DIR / "client.db"
# Optional runtime tuning overrides (existing phase-1 behaviour); defaults apply when absent.
TUNING_PATH = APP_DIR / "config" / "settings.json"

# Shared symmetric key used for both Fernet field-encryption (settings.xml secrets)
# and SQLCipher database encryption. Must match the cloud server's Fernet key.
# Override via DXAGENT_ENCRYPTION_KEY env var before shipping to production.
ENCRYPTION_KEY = os.environ.get("DXAGENT_ENCRYPTION_KEY", "urta.T33tar_")


@dataclass(frozen=True)
class Settings:
    extract_interval_seconds: int = 900
    lookahead_days: int = 3  # shortcut: placeholder window until eligibility criteria are decided
    mirror_interval_seconds: int = 1800  # from the end of one OpenDental copy cycle to the next
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        if not isinstance(self.extract_interval_seconds, int) or self.extract_interval_seconds <= 0:
            raise ValueError("extract_interval_seconds must be a positive integer")
        if not isinstance(self.mirror_interval_seconds, int) or self.mirror_interval_seconds <= 0:
            raise ValueError("mirror_interval_seconds must be a positive integer")
        if not isinstance(self.lookahead_days, int) or self.lookahead_days < 0:
            raise ValueError("lookahead_days must be a non-negative integer")


def ensure_runtime_dirs() -> None:
    """Create mutable runtime directories (``data/`` and ``logs/``) if missing."""
    for d in (DATA_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    """Create runtime dirs and load optional config/settings.json over the defaults."""
    ensure_runtime_dirs()
    if not TUNING_PATH.exists():
        return Settings()
    data = json.loads(TUNING_PATH.read_text(encoding="utf-8"))
    unknown = set(data) - {f.name for f in fields(Settings)}
    if unknown:
        raise ValueError(f"Unknown settings in {TUNING_PATH}: {sorted(unknown)}")
    return Settings(**data)
