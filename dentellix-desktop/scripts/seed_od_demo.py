"""Seed an OpenDental database with production-like rows for the tables Dentellix extracts
(db/models.py: clinic, provider, carrier, employer, insplan, insfilingcodesubtype, inssub,
patient, patplan, appointment) plus the procedurelog rows the eligibility sync reads.

    OD_DB_PASSWORD=... python scripts/seed_od_demo.py [--db demo] [--host 127.0.0.1] [--user root]

Codes follow the OpenDental 24.3 schema docs. Keys are auto-increment after the existing rows.
Refuses to run twice (looks for the seeded clinics). Phones use the fictional 555-01xx range and
emails use example.com, so OpenDental eServices can never text or mail a real person.
"""
import argparse
import os
import random
import re
import sys
import unicodedata
from datetime import date, datetime, time, timedelta

import pymysql

TODAY = date.today()
NOW = datetime.now().replace(microsecond=0)
rng = random.Random(20261218)

# OpenDental enums (OpenDentalDocumentation24-3.xml)
MALE, FEMALE, GENDER_OTHER = 0, 1, 3
PAT, NONPAT, INACTIVE, ARCHIVED, DELETED, DECEASED, PROSPECTIVE = 0, 1, 2, 3, 4, 5, 6
SINGLE, MARRIED, CHILD, WIDOWED, DIVORCED = 0, 1, 2, 3, 4                   # patient.Position
SELF, SPOUSE, CHILD_REL, HANDICAP_DEP, LIFE_PARTNER = 0, 1, 2, 4, 7        # patplan.Relationship
SCHEDULED, COMPLETE, UNSCHED_LIST, BROKEN, PLANNED = 1, 2, 3, 5, 6          # appointment.AptStatus
TP, C, D = 1, 2, 6                                                           # procedurelog.ProcStatus
DEF_REGIONS, DEF_GENERAL, DEF_HYGIENIST, DEF_ENDO = 39, 264, 265, 266        # DefCat 39 = Regions; 264-266 = specialties
BILL_STANDARD, BILL_INSURED, BILL_UNINSURED = 40, 313, 314
CONF_UNCONFIRMED, CONF_LEFT_MSG, CONF_CONFIRMED, CONF_TEXTED, CONF_ECONFIRM_SENT, CONF_OUT_THE_DOOR = 19, 20, 21, 255, 290, 326
FEE_OFFICE, FEE_PPO, FEE_COPAY, CLAIMFORM_ADA2024, ADMIN_USER = 53, 54, 56, 8, 1
FC = {"CI": 1, "PPO": 4, "Indemnity": 7, "MedicareRisk": 8, "DMO": 9, "FEP": 13, "Medicaid": 17}  # insfilingcode
MEDICAID_PLAN = 9  # existing demo plan on the "Medicaid" carrier
HOLIDAYS = {(12, 24), (12, 25), (12, 31), (1, 1), (1, 18), (2, 15)}

# Procedures by OpenDental trial code (demo has no CDT licence, so T-codes stand in for D-codes)
CODES = {
    "Ex": "T1356", "PA": "T1546", "Pano": "T1665", "4BWX": "T1698", "2BWX": "T1632", "Pro": "T3541",
    "Flo": "T1254", "ProCld": "T3543", "FloChld": "T1255", "Seal": "T3546", "SRP": "T9999",
    "BU": "T2345", "PFM": "T6531", "Ext": "T6357", "RCTMolar": "T7976",
    "C1": "T3512", "C2": "T3522", "C3": "T3532", "C1P": "T5823", "C2P": "T5833", "C3P": "T5843", "A2": "T4538",
}

CLINICS = [
    # key, description, abbr, address, address2, city, zip, region, billing (addr, city, zip) or None
    ("HV", "Relaxation Dental - Happy Valley", "HV", "12930 SE Sunnyside Rd", "Suite 200", "Happy Valley", "97086",
     "Portland Metro", ("PO Box 2290", "Happy Valley", "97086-2290")),
    ("PRL", "Relaxation Dental - Pearl District", "PRL", "1120 NW Couch St", "Suite 210", "Portland", "97209",
     "Portland Metro", ("PO Box 2290", "Happy Valley", "97086-2290")),
    ("SLM", "Relaxation Dental - Salem", "SLM", "3550 Liberty Rd S", "", "Salem", "97302", "Willamette Valley", None),
    ("GRS", "Relaxation Dental - Gresham (closed 2025)", "GRS", "1480 NE Division St", "", "Gresham", "97030",
     "Portland Metro", None),
]
CITIES = {
    "HV": [("Happy Valley", "97086"), ("Clackamas", "97015"), ("Damascus", "97089"), ("Milwaukie", "97222"), ("Gresham", "97080")],
    "PRL": [("Portland", "97209"), ("Portland", "97210"), ("Portland", "97232"), ("Beaverton", "97005"),
            ("Lake Oswego", "97034"), ("Tigard", "97223")],
    "SLM": [("Salem", "97302"), ("Salem", "97301"), ("Keizer", "97303"), ("Independence", "97351"), ("Woodburn", "97071")],
}
STREETS = ["SE Sunnyside Rd", "SE 172nd Ave", "SE King Rd", "NW Johnson St", "NE Broadway St", "SW Barbur Blvd",
           "SE Division St", "NE Alberta St", "SW Canyon Rd", "Commercial St SE", "Lancaster Dr NE", "State St",
           "Liberty Rd S", "SE Hawthorne Blvd", "SW Boones Ferry Rd", "NE Glisan St", "Center St NE", "SE Foster Rd",
           "NW 23rd Ave", "SW Murray Blvd", "SE Johnson Creek Blvd", "Orchard Heights Rd NW"]

