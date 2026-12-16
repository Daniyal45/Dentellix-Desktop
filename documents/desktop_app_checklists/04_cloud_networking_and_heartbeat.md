# 04 — Async Cloud Networking (`httpx`, `websockets`) & Heartbeat

## Scope
Handles asynchronous HTTPS communication with the FastAPI Cloud Server, real-time push notifications over WebSockets, and periodic agent health reporting.

## Architectural Rules
- **Non-Blocking Event Loop:** Keep all network I/O non-blocking using `httpx.AsyncClient` and `websockets`. Offload `cryptocode` decryption or SQLite lookups inside WebSocket handlers if needed so the event loop never stalls.
- **Zero PHI in Logs:** Log `chunk_id`, `transactionId`, `syncId`, HTTP status codes, and reconnect delays only.

## Implementation Checklist
- [ ] **Async HTTPS Client (`net/http_client.py`)**
  - [ ] Configure `httpx.AsyncClient` with explicit connect/read/write timeouts and bearer/API token auth headers.
  - [ ] Implement exponential backoff + retry logic for transient network/5xx errors.
  - [ ] Implement chunk submission (`POST`) sending encrypted/staged chunk to FastAPI and extracting `transactionId` and `response.syncId`.
  - [ ] Implement chunk status polling (`GET`) querying FastAPI using `transactionId` / `syncId`.
  - [ ] Implement processed result download (`GET`) retrieving final eligibility payload once ready.
- [ ] **Async WebSocket Listener (`net/ws_client.py`)**
  - [ ] Connect to FastAPI WebSocket endpoint using `asyncio` + `websockets` with auth headers/token.
  - [ ] Implement automatic reconnection loop with exponential backoff and randomized jitter on disconnect or network drop.
  - [ ] Decrypt incoming WebSocket frames using `security/crypto.py` (`cryptocode`).
  - [ ] Parse `"chunk_processed"` event messages and trigger immediate result fetch + OpenDental write-back for the referenced `transactionId` / `syncId`.
- [ ] **Periodic Heartbeat Loop**
  - [ ] Run async loop every 15–30 seconds (configurable).
  - [ ] Gather agent liveness, app version, OpenDental MySQL reachability status, and SQLite pending queue depth.
  - [ ] Transmit heartbeat payload to FastAPI and update local SQLite `HeartbeatState` (`last_sent_at`, `last_ack_at`, `status`).
