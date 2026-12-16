# Desktop Python App — Feature Checklist Index

This repository breaks down the **Desktop Python App** specification and implementation tasks into modular, feature-focused checklists.

## Architecture & Locked Stack Summary
- **Installer:** NSIS (`.nsi` script producing `.exe` Windows installer)
- **Local Web Server:** `bottle` (crash-resilient, auto-restarting)
- **ORM:** `sqlmodel` (for both local SQLite and OpenDental MySQL)
- **MySQL Driver:** `mysql-connector-python` (`mysql+mysqlconnector://`)
- **PDF Reports:** `xhtml2pdf`
- **XML Processing:** Python standard library (`xml.etree.ElementTree`)
- **Async & Networking:** `asyncio`, `websockets`, `httpx`
- **Encryption:** `cryptocode`

## Global Engineering Guardrails
- **Non-Blocking Event Loop:** Never run blocking SQLite, MySQL, `bottle`, `xhtml2pdf`, or `xml.etree.ElementTree` calls directly inside `async def` functions—always offload with `asyncio.to_thread()` or dedicated worker threads.
- **OpenDental DB Protection:** Keep MySQL connection pools small (`pool_size=2, max_overflow=2, pool_pre_ping=True`), use parameterized queries, and keep transactions brief so clinic workstations never block.
- **Zero PHI in Logs:** Never log patient identifiers or raw eligibility payloads—log `chunk_id`, `transactionId`, `syncId`, status, and error codes only.

## Feature Checklists
1. **[01_core_supervision.md](./01_core_supervision.md)** — Project skeleton, `C:\ProgramData` configuration, process/thread watchdog supervisor, and graceful Windows shutdown handling.
2. **[02_database_layer.md](./02_database_layer.md)** — Dual-database setup (`SQLModel` + SQLite + OpenDental MySQL), schema models, conservative pooling, and idempotent write-backs.
3. **[03_security_and_local_web.md](./03_security_and_local_web.md)** — `cryptocode` encryption/decryption wrapper, schema validation, and fault-isolated `bottle` local endpoints.
4. **[04_cloud_networking_and_heartbeat.md](./04_cloud_networking_and_heartbeat.md)** — Async `httpx` client, auto-reconnecting `websockets` listener, and periodic heartbeat reporting.
5. **[05_sync_orchestration_and_documents.md](./05_sync_orchestration_and_documents.md)** — End-to-end chunk state machine, `xml.etree.ElementTree` handler, and `xhtml2pdf` builder.
6. **[06_installer_and_testing.md](./06_installer_and_testing.md)** — NSIS `.exe` Windows installer (install/upgrade/uninstall) and comprehensive unit/integration test suite.
