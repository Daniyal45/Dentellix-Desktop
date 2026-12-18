import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from sqlmodel import select

from db import sqlite_db
from db.models import ClientSession, EligibilityChunk, utcnow
from db.mysql_db import test_connection
from db.repositories import session_repo

test_connection.__test__ = False  # type: ignore[attr-defined]  # prevent pytest from collecting this imported helper


def _make_cursor(fetchone_result=(1,), execute_error=None):
    cursor = MagicMock()
    cursor.__aenter__ = AsyncMock(return_value=cursor)
    cursor.__aexit__ = AsyncMock(return_value=False)
    cursor.execute = AsyncMock(side_effect=execute_error)
    cursor.fetchone = AsyncMock(return_value=fetchone_result)
    return cursor


class MySqlConnectionTest(unittest.IsolatedAsyncioTestCase):
    async def test_select_1_success_closes_resources(self) -> None:
        cursor = _make_cursor()
        connection = MagicMock()
        connection.cursor.return_value = cursor
        with patch("db.mysql_db.aiomysql.connect", new_callable=AsyncMock, return_value=connection) as connect:
            ok = await test_connection(
                "127.0.0.1", "opendental", "root", "top-secret-pw", 3306, timeout=3
            )
        self.assertTrue(ok)
        connect.assert_called_once_with(
            host="127.0.0.1",
            db="opendental",
            user="root",
            password="top-secret-pw",
            port=3306,
            connect_timeout=3,
        )
        cursor.execute.assert_called_once_with("SELECT 1")
        cursor.__aexit__.assert_called_once()
        connection.close.assert_called_once()

    async def test_failure_returns_false_and_never_logs_credentials(self) -> None:
        with patch("db.mysql_db.aiomysql.connect", new_callable=AsyncMock, side_effect=RuntimeError("boom")):
            with self.assertLogs("db.mysql_db", level="ERROR") as captured:
                ok = await test_connection("127.0.0.1", "opendental", "root", "top-secret-pw", 3306)
        self.assertFalse(ok)
        self.assertNotIn("top-secret-pw", "\n".join(captured.output))

    async def test_resources_closed_when_query_fails(self) -> None:
        cursor = _make_cursor(execute_error=RuntimeError("query failed"))
        connection = MagicMock()
        connection.cursor.return_value = cursor
        with patch("db.mysql_db.aiomysql.connect", new_callable=AsyncMock, return_value=connection):
            ok = await test_connection("127.0.0.1", "opendental", "root", "pw", 3306)
        self.assertFalse(ok)
        cursor.__aexit__.assert_called_once()
        connection.close.assert_called_once()


class SessionRepoTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = sqlite_db.init_sqlite(Path(self.tmp.name) / "client.db")

    def tearDown(self) -> None:
        self.engine.dispose()
        self.tmp.cleanup()

    def test_stale_sessions_table_is_rebuilt(self) -> None:
        with sqlite_db.get_sqlite_session() as session:
            conn = session.connection()
            conn.exec_driver_sql("DROP TABLE sessions")
            conn.exec_driver_sql("CREATE TABLE sessions (id INTEGER PRIMARY KEY, createdAt TEXT, token TEXT)")
            session.commit()
        self.engine.dispose()
        self.engine = sqlite_db.init_sqlite(Path(self.tmp.name) / "client.db")
        self.assertIsNone(session_repo.get_valid_session())

    def test_sessions_table_schema(self) -> None:
        with sqlite_db.get_sqlite_session() as session:
            conn = session.connection()
            tables = {
                row[0]
                for row in conn.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(sessions)")}
        self.assertIn("sessions", tables)
        self.assertTrue({"Id", "ExpiresAt", "CreatedAt", "Token"} <= columns)

    def test_snake_case_columns_are_renamed_in_place(self) -> None:
        with sqlite_db.get_sqlite_session() as session:
            conn = session.connection()
            conn.exec_driver_sql("DROP TABLE eligibilitychunk")
            conn.exec_driver_sql(
                "CREATE TABLE eligibilitychunk (id INTEGER PRIMARY KEY, created_at TEXT, updated_at TEXT,"
                " idempotency_key TEXT UNIQUE, status TEXT, payload_json TEXT, retry_count INTEGER)"
            )
            conn.exec_driver_sql(
                "INSERT INTO eligibilitychunk VALUES"
                " (7, '2026-12-01 00:00:00', '2026-12-01 00:00:00', 'k', 'UNPROCESSED', 'p', 0)"
            )
            session.commit()
        self.engine.dispose()
        self.engine = sqlite_db.init_sqlite(Path(self.tmp.name) / "client.db")
        with sqlite_db.get_sqlite_session() as session:
            chunk = session.exec(select(EligibilityChunk)).one()
        self.assertEqual((chunk.Id, chunk.IdempotencyKey, chunk.PayloadJson), (7, "k", "p"))

    def test_session_reuse_expiry_and_latest_only(self) -> None:
        self.assertIsNone(session_repo.get_valid_session())
        session_repo.save_session("token-one", utcnow() + timedelta(hours=1), "c")
        valid = session_repo.get_valid_session()
        self.assertIsNotNone(valid)
        assert valid is not None
        self.assertEqual(valid.Token, "token-one")
        self.assertIsNotNone(valid.CreatedAt)

        session_repo.save_session("token-two", utcnow() + timedelta(hours=2), "c")
        with sqlite_db.get_sqlite_session() as session:
            rows = list(session.exec(select(ClientSession)).all())
        self.assertEqual([r.Token for r in rows], ["token-two"])
        latest = session_repo.get_valid_session()
        assert latest is not None
        self.assertEqual(latest.Token, "token-two")

        session_repo.save_session("token-expired", utcnow() - timedelta(minutes=1), "c")
        self.assertIsNone(session_repo.get_valid_session())


if __name__ == "__main__":
    unittest.main()
