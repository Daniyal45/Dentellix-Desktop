"""Local SQLite models (Docs/02 §3.3) and OpenDental read schemas."""
from datetime import date, datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, ClassVar, Optional

from pydantic import NaiveDatetime
from sqlalchemy import Table
from sqlmodel import AutoString, Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# SQLite base — inherit for every local table
# ---------------------------------------------------------------------------

class SQLiteBase(SQLModel):
    """Shared columns for every SQLite table: audit timestamps (UTC). Each table declares its own PK."""

    CreatedAt: datetime = Field(default_factory=utcnow)
    UpdatedAt: datetime = Field(default_factory=utcnow)
    ClientId: Optional[str] = Field(default=None, index=True)  # issued by Dentellix cloud on login
    LastSync: Optional[datetime] = None

    if TYPE_CHECKING:
        __table__: ClassVar[Table]  # SQLAlchemy adds it to table=True models; SQLModel does not declare it


# ---------------------------------------------------------------------------
# OpenDental read schemas, also the local copies (od_* tables) kept by mirror_service.
# These fields are the only OpenDental columns read; removing one stops syncing it.
# New fields must be Optional; rows copied earlier get their value on the next full pass.
# OpenDental times are clinic-local with no timezone, hence NaiveDatetime.
# Enum fields use AutoString so SQLite stores the value ("Male"), not the name ("MALE").
# ---------------------------------------------------------------------------

class ODMirrorBase(SQLiteBase):
    DeletedAt: Optional[datetime] = None  # set when the row disappears from OpenDental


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


class ODPatient(ODMirrorBase, table=True):
    """One row from the OpenDental `patient` table as returned by get_patients()."""

    __tablename__ = "od_patient"  # type: ignore[assignment]

    PatNum: int = Field(primary_key=True)
    FName: Optional[str] = None
    LName: Optional[str] = None
    SSN: Optional[str] = None
    State: Optional[str] = None
    Gender: ODGender = Field(sa_type=AutoString)
    Birthdate: Optional[date] = None
    PatientStatus: ODPatientStatus = Field(sa_type=AutoString)
    Address: Optional[str] = None
    Zip: Optional[str] = None
    ClinicNum: int
    DateTStamp: Optional[NaiveDatetime] = None
    HmPhone: Optional[str] = None
    WkPhone: Optional[str] = None
    Email: Optional[str] = None


class ODClinic(ODMirrorBase, table=True):
    """One row from the OpenDental `clinic` table as returned by get_clinics()."""

    __tablename__ = "od_clinic"  # type: ignore[assignment]

    ClinicNum: int = Field(primary_key=True)
    Address: Optional[str] = None
    State: Optional[str] = None
    Zip: Optional[str] = None
    City: Optional[str] = None
    Phone: Optional[str] = None
    EmailAddressNum: int = 0
    InsBillingProv: int = 0  # ProvNum
    DefaultProv: int = 0  # ProvNum
    BillingAddress: str = ""
    BillingAddress2: str = ""
    BillingCity: str = ""
    BillingState: str = ""
    BillingZip: str = ""
    PayToAddress: str = ""
    PayToAddress2: str = ""
    PayToCity: str = ""
    PayToState: str = ""
    PayToZip: str = ""
    ExternalID: int = 0
    Region: int = 0  # DefNum


class ODAppointment(ODMirrorBase, table=True):
    """One row from the OpenDental `appointment` table as returned by get_appointments()."""

    __tablename__ = "od_appointment"  # type: ignore[assignment]

    AptNum: int = Field(primary_key=True)
    PatNum: int
    AptDateTime: Optional[NaiveDatetime] = None  # NULL when unscheduled
    AptStatus: int  # OpenDental ApptStatus enum (1 = Scheduled)
    ProvNum: int
    ClinicNum: int
    InsPlan1: int  # PlanNum, 0 when none
    InsPlan2: int
    DateTStamp: Optional[NaiveDatetime] = None


class ODRelationship(str, Enum):
    SELF = "Self"
    SPOUSE = "Spouse"
    CHILD = "Child"
    EMPLOYEE = "Employee"
    HANDICAP_DEP = "HandicapDep"
    SIGNIF_OTHER = "SignifOther"
    INJURED_PLAINTIFF = "InjuredPlaintiff"
    LIFE_PARTNER = "LifePartner"
    DEPENDENT = "Dependent"
    UNKNOWN = "Unknown"


class ODOrdinal(str, Enum):
    PRIMARY = "Primary insurance"
    SECONDARY = "Secondary insurance"
    TERTIARY = "Tertiary insurance"
    NOT_USED = "Not Used"


class ODPatPlan(ODMirrorBase, table=True):
    """One row from the OpenDental `patplan` table as returned by get_patplans()."""

    __tablename__ = "od_patplan"  # type: ignore[assignment]

    PatPlanNum: int = Field(primary_key=True)
    PatNum: int
    InsSubNum: int
    PatID: Optional[str] = None
    Relationship: ODRelationship = Field(sa_type=AutoString)
    SecDateTEdit: Optional[NaiveDatetime] = None
    SecDateTEntry: Optional[NaiveDatetime] = None
    Ordinal: ODOrdinal = Field(sa_type=AutoString)


class ODCarrier(ODMirrorBase, table=True):
    """One row from the OpenDental `carrier` table as returned by get_carriers()."""

    __tablename__ = "od_carrier"  # type: ignore[assignment]

    CarrierNum: int = Field(primary_key=True)
    CarrierName: str = ""
    Address: str = ""
    City: str = ""
    State: str = ""
    Zip: str = ""
    Phone: str = ""
    SecDateEntry: Optional[date] = None
    SecDateTEdit: Optional[NaiveDatetime] = None
    ElectID: str = ""


