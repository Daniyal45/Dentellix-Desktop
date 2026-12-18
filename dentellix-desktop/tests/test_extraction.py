import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from sqlmodel import col, select

from db import sqlite_db
from db.models import ChunkStatus, EligibilityChunk
from db.repositories import chunk_repo, opendental_repo
from services import runtime
from services.sync_service import extract_once


class ExtractionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = sqlite_db.init_sqlite(Path(self.tmp.name) / "test.db")
        runtime.set_context(MagicMock(client_id="client-1"))

    def tearDown(self) -> None:
        runtime.clear_context()
        self.engine.dispose()
        self.tmp.cleanup()

    def _chunks(self) -> list[EligibilityChunk]:
        with sqlite_db.get_sqlite_session() as s:
            return list(s.exec(select(EligibilityChunk).order_by(col(EligibilityChunk.Id))).all())

    def test_one_chunk_per_date_and_rerun_is_idempotent(self) -> None:
        by_day = {date(2026, 12, 14): [{"AptNum": 1}], date(2026, 12, 16): [{"AptNum": 2}]}
        extract_once(by_day, date(2026, 12, 14), 6)
        first = self._chunks()
        self.assertEqual(len(first), 2)
        for c in first:
            payload = json.loads(c.PayloadJson)
            self.assertEqual(c.IdempotencyKey, f"appt-date:{payload['AppointmentDate']}")
            self.assertEqual(c.Status, ChunkStatus.UNPROCESSED)
            self.assertTrue(payload["Appointments"])
            self.assertEqual(c.ClientId, "client-1")

        results = extract_once(by_day, date(2026, 12, 14), 6)
        self.assertEqual(set(results), {"unchanged"})
        self.assertEqual(
            [(c.Id, c.PayloadJson) for c in first], [(c.Id, c.PayloadJson) for c in self._chunks()]
        )

    def test_date_without_appointments_drops_its_unsent_chunk(self) -> None:
        extract_once({date(2026, 12, 14): [{"AptNum": 1}]}, date(2026, 12, 14), 0)
        self.assertEqual(extract_once({}, date(2026, 12, 14), 0), {"discarded": 1})
        self.assertEqual(self._chunks(), [])

    def test_only_unprocessed_chunks_are_overwritten(self) -> None:
        self.assertEqual(chunk_repo.stage_chunk("k", "a", "client-1")[1], "created")
        self.assertEqual(chunk_repo.stage_chunk("k", "b", "client-1")[1], "refreshed")
        with sqlite_db.get_sqlite_session() as s:
            chunk = s.exec(select(EligibilityChunk)).one()
            chunk.Status = ChunkStatus.SUBMITTED
            s.add(chunk)
            s.commit()
        self.assertEqual(chunk_repo.stage_chunk("k", "c", "client-1")[1], "stale")
        self.assertEqual(self._chunks()[0].PayloadJson, "b")

    def test_unsent_chunk_takes_a_new_client_id(self) -> None:
        chunk_repo.stage_chunk("k", "a", "old")
        self.assertEqual(chunk_repo.stage_chunk("k", "a", "new")[1], "refreshed")
        self.assertEqual(self._chunks()[0].ClientId, "new")


class FetchAppointmentsTest(unittest.IsolatedAsyncioTestCase):
    async def test_rows_are_grouped_by_date_with_their_plans_and_procedures(self) -> None:
        person = {"PatNum": 8, "FName": "A", "LName": "B", "Birthdate": date(1990, 1, 2), "Gender": 1}
        appointment = {
            **person, "AptNum": 3, "AptDateTime": datetime(2026, 12, 14, 9), "AptStatus": 1,
            "ProvNum": 1, "ProvFName": "C", "ProvLName": "D", "NationalProvID": "123",
        }
        plan = {
            **person, "InsuredPatNum": 8, "Ordinal": 1, "Relationship": 2, "InsSubNum": 5,
            "SubscriberID": "S", "GroupNum": "G", "CarrierName": "N", "ElectID": "E",
        }
        cursor = AsyncMock()
        cursor.fetchall.side_effect = [[appointment], [plan], [{"AptNum": 3, "ProcCode": "D0120"}]]
        conn = MagicMock()
        conn.cursor.return_value.__aenter__.return_value = cursor

        by_day = await opendental_repo.fetch_appointments(conn, date(2026, 12, 14), date(2026, 12, 14))

        [apt] = by_day[date(2026, 12, 14)]
        self.assertEqual(apt["Plans"][0]["Relationship"], "Child")
        self.assertEqual(apt["Plans"][0]["Subscriber"]["Birthdate"], "1990-01-02")
        self.assertEqual(apt["Procedures"], [{"ProcCode": "D0120"}])


if __name__ == "__main__":
    unittest.main()
