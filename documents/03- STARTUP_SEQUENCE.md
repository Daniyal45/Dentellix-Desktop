# Task: Implement SQLite Settings & Startup Initialization

Inspect the existing Python desktop application and implement a persistent SQLite-backed settings system.
Settings are stored as a single row in the local `client.db` database (the same SQLite file used for all
other agent state). There is no `settings.xml`.

## 1. Required File Placement

```text
dentellix-desktop/
├── db/
│   ├── models.py              # AgentSettingsRow + EligibilityChunk + ClientSession
│   ├── sqlite_db.py           # engine init, get_sqlite_session
│   └── repositories/
│       └── settings_repo.py   # upsert / fetch
├── security/
│   └── settings_manager.py   # collect inputs, encrypt/decrypt, ensure_settings
├── config.py                  # APP_DIR, SQLITE_PATH, LOGS_DIR
└── main.py                    # Startup orchestration
```

Responsibilities:
- `config.py`: Resolve application root and define paths. No `SETTINGS_PATH`.
- `db/models.py`: Define `AgentSettingsRow` SQLModel table.
- `db/repositories/settings_repo.py`: Raw SQLite CRUD — `upsert(row)` / `fetch()`.
- `security/settings_manager.py`: Collect terminal inputs, encrypt/decrypt, persist via repo.
- `main.py`: Coordinate startup.

Do not duplicate existing functionality. Adapt to existing modules where appropriate.

## 2. Application Paths

Use `pathlib.Path`.

- Development: `dentellix-desktop/` project root → `config.APP_DIR`
- Production: directory containing the installed executable
- SQLite (all state including settings): `<APP_DIR>/data/client.db` → `config.SQLITE_PATH`
- Logs: `<APP_DIR>/logs/`

There is no `settings.xml`. Settings are a single row in the `settings` SQLite table.

Add `data/` and `logs/` to `.gitignore`.

## 3. Settings Table Parameters

SQLite table `settings` (single row, defined as `AgentSettingsRow` in `db/models.py`):

**Database (OpenDental MySQL)**
| Column | Default |
|---|---|
| `db_host` | `127.0.0.1` |
| `db_name` | — |
| `db_user` | — |
| `db_password` | encrypted |
| `db_port` | `3306` |

**Cloud account**
| Column | Default |
|---|---|
| `client_key` | encrypted |
| `user_email` | — |
| `user_password` | encrypted |
| `base_url` | — |

**Metadata**
| Column | Default |
|---|---|
| `created_at` | UTC timestamp |
| `updated_at` | UTC timestamp |

Encrypt exactly these three values using `security.crypto` before persisting:
- `db_password`
- `client_key`
- `user_password`

Never store plaintext credentials. The SQLite file itself is SQLCipher-encrypted at page level
(a separate layer), so sensitive columns get an additional field-level encryption pass.

## 4. First-Time Initialization

On startup, if the `settings` table is empty:

Display:

`>> DentalXChange Client Started ✓`

Collect interactively in this order:
1. DB IP address (default `127.0.0.1` if left blank)
2. DB name (case sensitive) — required
3. DB login user — required
4. DB login password — masked input
5. DB port (default `3306` if left blank, validate 1–65535)
6. Client key — masked input
7. Account email — required
8. Account password — masked input
9. FastAPI Base URL — required, must start with `http://` or `https://`

Use `masked_input` (Windows console asterisk masking, falls back to `getpass`) for sensitive fields.
Validate required fields and port range. Encrypt sensitive values and upsert the row via `settings_repo`.

## 5. Subsequent Startup

If a row exists in the `settings` table, ask:

`>> Do you wish continue with the same config as previous session? Y/N`

- Y/y: Decrypt and return existing settings.
- N/n: Collect all inputs again and overwrite the row.
- Other input: Ask again.

If the stored row cannot be decrypted or is otherwise unusable, skip the reuse prompt, log a warning,
print `"Existing settings are unusable: <reason>"`, and collect fresh settings.
Never continue with incomplete configuration.

## 6. Open Dental Database Connection

After settings are resolved, test the MySQL connection using the configured credentials.

Use `mysql-connector-python`.

- Execute `SELECT 1`.
- Use try/except/finally.
- Set a connection timeout.
- Close cursor and connection reliably.
- Return success/failure.
- Never log credentials.

If connection fails, do not continue startup.

## 7. FastAPI Authentication

After successful MySQL connectivity, call:

`POST {base_url}/api/client_login`

Payload:

```json
{
  "Email": "user_email",
  "Password": "user_password",
  "ClientKey": "client_key"
}
```

Use HTTPX with timeout and appropriate async handling.

Expected response:

```json
{
  "Token": "JWT_TOKEN",
  "ExpiresAt": "2026-12-15T14:30:00Z",
  "ClientId": "CLIENT_ID"
}
```

Validate the response and handle HTTP, network, and parsing errors. Never log credentials or JWTs.

If login fails, log a warning and continue: the local copy of OpenDental does not need the cloud.

## 8. SQLite JWT Sessions

The `sessions` table in `client.db` stores the latest cloud JWT.

| Column | Type |
|---|---|
| Id | Auto-generated integer primary key |
| ExpiresAt | DateTime |
| CreatedAt | UTC DateTime, automatically generated |
| Token | Text |
| ClientId | Text, issued by the cloud on login |

Before cloud login:
- Reuse an existing unexpired JWT if available and it has a ClientId.
- Otherwise authenticate with FastAPI.
- Store the new JWT and expiry.
- Keep only the latest session.

The settings row and sessions row live in the same `client.db` file. Never store JWTs in the
settings row, and never store session tokens in the settings row.

## 9. Startup Sequence

Implement this order:

1. Resolve application paths.
2. **Initialize SQLite** (`client.db`) and create all tables including `settings`.
3. Load settings from the `settings` table, or collect them interactively if absent/unusable.
4. Decrypt sensitive setting values into memory (`AgentSettings` dataclass).
5. Test Open Dental MySQL connectivity.
6. Check for a valid saved JWT in the `sessions` table.
7. Authenticate with FastAPI if required. A failure does not stop startup.
8. Save the JWT session.
9. Make configuration and token available to application services.
10. Start the OpenDental copy (`mirror_service`). Cloud-bound services, including the appointment staging in
    `sync_service`, are on hold until Dentellix Cloud is ready.

**Important:** SQLite must be initialized before settings are accessed because settings live in SQLite.
Do not start background services before initialization succeeds.

## 10. Development Requirements

- Follow existing project conventions and architecture.
- Use SQLModel for agent-owned SQLite (`AgentSettingsRow`, `ClientSession`, `EligibilityChunk`).
- Use parameterized SQL.
- Use HTTPX for cloud communication.
- Maintain asyncio compatibility; avoid blocking the event loop.
- Do not modify Open Dental data during connection testing.
- Do not introduce unnecessary dependencies.
- Add appropriate error handling and sanitized logging.

## 11. Completion

After implementation, briefly report:
- Files created or modified.
- Final settings table schema with field types.
- Development and production database locations.
- Startup and JWT reuse behavior.
- Any missing environment variables or security requirements.
- Tests performed and any remaining issues.
