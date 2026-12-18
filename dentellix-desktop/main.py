"""Desktop agent entry point. Startup initialization followed by background services (Docs/03)."""
import asyncio
import logging
from logging.handlers import RotatingFileHandler

import config
import security.settings_manager as settings_manager
from db.mysql_db import test_connection
from db.sqlite_db import init_sqlite
from services import auth_service, runtime
from services.mirror_service import run_mirror_loop

log = logging.getLogger("agent")


def setup_logging(level: str) -> None:
    file_handler = RotatingFileHandler(
        config.LOGS_DIR / "agent.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8"
    )
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[file_handler, logging.StreamHandler()],
    )


async def main() -> int:
    """Run the startup sequence, then start background services. Returns the exit code."""
    tuning = config.load_settings()
    setup_logging(tuning.log_level)
    log.info("agent startup, app dir=%s", config.APP_DIR)
    settings_manager.print_banner()

    # 1. Local SQLite database (settings + sessions + staging queues).
    try:
        engine = await asyncio.to_thread(init_sqlite, config.SQLITE_PATH)
    except Exception as exc:
        log.error("local SQLite initialization failed error=%s", type(exc).__name__)
        return 1

    try:
        # 2-3. Load or collect settings from SQLite, decrypt sensitive values.
        try:
            agent_settings = await asyncio.to_thread(settings_manager.ensure_settings)
        except settings_manager.SettingsError as exc:
            log.error("configuration initialization failed: %s", exc)
            return 1
        except (EOFError, KeyboardInterrupt):
            log.error("configuration input interrupted; startup aborted")
            return 1

        # 5. Open Dental MySQL connectivity (read-only SELECT 1).
        connected = await test_connection(
            host=agent_settings.db_host,
            database=agent_settings.db_name,
            user=agent_settings.db_user,
            password=agent_settings.db_password,
            port=agent_settings.db_port,
        )
        if not connected:
            log.error("Open Dental MySQL connection failed; startup aborted")
            return 1

        # 6-8. Reuse a valid saved JWT, otherwise authenticate with FastAPI and store it.
        # The OpenDental copy does not need the cloud, so a failed login does not stop startup.
        token = expires_at = client_id = None
        try:
            token, expires_at, client_id = await auth_service.ensure_token(agent_settings)
        except auth_service.AuthenticationError as exc:
            log.warning("cloud authentication failed, continuing without the cloud: %s", exc)

        # 9. Make configuration and token available to application services.
        runtime.set_context(runtime.RuntimeContext(agent_settings, token, expires_at, client_id))
        log.info("startup complete; starting background services")

        # 10. Background services start only after initialization succeeded.
        # On hold until Dentellix Cloud is ready: sync_service.run_extraction_loop (stages cloud uploads).
        await run_mirror_loop(tuning.mirror_interval_seconds)
        return 0
    finally:
        engine.dispose()
        runtime.clear_context()
        log.info("agent stopped")


if __name__ == "__main__":
    try:
        # On Ctrl+C asyncio.run cancels the loop and waits for an in-flight to_thread commit.
        exit_code = asyncio.run(main())
    except KeyboardInterrupt:
        exit_code = 0
    raise SystemExit(exit_code)
