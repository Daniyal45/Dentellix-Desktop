import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import config
import main as agent_main
from security.settings_manager import AgentSettings
from services import auth_service, runtime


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


class StartupFlowTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        runtime.clear_context()
        self.tuning = config.Settings()
        self.agent_settings = _settings()

    def tearDown(self) -> None:
        runtime.clear_context()

    def _base_patches(self, **overrides):
        defaults = {
            "load_settings": patch.object(agent_main.config, "load_settings", return_value=self.tuning),
            "setup_logging": patch.object(agent_main, "setup_logging"),
            "print_banner": patch.object(agent_main.settings_manager, "print_banner"),
            "ensure_settings": patch.object(
                agent_main.settings_manager, "ensure_settings", return_value=self.agent_settings
            ),
        }
        defaults.update(overrides)
        return defaults

    async def test_mysql_failure_aborts_startup_before_services(self) -> None:
        engine = MagicMock()
        auth = AsyncMock()
        loop = AsyncMock()
        patches = self._base_patches(**{
            "init_sqlite": patch.object(agent_main, "init_sqlite", return_value=engine),
            "test_connection": patch.object(agent_main, "test_connection", return_value=False),
            "auth": patch.object(agent_main.auth_service, "ensure_token", new=auth),
            "loop": patch.object(agent_main, "run_mirror_loop", new=loop),
        })
        with patches["load_settings"], patches["setup_logging"], patches["print_banner"], \
                patches["ensure_settings"], patches["init_sqlite"], patches["test_connection"], \
                patches["auth"], patches["loop"]:
            exit_code = await agent_main.main()
        self.assertEqual(exit_code, 1)
        auth.assert_not_awaited()
        loop.assert_not_awaited()
        engine.dispose.assert_called_once()
        with self.assertRaises(RuntimeError):
            runtime.get_context()

    async def test_successful_startup_sets_context_then_starts_services(self) -> None:
        events: list[str] = []
        engine = MagicMock()
        engine.dispose.side_effect = lambda: events.append("dispose")
        expires = datetime.now(timezone.utc) + timedelta(hours=1)

        async def fake_auth(settings: AgentSettings):
            events.append("auth")
            return "jwt-token", expires, "client-1"

        async def fake_loop(interval_seconds: int) -> None:
            events.append("services")
            self.assertEqual(interval_seconds, self.tuning.mirror_interval_seconds)
            context = runtime.get_context()
            self.assertEqual((context.token, context.client_id), ("jwt-token", "client-1"))
            self.assertEqual(context.settings, self.agent_settings)

        patches = self._base_patches(**{
            "init_sqlite": patch.object(agent_main, "init_sqlite", return_value=engine),
            "test_connection": patch.object(agent_main, "test_connection", return_value=True),
            "auth": patch.object(agent_main.auth_service, "ensure_token", new=fake_auth),
            "loop": patch.object(agent_main, "run_mirror_loop", new=fake_loop),
        })
        with patches["load_settings"], patches["setup_logging"], patches["print_banner"], \
                patches["ensure_settings"], patches["init_sqlite"], patches["test_connection"], \
                patches["auth"], patches["loop"]:
            exit_code = await agent_main.main()
        self.assertEqual(exit_code, 0)
        self.assertEqual(events, ["auth", "services", "dispose"])
        engine.dispose.assert_called_once()
        with self.assertRaises(RuntimeError):
            runtime.get_context()

    async def test_sqlite_failure_aborts_before_settings(self) -> None:
        patches = self._base_patches(**{
            "init_sqlite": patch.object(
                agent_main, "init_sqlite", side_effect=OSError("disk full")
            ),
        })
        with patches["load_settings"], patches["setup_logging"], patches["print_banner"], \
                patches["ensure_settings"], patches["init_sqlite"]:
            exit_code = await agent_main.main()
        self.assertEqual(exit_code, 1)

    async def test_settings_error_aborts_startup(self) -> None:
        engine = MagicMock()
        patches = self._base_patches(**{
            "init_sqlite": patch.object(agent_main, "init_sqlite", return_value=engine),
            "ensure_settings": patch.object(
                agent_main.settings_manager,
                "ensure_settings",
                side_effect=agent_main.settings_manager.SettingsError("bad settings"),
            ),
        })
        with patches["load_settings"], patches["setup_logging"], patches["print_banner"], \
                patches["ensure_settings"], patches["init_sqlite"]:
            exit_code = await agent_main.main()
        self.assertEqual(exit_code, 1)
        engine.dispose.assert_called_once()

    async def test_auth_failure_still_starts_the_mirror(self) -> None:
        async def fake_loop(interval_seconds: int) -> None:
            context = runtime.get_context()
            contexts.append((context.token, context.client_id))
            self.assertEqual(context.settings, self.agent_settings)

        contexts: list[tuple] = []
        engine = MagicMock()
        auth = AsyncMock(side_effect=auth_service.AuthenticationError("status 401"))
        patches = self._base_patches(**{
            "init_sqlite": patch.object(agent_main, "init_sqlite", return_value=engine),
            "test_connection": patch.object(agent_main, "test_connection", return_value=True),
            "auth": patch.object(agent_main.auth_service, "ensure_token", new=auth),
            "loop": patch.object(agent_main, "run_mirror_loop", new=fake_loop),
        })
        with patches["load_settings"], patches["setup_logging"], patches["print_banner"], \
                patches["ensure_settings"], patches["init_sqlite"], patches["test_connection"], \
                patches["auth"], patches["loop"]:
            exit_code = await agent_main.main()
        self.assertEqual(exit_code, 0)
        auth.assert_awaited_once()
        self.assertEqual(contexts, [(None, None)])
        engine.dispose.assert_called_once()
        with self.assertRaises(RuntimeError):
            runtime.get_context()


if __name__ == "__main__":
    unittest.main()
