import asyncio
import io
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from sqlmodel import select

from db import sqlite_db
from db.models import MirrorState, ODCarrier, ODInsSub
from db.repositories import opendental_repo as od
from services import mirror_service, runtime

START = datetime(2026, 12, 18, 10)


class FakeOpenDental:
    """In-memory carrier table standing in for the MySQL query functions."""

    def __init__(self) -> None:
        self.now = START
        self.rows: dict[int, dict] = {}
        self.since: list = []  # the `since` of every row query
        self.fail_after: int | None = None

    def put(self, pk: int, **values) -> None:
        self.rows[pk] = {
            **dict.fromkeys(od.CARRIER.columns, ""), "CarrierNum": pk,
            "SecDateEntry": date(1, 1, 1), "SecDateTEdit": self.now, **values,
        }

    async def server_now(self, conn):
        return self.now

    async def fetch_keys(self, conn, t, after):
        return sorted(k for k in self.rows if k > after)[:od.WINDOW]

    async def fetch_window(self, conn, t, lo, hi, since):
        if self.fail_after is not None and lo >= self.fail_after:
            raise RuntimeError("connection lost")
        self.since.append(since)
        return [
            dict(r) for k, r in self.rows.items()
            if lo < k <= hi and (since is None or r["SecDateTEdit"] >= since)
        ]


class MirrorTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = sqlite_db.init_sqlite(Path(self.tmp.name) / "test.db")
        runtime.set_context(MagicMock(client_id="client-1"))
        self.od = FakeOpenDental()
        patches = [patch.object(od, f, getattr(self.od, f)) for f in ("server_now", "fetch_keys", "fetch_window")]
        patches += [patch.object(od, "WINDOW", 2), patch.object(mirror_service, "PAUSE_SECONDS", 0)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for pk in (1, 2, 3, 7_000_000_000_000_000_000):  # OpenDental may use random 64-bit keys
            self.od.put(pk, CarrierName=f"c{pk}")

    def tearDown(self) -> None:
        runtime.clear_context()
        self.engine.dispose()
        self.tmp.cleanup()

    async def _pass(self, later: timedelta = timedelta(0)) -> dict[int, ODCarrier]:
        self.od.now += later
        await mirror_service.mirror_table(MagicMock(), od.CARRIER)
        return self._local()

    def _local(self) -> dict[int, ODCarrier]:
        with sqlite_db.get_sqlite_session() as s:
            return {c.CarrierNum: c for c in s.exec(select(ODCarrier))}

    def _state(self) -> MirrorState:
        with sqlite_db.get_sqlite_session() as s:
            return s.exec(select(MirrorState)).one()

    async def test_full_pass_copies_every_row(self) -> None:
        local = await self._pass()
        self.assertEqual(set(local), set(self.od.rows))
        self.assertEqual({c.ClientId for c in local.values()}, {"client-1"})
        self.assertIsNone(local[1].SecDateEntry)  # 0001-01-01
        self.assertEqual(local[1].SecDateTEdit, START)
        self.assertEqual(set(self.od.since), {None})
        state = self._state()
        self.assertEqual((state.Watermark, state.LastFullPass, state.PassStartedAt, state.Cursor), (START, START, None, 0))

    async def test_only_changed_rows_get_a_new_updated_at(self) -> None:
        before = await self._pass()
        self.od.now += timedelta(hours=3)
        self.od.put(2, CarrierName="renamed")
        after = await self._pass()
        self.assertEqual(self.od.since[-1], START - mirror_service.OVERLAP)
        self.assertEqual(after[2].CarrierName, "renamed")
        self.assertGreater(after[2].UpdatedAt, before[2].UpdatedAt)
        self.assertEqual(after[2].CreatedAt, before[2].CreatedAt)
        # Row 1 is fetched again (full pass) and is identical.
        again = await self._pass(mirror_service.FULL_PASS_EVERY)
        self.assertIsNone(self.od.since[-1])
        self.assertEqual(again[1].UpdatedAt, before[1].UpdatedAt)

    async def test_new_client_id_rewrites_rows(self) -> None:
        await self._pass()
        runtime.set_context(MagicMock(client_id="client-2"))
        local = await self._pass(mirror_service.FULL_PASS_EVERY)
        self.assertEqual({c.ClientId for c in local.values()}, {"client-2"})

    async def test_pass_without_cloud_login_keeps_known_client_ids(self) -> None:
        before = await self._pass()
        runtime.set_context(MagicMock(client_id=None))
        self.od.put(4, CarrierName="c4")
        local = await self._pass(mirror_service.FULL_PASS_EVERY)
        self.assertEqual((local[1].ClientId, local[4].ClientId), ("client-1", None))
        self.assertEqual(local[1].UpdatedAt, before[1].UpdatedAt)

    async def test_missing_rows_are_soft_deleted_and_restored(self) -> None:
        await self._pass()
        gone = {pk: self.od.rows.pop(pk) for pk in (2, 7_000_000_000_000_000_000)}  # mid-table and last key
        local = await self._pass(timedelta(hours=3))
        self.assertEqual({k for k, c in local.items() if c.DeletedAt}, set(gone))
        self.od.put(2, CarrierName="back")
        self.assertIsNone((await self._pass())[2].DeletedAt)
        self.od.rows.clear()
        self.assertTrue(all(c.DeletedAt for c in (await self._pass()).values()))

    async def test_failed_pass_resumes_from_its_cursor(self) -> None:
        self.od.fail_after = 2
        with self.assertRaises(RuntimeError):
            await self._pass()
        self.assertEqual(set(self._local()), {1, 2})
        self.assertEqual((self._state().Cursor, self._state().Watermark), (2, None))
        self.od.fail_after = None
        self.od.since.clear()
        local = await self._pass(timedelta(hours=1))
        self.assertEqual(set(local), set(self.od.rows))
        self.assertEqual(len(self.od.since), 1)  # the first window was not read again
        self.assertEqual(self._state().Watermark, START)  # start of the interrupted pass

    async def test_slow_queries_are_logged_and_counted(self) -> None:
        with patch.object(mirror_service, "SLOW_QUERY_MS", -1), self.assertLogs("services.mirror_service") as logs:
            await self._pass()
        self.assertEqual(sum("slow OpenDental query table=carrier" in line for line in logs.output), 5)
        self.assertIn("slow=5", logs.output[-1])
        self.assertNotIn("c1", "".join(logs.output))

    async def test_mismatched_or_failing_table_does_not_stop_the_others(self) -> None:
        async def fake_table(conn, t):
            done.append(t.name)
            if t is od.PATIENT:
                raise RuntimeError("boom")

        done: list[str] = []
        conn = MagicMock()
        with patch.object(mirror_service, "connect_od", AsyncMock(return_value=conn)), \
                patch.object(od, "missing_columns", AsyncMock(return_value={"carrier": ["SecDateEntry"]})), \
                patch.object(mirror_service, "mirror_table", fake_table), \
                self.assertLogs("services.mirror_service", level="ERROR") as logs:
            await mirror_service.mirror_once()
        self.assertEqual(done, [t.name for t in od.OD_TABLES if t is not od.CARRIER])
        self.assertIn("schema mismatch table=carrier missing=['SecDateEntry']", logs.output[-1])
        conn.close.assert_called_once()


class SpinnerTest(unittest.IsolatedAsyncioTestCase):
    async def test_terminal_animates_only_while_syncing(self) -> None:
        async def fake_sync() -> None:
            while terminal.getvalue().count("\r") < 5:
                await asyncio.sleep(0.01)
            synced.set()

        synced = asyncio.Event()
        terminal = io.StringIO()
        with patch.object(terminal, "isatty", return_value=True), patch("sys.stdout", terminal), \
                patch.object(mirror_service, "mirror_once", fake_sync):
            loop = asyncio.create_task(mirror_service.run_mirror_loop(60))
            await asyncio.wait_for(synced.wait(), 10)
            await asyncio.sleep(0.4)  # idle: longer than two frames
            loop.cancel()
        *frames, cleared, end = terminal.getvalue().split("\r")
        self.assertEqual(frames, [f"Syncing data. Please wait {c}" for c in "/|\\|/"])
        self.assertEqual((cleared.strip(), len(cleared), end), ("", len(frames[0]), ""))


class GeneratedSqlTest(unittest.IsolatedAsyncioTestCase):
    def test_patient_and_appointment_columns(self) -> None:
        # Spelled out so that dropping a model field is a deliberate change.
        self.assertEqual(od.PATIENT.columns, [
            "PatNum", "FName", "LName", "SSN", "State", "Gender", "Birthdate", "PatientStatus", "Address", "Zip",
            "ClinicNum", "DateTStamp", "HmPhone", "WkPhone", "Email",
        ])
        self.assertEqual(od.APPOINTMENT.columns, [
            "AptNum", "PatNum", "AptDateTime", "AptStatus", "ProvNum", "ClinicNum", "InsPlan1", "InsPlan2",
            "DateTStamp",
        ])

    def test_change_filters(self) -> None:
        self.assertEqual(
            od.CARRIER.changed_filter, "SecDateTEdit >= %(since)s OR SecDateEntry >= DATE(%(since)s)"
        )
        self.assertEqual(od.PATPLAN.changed_filter, "SecDateTEdit >= %(since)s OR SecDateTEntry >= %(since)s")

    def test_enum_mappings_match_opendental_codes(self) -> None:
        self.assertIn("WHEN Gender = 0 THEN 'Male' WHEN Gender = 1 THEN 'Female' ELSE 'Unknown' END", od.PATIENT.select)
        self.assertIn("WHEN PatStatus = 6 THEN 'Prospective' ELSE 'Unknown' END AS PatientStatus", od.PATIENT.select)
        self.assertIn("WHEN Relationship = 8 THEN 'Dependent' ELSE 'Unknown' END", od.PATPLAN.select)
        self.assertIn("WHEN Ordinal = 1 THEN 'Primary insurance'", od.PATPLAN.select)
        self.assertIn("ELSE 'Not Used' END AS Ordinal", od.PATPLAN.select)

    async def test_missing_columns_uses_source_names_and_ignores_case(self) -> None:
        have = [
            (t.name, c.upper()) for t in od.OD_TABLES for c in t.source_columns if (t.name, c) != ("carrier", "ElectID")
        ]
        self.assertIn(("patient", "PATSTATUS"), have)
        with patch.object(od, "_fetch_all", AsyncMock(return_value=have)) as fetch:
            self.assertEqual(await od.missing_columns(MagicMock()), {"carrier": ["ElectID"]})
        _, sql, params, _ = fetch.await_args_list[0].args
        self.assertEqual(sql.count("%s"), len(params))  # aiomysql rejects a tuple as one parameter

    def test_zero_dates_and_odd_tinyints_are_cleaned(self) -> None:
        from db.repositories.mirror_repo import _clean
        row = _clean(ODInsSub.__table__, {"DateTerm": "0000-00-00", "DateEffective": date(2026, 1, 1), "ReleaseInfo": 2})
        self.assertEqual(row, {"DateTerm": None, "DateEffective": date(2026, 1, 1), "ReleaseInfo": True})


if __name__ == "__main__":
    unittest.main()
