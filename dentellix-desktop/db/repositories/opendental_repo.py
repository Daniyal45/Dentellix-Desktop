"""Read access to the OpenDental database. Payload keys mirror OpenDental column names.

OpenDental uses MyISAM: every SELECT blocks its writers, so reads are short primary-key pages.
"""
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum

import aiomysql
from sqlalchemy import Date

from db.models import (
    ODAppointment, ODCarrier, ODClinic, ODGender, ODInsFilingCode, ODInsFilingCodeSubtype, ODInsPlan,
    ODInsSub, ODMirrorBase, ODOrdinal, ODPatient, ODPatientStatus, ODPatPlan, ODProvider, ODRelationship,
)

log = logging.getLogger(__name__)

PAGE_SIZE = 50
WINDOW = 2000  # rows per sync query; lower it if a clinic's agent.log shows slow OpenDental queries


def _case(column: str, enum: type[Enum], first: int = 0) -> str:
    """Map OpenDental codes first, first+1, ... to the enum's values in order; the last member is the ELSE."""
    *known, other = enum
    whens = " ".join(f"WHEN {column} = {code} THEN '{m.value}'" for code, m in enumerate(known, first))
    return f"CASE {whens} ELSE '{other.value}' END"


@dataclass(frozen=True)
class ODTable:
    """An OpenDental table and the model whose fields are the only columns read from it."""

    name: str
    model: type[ODMirrorBase]
    changed: tuple[str, ...] = ()  # columns that move when a row changes; empty = read every row each cycle
    exprs: dict[str, str] = field(default_factory=dict)  # field -> SQL, where the raw value needs mapping
    sources: dict[str, str] = field(default_factory=dict)  # field -> OpenDental column, where names differ

    @property
    def pk(self) -> str:
        return self.model.__table__.primary_key.columns[0].name

    @property
    def columns(self) -> list[str]:
        return [c.name for c in self.model.__table__.columns if c.name not in ODMirrorBase.model_fields]

    @property
    def source_columns(self) -> set[str]:
        return {self.sources.get(c, c) for c in self.columns}

    @property
    def select(self) -> str:
        return "SELECT " + ", ".join(f"{self.exprs.get(c, c)} AS {c}" for c in self.columns) + f" FROM {self.name}"

    @property
    def changed_filter(self) -> str:
        # DATE(): a day-level column compared with a time of day would miss rows entered later that day.
        return " OR ".join(
            f"{c} >= DATE(%(since)s)" if isinstance(self.model.__table__.columns[c].type, Date)
            else f"{c} >= %(since)s"
            for c in self.changed
        )


PATIENT = ODTable(
    "patient", ODPatient, ("DateTStamp",),
    exprs={"Gender": _case("Gender", ODGender), "PatientStatus": _case("PatStatus", ODPatientStatus)},
    sources={"PatientStatus": "PatStatus"},
)
APPOINTMENT = ODTable("appointment", ODAppointment, ("DateTStamp",))
PROVIDER = ODTable("provider", ODProvider, ("DateTStamp",))
PATPLAN = ODTable(
    "patplan", ODPatPlan, ("SecDateTEdit", "SecDateTEntry"),
    exprs={"Relationship": _case("Relationship", ODRelationship), "Ordinal": _case("Ordinal", ODOrdinal, first=1)},
)
CARRIER = ODTable("carrier", ODCarrier, ("SecDateTEdit", "SecDateEntry"))
INSSUB = ODTable("inssub", ODInsSub, ("SecDateTEdit", "SecDateEntry"))
INSPLAN = ODTable("insplan", ODInsPlan, ("SecDateTEdit", "SecDateEntry"))
CLINIC = ODTable("clinic", ODClinic)
INSFILINGCODE = ODTable("insfilingcode", ODInsFilingCode)
INSFILINGCODESUBTYPE = ODTable("insfilingcodesubtype", ODInsFilingCodeSubtype)

OD_TABLES = (
    PATIENT, APPOINTMENT, PROVIDER, PATPLAN, CARRIER, INSSUB, INSPLAN, CLINIC, INSFILINGCODE, INSFILINGCODESUBTYPE,
)


async def _fetch_all(
    conn: aiomysql.Connection, sql: str, params=None, cursor_class: type[aiomysql.Cursor] = aiomysql.DictCursor,
):
    async with conn.cursor(cursor_class) as cursor:
        await cursor.execute(sql, params)
        return await cursor.fetchall()


