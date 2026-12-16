I've removed the implementation phases, task checkboxes, and project checklist. The revised `CLAUDE.md` focuses entirely on explaining the desktop application's architecture, responsibilities, technology stack, and coding conventions so Claude Code can understand the project context before implementing features.

# CLAUDE.md — Open Dental Desktop Client Architecture

## 1. Project Overview

The **Open Dental Desktop Client** is a Python-based background application installed on clinic Windows machines through an **NSIS `.exe` installer**.

Its primary responsibility is to act as a local integration agent between the clinic's **Open Dental MySQL database** and a centralized **FastAPI Cloud Server**.

The desktop application extracts patient appointment and eligibility information from Open Dental, prepares and submits eligibility requests to the cloud server, receives processed results, and writes the returned eligibility information back into the local Open Dental database.

The cloud server handles third-party integrations, including DentalXChange APIs. The desktop client is responsible for local database communication, data synchronization, request persistence, and result write-back.

The application must run continuously in the background without requiring manual interaction from clinic staff.

## 2. Technology Stack

The following libraries and technologies are selected for this project.

| Component            | Technology             | Responsibility                        |
| -------------------- | ---------------------- | ------------------------------------- |
| Programming Language | Python                 | Core application                      |
| Installer            | NSIS                   | Windows `.exe` installer              |
| Local Web Server     | Bottle                 | Local HTTP API                        |
| ORM                  | SQLModel               | SQLite and MySQL database operations  |
| MySQL Driver         | mysql-connector-python | Open Dental database connectivity     |
| Local Database       | SQLite                 | Request staging and application state |
| PDF Generation       | xhtml2pdf              | Eligibility PDF reports               |
| XML Processing       | xml.etree.ElementTree  | XML configuration processing          |
| Async Runtime        | asyncio                | Asynchronous task orchestration       |
| WebSocket Client     | websockets             | Persistent cloud communication        |
| HTTP Client          | httpx                  | REST API communication                |
| Encryption           | cryptocode             | Message and token payload encryption  |

These technologies are considered the project's locked stack. Do not introduce alternative libraries without discussing the architectural implications first.

## 3. Application Architecture

The desktop application consists of several independent internal components.

### 3.1 Application Entry Point and Process Supervision

The main application entry point is responsible for initializing and supervising the application's internal components.

The application must continuously run in the background.

It should supervise:

- Bottle local HTTP server.
- Async networking workers.
- WebSocket connection manager.
- Heartbeat service.
- Background synchronization workers.

If an internal component crashes unexpectedly, the supervisor should detect the failure, log the exception, and restart the affected component automatically.

Use exponential backoff when restarting failed components to prevent continuous restart loops.

The application should support graceful shutdown when Windows stops the process or service.

### 3.2 Open Dental MySQL Integration

The desktop client connects directly to the clinic's local Open Dental MySQL database.

It has two primary responsibilities:

**Data extraction**

- Read patient and appointment information required for eligibility verification.
- Identify appointments that require eligibility processing.
- Extract the necessary insurance and subscriber information.
- Prepare structured eligibility request data for submission to the cloud server.

**Data write-back**

- Receive processed eligibility results from the cloud server.
- Update the appropriate Open Dental records.
- Prevent duplicate writes when the same result is received multiple times.
- Maintain consistency between the cloud processing state and the local database.

Use SQLModel as the database integration layer, including its ability to execute raw SQL queries where necessary.

Open Dental database operations must be conservative to avoid affecting normal clinic operations.

Database connections should use small connection pools, parameterized queries, and short transactions.

Suggested connection pool configuration:

- `pool_size=2`
- `max_overflow=2`
- `pool_pre_ping=True`
- `pool_recycle=1800`

### 3.3 Local SQLite Database

SQLite is used as the desktop application's internal persistence layer.

It is separate from the Open Dental MySQL database and must never replace or modify Open Dental's database structure for application-specific state management.

Its responsibilities include:

- Storing eligibility request chunks.
- Maintaining submission and processing statuses.
- Persisting transaction identifiers.
- Persisting DentalXChange synchronization identifiers (`syncId`).
- Tracking retries and errors.
- Maintaining heartbeat information.
- Recovering pending operations after application restarts.

SQLite models (all in `db/models.py`):

**`AgentSettingsRow`** — single-row `settings` table persisting all application configuration.
Sensitive columns (`db_password`, `client_key`, `user_password`) hold field-level ciphertext on top
of the SQLCipher page-level encryption. This replaces any external configuration file; there is no
`settings.xml`.

