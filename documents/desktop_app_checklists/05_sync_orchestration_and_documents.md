# 05 — End-to-End Chunk Orchestration, XML & PDF Reports

## Scope
Coordinates the full eligibility synchronization lifecycle across OpenDental MySQL, local SQLite, and FastAPI, plus XML payload handling and PDF audit/summary generation.

## Architectural Rules
- **Non-Blocking Event Loop:** Offload `xml.etree.ElementTree` parsing/serialization, `xhtml2pdf` rendering, and all SQLite/MySQL calls using `asyncio.to_thread()`.
- **Zero PHI in Logs:** Track orchestration transitions using `chunk_id`, `transactionId`, `syncId`, and state names only.

## Implementation Checklist
- [ ] **Sync State Machine (`services/sync_service.py`)**
  - [ ] Implement extraction worker: pull new eligibility requests from OpenDental MySQL and insert into SQLite as `UNPROCESSED`.
  - [ ] Implement submission worker: pick `UNPROCESSED` chunks, `POST` to FastAPI, store `transaction_id` & `sync_id`, and transition to `SUBMITTED`.
  - [ ] Implement polling fallback worker: query FastAPI status for `SUBMITTED` / `POLLING` chunks in case a WebSocket push is missed, transitioning to `READY_TO_FETCH` when complete.
  - [ ] Implement fetch & write-back worker: for `READY_TO_FETCH` chunks (triggered via WebSocket ping or polling), `GET` result, write back idempotently to OpenDental MySQL, and mark `COMPLETED`.
  - [ ] Implement retry & dead-letter handling: increment `retry_count` on transient failures and transition to `FAILED` with `error_code` after max retries.
- [ ] **XML Processing (`docs/xml_handler.py`)**
  - [ ] Implement XML parsing and generation using Python's standard library `xml.etree.ElementTree`.
  - [ ] Enforce explicit UTF-8 encoding/decoding (`encoding="utf-8"`) and safe handling of missing/optional XML nodes.
- [ ] **PDF Report Generation (`docs/pdf_builder.py`)**
  - [ ] Implement HTML-to-PDF report generation using `xhtml2pdf` (`pisa.CreatePDF`); check the returned `err` count and treat a non-zero value as a failed render.
  - [ ] Keep templates to the CSS subset `xhtml2pdf` supports (tables, basic box model; no flexbox/grid).
  - [ ] Build clean templates for formatted eligibility summary and audit PDF reports.
  - [ ] Save generated PDFs to `C:\ProgramData\<AppName>\reports\` via `asyncio.to_thread()`.