PROVIDERS = [
    # key, abbr, first, last, MI, suffix, specialty, secondary(hyg), clinic, hidden, status, color
    ("NGUYEN", "DOC3", "Michael", "Nguyen", "T", "DDS", DEF_GENERAL, 0, "HV", 0, 0, -16744320),
    ("RAMAN", "DOC4", "Priya", "Raman", "", "DMD", DEF_GENERAL, 0, "PRL", 0, 0, -10185235),
    ("MENDOZA", "DOC5", "Carlos", "Mendoza", "A", "DDS", DEF_GENERAL, 0, "SLM", 0, 0, -2987746),
    ("OKAFOR", "ENDO1", "Daniel", "Okafor", "C", "DDS, MS", DEF_ENDO, 0, None, 0, 0, -7114533),
    ("CARTER", "HYG3", "Melissa", "Carter", "J", "RDH", DEF_HYGIENIST, 1, "HV", 0, 0, -3355393),
    ("MORALES", "HYG4", "Jessica", "Morales", "", "RDH", DEF_HYGIENIST, 1, "PRL", 0, 0, -13312),
    ("WHITFIELD", "HYG5", "Rachel", "Whitfield", "L", "RDH", DEF_HYGIENIST, 1, "SLM", 0, 0, -6632142),
    ("HALE", "DOC6", "Robert", "Hale", "W", "DDS", DEF_GENERAL, 0, "GRS", 1, 0, -8355712),  # retired, hidden
    ("LOCUM", "TEMP", "Locum", "Temp", "", "", DEF_GENERAL, 0, None, 1, 1, -1),              # ProvStatus 1 = Deleted
]
EXISTING_PROVIDERS = {"HV": ([1], [2]), "PRL": ([3], [4]), "SLM": ([], [])}  # demo's own dentists / hygienists

CARRIERS = [
    # key, name, address, city, state, zip, ElectID (payer ID), NoSendElect, sub-id prefix, sub-id digits
    ("METLIFE", "MetLife", "PO Box 981282", "El Paso", "TX", "79998-1282", "65978", 0, "", 9),
    ("DELTACA", "Delta Dental of California", "PO Box 997330", "Sacramento", "CA", "95899-7330", "77777", 0, "", 11),
    ("DELTAWA", "Delta Dental of Washington", "PO Box 75983", "Seattle", "WA", "98175-0983", "91062", 0, "", 9),
    ("CIGNA", "Cigna Dental", "PO Box 188037", "Chattanooga", "TN", "37422-8037", "62308", 0, "U", 8),
    ("AETNA", "Aetna Dental", "PO Box 14094", "Lexington", "KY", "40512-4094", "60054", 0, "W", 9),
    ("GUARDIAN", "Guardian", "PO Box 981573", "El Paso", "TX", "79998-1573", "64246", 0, "", 9),
    ("UHC", "UnitedHealthcare Dental", "PO Box 30567", "Salt Lake City", "UT", "84130-0567", "52133", 0, "", 9),
    ("HUMANA", "Humana Dental", "PO Box 14611", "Lexington", "KY", "40512-4611", "73288", 0, "H", 8),
    ("PRINCIPAL", "Principal Financial Group", "PO Box 10401", "Des Moines", "IA", "50306-0401", "61271", 0, "", 9),
    ("AMERITAS", "Ameritas", "PO Box 82520", "Lincoln", "NE", "68501-2520", "47009", 0, "", 9),
    ("UCCI", "United Concordia", "PO Box 69421", "Harrisburg", "PA", "17106-9421", "CX014", 0, "", 9),
    ("NWTRUST", "Northwest Trades Dental Trust", "2205 N Lombard St", "Portland", "OR", "97217", "", 1, "NT", 6),  # paper-only
]
EMPLOYERS = ["Intel Corporation", "Nike Inc", "Providence Health & Services", "Oregon Health & Science University",
             "Portland Public Schools", "Columbia Sportswear", "Fred Meyer", "Daimler Truck North America",
             "Rose City Landscaping LLC", "Salem Family Medicine PC", "Columbia River Logistics Inc",
             "Carpenters Local 1503"]
SUBTYPES = [("Medicaid", "OHP Plus"), ("Medicaid", "CHIP"), ("FEP", "FEDVIP"), ("MedicareRisk", "Medicare Advantage")]
PLANS = [
    # key, carrier, employer (None = individual / existing), GroupNum, GroupName, PlanType, filing code, subtype,
    # MonthRenew, CobRule, employer-sponsored?, PlanNote
    ("INTEL", "METLIFE", "Intel Corporation", "0312879", "Intel Corporation", "p", "PPO", None, 0, 0, 1,
     "PDP Plus. Max $2,000/yr. BWX 1/12mo, FMX/Pano 1/60mo. Fl to age 19."),
    ("COLUMBIA", "METLIFE", "Columbia Sportswear", "5584120", "Columbia Sportswear", "p", "PPO", None, 0, 0, 1, ""),
    ("PROVIDENCE", "DELTACA", "Providence Health & Services", "07810-00013", "Providence Health & Services", "p",
     "PPO", None, 0, 1, 1, "Delta PPO + Premier. Max $1,500. Ortho lifetime $1,500 to age 19."),
    ("OHSU", "DELTACA", "Oregon Health & Science University", "09925-01001", "OHSU", "p", "PPO", None, 0, 1, 1, ""),
    ("NIKE", "CIGNA", "Nike Inc", "3334102", "Nike Inc", "p", "PPO", None, 0, 0, 1, "Cigna DPPO Advantage."),
    ("FREDMEYER", "CIGNA", "Fred Meyer", "3218877", "Fred Meyer - Cigna Dental Care", "c", "DMO", None, 0, 0, 1,
     "DHMO - copay schedule applies. Assigned office must match."),
    ("DAIMLER", "AETNA", "Daimler Truck North America", "0865120-11-001", "Daimler Truck NA", "p", "PPO", None, 0, 0, 1, ""),
    ("PPS", "GUARDIAN", "Portland Public Schools", "00447810", "Portland Public Schools", "", "CI", None, 9, 0, 1,
     "Plan year Sept-Aug."),
    ("UHCIND", "UHC", None, "", "", "", "CI", None, 0, 0, 0, "Individual plan purchased on marketplace."),
    ("HUMANAMA", "HUMANA", None, "H5216-298", "Humana Gold Plus HMO", "", "MedicareRisk", "Medicare Advantage", 0, 0, 0,
     "Medicare Advantage dental rider. Max $1,000."),
    ("ROSECITY", "PRINCIPAL", "Rose City Landscaping LLC", "1158843", "Rose City Landscaping LLC", "", "CI", None, 0, 0, 1, ""),
    ("SALEMFM", "AMERITAS", "Salem Family Medicine PC", "040-112847", "Salem Family Medicine PC", "", "Indemnity",
     None, 0, 2, 1, ""),
    ("CRL", "DELTAWA", "Columbia River Logistics Inc", "01234-0007", "Columbia River Logistics", "p", "PPO", None, 0, 0, 1, ""),
    ("FEDVIP", "UCCI", None, "169", "FEDVIP High Option", "p", "FEP", "FEDVIP", 0, 0, 0, "Federal employee - USPS."),
    ("UNION", "NWTRUST", "Carpenters Local 1503", "1503", "Carpenters Local 1503", "", "CI", None, 7, 0, 1,
     "Paper claims only. Plan year July-June."),
]