async def server_now(conn: aiomysql.Connection) -> datetime:
    [(now,)] = await _fetch_all(conn, "SELECT NOW()", cursor_class=aiomysql.Cursor)
    return now


async def missing_columns(conn: aiomysql.Connection) -> dict[str, list[str]]:
    """OpenDental columns the models need but this database lacks, by table. MySQL names ignore case."""
    rows = await _fetch_all(
        conn,
        "SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS"
        f" WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN ({', '.join(['%s'] * len(OD_TABLES))})",
        [t.name for t in OD_TABLES],
        aiomysql.Cursor,
    )
    have = {(table.lower(), column.lower()) for table, column in rows}
    missing = {t.name: sorted(c for c in t.source_columns if (t.name, c.lower()) not in have) for t in OD_TABLES}
    return {name: columns for name, columns in missing.items() if columns}


async def fetch_keys(conn: aiomysql.Connection, t: ODTable, after: int) -> list[int]:
    """The next WINDOW primary keys after `after`. Reads only the primary-key index."""
    rows = await _fetch_all(
        conn, f"SELECT {t.pk} FROM {t.name} WHERE {t.pk} > %s ORDER BY {t.pk} LIMIT %s", (after, WINDOW),
        aiomysql.Cursor,
    )
    return [pk for (pk,) in rows]


async def fetch_window(
    conn: aiomysql.Connection, t: ODTable, lo: int, hi: int, since: datetime | None,
) -> list[dict]:
    """Rows with lo < key <= hi, only those changed since `since` when it is given."""
    sql = f"{t.select} WHERE {t.pk} > %(lo)s AND {t.pk} <= %(hi)s"
    if since is not None:
        sql += f" AND ({t.changed_filter})"
    return await _fetch_all(conn, sql, {"lo": lo, "hi": hi, "since": since})


async def _get_page(conn: aiomysql.Connection, t: ODTable, after: int) -> list:
    """One validated page of rows after key `after` (pass the last row's key to paginate)."""
    rows = await _fetch_all(conn, f"{t.select} WHERE {t.pk} > %s ORDER BY {t.pk} LIMIT %s", (after, PAGE_SIZE))
    log.debug("page table=%s after=%d rows=%d", t.name, after, len(rows))
    return [t.model.model_validate(row) for row in rows]


async def get_patients(conn: aiomysql.Connection, after_patnum: int = 0) -> list[ODPatient]:
    return await _get_page(conn, PATIENT, after_patnum)


async def get_clinics(conn: aiomysql.Connection, after_clinicnum: int = 0) -> list[ODClinic]:
    return await _get_page(conn, CLINIC, after_clinicnum)


async def get_appointments(conn: aiomysql.Connection, after_aptnum: int = 0) -> list[ODAppointment]:
    return await _get_page(conn, APPOINTMENT, after_aptnum)


async def get_patplans(conn: aiomysql.Connection, after_patplannum: int = 0) -> list[ODPatPlan]:
    return await _get_page(conn, PATPLAN, after_patplannum)


async def get_carriers(conn: aiomysql.Connection, after_carriernum: int = 0) -> list[ODCarrier]:
    return await _get_page(conn, CARRIER, after_carriernum)


async def get_providers(conn: aiomysql.Connection, after_provnum: int = 0) -> list[ODProvider]:
    return await _get_page(conn, PROVIDER, after_provnum)


async def get_inssubs(conn: aiomysql.Connection, after_inssubnum: int = 0) -> list[ODInsSub]:
    return await _get_page(conn, INSSUB, after_inssubnum)


async def get_insplans(conn: aiomysql.Connection, after_plannum: int = 0) -> list[ODInsPlan]:
    return await _get_page(conn, INSPLAN, after_plannum)


# Enum values: OpenDental ApptStatus 1 = Scheduled, ProcStat 6 = Deleted, Relat in order from 0.
_RELATIONSHIPS = (
    "Self", "Spouse", "Child", "Employee", "HandicapDep",
    "SignifOther", "InjuredPlaintiff", "LifePartner", "Dependent",
)

