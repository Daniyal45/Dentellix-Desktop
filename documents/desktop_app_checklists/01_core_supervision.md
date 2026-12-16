# 01 — Core Project Skeleton, Config & Watchdog Supervision

## Scope
Establishes the directory structure, Windows-compliant runtime storage paths, top-level crash-resilient process/thread supervisor, and clean shutdown lifecycle.

## Architectural Rules
- **Windows Runtime Storage:** Store mutable SQLite databases, logs, and local configuration in `C:\ProgramData\<AppName>\` (never inside `Program Files`).
- **Zero PHI in Logs:** Configure structured logging formatters to emit only `chunk_id`, `transactionId`, `syncId`, status, and error codes.

## Implementation Checklist
- [ ] **Directory Layout Setup**
  - [ ] Create root entrypoints: `main.py`, `config.py`.
  - [ ] Create feature packages: `web/`, `db/`, `net/`, `security/`, `docs/`, `services/`, `installer/`, `tests/`.
- [ ] **Configuration Management (`config.py`)**
  - [ ] Implement path resolution using `pathlib.Path` targeting `C:\ProgramData\<AppName>\`.
  - [ ] Auto-create runtime subdirectories (`data/`, `logs/`, `reports/`) on startup if missing.
  - [ ] Load environment/config settings (FastAPI URL, WebSocket URL, MySQL credentials, `cryptocode` secret key, heartbeat interval).
- [ ] **Watchdog & Process/Thread Supervisor (`main.py`)**
  - [ ] Monitor the `bottle` local web server thread/process and restart automatically on unexpected exit.
  - [ ] Monitor `asyncio` background workers (sync loop, WebSocket client, heartbeat loop) and restart on unhandled exceptions.
  - [ ] Implement exponential backoff with jitter on repeated worker/server crashes to prevent tight restart loops.
  - [ ] Log crash tracebacks/error codes cleanly without exposing PHI.
- [ ] **Graceful Shutdown Handling**
  - [ ] Register handlers for Windows service/process stop signals (`SIGINT`, `SIGTERM`, `SIGBREAK` / Windows service stop events).
  - [ ] Cancel active `asyncio` tasks cleanly, allow in-flight DB transactions to commit/rollback safely, and close DB engine pools before exit.
