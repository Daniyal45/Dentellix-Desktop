# 06 — NSIS `.exe` Installer & Automated Test Suite

## Scope
Packages the Python desktop application into a production-ready Windows installer with service recovery and validates all critical subsystems with unit and integration tests.

## Architectural Rules
- **Data Preservation on Upgrade:** Upgrades must replace application binaries in `Program Files` without deleting or overwriting the clinic's SQLite database or configuration in `C:\ProgramData\<AppName>\`.

## Implementation Checklist
- [ ] **NSIS Windows Installer (`installer/setup.nsi`)**
  - [ ] **Clean Install:**
    - [ ] Install application binaries and runtime dependencies to `$PROGRAMFILES64\<AppName>\`.
    - [ ] Initialize `$APPDATA` / `C:\ProgramData\<AppName>\` directories (`data/`, `logs/`, `reports/`) and default config template if not present.
  - [ ] **Service / Background Registration:**
    - [ ] Register the desktop app as a Windows service or persistent background task.
    - [ ] Configure Windows Service Control Manager (SCM) failure recovery actions (`sc failure` -> restart service on 1st, 2nd, and subsequent failures).
  - [ ] **Upgrade / Reinstall Mode:**
    - [ ] Detect existing installation and gracefully stop running service/processes before copying files.
    - [ ] Overwrite application binaries while preserving `C:\ProgramData\<AppName>\` (SQLite DB and config).
    - [ ] Restart the service automatically upon completion.
  - [ ] **Clean Uninstallation:**
    - [ ] Stop and remove the Windows service/background registration.
    - [ ] Remove binaries from `Program Files` and registry uninstall entries (with optional prompt for `ProgramData` cleanup).
- [ ] **Unit & Integration Tests (`tests/`)**
  - [ ] **Security Tests:** Verify `cryptocode` round-trip encryption/decryption, wrong-key rejection, and tampered ciphertext fail-closed behavior.
  - [ ] **Database & Idempotency Tests:** Verify `EligibilityChunk` state transitions, `transactionId`/`syncId` persistence, and prevention of duplicate OpenDental MySQL write-backs.
  - [ ] **Networking & Heartbeat Tests:** Verify `websockets` exponential backoff reconnection, `"chunk_processed"` ping handling, and periodic heartbeat updates to `HeartbeatState`.
  - [ ] **Web & Supervisor Resilience Tests:** Verify `bottle` route exception isolation (malformed input does not kill server) and `main.py` watchdog auto-restart on simulated worker crashes.