_SYNC_APPOINTMENTS_SQL = """
    SELECT ap.AptNum, ap.AptDateTime, ap.AptStatus,
        pt.PatNum, pt.FName, pt.LName, pt.Birthdate, pt.Gender,
        pr.ProvNum, pr.FName AS ProvFName, pr.LName AS ProvLName, pr.NationalProvID
    FROM appointment AS ap
    JOIN patient AS pt ON pt.PatNum = ap.PatNum
    LEFT JOIN provider AS pr ON pr.ProvNum = ap.ProvNum
    WHERE ap.AptStatus = 1 AND ap.AptDateTime >= %s AND ap.AptDateTime < %s
    ORDER BY ap.AptDateTime, ap.AptNum
"""

_SYNC_PLANS_SQL = """
    SELECT pp.PatNum AS InsuredPatNum, pp.Ordinal, pp.Relationship,
        ib.InsSubNum, ib.SubscriberID, ip.GroupNum, ca.CarrierName, ca.ElectID,
        sub.PatNum, sub.FName, sub.LName, sub.Birthdate, sub.Gender
    FROM patplan AS pp
    JOIN inssub AS ib ON ib.InsSubNum = pp.InsSubNum
    JOIN insplan AS ip ON ip.PlanNum = ib.PlanNum
    JOIN carrier AS ca ON ca.CarrierNum = ip.CarrierNum
    JOIN patient AS sub ON sub.PatNum = ib.Subscriber
    WHERE pp.PatNum IN (SELECT PatNum FROM appointment WHERE AptStatus = 1 AND AptDateTime >= %s AND AptDateTime < %s)
    ORDER BY pp.PatNum, pp.Ordinal, pp.PatPlanNum
"""

_SYNC_PROCEDURES_SQL = """
    SELECT pl.AptNum, pc.ProcCode
    FROM procedurelog AS pl
    JOIN procedurecode AS pc ON pc.CodeNum = pl.CodeNum
    WHERE pl.AptNum IN (SELECT AptNum FROM appointment WHERE AptStatus = 1 AND AptDateTime >= %s AND AptDateTime < %s) AND pl.ProcStatus <> 6
    ORDER BY pl.AptNum, pl.ProcNum
"""


def _person(row: dict) -> dict:
    return {
        "PatNum": row["PatNum"],
        "FName": row["FName"],
        "LName": row["LName"],
        "Birthdate": str(row["Birthdate"]),
        "Gender": row["Gender"],  # OpenDental: 0=Male, 1=Female, 2=Unknown
    }


async def fetch_appointments(conn: aiomysql.Connection, first: date, last: date) -> dict[date, list[dict]]:
    """Scheduled appointments (patient, provider, plans, procedures) for first..last, by date."""
    async with conn.cursor(aiomysql.DictCursor) as cursor:
        window = (first, last + timedelta(days=1))
        await cursor.execute(_SYNC_APPOINTMENTS_SQL, window)
        rows = await cursor.fetchall()
        if not rows:
            return {}
        await cursor.execute(_SYNC_PLANS_SQL, window)
        plan_rows = await cursor.fetchall()
        await cursor.execute(_SYNC_PROCEDURES_SQL, window)
        procedure_rows = await cursor.fetchall()

    plans: dict[int, list[dict]] = {}
    for p in plan_rows:
        relat = p["Relationship"]
        plans.setdefault(p["InsuredPatNum"], []).append({
            "Ordinal": p["Ordinal"],
            "InsSubNum": p["InsSubNum"],
            "SubscriberID": p["SubscriberID"],
            "GroupNum": p["GroupNum"],
            "CarrierName": p["CarrierName"],
            "ElectID": p["ElectID"],
            "Relationship": _RELATIONSHIPS[relat] if 0 <= relat < len(_RELATIONSHIPS) else "Unknown",
            "Subscriber": _person(p),
        })
    procedures: dict[int, list[dict]] = {}
    for p in procedure_rows:
        procedures.setdefault(p["AptNum"], []).append({"ProcCode": p["ProcCode"]})

    by_day: dict[date, list[dict]] = {}
    for r in rows:
        by_day.setdefault(r["AptDateTime"].date(), []).append({
            "AptNum": r["AptNum"],
            "AptDateTime": r["AptDateTime"].isoformat(),
            "AptStatus": r["AptStatus"],
            "Patient": _person(r),
            "Provider": {
                "ProvNum": r["ProvNum"],
                "FName": r["ProvFName"],
                "LName": r["ProvLName"],
                "NPI": r["NationalProvID"],
            },
            "Plans": plans.get(r["PatNum"], []),
            "Procedures": procedures.get(r["AptNum"], []),
        })
    return by_day