SURNAMES = ["Anderson", "Nguyen", "Garcia", "Johnson", "Patel", "Kim", "Martinez", "Thompson", "Olson", "Nelson",
            "Rodriguez", "Tran", "Lee", "Wilson", "Hansen", "Peterson", "Lopez", "Clark", "Wright", "Larson", "Chen",
            "Morales", "Baker", "Reyes", "Schmidt", "Walker", "Young", "Ramirez", "Phillips", "Kowalski", "Yamamoto",
            "Sorensen", "Flores", "Bennett", "Novak", "Begay"]
ODD_SURNAMES = ["O'Connor", "Garcia-Lopez", "Núñez", "St. Clair", "Van der Berg", "MCALLISTER", "Hernandez "]  # as typed at front desk
MALE_NAMES = ["James", "Michael", "Robert", "David", "William", "Daniel", "Matthew", "Joshua", "Christopher", "Andrew",
              "Ryan", "Kevin", "Brian", "Jose", "Luis", "Minh", "Raj", "Thomas", "Richard", "Gary", "Dennis", "Eric"]
FEMALE_NAMES = ["Jennifer", "Sarah", "Jessica", "Ashley", "Emily", "Amanda", "Melissa", "Michelle", "Laura", "Maria",
                "Ana", "Linh", "Priya", "Patricia", "Barbara", "Linda", "Carol", "Mary Ann", "Sandra", "Elizabeth"]
BOY_NAMES = ["Ethan", "Noah", "Liam", "Owen", "Mateo", "Elijah", "Lucas", "Henry", "Jack", "Wyatt", "Gabriel", "Leo"]
GIRL_NAMES = ["Hannah", "Olivia", "Emma", "Ava", "Sophia", "Isabella", "Mia", "Harper", "Chloe", "Lily", "Grace", "Zoe"]
NICKNAMES = {"William": "Bill", "Robert": "Bob", "Michael": "Mike", "Christopher": "Chris", "Elizabeth": "Liz",
             "Patricia": "Patty", "Richard": "Rick", "Matthew": "Matt"}
APPT_NOTES = ["Pt prefers morning appts.", "Premed - amoxicillin 2g 1hr prior.", "Spanish speaking.",
              "Anxious pt - offer nitrous.", "Call cell, not home.", "Running late often - confirm day before."]
VERIFY_NOTES = ["Verified {d} via portal. Max $1,500, used $320. Ded $50 met. Prev 100/Basic 80/Major 50.",
                "Verified {d} by phone, ref #{n}. Max $2,000, used $0. Ded $50 not met. Prev 100/Basic 80/Major 50.",
                "Verified {d} via portal. Waiting period on major svcs until 07/01."]


def npi() -> str:
    """Random NPI with a valid Luhn check digit (computed over the 80840 prefix, as CMS specifies)."""
    body = "1" + "".join(rng.choice("0123456789") for _ in range(8))
    return body + npi_check_digit(body)


def npi_check_digit(body: str) -> str:
    total = 0
    for i, ch in enumerate(reversed("80840" + body)):
        d = int(ch) * (2 if i % 2 == 0 else 1)
        total += d - 9 if d > 9 else d
    return str((10 - total % 10) % 10)


assert npi_check_digit("123456789") == "3"  # CMS example NPI 1234567893


def digits(n: int) -> str:
    return "".join(rng.choice("0123456789") for _ in range(n))


def ssn() -> str:
    area = rng.choice([a for a in range(1, 900) if a != 666])  # 000, 666 and 9xx are never issued
    return f"{area:03d}{rng.randint(1, 99):02d}{rng.randint(1, 9999):04d}"


def phone(area: str = "503") -> str:
    return f"({area})555-01{rng.randint(0, 99):02d}"


def email(first: str, last: str) -> str:
    plain = unicodedata.normalize("NFKD", f"{first}.{last}").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z.]", "", plain) + f"{rng.randint(1, 99)}@example.com"


def birthdate(min_age: int, max_age: int) -> date:
    return TODAY - timedelta(days=rng.randint(min_age * 365, max_age * 365 + 364))


def past(min_days: int, max_days: int) -> datetime:
    return NOW - timedelta(days=rng.randint(min_days, max_days), minutes=rng.randint(0, 600))


def insert(cur, table: str, row: dict) -> int:
    cur.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))})", list(row.values()))
    return cur.lastrowid


