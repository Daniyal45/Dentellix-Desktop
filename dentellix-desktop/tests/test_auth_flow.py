import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from db import sqlite_db
from db.repositories import session_repo
from net.http_client import CloudAuthError, client_login
from security.settings_manager import AgentSettings
from services import auth_service


def _settings() -> AgentSettings:
    return AgentSettings(
        db_host="127.0.0.1",
        db_name="opendental",
        db_user="root",
        db_password="db-pass",
        db_port=3306,
        client_key="client-key",
        user_email="admin@example.com",
        user_password="acct-pass",
        base_url="http://api.test",
    )


class ClientLoginTest(unittest.IsolatedAsyncioTestCase):
    async def test_login_posts_expected_payload_and_parses_response(self) -> None:
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["method"] = request.method
            seen["url"] = str(request.url)
            seen["body"] = json.loads(request.content)
            return httpx.Response(
                200, json={"token": "jwt-token", "expires_at": "2026-12-15T14:30:00Z"}
            )

        token, expires_at = await client_login(
            "http://api.test/",
            "admin@example.com",
            "acct-pass",
            "client-key",
            transport=httpx.MockTransport(handler),
        )
        self.assertEqual(token, "jwt-token")
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(seen["url"], "http://api.test/api/client_login")
        self.assertEqual(
            seen["body"],
            {"email": "admin@example.com", "password": "acct-pass", "client_key": "client-key"},
        )
        self.assertEqual(expires_at, datetime(2026, 12, 15, 14, 30, tzinfo=timezone.utc))

    async def test_login_errors_are_sanitized(self) -> None:
        cases = [
            (httpx.Response(401, json={"detail": "bad credentials"}), "status 401"),
            (httpx.Response(200, text="not json"), "invalid JSON"),
            (httpx.Response(200, json={"expires_at": "2026-12-15T14:30:00Z"}), "missing token"),
            (httpx.Response(200, json={"token": "jwt"}), "missing expires_at"),
        ]
        for response, expected in cases:
            transport = httpx.MockTransport(lambda request, r=response: r)
            with self.subTest(expected=expected), self.assertRaises(CloudAuthError) as ctx:
                await client_login(
                    "http://api.test", "admin@example.com", "acct-pass", "client-key",
                    transport=transport,
                )
            self.assertIn(expected, str(ctx.exception))
            self.assertNotIn("acct-pass", str(ctx.exception))
            self.assertNotIn("client-key", str(ctx.exception))

        def network_failure(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no route", request=request)

        with self.assertRaises(CloudAuthError) as ctx:
            await client_login(
                "http://api.test", "admin@example.com", "acct-pass", "client-key",
                transport=httpx.MockTransport(network_failure),
            )
        self.assertIn("request failed", str(ctx.exception))
        self.assertNotIn("acct-pass", str(ctx.exception))

class AuthServiceTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = sqlite_db.init_sqlite(Path(self.tmp.name) / "client.db")

    def tearDown(self) -> None:
        self.engine.dispose()
        self.tmp.cleanup()

    async def test_reuses_valid_saved_session_without_network_call(self) -> None:
        expires = datetime.now(timezone.utc) + timedelta(hours=1)
        session_repo.save_session("saved-jwt", expires)
        with patch("services.auth_service.client_login", new=AsyncMock()) as login:
            token, expiry = await auth_service.ensure_token(_settings())
        self.assertEqual(token, "saved-jwt")
        self.assertEqual(expiry.replace(microsecond=0), expires.replace(microsecond=0))
        login.assert_not_awaited()

    async def test_logs_in_and_stores_new_session_when_none_saved(self) -> None:
        expires = datetime.now(timezone.utc) + timedelta(hours=2)
        login = AsyncMock(return_value=("new-jwt", expires))
        with patch("services.auth_service.client_login", new=login):
            token, expiry = await auth_service.ensure_token(_settings())
        self.assertEqual(token, "new-jwt")
        self.assertEqual(expiry, expires)
        login.assert_awaited_once_with(
            base_url="http://api.test",
            email="admin@example.com",
            password="acct-pass",
            client_key="client-key",
        )
        saved = session_repo.get_valid_session()
        self.assertIsNotNone(saved)
        assert saved is not None
        self.assertEqual(saved.token, "new-jwt")

    async def test_logs_in_again_when_saved_session_expired(self) -> None:
        session_repo.save_session("old-jwt", datetime.now(timezone.utc) - timedelta(minutes=1))
        expires = datetime.now(timezone.utc) + timedelta(hours=2)
        login = AsyncMock(return_value=("fresh-jwt", expires))
        with patch("services.auth_service.client_login", new=login):
            token, _ = await auth_service.ensure_token(_settings())
        self.assertEqual(token, "fresh-jwt")
        login.assert_awaited_once()
        saved = session_repo.get_valid_session()
        assert saved is not None
        self.assertEqual(saved.token, "fresh-jwt")

    async def test_authentication_error_is_raised(self) -> None:
        login = AsyncMock(side_effect=CloudAuthError("cloud login failed with status 401"))
        with patch("services.auth_service.client_login", new=login):
            with self.assertRaises(auth_service.AuthenticationError) as ctx:
                await auth_service.ensure_token(_settings())
        self.assertIn("401", str(ctx.exception))
        self.assertNotIn("acct-pass", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