**`EligibilityChunk`** — staging queue for eligibility requests, containing fields:

- `id`
- `idempotency_key`
- `status`
- `payload_json`
- `transaction_id`
- `sync_id`
- `retry_count`
- `error_code`
- `created_at`
- `updated_at`

**`ClientSession`** — stores the latest cloud JWT (token + expiry).

A `HeartbeatState` model maintains the latest heartbeat and acknowledgment information.

SQLite persistence is important because the application must recover its processing state after unexpected shutdowns, network interruptions, or Windows restarts.

### 3.4 Local Bottle HTTP Server

The desktop application exposes a local HTTP API using Bottle.

The local server provides communication between the desktop application and browser-based interfaces when required.

It should remain running in the background throughout the application's lifecycle.

Expected endpoints include:

- `/health` — Application health status.
- `/status` — Current synchronization and connection status.
- `/sync/trigger` — Manually trigger synchronization.

All routes must have proper exception handling and input validation.

An exception in an individual request handler must not terminate the Bottle server.

### 3.5 Cloud Communication

The desktop application communicates with the FastAPI Cloud Server using two communication mechanisms.

**HTTP communication using httpx**

HTTP requests handle operations that require explicit request-response interactions.

These include:

- Submitting eligibility request chunks.
- Retrieving transaction processing status.
- Fetching completed eligibility results.
- Communicating with cloud API endpoints using authentication tokens.

HTTP requests must implement appropriate timeouts, error handling, and retry mechanisms.

**WebSocket communication using websockets**

WebSockets maintain a persistent connection between the desktop client and the cloud server.

Their responsibilities include:

- Maintaining a real-time connection.
- Receiving server notifications.
- Detecting completed eligibility processing.
- Triggering immediate result retrieval.
- Receiving connection and processing-related events.

The WebSocket client must automatically reconnect after network interruptions using exponential backoff and jitter.

Incoming messages must be decrypted and validated before processing.

### 3.6 Heartbeat Service

The desktop application periodically sends heartbeat messages to the FastAPI Cloud Server.

The heartbeat interval should be configurable, with an initial target of 15–30 seconds.

Heartbeat information should include:

- Desktop agent identifier.
- Application version.
- Agent operational status.
- Open Dental database connectivity status.
- Pending eligibility queue count.
- Last successful synchronization information.

The server uses heartbeat information to determine whether a clinic's desktop agent is online and operational.

### 3.7 Eligibility Synchronization Service

The synchronization service coordinates the complete eligibility processing lifecycle.

The general processing flow is:

1. Identify unprocessed appointments in Open Dental.
2. Extract the required patient, appointment, and insurance information.
3. Prepare eligibility request chunks.
4. Persist chunks in SQLite.
5. Submit chunks to the FastAPI Cloud Server.
6. Store the returned `transactionId` and `syncId`.
7. Track processing status through WebSocket notifications and HTTP requests.
8. Retrieve completed eligibility results.
9. Validate and process the returned data.
10. Write eligibility results back into Open Dental.
11. Mark completed chunks in SQLite.

The processing lifecycle should support the following states:

`UNPROCESSED → SUBMITTED → POLLING → READY_TO_FETCH → COMPLETED`

A `FAILED` state should be available for unsuccessful operations.

The service must support application restarts, network interruptions, retries, and duplicate notifications without losing processing progress.

### 3.8 XML Document Handling

The application uses Python's built-in `xml.etree.ElementTree` library for XML document processing.

This covers reading and processing Open Dental XML documents (eligibility results, reports) where required.
Application configuration is **not** stored in XML — it lives in the SQLite `settings` table (see §3.3).

XML operations should be isolated in `docs/xml_handler.py` rather than scattered throughout the application.

### 3.9 PDF Report Generation

The desktop client is responsible for generating eligibility summary and audit PDF reports using `xhtml2pdf` (pure Python HTML-to-PDF; no GTK/native dependencies, which keeps the NSIS installer self-contained).

PDF generation should be isolated from the synchronization and networking layers.

Reports should contain the relevant eligibility information and processing details required by the clinic.

## 4. Security and Data Protection

Security is an important requirement because the application processes patient and insurance information.

### Encryption

Use `cryptocode` as the project's encryption mechanism for application messages and payloads exchanged with the cloud server.

Encryption and decryption operations must be isolated in a dedicated security module.

Use the configured secret key consistently across both systems.

### Data Validation

