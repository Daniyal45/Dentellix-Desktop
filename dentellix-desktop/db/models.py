"""Local SQLite models (Docs/02 §3.3) and OpenDental read schemas."""
from datetime import date, datetime, timezone
from enum import Enum
from typing import Optional

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# SQLite base — inherit for every local table
# ---------------------------------------------------------------------------

class SQLiteBase(SQLModel):
    """Shared columns for every SQLite table: auto PK + audit timestamps (UTC)."""

    id: Optional[int] = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


# ---------------------------------------------------------------------------
# OpenDental read schemas (not SQLite tables — `table` defaults to False)
# ---------------------------------------------------------------------------

class ODGender(str, Enum):
    MALE = "Male"
    FEMALE = "Female"
    UNKNOWN = "Unknown"


class ODPatientStatus(str, Enum):
    PATIENT = "Patient"
    NON_PATIENT = "NonPatient"
    INACTIVE = "Inactive"
    ARCHIVED = "Archived"
    DELETED = "Deleted"
    DECEASED = "Deceased"
    PROSPECTIVE = "Prospective"
    UNKNOWN = "Unknown"


class ODPatient(SQLModel):
    """One row from the OpenDental `patient` table as returned by get_patients()."""

    PatNum: int
    FName: str
    LName: str
    SSN: str = ""
    State: str = ""
    Gender: ODGender
    Birthdate: Optional[date] = None
    PatientStatus: ODPatientStatus


class ODAppointment(SQLModel):
    """One row from `appointment` joined to `patient`, as returned by get_appointments()."""

    AptNum: int
    PatNum: int
    FName: Optional[str] = None  # NULL when the patient row is missing (LEFT JOIN)
    LName: Optional[str] = None
    AptDateTime: datetime


class ChunkStatus(str, Enum):
    UNPROCESSED = "UNPROCESSED"
    SUBMITTED = "SUBMITTED"
    POLLING = "POLLING"
    READY_TO_FETCH = "READY_TO_FETCH"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class EligibilityChunk(SQLiteBase, table=True):
    """One chunk = all appointments of one appointment date (bulk send date-wise)."""

    idempotency_key: str = Field(unique=True, index=True)  # "appt-date:YYYY-MM-DD"
    status: ChunkStatus = Field(default=ChunkStatus.UNPROCESSED, index=True)
    payload_json: str
    transaction_id: str | None = Field(default=None, index=True)
    sync_id: str | None = Field(default=None, index=True)
    retry_count: int = 0
    error_code: str | None = None


class AgentSettingsRow(SQLiteBase, table=True):
    """Single-row settings table; sensitive columns hold encrypted ciphertext."""

    __tablename__ = "settings"  # type: ignore[assignment]

    db_host: str = "127.0.0.1"
    db_name: str
    db_user: str
    db_password: str  # encrypted
    db_port: int = 3306
    client_key: str  # encrypted
    user_email: str
    user_password: str  # encrypted
    base_url: str


class ClientSession(SQLiteBase, table=True):
    """Latest cloud JWT session (Docs/03 §8). SQLite stores strings, effectively TEXT."""

    __tablename__ = "sessions"  # type: ignore[assignment]

    expires_at: datetime
    token: str
