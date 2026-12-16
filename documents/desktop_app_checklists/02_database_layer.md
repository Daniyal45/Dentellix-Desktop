# 02 — Dual-Database Layer (`SQLModel` + SQLite + OpenDental MySQL)

## Scope
Manages local state persistence in SQLite and safe, low-impact extraction and write-back operations against the clinic's OpenDental MySQL database.

## Architectural Rules
- **Non-Blocking Event Loop:** All `SQLModel` / SQLite / `mysql-connector-python` calls are synchronous—always execute them via `asyncio.to_thread()` or dedicated worker threads when called from async workflows.
- **OpenDental DB Protection:** Enforce `pool_size=2, max_overflow=2, pool_pre_ping=True, pool_recycle=1800`, use parameterized queries exclusively, and keep transactions short so clinic workstations never lock or stall.

## Implementation Checklist
- [ ] **Local SQLite Engine (`db/sqlite_db.py`)**
  - [ ] Configure `SQLModel` SQLite engine pointing to `C:\ProgramData\<AppName>\data\state.db`.
  - [ ] Enable SQLite WAL mode (`PRAGMA journal_mode=WAL;`) and reasonable busy timeout for concurrent thread safety.
  - [ ] Provide a clean session factory / context manager (`get_sqlite_session()`).
  - [ ] Run schema initialization (`SQLModel.metadata.create_all`) on startup.
- [ ] **SQLite Data Models (`db/models.py`)**
  - [ ] Define `AgentSettingsRow` table (`settings`) with fields:
    - [ ] `id` (Primary Key)
    - [ ] `db_host` (String, default `127.0.0.1`)
    - [ ] `db_name`, `db_user` (String, required)
    - [ ] `db_password` (String, encrypted ciphertext)
    - [ ] `db_port` (Integer, default `3306`)
    - [ ] `client_key` (String, encrypted ciphertext)
    - [ ] `user_email` (String)
    - [ ] `user_password` (String, encrypted ciphertext)
    - [ ] `base_url` (String)
    - [ ] `created_at` & `updated_at` (UTC timestamps)
  - [ ] Define `EligibilityChunk` table with fields:
    - [ ] `id` (Primary Key)
    - [ ] `idempotency_key` (Unique indexed string to prevent duplicate staging/write-backs)
    - [ ] `status` (Enum/String: `UNPROCESSED`, `SUBMITTED`, `POLLING`, `READY_TO_FETCH`, `COMPLETED`, `FAILED`)
    - [ ] `payload_json` (Serialized chunk payload)
    - [ ] `transaction_id` (String, nullable, indexed)
    - [ ] `sync_id` (String, nullable, indexed)
    - [ ] `retry_count` (Integer, default `0`)
    - [ ] `error_code` (String, nullable)
    - [ ] `created_at` & `updated_at` (UTC timestamps)
  - [ ] Define `HeartbeatState` table with fields:
    - [ ] `id` (Primary Key)
    - [ ] `last_sent_at` (UTC timestamp, nullable)
    - [ ] `last_ack_at` (UTC timestamp, nullable)
    - [ ] `status` (String)
- [ ] **OpenDental MySQL Engine (`db/mysql_db.py`)**
  - [ ] Configure `SQLModel` engine with `mysql+mysqlconnector://` driver.
  - [ ] Apply strict pooling limits: `pool_size=2, max_overflow=2, pool_pre_ping=True, pool_recycle=1800`.
  - [ ] Add lightweight health-check query helper (`SELECT 1`) for heartbeat DB reachability checks.
- [ ] **OpenDental Repository Operations**
  - [ ] Implement parameterized extraction query to pull pending eligibility requests without locking clinic tables.
  - [ ] Stage extracted records into SQLite `EligibilityChunk` using `idempotency_key` deduplication.
  - [ ] Implement idempotent write-back function to update OpenDental MySQL with processed eligibility results (verifying record has not already been written).
