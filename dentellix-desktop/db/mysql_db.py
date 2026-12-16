"""Open Dental MySQL connectivity helpers (checklist 02, Docs/03 §6).

Read-only health checks only; credentials are never logged.
"""
import logging

import aiomysql

log = logging.getLogger(__name__)

DEFAULT_CONNECT_TIMEOUT = 5


async def test_connection(
    host: str,
    database: str,
    user: str,
    password: str,
    port: int,
    timeout: int = DEFAULT_CONNECT_TIMEOUT,
) -> bool:
    """Run ``SELECT 1`` against the Open Dental database. Returns success/failure."""
    conn = None
    try:
        conn = await aiomysql.connect(
            host=host,
            db=database,
            user=user,
            password=password,
            port=port,
            connect_timeout=timeout,
        )
        async with conn.cursor() as cursor:
            await cursor.execute("SELECT 1")
            row = await cursor.fetchone()
        if row is None or row[0] != 1:
            log.error("OpenDental MySQL connectivity check returned unexpected result")
            return False
        log.info("OpenDental MySQL connectivity check succeeded host=%s port=%s", host, port)
        return True
    except aiomysql.Error as exc:
        errno = exc.args[0] if exc.args else None
        log.error(
            "OpenDental MySQL connectivity check failed host=%s port=%s errno=%s", host, port, errno
        )
        return False
    except Exception as exc:
        log.error(
            "OpenDental MySQL connectivity check failed host=%s port=%s error=%s",
            host,
            port,
            type(exc).__name__,
        )
        return False
    finally:
        if conn is not None:
            conn.close()