All incoming HTTP and WebSocket messages must be validated before processing.

Malformed, incomplete, or invalid messages must be rejected safely.

Decryption failures must not result in partially processed operations.

### Patient Information and Logging

Patient health information (PHI) must never appear in application logs.

Logs should contain operational identifiers and diagnostic information only, such as:

- `chunk_id`
- `transactionId`
- `syncId`
- Processing status
- Error codes
- Timestamps

Never log raw eligibility payloads, patient names, insurance information, or other sensitive patient data.

## 5. Asynchronous Programming and Thread Safety

The application uses `asyncio` for asynchronous orchestration and networking.

Blocking operations must never execute directly inside `async def` functions.

This includes:

- SQLite database operations.
- MySQL operations through `mysql-connector-python`.
- Bottle server operations.
- PDF generation.
- XML processing.

Use `asyncio.to_thread()` or dedicated worker threads to offload blocking operations.

Database sessions and connections must be managed safely and must not be shared concurrently across threads.

The application should maintain clear boundaries between asynchronous networking, synchronous database operations, and background processing.

## 6. Idempotency and Reliability

The desktop client must be designed to tolerate duplicate events and repeated requests.

The same eligibility result may arrive more than once because of WebSocket reconnections, HTTP retries, or repeated server notifications.

Therefore:

- Eligibility chunk submissions must use stable idempotency keys.
- Result write-back operations must be idempotent.
- Processing state must be persisted before relying on remote operations.
- Repeated notifications must not trigger duplicate database updates.
- Failed operations must be recoverable.
- Application restarts must not cause completed transactions to be processed again unnecessarily.

The application should prioritize data consistency and recoverability over processing speed.

## 7. Project Structure and Code Organization

Keep the application modular, with clear separation of responsibilities.

Suggested directory structure:

```
desktop-client/
│
├── main.py
├── config.py
│
├── web/
│   └── bottle_app.py
│
├── db/
│   ├── sqlite_db.py
│   ├── mysql_db.py
│   ├── models.py
│   └── repositories/
│
├── net/
│   ├── http_client.py
│   └── ws_client.py
│
├── security/
│   └── crypto.py
│
├── services/
│   ├── sync_service.py
│   ├── heartbeat_service.py
│   └── supervisor.py
│
├── docs/
│   ├── xml_handler.py
│   └── pdf_builder.py
│
├── installer/
│   └── setup.nsi
│
├── tests/
│
└── requirements.txt
```

Runtime application data, including SQLite databases, logs, and configuration, should be stored under:

```
<installation_directory>/
├── app/
├── database/
│   └── local.db
├── logs/
├── config/
└── main.exe
```

Application binaries should be installed in the directory selected by the user during installation (<installation_directory>). Runtime data, including SQLite databases, logs, and configuration, should be stored separately in a dedicated data directory. The installer must ensure appropriate write permissions for runtime data.

## 8. NSIS Windows Installer

The application is distributed through an NSIS installer that produces a standalone Windows `.exe` installer.

The installer is responsible for installing and configuring the desktop application on clinic machines.

It should support:

- Initial installation.
- Background application or service registration.
- Automatic recovery after application crashes.
- Application upgrades without losing existing SQLite data or configuration.
- Clean uninstallation.

Runtime data must remain separate from the application binaries so upgrades do not overwrite persistent application state.

## 9. Architectural Guidelines for Claude Code

When working on this project, follow these principles:

1. Preserve the architecture and locked technology stack described in this document.
2. Maintain strict separation between Open Dental MySQL, local SQLite, and cloud communication.
3. Keep the desktop client independent from the FastAPI server's internal implementation.
4. Treat the FastAPI server as an external cloud system accessed through documented HTTP and WebSocket contracts.
5. Keep database operations isolated in repositories or dedicated database modules.
6. Keep business logic inside service modules.
7. Keep networking code separate from synchronization logic.
8. Use type hints and clear function signatures.
9. Handle exceptions explicitly and avoid silently swallowing errors.
10. Design operations to be recoverable, idempotent, and safe for continuous background execution.
11. Never expose patient information in logs.
12. Do not introduce unnecessary dependencies or architectural complexity.
13. Follow the project's coding standards and existing conventions when implementing new functionality.

**Important:** This document describes the desktop client's architecture and technical context. It is not an implementation task list. Use separate feature specifications to determine what needs to be implemented and in what order.

The result is now an architecture/context document for Claude Code rather than an implementation checklist. You can keep implementation tasks in separate specification files.
