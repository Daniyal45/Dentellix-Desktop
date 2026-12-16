import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from sqlmodel import select

from db import sqlite_db
from db.models import ChunkStatus, EligibilityChunk
from db.repositories import chunk_repo, opendental_repo
from services.sync_service import extract_once


class ExtractionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = sqlite_db.init_sqlite(Path(self.tmp.name) / "test.db")

    def tearDown(self) -> None:
        self.engine.dispose()
        self.tmp.cleanup()

    def _chunks(self) -> list[EligibilityChunk]:
        with sqlite_db.get_sqlite_session() as s:
            return list(s.exec(select(EligibilityChunk).order_by(EligibilityChunk.id)).all())

    def test_one_chunk_per_date_and_rerun_is_idempotent(self) -> None:
        by_day = {date(2026, 12, 14): [{"AptNum": 1}], date(2026, 12, 16): [{"AptNum": 2}]}
        extract_once(by_day, date(2026, 12, 14), 6)
        first = self._chunks()
        self.assertEqual(len(first), 2)
        for c in first:
            payload = json.loads(c.payload_json)
            self.assertEqual(c.idempotency_key, f"appt-date:{payload['appointment_date']}")
            self.assertEqual(c.status, ChunkStatus.UNPROCESSED)
            self.assertTrue(payload["appointments"])

        results = extract_once(by_day, date(2026, 12, 14), 6)
        self.assertEqual(set(results), {"unchanged"})
        self.assertEqual(
            [(c.id, c.payload_json) for c in first], [(c.id, c.payload_json) for c in self._chunks()]
        )

    def test_date_without_appointments_drops_its_unsent_chunk(self) -> None:
        extract_once({date(2026, 12, 14): [{"AptNum": 1}]}, date(2026, 12, 14), 0)
        self.assertEqual(extract_once({}, date(2026, 12, 14), 0), {"discarded": 1})
        self.assertEqual(self._chunks(), [])

    def test_only_unprocessed_chunks_are_overwritten(self) -> None:
        self.assertEqual(chunk_repo.stage_chunk("k", "a")[1], "created")
        self.assertEqual(chunk_repo.stage_chunk("k", "b")[1], "refreshed")
        with sqlite_db.get_sqlite_session() as s:
            chunk = s.exec(select(EligibilityChunk)).one()
            chunk.status = ChunkStatus.SUBMITTED
            s.add(chunk)
            s.commit()
        self.assertEqual(chunk_repo.stage_chunk("k", "c")[1], "stale")
        self.assertEqual(self._chunks()[0].payload_json, "b")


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
        self.assertEqual(apt["plans"][0]["Relationship"], "Child")
        self.assertEqual(apt["plans"][0]["subscriber"]["Birthdate"], "1990-01-02")
        self.assertEqual(apt["procedures"], [{"ProcCode": "D0120"}])


if __name__ == "__main__":
    unittest.main()