class ODProvider(ODMirrorBase, table=True):
    """One row from the OpenDental `provider` table as returned by get_providers()."""

    __tablename__ = "od_provider"  # type: ignore[assignment]

    ProvNum: int = Field(primary_key=True)
    Abbr: Optional[str] = None
    LName: Optional[str] = None
    FName: Optional[str] = None
    NationalProvID: Optional[str] = None  # NPI
    StateLicense: Optional[str] = None
    SSN: Optional[str] = None
    Specialty: int = 0  # DefNum
    ProvStatus: int = 0  # OpenDental ProviderStatus enum (0 = Active, 1 = Deleted)
    DateTStamp: Optional[NaiveDatetime] = None


class ODInsSub(ODMirrorBase, table=True):
    """One row from the OpenDental `inssub` table as returned by get_inssubs()."""

    __tablename__ = "od_inssub"  # type: ignore[assignment]

    InsSubNum: int = Field(primary_key=True)
    PlanNum: int  # insplan.PlanNum
    Subscriber: int  # patient.PatNum
    DateEffective: Optional[date] = None
    DateTerm: Optional[date] = None
    ReleaseInfo: bool = False
    AssignBen: bool = False
    SubscriberID: str = ""
    BenefitNotes: str = ""
    SubscNote: str = ""
    SecUserNumEntry: int = 0  # userod.UserNum
    SecDateEntry: Optional[date] = None
    SecDateTEdit: Optional[NaiveDatetime] = None
    SecurityHash: str = ""


class ODInsPlan(ODMirrorBase, table=True):
    """One row from the OpenDental `insplan` table as returned by get_insplans()."""

    __tablename__ = "od_insplan"  # type: ignore[assignment]

    PlanNum: int = Field(primary_key=True)
    CarrierNum: int  # carrier.CarrierNum
    GroupNum: Optional[str] = None  # nullable in MySQL
    GroupName: Optional[str] = None
    PlanType: Optional[str] = None  # '' = Category %, 'p' = PPO, 'f' = Flat copay, 'c' = Capitation
    CobRule: int = 0  # 0 = Basic, 1 = Standard, 2 = CarveOut, 3 = SecondaryMedicaid
    MonthRenew: int = 0  # 0 = calendar year, else month 1-12
    EmployerNum: int = 0  # employer.EmployerNum, 0 when none
    FilingCode: int = 0  # insfilingcode.InsFilingCodeNum
    PlanNote: str = ""
    SecDateEntry: Optional[date] = None
    SecDateTEdit: Optional[NaiveDatetime] = None


class ODInsFilingCode(ODMirrorBase, table=True):
    """One row from the OpenDental `insfilingcode` table."""

    __tablename__ = "od_insfilingcode"  # type: ignore[assignment]

    InsFilingCodeNum: int = Field(primary_key=True)
    Descript: Optional[str] = None  # nullable in MySQL
    EclaimCode: Optional[str] = None
    ItemOrder: Optional[int] = None
    GroupType: int = 0  # DefNum
    ExcludeOtherCoverageOnPriClaims: bool = False


class ODInsFilingCodeSubtype(ODMirrorBase, table=True):
    """One row from the OpenDental `insfilingcodesubtype` table."""

    __tablename__ = "od_insfilingcodesubtype"  # type: ignore[assignment]

    InsFilingCodeSubtypeNum: int = Field(primary_key=True)
    InsFilingCodeNum: int  # insfilingcode.InsFilingCodeNum
    Descript: Optional[str] = None


class ChunkStatus(str, Enum):
    UNPROCESSED = "UNPROCESSED"
    SUBMITTED = "SUBMITTED"
    POLLING = "POLLING"
    READY_TO_FETCH = "READY_TO_FETCH"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class EligibilityChunk(SQLiteBase, table=True):
    """One chunk = all appointments of one appointment date (bulk send date-wise)."""

    Id: Optional[int] = Field(default=None, primary_key=True)
    IdempotencyKey: str = Field(unique=True, index=True)  # "appt-date:YYYY-MM-DD"
    Status: ChunkStatus = Field(default=ChunkStatus.UNPROCESSED, index=True)
    PayloadJson: str
    TransactionId: str | None = Field(default=None, index=True)
    SyncId: str | None = Field(default=None, index=True)
    RetryCount: int = 0
    ErrorCode: str | None = None


class AgentSettingsRow(SQLiteBase, table=True):
    """Single-row settings table; sensitive columns hold encrypted ciphertext."""

    __tablename__ = "settings"  # type: ignore[assignment]

    Id: Optional[int] = Field(default=None, primary_key=True)
    DbHost: str = "127.0.0.1"
    DbName: str
    DbUser: str
    DbPassword: str  # encrypted
    DbPort: int = 3306
    ClientKey: str  # encrypted
    UserEmail: str
    UserPassword: str  # encrypted
    BaseUrl: str


class MirrorState(SQLiteBase, table=True):
    """Sync progress of one OpenDental table. Times are MySQL server time, never the agent's clock."""

    __tablename__ = "mirror_state"  # type: ignore[assignment]

    TableName: str = Field(primary_key=True)
    Watermark: Optional[NaiveDatetime] = None  # start of the last finished pass
    LastFullPass: Optional[NaiveDatetime] = None
    PassStartedAt: Optional[NaiveDatetime] = None  # NULL when no pass is in progress
    Cursor: int = 0  # last primary key done in the current pass


class ClientSession(SQLiteBase, table=True):
    """Latest cloud JWT session (Docs/03 §8). SQLite stores strings, effectively TEXT."""

    __tablename__ = "sessions"  # type: ignore[assignment]

    Id: Optional[int] = Field(default=None, primary_key=True)
    ExpiresAt: datetime
    Token: str
