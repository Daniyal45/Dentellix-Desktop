"""Read access to the OpenDental database. Payload keys mirror OpenDental column names."""
import logging
from datetime import date, timedelta

import aiomysql

from db.models import ODAppointment, ODPatient

log = logging.getLogger(__name__)

PAGE_SIZE = 50

_GET_PATIENTS_SQL = """
    SELECT
        PatNum, FName, LName, SSN, State,
        CASE
            WHEN Gender = 0 THEN 'Male'
            WHEN Gender = 1 THEN 'Female'
            ELSE 'Unknown'
        END AS Gender,
        Birthdate,
        CASE
            WHEN PatStatus = 0 THEN 'Patient'
            WHEN PatStatus = 1 THEN 'NonPatient'
            WHEN PatStatus = 2 THEN 'Inactive'
            WHEN PatStatus = 3 THEN 'Archived'
            WHEN PatStatus = 4 THEN 'Deleted'
            WHEN PatStatus = 5 THEN 'Deceased'
            WHEN PatStatus = 6 THEN 'Prospective'
            ELSE 'Unknown'
        END AS PatientStatus
    FROM patient
    WHERE PatNum > %s
    ORDER BY PatNum
    LIMIT %s
"""


async def get_patients(
    conn: aiomysql.Connection,
    after_patnum: int = 0,
) -> list[ODPatient]:
    """Fetch one page of patients after `after_patnum` (pass last row's PatNum to paginate)."""
    async with conn.cursor(aiomysql.DictCursor) as cursor:
        await cursor.execute(_GET_PATIENTS_SQL, (after_patnum, PAGE_SIZE))
        rows = await cursor.fetchall()
    log.debug("get_patients after=%d returned %d rows", after_patnum, len(rows))
    return [ODPatient(**row) for row in rows]


# Keyset pagination on the PK: no OFFSET scan, and the join is a PK lookup per row.
_GET_APPOINTMENTS_SQL = """
    SELECT ap.AptNum, ap.PatNum, pt.FName, pt.LName, ap.AptDateTime
    FROM appointment AS ap
    LEFT JOIN patient AS pt ON pt.PatNum = ap.PatNum
    WHERE ap.AptNum > %s
    ORDER BY ap.AptNum
    LIMIT %s
"""


async def get_appointments(
    conn: aiomysql.Connection,
    after_aptnum: int = 0,
) -> list[ODAppointment]:
    """Fetch one page of appointments after `after_aptnum` (pass last row's AptNum to paginate)."""
    async with conn.cursor(aiomysql.DictCursor) as cursor:
        await cursor.execute(_GET_APPOINTMENTS_SQL, (after_aptnum, PAGE_SIZE))
        rows = await cursor.fetchall()
    log.debug("get_appointments after=%d returned %d rows", after_aptnum, len(rows))
    return [ODAppointment(**row) for row in rows]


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
            "subscriber": _person(p),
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
            "patient": _person(r),
            "provider": {
                "ProvNum": r["ProvNum"],
                "FName": r["ProvFName"],
                "LName": r["ProvLName"],
                "NPI": r["NationalProvID"],
            },
            "plans": plans.get(r["PatNum"], []),
            "procedures": procedures.get(r["AptNum"], []),
        })
    return by_day