class Scheduler:
    """Books operatory time in 5-minute units so new appointments never overlap existing ones."""

    def __init__(self, cur):
        cur.execute("SELECT Op, AptDateTime, Pattern FROM appointment WHERE AptStatus IN (1, 2)")
        self.busy = {(op, start + timedelta(minutes=5 * i)) for op, start, pat in cur.fetchall() for i in range(len(pat))}

    def book(self, first_day: int, last_day: int, minutes: int, ops: list[int]) -> tuple[int, datetime]:
        for _ in range(500):
            day = TODAY + timedelta(days=rng.randint(first_day, last_day))
            if day.weekday() >= 5 or (day.month, day.day) in HOLIDAYS:
                continue
            start = datetime.combine(day, time(8)) + timedelta(minutes=10 * rng.randint(0, (540 - minutes) // 10))
            op = rng.choice(ops)
            units = {(op, start + timedelta(minutes=5 * i)) for i in range(minutes // 5)}
            if not units & self.busy:
                self.busy |= units
                return op, start
        raise RuntimeError("could not find a free slot")


def visit(kind: str, age: int) -> tuple[int, list[tuple[str, str, str, str]]]:
    """(minutes, [(code key, tooth, surface, 'doc'|'hyg'|'endo')]) for one appointment type."""
    if kind == "recall" and age < 14:
        procs = [("Ex", "", "", "doc"), ("ProCld", "", "", "hyg"), ("FloChld", "", "", "hyg")]
        if rng.random() < 0.5:
            procs.append(("2BWX", "", "", "hyg"))
        if 6 <= age <= 14 and rng.random() < 0.3:
            procs += [("Seal", t, "", "hyg") for t in rng.sample(["3", "14", "19", "30"], 2)]
        return 40, procs
    if kind == "recall":
        procs = [("Ex", "", "", "doc"), ("Pro", "", "", "hyg")]
        if rng.random() < 0.5:
            procs.append(("4BWX", "", "", "hyg"))
        if rng.random() < 0.2:
            procs.append(("Flo", "", "", "hyg"))
        return 60, procs
    if kind == "newpat":
        return 60, [("Ex", "", "", "doc"), ("4BWX", "", "", "doc"), ("Pano", "", "", "doc")]
    if kind == "perio":
        quads = rng.choice([("UR", "LR"), ("UL", "LL")])
        return 60, [("SRP", "", q, "hyg") for q in quads]
    choice = rng.choice(["comp", "comp", "comp", "crown", "rct", "ext", "amalgam", "anterior"])
    if choice == "comp":
        surf = rng.choice(["O", "MO", "DO", "MOD"])
        return 40, [(f"C{len(surf)}P", rng.choice(["2", "3", "4", "5", "12", "13", "14", "15", "18", "19", "20",
                                                     "21", "28", "29", "30", "31"]), surf, "doc")]
    if choice == "anterior":
        surf = rng.choice(["M", "DL", "MIF"])
        return 40, [(f"C{len(surf)}", rng.choice(["6", "7", "8", "9", "10", "11", "23", "24", "25", "26"]), surf, "doc")]
    if choice == "amalgam":
        return 40, [("A2", rng.choice(["3", "14", "19", "30"]), rng.choice(["MO", "DO"]), "doc")]
    if choice == "crown":
        tooth = rng.choice(["3", "14", "19", "30", "4", "13"])
        return 90, [("BU", tooth, "", "doc"), ("PFM", tooth, "", "doc")]
    if choice == "rct":
        tooth = rng.choice(["3", "14", "19", "30"])
        return 90, [("PA", tooth, "", "endo"), ("RCTMolar", tooth, "", "endo")]
    return 40, [("Ext", t, "", "doc") for t in rng.sample(["1", "16", "17", "32"], rng.randint(1, 2))]


def pattern(minutes: int, hygiene: bool) -> str:
    units = minutes // 5
    return "/" * (units - 4) + "XX//" if hygiene else "//" + "X" * (units - 4) + "//"


def seed(conn) -> dict[str, int]:
    counts: dict[str, int] = {}
    cur = conn.cursor()

    def add(table: str, row: dict) -> int:
        counts[table] = counts.get(table, 0) + 1
        return insert(cur, table, row)

    cur.execute("SELECT CodeNum, ProcCode, AbbrDesc FROM procedurecode")
    code_rows = {proc: (num, abbr) for num, proc, abbr in cur.fetchall()}
    code = {k: code_rows[v] for k, v in CODES.items()}  # KeyError = this database lacks a needed code
    cur.execute("SELECT CodeNum, Amount FROM fee WHERE FeeSched=%s AND ClinicNum=0 AND ProvNum=0", (FEE_OFFICE,))
    fees = dict(cur.fetchall())

    # Regions, clinics ------------------------------------------------------------------------------
    regions = {name: add("definition", {"Category": DEF_REGIONS, "ItemOrder": i, "ItemName": name, "ItemValue": "",
                                        "ItemColor": 0, "IsHidden": 0})
               for i, name in enumerate(["Portland Metro", "Willamette Valley"])}
    clinics = {}
    for i, (key, desc, abbr, addr, addr2, city, zip_, region, billing) in enumerate(CLINICS):
        bill = billing or ("", "", "")
        clinics[key] = add("clinic", {
            "Description": desc, "Abbr": abbr, "Address": addr, "Address2": addr2, "City": city, "State": "OR",
            "Zip": zip_, "Phone": "503555" + f"01{rng.randint(0, 99):02d}", "Fax": "503555" + f"01{rng.randint(0, 99):02d}",
            "BankNumber": "", "DefaultPlaceService": 0, "InsBillingProv": 0, "EmailAddressNum": 0, "DefaultProv": 0,
            "BillingAddress": bill[0], "BillingAddress2": "", "BillingCity": bill[1], "BillingState": "OR" if billing else "",
            "BillingZip": bill[2], "UseBillAddrOnClaims": 1 if billing else 0,
            "PayToAddress": bill[0], "PayToAddress2": "", "PayToCity": bill[1], "PayToState": "OR" if billing else "",
            "PayToZip": bill[2], "Region": regions[region], "ItemOrder": i, "IsHidden": 1 if key == "GRS" else 0,
            "ExternalID": 1001 + i, "MedLabAccountNum": "", "SchedNote": "", "TimeZone": "", "EmailAliasOverride": "",
        })

    # Providers -------------------------------------------------------------------------------------
    provs = {}
    dentists = {k: list(v[0]) for k, v in EXISTING_PROVIDERS.items()}
    hygienists = {k: list(v[1]) for k, v in EXISTING_PROVIDERS.items()}
    for i, (key, abbr, first, last, mi, suffix, spec, secondary, clinic, hidden, status, color) in enumerate(PROVIDERS):
        provs[key] = add("provider", {
            "Abbr": abbr, "ItemOrder": 4 + i, "LName": last, "FName": first, "MI": mi, "Suffix": suffix,
            "FeeSched": FEE_OFFICE, "Specialty": spec, "SSN": ssn() if not secondary and status == 0 else "",
            "StateLicense": ("H" if secondary else "D") + digits(5) if status == 0 else "", "DEANum": "",
            "IsSecondary": secondary, "ProvColor": color, "IsHidden": hidden, "UsingTIN": 0,
            "NationalProvID": npi() if status == 0 else "", "StateWhereLicensed": "OR", "ProvStatus": status,
            "DateTStamp": past(30, 900), "BlueCrossID": "", "MedicaidID": "", "CanadianOfficeNum": "",
            "TaxonomyCodeOverride": "", "EcwID": "", "StateRxID": "", "CustomID": "", "SchedNote": "",
            "WebSchedDescript": "", "WebSchedImageLocation": "", "PreferredName": "",
        })
        if clinic in dentists and not hidden:
            (hygienists if secondary else dentists)[clinic].append(provs[key])
    for key, prov in (("HV", "NGUYEN"), ("PRL", "RAMAN"), ("SLM", "MENDOZA"), ("GRS", "HALE")):
        billing_prov = {"PRL": -1, "SLM": provs["MENDOZA"]}.get(key, 0)  # -1 = bill as treating provider
        cur.execute("UPDATE clinic SET DefaultProv=%s, InsBillingProv=%s WHERE ClinicNum=%s",
                    (provs[prov], billing_prov, clinics[key]))

    # Carriers, employers, filing code subtypes, plans ---------------------------------------------
    carriers = {}
    for key, name, addr, city, state, zip_, elect, nosend, _, _ in CARRIERS:
        carriers[key] = add("carrier", {
            "CarrierName": name, "Address": addr, "Address2": "", "City": city, "State": state, "Zip": zip_,
            "Phone": phone("800"), "ElectID": elect, "NoSendElect": nosend, "IsCDA": 0, "CDAnetVersion": "",
            "CanadianNetworkNum": 0, "IsHidden": 0, "CanadianEncryptionMethod": 1, "CanadianSupportedTypes": 0,
            "SecUserNumEntry": ADMIN_USER, "SecDateEntry": past(400, 1500).date(), "SecDateTEdit": past(10, 390),
            "TIN": "", "CarrierGroupName": 0, "ApptTextBackColor": 0, "IsCoinsuranceInverted": 0,
            "TrustedEtransFlags": 0, "CobInsPaidBehaviorOverride": 0, "EraAutomationOverride": 0,
            "OrthoInsPayConsolidate": 0,
        })
    employers = {name: add("employer", {"EmpName": name, "Address": "", "Address2": "", "City": "", "State": "",
                                        "Zip": "", "Phone": ""}) for name in EMPLOYERS}
    subtypes = {descript: add("insfilingcodesubtype", {"InsFilingCodeNum": FC[fc], "Descript": descript})
                for fc, descript in SUBTYPES}
    plans, plan_employer = {}, {}
    for key, carrier, employer, group, group_name, ptype, fc, subtype, renew, cob, _, note in PLANS:
        plan_employer[key] = employers.get(employer, 3 if key == "FEDVIP" else 0)  # 3 = demo's "United States Post Office"
        plans[key] = add("insplan", {
            "GroupName": group_name, "GroupNum": group, "PlanNote": note,
            "FeeSched": FEE_PPO if ptype == "p" else 0, "CopayFeeSched": FEE_COPAY if ptype == "c" else 0,
            "PlanType": ptype, "ClaimFormNum": CLAIMFORM_ADA2024, "EmployerNum": plan_employer[key],
            "CarrierNum": carriers[carrier], "AllowedFeeSched": 0, "TrojanID": "", "DivisionNo": "", "IsMedical": 0,
            "FilingCode": FC[fc], "FilingCodeSubtype": subtypes.get(subtype, 0), "MonthRenew": renew, "CobRule": cob,
            "SecUserNumEntry": ADMIN_USER, "SecDateEntry": past(300, 1400).date(), "SecDateTEdit": past(5, 290),
            "CanadianPlanFlag": "", "CanadianDiagnosticCode": "", "CanadianInstitutionCode": "", "RxBIN": "",
            "SopCode": "", "BillingType": 0,
        })
    plan_carrier = {key: next(c for c in CARRIERS if c[0] == carrier) for key, carrier, *_ in PLANS}
    plan_carrier["MEDICAID"] = ("MEDICAID", "", "", "", "", "", "", 0, "ZM", 6)
    plans["MEDICAID"], plan_employer["MEDICAID"] = MEDICAID_PLAN, 0
    group_plans = [p[0] for p in PLANS if p[10]]

    def subscribe(plan_key: str, subscriber: dict, term: bool = False) -> int:
        *_, prefix, n = plan_carrier[plan_key]
        effective = date(TODAY.year - rng.randint(0, 6), rng.choice([1, 1, 1, 4, 7, 9]), 1)
        return add("inssub", {
            "PlanNum": plans[plan_key], "Subscriber": subscriber["pat"],
            "DateEffective": effective if rng.random() < 0.6 else date(1, 1, 1),
            "DateTerm": TODAY - timedelta(days=rng.randint(20, 60)) if term else date(1, 1, 1),
            "ReleaseInfo": 1, "AssignBen": 0 if rng.random() < 0.08 else 1,
            "SubscriberID": prefix + digits(n),
            "BenefitNotes": rng.choice(VERIFY_NOTES).format(d=(TODAY - timedelta(days=rng.randint(3, 90))).strftime("%m/%d/%Y"),
                                                           n=digits(8)) if rng.random() < 0.4 else "",
            "SubscNote": "", "SecUserNumEntry": ADMIN_USER, "SecDateEntry": past(100, 1500).date(),
            "SecDateTEdit": past(1, 99), "SecurityHash": "",
        })

    def attach(member: dict, sub: int, ordinal: int, relationship: int, pat_id: str = "") -> None:
        entered = past(60, 1500)
        add("patplan", {"PatNum": member["pat"], "Ordinal": ordinal, "IsPending": 0, "Relationship": relationship,
                        "PatID": pat_id, "InsSubNum": sub, "OrthoAutoFeeBilledOverride": -1,
                        "SecDateTEntry": entered, "SecDateTEdit": max(entered, past(1, 59))})

    # Families --------------------------------------------------------------------------------------
    # Special one-person households: web-sched leads (one without a birthdate) and an archived chart
    special = {30: PROSPECTIVE, 31: PROSPECTIVE, 32: ARCHIVED}
    quota = {"termed": 2, "widowed": 1}  # filled by the first families that qualify
    sched = Scheduler(cur)
    patients: list[tuple] = []
    surnames = rng.sample(SURNAMES, len(SURNAMES)) + ODD_SURNAMES
    for fam_no, last in enumerate(surnames):
        clinic_key = ["HV", "PRL", "SLM"][fam_no % 3]
        city, zip_ = rng.choice(CITIES[clinic_key])
        area = rng.choice(["503", "971"]) if clinic_key != "SLM" else "503"
        address = f"{rng.randint(100, 19999)} {rng.choice(STREETS)}"
        address2 = rng.choice(["", "", "", "", f"Apt {rng.randint(1, 40)}{rng.choice('ABCD')}", f"Unit {rng.randint(100, 420)}"])
        home = phone(area) if rng.random() < 0.4 else ""
        shape = rng.choices(["single", "couple", "family", "single_parent", "senior"], [24, 18, 36, 12, 10])[0]
        if fam_no in special:
            shape = "single"
        head_gender = rng.choice([MALE, FEMALE])
        members = [{"role": "head", "gender": head_gender, "age": rng.randint(66, 84) if shape == "senior" else rng.randint(24, 62)}]
        if shape in ("couple", "family", "senior"):
            members.append({"role": "spouse", "gender": FEMALE if head_gender == MALE else MALE,
                            "age": max(22, members[0]["age"] + rng.randint(-6, 6))})
        if shape in ("family", "single_parent"):
            for _ in range(rng.randint(1, 4)):
                kid_age = rng.randint(1, min(24, members[0]["age"] - 20))
                members.append({"role": "child", "gender": rng.choice([MALE, FEMALE]), "age": kid_age})
        partners = shape == "couple" and rng.random() < 0.2  # unmarried: LifePartner on the plan
        if fam_no == 7:  # adult disabled dependent stays on the parents' plan
            members.append({"role": "child", "gender": MALE, "age": 31, "handicap": True})

        # Coverage decided up front: (plan key, subscriber member index)
        has_spouse = len(members) > 1 and members[1]["role"] == "spouse"
        widowed = shape == "senior" and has_spouse and quota["widowed"] > 0
        insured = shape != "single_parent" and rng.random() < 0.85
        termed = insured and fam_no >= 5 and quota["termed"] > 0  # coverage ended but the plan is still attached
        quota["termed"] -= termed
        quota["widowed"] -= widowed
        head_plan = spouse_plan = None
        if insured:
            if shape == "senior":
                head_plan = "HUMANAMA"
            elif shape == "single" and rng.random() < 0.25:
                head_plan = rng.choice(["UHCIND", "FEDVIP"])
            else:
                head_plan = rng.choice(group_plans)
            if len(members) > 1 and members[1]["role"] == "spouse" and shape != "senior" and rng.random() < 0.35:
                spouse_plan = rng.choice([p for p in group_plans if p != head_plan])
        head_is_nonpatient = shape == "family" and insured and rng.random() < 0.12

        for idx, m in enumerate(members):
            female = m["gender"] == FEMALE
            if m["role"] == "child":
                first = rng.choice(GIRL_NAMES if female else BOY_NAMES) if m["age"] < 18 else rng.choice(FEMALE_NAMES if female else MALE_NAMES)
            else:
                first = rng.choice(FEMALE_NAMES if female else MALE_NAMES)
            status = special.get(fam_no, PAT)
            if idx == 0 and head_is_nonpatient:
                status = NONPAT  # holds the insurance, never seen at the office
            if fam_no in (11, 23):
                status = INACTIVE  # moved away
            if widowed and m["role"] == "spouse":
                status = DECEASED
            m.update(first=first, status=status, last=last.strip() if rng.random() < 0.9 else last)
        if fam_no == 2:
            members[0]["gender"] = GENDER_OTHER

        dentist = rng.choice(dentists[clinic_key])
        hygienist = rng.choice(hygienists[clinic_key])
        first_visit = TODAY - timedelta(days=rng.randint(200, 4000))
        guarantor = None
        family_rows = []
        for idx, m in enumerate(members):
            age = m["age"]
            adult = age >= 18
            unknown_dob = fam_no == 31
            entered = past(200, 4000) if m["status"] != PROSPECTIVE else past(1, 20)
            position = {"head": MARRIED if has_spouse and not partners else rng.choice([SINGLE, SINGLE, DIVORCED]),
                        "spouse": SINGLE if partners else MARRIED, "child": CHILD}[m["role"]]
            if widowed and m["role"] == "head":
                position = WIDOWED
            if shape == "single_parent":
                has_ins = m["role"] == "child" and age < 19  # OHP Medicaid
            else:
                has_ins = insured and (m["role"] != "child" or age < 26 or bool(m.get("handicap")))
            own_plan = {"head": head_plan, "spouse": spouse_plan}.get(m["role"]) if insured else None
            m["dob"] = date(1, 1, 1) if unknown_dob else birthdate(age, age)
            row = {
                "LName": m["last"], "FName": m["first"], "MiddleI": rng.choice("ABCDEFGHJKLMNPRSTW") if rng.random() < 0.6 else "",
                "Preferred": NICKNAMES.get(m["first"], "") if rng.random() < 0.5 else "",
                "PatStatus": m["status"], "Gender": m["gender"], "Position": position,
                "Birthdate": m["dob"],
                "SSN": ssn() if (adult and rng.random() < 0.55) or (not adult and rng.random() < 0.25) else "",
                "Address": address, "Address2": address2, "City": city, "State": "OR", "Zip": zip_,
                "HmPhone": home, "WkPhone": phone(area) if adult and rng.random() < 0.25 else "",
                "WirelessPhone": phone(area) if adult else "",
                "Email": email(m["first"], m["last"]) if adult and rng.random() < 0.75 else "",
                "Guarantor": guarantor or 0, "PriProv": dentist, "SecProv": hygienist,
                "BillingType": BILL_INSURED if has_ins else BILL_UNINSURED if rng.random() < 0.5 else BILL_STANDARD,
                "ClinicNum": clinics[clinic_key] if m["status"] != INACTIVE else clinics["GRS"],
                "ChartNumber": "", "MedicaidID": "", "EmployerNum": plan_employer[own_plan] if own_plan else 0,
                "StudentStatus": "F" if m["role"] == "child" and 19 <= age <= 25 else "",
                "DateFirstVisit": date(1, 1, 1) if m["status"] in (PROSPECTIVE, NONPAT) else first_visit,
                "HasIns": "I" if has_ins else "", "TxtMsgOk": rng.choice([0, 1, 1, 2]) if adult else 0,
                "PreferContactMethod": rng.choice([0, 2, 4, 4, 5]), "PreferConfirmMethod": rng.choice([0, 4, 5, 8]),
                "PreferRecallMethod": rng.choice([0, 4, 5, 7]),
                "DateTimeDeceased": past(30, 200) if m["status"] == DECEASED else datetime(1, 1, 1),
                "SecUserNumEntry": ADMIN_USER, "SecDateEntry": entered.date(), "DateTStamp": max(entered, past(1, 300)),
                "CreditType": "", "Salutation": "", "ImageFolder": "", "AddrNote": "", "FamFinUrgNote": "",
                "MedUrgNote": "", "ApptModNote": "", "SchoolName": "", "EmploymentNote": "", "County": "",
                "TrophyFolder": "", "Ward": "", "Language": "", "Title": "", "SmokingSnoMed": "", "Country": "",
                "SecurityHash": "",
            }
            pat = add("patient", row)
            if guarantor is None:
                guarantor = pat
                cur.execute("UPDATE patient SET Guarantor=%s, DateTStamp=%s WHERE PatNum=%s", (pat, row["DateTStamp"], pat))
            m["pat"] = pat
            family_rows.append((m, row))
        patients.extend((m, row, clinic_key, dentist, hygienist) for m, row in family_rows)

        # Subscribers, then each member's plans in ordinal order
        if shape == "single_parent":
            for m in members[1:]:
                if m["age"] < 19:  # kids on OHP Medicaid are their own subscribers
                    attach(m, subscribe("MEDICAID", m), 1, SELF)
            continue
        if head_plan is None:  # uninsured
            continue
        head, spouse = members[0], members[1] if has_spouse else None
        head_sub = subscribe(head_plan, head, term=termed)
        spouse_sub = subscribe(spouse_plan, spouse) if spouse_plan and spouse else None
        attach(head, head_sub, 1, SELF)
        if spouse_sub:
            attach(head, spouse_sub, 2, SPOUSE)
        if spouse:
            rel = LIFE_PARTNER if partners else SPOUSE
            if spouse_sub:
                attach(spouse, spouse_sub, 1, SELF)
                attach(spouse, head_sub, 2, rel)
            else:
                attach(spouse, head_sub, 1, rel)
        # Birthday rule: the parent whose birthday falls first in the year is primary for the children
        parent_subs = [(head, head_sub)] + ([(spouse, spouse_sub)] if spouse and spouse_sub else [])
        parent_subs.sort(key=lambda ps: ps[0]["dob"].strftime("%m%d"))
        for m in members:
            if m["role"] != "child" or (m["age"] >= 26 and not m.get("handicap")):
                continue
            rel = HANDICAP_DEP if m.get("handicap") else CHILD_REL
            for ordinal, (_, sub) in enumerate(parent_subs, start=1):
                attach(m, sub, ordinal, rel, pat_id="01" if plan_carrier[head_plan][0] == "DELTACA" and ordinal == 1 and rng.random() < 0.3 else "")

    # Deleted duplicate of an existing seeded patient (front desk created it twice)
    _, dup_row, *_ = patients[3]
    dup = dict(dup_row, PatStatus=DELETED, HasIns="", Guarantor=0, DateTStamp=past(1, 30))
    dup_pat = add("patient", dup)
    cur.execute("UPDATE patient SET Guarantor=%s, DateTStamp=DateTStamp WHERE PatNum=%s", (dup_pat, dup_pat))

    # Appointments and procedures -------------------------------------------------------------------
    cur.execute("SELECT PatNum, Ordinal, ip.PlanNum FROM patplan pp JOIN inssub ib ON ib.InsSubNum=pp.InsSubNum "
                "JOIN insplan ip ON ip.PlanNum=ib.PlanNum")
    pat_plans: dict[int, dict[int, int]] = {}
    for pat, ordinal, plan in cur.fetchall():
        pat_plans.setdefault(pat, {})[ordinal] = plan

    def appointment(m, clinic_key, dentist, hygienist, kind, status, when=None, new_patient=False):
        minutes, procs = visit(kind, m["age"])
        is_hyg = kind in ("recall", "perio")
        endo = any(role == "endo" for *_, role in procs)
        doctor = provs["OKAFOR"] if endo else dentist
        ops = [5, 6] if is_hyg else [1, 2, 3, 4]
        if status == SCHEDULED:
            op, start = sched.book(1, 75, minutes, ops)
        elif status in (COMPLETE, BROKEN):
            op, start = sched.book(-240, -3, minutes, ops)
        else:  # planned / unscheduled-list appointments keep a date-only stamp
            op, start = 0, datetime.combine(TODAY - timedelta(days=rng.randint(10, 120)), time(0))
        entered = min(start, NOW) - timedelta(days=rng.randint(1, 120)) if status == SCHEDULED else start - timedelta(days=rng.randint(7, 90))
        days_out = (start.date() - TODAY).days
        confirmed = {SCHEDULED: rng.choice([CONF_CONFIRMED, CONF_TEXTED, CONF_ECONFIRM_SENT, CONF_LEFT_MSG]) if days_out <= 3
                     else CONF_UNCONFIRMED, COMPLETE: CONF_OUT_THE_DOOR}.get(status, CONF_UNCONFIRMED)
        plans_for = pat_plans.get(m["pat"], {})
        done = status == COMPLETE
        apt = add("appointment", {
            "PatNum": m["pat"], "AptStatus": status, "Pattern": pattern(minutes, is_hyg), "Confirmed": confirmed,
            "TimeLocked": 0, "Op": op, "Note": rng.choice(APPT_NOTES) if rng.random() < 0.12 else "",
            "ProvNum": doctor, "ProvHyg": hygienist if is_hyg else 0, "AptDateTime": start,
            "IsNewPatient": int(new_patient), "ProcDescript": ", ".join(code[k][1] for k, *_ in procs),
            "ClinicNum": clinics[clinic_key], "IsHygiene": int(is_hyg),
            "DateTimeArrived": start - timedelta(minutes=rng.randint(0, 10)) if done else datetime(1, 1, 1),
            "DateTimeSeated": start + timedelta(minutes=rng.randint(0, 8)) if done else datetime(1, 1, 1),
            "DateTimeDismissed": start + timedelta(minutes=minutes + rng.randint(0, 10)) if done else datetime(1, 1, 1),
            "InsPlan1": plans_for.get(1, 0), "InsPlan2": plans_for.get(2, 0), "ProcsColored": "",
            "SecUserNumEntry": ADMIN_USER, "SecDateTEntry": entered, "DateTStamp": start if done else max(entered, past(0, 7)),
            "Priority": 0, "ProvBarText": "", "PatternSecondary": "", "SecurityHash": "",
        })
        for k, tooth, surf, role in procs:
            num = code[k][0]
            prov = {"doc": doctor, "endo": provs["OKAFOR"], "hyg": hygienist if is_hyg else doctor}[role]
            planned = status == PLANNED  # planned-appointment procs hang off PlannedAptNum, not AptNum
            add("procedurelog", {
                "PatNum": m["pat"], "AptNum": 0 if planned else apt, "PlannedAptNum": apt if planned else 0,
                "OldCode": "", "ProcDate": start.date() if not planned else date(1, 1, 1), "ProcFee": fees.get(num, 0),
                "Surf": surf, "ToothNum": tooth, "ToothRange": "", "Priority": 0, "ProcStatus": C if done else TP,
                "ProvNum": prov, "Dx": 0, "PlaceService": 0, "Prosthesis": "", "ClaimNote": "",
                "DateEntryC": start.date() if done else date(1, 1, 1), "ClinicNum": clinics[clinic_key],
                "MedicalCode": "", "DiagnosticCode": "", "CodeNum": num, "CodeMod1": "", "CodeMod2": "", "CodeMod3": "",
                "CodeMod4": "", "RevCode": "", "UnitQty": 1, "BaseUnits": 0, "DateTP": entered.date(),
                "CanadianTypeCodes": "", "ProcTime": "00:00:00", "ProcTimeEnd": "00:00:00",
                "DateTStamp": start if done else entered, "BillingNote": "", "SnomedBodySite": "",
                "DiagnosticCode2": "", "DiagnosticCode3": "", "DiagnosticCode4": "", "SecUserNumEntry": ADMIN_USER,
                "SecDateEntry": entered, "DateComplete": start.date() if done else date(1, 1, 1),
            })
        return apt

    deleted_on_appt = 0
    for m, row, clinic_key, dentist, hygienist in patients:
        status = m["status"]
        if status == PROSPECTIVE:
            appointment(m, clinic_key, dentist, hygienist, "newpat", SCHEDULED, new_patient=True)
            continue
        if status == INACTIVE:
            appointment(m, clinic_key, dentist, hygienist, "recall", BROKEN)
            continue
        if status != PAT:
            continue
        for _ in range(rng.choice([0, 1, 1, 2])):
            appointment(m, clinic_key, dentist, hygienist, "recall", COMPLETE)
        if rng.random() < 0.75:
            apt = appointment(m, clinic_key, dentist, hygienist, "perio" if m["age"] > 45 and rng.random() < 0.15 else "recall", SCHEDULED)
            if deleted_on_appt < 3 and rng.random() < 0.1:  # procedure removed from the visit; must not reach the payload
                deleted_on_appt += 1
                add("procedurelog", {"PatNum": m["pat"], "AptNum": apt, "ProcDate": TODAY, "ProcStatus": D,
                                     "ProcFee": fees.get(code["Pano"][0], 0), "ProvNum": dentist, "CodeNum": code["Pano"][0],
                                     "ClinicNum": clinics[clinic_key], "UnitQty": 1, "DateTP": TODAY, "ProcTime": "00:00:00",
                                     "ProcTimeEnd": "00:00:00", "SecUserNumEntry": ADMIN_USER, "SecDateEntry": NOW})
        if m["age"] < 16:
            continue
        if rng.random() < 0.3:
            appointment(m, clinic_key, dentist, hygienist, "resto", SCHEDULED)
        roll = rng.random()
        if roll < 0.06:
            appointment(m, clinic_key, dentist, hygienist, "resto", BROKEN)
        elif roll < 0.10:
            appointment(m, clinic_key, dentist, hygienist, "resto", UNSCHED_LIST)
        elif roll < 0.20:
            appointment(m, clinic_key, dentist, hygienist, "resto", PLANNED)

    conn.commit()
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=3306)
    ap.add_argument("--user", default="root")
    ap.add_argument("--db", default="demo")
    args = ap.parse_args()
    password = os.environ.get("OD_DB_PASSWORD")
    if password is None:
        sys.exit("set OD_DB_PASSWORD")
    conn = pymysql.connect(host=args.host, port=args.port, user=args.user, password=password, database=args.db,
                           charset="utf8mb4")
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM clinic WHERE Description LIKE %s", ("Relaxation Dental - %",))
        row = cur.fetchone()
        if row and row[0]:
            sys.exit(f"{args.db} is already seeded (seeded clinics found); nothing done")
    counts = seed(conn)
    for table, n in sorted(counts.items()):
        print(f"{table:22} +{n}")


if __name__ == "__main__":
    main()
