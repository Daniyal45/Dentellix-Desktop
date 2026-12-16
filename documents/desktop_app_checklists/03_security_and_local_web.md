# 03 — Security (`cryptocode`) & Local Bottle Web Server

## Scope
Provides symmetric payload encryption/decryption with fail-closed validation and exposes a resilient local HTTP control/status interface via `bottle`.

## Architectural Rules
- **Non-Blocking Event Loop:** Run `bottle` in a dedicated supervised thread; offload any blocking DB status queries inside routes safely.
- **Fail-Closed Security:** Never pass unvalidated or partially decrypted payloads downstream. Reject tampered or malformed ciphertext immediately.
- **Zero PHI in Logs:** Log HTTP status codes and route names only—never log request/response bodies containing patient or eligibility data.

## Implementation Checklist
- [ ] **Encryption & Payload Validation (`security/crypto.py`)**
  - [ ] Wrap `cryptocode.encrypt(plaintext, secret_key)` for outbound serialization.
  - [ ] Wrap `cryptocode.decrypt(ciphertext, secret_key)` for inbound deserialization.
  - [ ] Handle `cryptocode.decrypt` returning `False` (invalid key or corrupted/tampered ciphertext) by raising a dedicated `DecryptionError`.
  - [ ] Enforce strict JSON parsing and schema validation immediately after decryption (fail-closed if required fields or types are invalid).
- [ ] **Fault-Isolated Local Bottle Server (`web/bottle_app.py`)**
  - [ ] Initialize `bottle.Bottle()` application instance.
  - [ ] Implement global error/exception middleware/hooks so unhandled exceptions return structured JSON error responses (`500`/`400`) without crashing the server thread.
  - [ ] Implement `GET /health` endpoint reporting local server liveness.
  - [ ] Implement `GET /status` endpoint returning SQLite queue counts by status, OpenDental DB reachability, and last `HeartbeatState`.
  - [ ] Implement `POST /sync/trigger` endpoint to safely signal an immediate sync cycle.
  - [ ] Configure `bottle` to bind strictly to `127.0.0.1` on the configured local port.
