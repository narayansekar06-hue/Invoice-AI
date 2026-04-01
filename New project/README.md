# Invoice to PO Verifier

Pilot-focused app for checking supplier invoices against purchase orders and surfacing clear mismatch reasons.

## Stack

- Frontend: Next.js (`src/app`)
- Backend: FastAPI (`app`)
- Database: Supabase/Postgres

## Run locally

```bash
npm install
npm run dev
```

In a second terminal:

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

## Hosted pilot deployment

The simplest supported hosted pilot deployment is:

- one Linux VM
- one public domain
- one reverse proxy
- one Next.js process on `127.0.0.1:3000`
- one FastAPI process on `127.0.0.1:8000`
- same-origin routing so the browser serves the UI and `/api/*` from the same hostname

### Required Linux packages

Ubuntu/Debian example:

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip nodejs npm tesseract-ocr tesseract-ocr-eng poppler-utils caddy
```

### Hosted pilot environment

Recommended hosted pilot values:

```bash
NEXT_PUBLIC_API_BASE_URL=https://pilot.example.com
PILOT_MODE=true
DEMO_MODE=false
DEV_MODE=false
NEXT_PUBLIC_PILOT_MODE=true
NEXT_PUBLIC_DEMO_MODE=false
NEXT_PUBLIC_DEV_MODE=false
PILOT_API_KEY=replace-with-a-long-random-secret
BACKEND_CORS_ALLOWED_ORIGINS=
OCR_PROVIDER=tesseract
TESSERACT_CMD=/usr/bin/tesseract
PDFTOPPM_CMD=/usr/bin/pdftoppm
TESSERACT_LANG=eng
TESSERACT_DPI=300
OCR_TIMEOUT_SECONDS=20
MAX_PDF_UPLOAD_BYTES=10485760
MAX_PDF_PAGE_COUNT=20
DELETE_UPLOAD_AFTER_EXTRACTION=true
UPLOAD_STORAGE_DIR=/var/lib/invoice-po-verifier/uploads
UPLOAD_RETENTION_SECONDS=86400
PILOT_LOG_PATH=/var/lib/invoice-po-verifier/pilot/pilot-decisions.jsonl
PILOT_LOG_RETENTION_SECONDS=604800
PILOT_LOG_MAX_BYTES=1048576
```

Notes:

- `BACKEND_CORS_ALLOWED_ORIGINS=` is intentionally empty for same-origin deployments behind a reverse proxy.
- Prefer leaving `NEXT_PUBLIC_PILOT_API_KEY` unset in hosted deployments and injecting `X-Pilot-Key` from the reverse proxy instead.
- `UPLOAD_STORAGE_DIR` and `PILOT_LOG_PATH` should point to persistent app-data locations owned by the service user.

### Startup commands

From the repo root on the VM:

```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
npm ci
npm run build
./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second shell:

```bash
npm run start -- --hostname 127.0.0.1 --port 3000
```

Example `systemd` units are included in:

- [`deploy/systemd/invoice-po-verifier-backend.service`](/Users/dhyaansekar/Documents/New%20project/deploy/systemd/invoice-po-verifier-backend.service)
- [`deploy/systemd/invoice-po-verifier-frontend.service`](/Users/dhyaansekar/Documents/New%20project/deploy/systemd/invoice-po-verifier-frontend.service)

### Reverse proxy expectations

The reverse proxy should:

- terminate HTTPS
- serve the frontend at `/`
- proxy `/api/*` to FastAPI
- inject `X-Pilot-Key` upstream for protected API requests
- keep FastAPI and Next.js bound to localhost only

An example Caddy configuration is included in:

- [`deploy/Caddyfile.example`](/Users/dhyaansekar/Documents/New%20project/deploy/Caddyfile.example)

### Deployment checklist

- Create a dedicated service user such as `invoicepo`
- Create persistent directories for uploads and pilot logs
- Set the hosted pilot environment variables
- Install Python, Node, Tesseract, Poppler, and Caddy
- Run `npm ci`, `npm run build`, and `./.venv/bin/pip install -r requirements.txt`
- Start both services and confirm `GET /api/health`
- Confirm the public hostname serves the UI and proxies `/api/*`
- Confirm the UI still hides demo/sample controls
- Upload a known-good invoice/PO pair and verify extraction, verification, logs, and metrics

## Pilot-safe mode defaults

The app now starts in strict pilot mode by default.

- The primary UI requires uploaded invoice and purchase order PDFs.
- Manual JSON verification is disabled in pilot mode.
- Demo/sample buttons and synthetic preload data are hidden in pilot mode.
- Verification requests must be linked to uploaded pilot documents.

To intentionally re-enable the internal demo/dev scaffolding for local-only work, set both backend and frontend flags:

```bash
PILOT_MODE=false
DEMO_MODE=true
NEXT_PUBLIC_PILOT_MODE=false
NEXT_PUBLIC_DEMO_MODE=true
```

`DEV_MODE=true` and `NEXT_PUBLIC_DEV_MODE=true` can be used instead of the demo flags if you prefer a development label, but pilot-safe defaults should remain on for any real pilot environment.

## OCR setup for scanned PDFs

Direct PDF text extraction runs first by default. To enable local OCR fallback for scanned PDFs on macOS:

```bash
brew install tesseract poppler
```

Then set:

```bash
MAX_PDF_UPLOAD_BYTES=10485760
MAX_PDF_PAGE_COUNT=20
DELETE_UPLOAD_AFTER_EXTRACTION=true
UPLOAD_RETENTION_SECONDS=86400
PILOT_LOG_RETENTION_SECONDS=604800
PILOT_LOG_MAX_BYTES=1048576
OCR_PROVIDER=tesseract
TESSERACT_CMD=tesseract
PDFTOPPM_CMD=pdftoppm
TESSERACT_LANG=eng
TESSERACT_DPI=300
OCR_TIMEOUT_SECONDS=20
```

Notes:

- `tesseract` performs OCR on rasterized page images.
- `pdftoppm` from Poppler is used to convert PDF pages into images before OCR.
- If OCR is not configured, scanned PDFs continue to return `ocr_required`.
- Uploads larger than `MAX_PDF_UPLOAD_BYTES` are rejected before processing.
- PDFs with more than `MAX_PDF_PAGE_COUNT` pages are rejected before extraction continues.
- OCR subprocesses time out after `OCR_TIMEOUT_SECONDS` so slow scans do not hang pilot requests indefinitely.
- `DELETE_UPLOAD_AFTER_EXTRACTION=true` removes the uploaded PDF after extraction finishes, which is the safest pilot default.
- `UPLOAD_RETENTION_SECONDS` prunes older leftover temp uploads if immediate deletion is turned off.
- `PILOT_LOG_RETENTION_SECONDS` and `PILOT_LOG_MAX_BYTES` prune the local JSONL pilot log by age and file size.

## Pilot access control

The pilot-sensitive API endpoints are protected with a lightweight shared key:

- `POST /api/extract/{document_type}`
- `POST /api/verify`
- `GET /api/pilot/logs`
- `GET /api/pilot/metrics`

For a constrained pilot, set a backend key:

```bash
PILOT_API_KEY=replace-with-a-long-random-secret
```

If you are using the browser UI directly against that protected backend, set the same
value for the frontend:

```bash
NEXT_PUBLIC_PILOT_API_KEY=replace-with-the-same-secret
```

Notes:

- If `PILOT_API_KEY` is not configured, those endpoints are limited to localhost-only
  access so local development still works.
- `NEXT_PUBLIC_PILOT_API_KEY` is a pilot-only convenience for the current client-side UI.
  It is not a substitute for real user authentication or a server-side secret store.
- Clients can optionally send `X-Request-ID` to reuse their own correlation ID across extraction and verification requests. If they do not, the backend generates one and returns it in the response body.
- For anything beyond a tightly controlled pilot, put the app behind proper auth and a
  private network boundary.

## Tests

```bash
npm test
pytest
```

## Pilot runbook

### Scope

In-scope pilot documents:

- Supplier invoices in PDF form
- Purchase orders in PDF form
- Text PDFs and scanned PDFs supported through direct extraction plus local Tesseract OCR fallback
- Clearly structured headers and totals
- SKU-based tables as the highest-confidence path
- Narrow description-based fallback only for clearly structured `Description / Qty / Unit Price / Line Total` tables with unique descriptions

Out of scope for unattended trust:

- Handwritten documents
- Very messy or irregular tables
- Documents with duplicate or weak description-only rows
- Layouts that require ERP context or non-local integrations

### Required environment

Minimum pilot settings:

- `NEXT_PUBLIC_API_BASE_URL`
- `PILOT_API_KEY`
- `NEXT_PUBLIC_PILOT_API_KEY` if using the browser UI against a protected backend
- `OCR_PROVIDER=tesseract` for scanned-document pilot coverage
- `TESSERACT_CMD`
- `PDFTOPPM_CMD`
- `TESSERACT_LANG`
- `TESSERACT_DPI`
- `OCR_TIMEOUT_SECONDS`
- `MAX_PDF_UPLOAD_BYTES`
- `MAX_PDF_PAGE_COUNT`
- `DELETE_UPLOAD_AFTER_EXTRACTION`
- `UPLOAD_RETENTION_SECONDS`
- `PILOT_LOG_RETENTION_SECONDS`
- `PILOT_LOG_MAX_BYTES`

Optional operator convenience:

- `X-Request-ID` header on extraction, verification, log, or metrics requests if you want to reuse your own correlation ID across a single review flow

### Startup

1. Install frontend dependencies: `npm install`
2. Install backend dependencies: `pip install -r requirements.txt`
3. Install OCR binaries for scanned PDFs on macOS: `brew install tesseract poppler`
4. Start the frontend: `npm run dev`
5. Start the backend: `uvicorn app.main:app --reload`
6. Confirm the health endpoint responds: `GET /api/health`
7. Confirm protected pilot endpoints are reachable with the pilot key before processing real documents

### Submit documents

1. Open the UI and upload one invoice PDF and one purchase order PDF.
2. Let extraction load the normalized JSON into the document review panes.
3. Review warnings, confidence notes, OCR usage, and description-based fallback notes before verifying.
4. Run verification only when the document state is appropriate for pilot review.
5. Record or reuse the `request_id` if you need to trace the flow in the pilot log.

### Status meanings

- `Ready for verification`: extraction completed without review-blocking signals and looks suitable for automated comparison.
- `Matched`: verification ran and found no configured mismatches.
- `Mismatch`: verification ran and found one or more configured mismatch reasons.
- `Needs human review`: extraction completed but includes partial data, medium-confidence notes, OCR caveats, or fallback behavior that should be checked by a person.
- `Blocked`: the system should not be trusted to continue automatically because required information is missing or the document cannot be verified safely.

### Human review rules

A human must review when:

- The document is marked `Needs human review`
- The document is marked `Blocked`
- Description-based fallback matching was used
- Any medium-confidence or low-confidence note is present
- OCR was used and the extracted totals or line items look suspicious
- Verification is blocked for missing or ambiguous line items

### Logs and tracing

- Export the local pilot decision log from the UI or call `GET /api/pilot/logs`
- Each extraction and verification event includes a `request_id` for correlation
- Use the `request_id`, filename, document id, extraction status, verification result, and blocked reason to trace a pilot issue
- Remember that temp uploads may already be deleted if `DELETE_UPLOAD_AFTER_EXTRACTION=true`

### Metrics

- Use `GET /api/pilot/metrics` for the current machine’s file-based pilot summary
- The summary includes:
  - total extraction events
  - total verification events
  - extraction complete / partial / blocked counts
  - verification matched / mismatch / blocked counts
  - OCR usage count
  - description-based fallback usage count
  - needs-human-review count

### Known limitations

- Access control uses a shared pilot key, not full user authentication or per-user audit.
- Pilot decisions are logged to a local JSONL file under the system temp directory, not a production audit store.
- Pilot metrics are aggregated from that same local JSONL log, so they reflect only the retained events on the current machine.
- Upload and OCR limits protect single requests, but there is still no broader rate limiting or background job queue.
- Temp uploads and pilot logs are pruned locally, so operators should not treat them as durable records.
- Description-based fallback matching stays intentionally narrow and will block duplicate or weak descriptions rather than guessing.
- Very messy tables, handwritten documents, and unusual supplier layouts may still require manual review.

### Pre-pilot checklist

- Confirm `PILOT_API_KEY` is set and not using an empty or placeholder value
- Confirm `PILOT_MODE=true`
- Confirm `DEMO_MODE=false` and `DEV_MODE=false`
- Confirm `NEXT_PUBLIC_PILOT_MODE=true`
- Confirm `NEXT_PUBLIC_DEMO_MODE=false` and `NEXT_PUBLIC_DEV_MODE=false`
- Confirm OCR binaries are installed on the pilot machine if scanned PDFs are in scope
- Confirm `OCR_PROVIDER=tesseract`
- Confirm upload, page-count, timeout, and retention settings are set to the intended pilot values
- Confirm the frontend points to the correct backend with `NEXT_PUBLIC_API_BASE_URL`
- Confirm the backend and frontend both start cleanly
- Confirm `GET /api/health`, `GET /api/pilot/logs`, and `GET /api/pilot/metrics` work with the pilot key
- Run `pytest` before starting a new pilot round
- Keep a small known-good document pair available as a smoke test

### Daily pilot operations checklist

- Start the frontend and backend and verify health
- Confirm pilot logs and metrics are readable
- Submit documents only within the in-scope pilot formats
- Confirm the UI still requires uploaded documents and is not showing demo/sample controls
- Check document statuses before trusting verification results
- Manually review anything marked `Needs human review` or `Blocked`
- Export and inspect pilot logs for blocked documents, OCR-heavy documents, and mismatch cases
- Check pilot metrics for spikes in blocked, OCR, or needs-human-review counts
- Save any problematic real pilot documents outside temp storage before retention cleanup removes them
- Record recurring failure patterns for the next reliability-fix pass

## API contract

`POST /api/verify`

```json
{
  "invoice": {
    "invoice_number": "INV-1001",
    "supplier_name": "Acme Supplies",
    "invoice_date": "2026-03-18",
    "line_items": [
      {
        "sku": "SKU-001",
        "description": "Industrial bolts",
        "quantity": 10,
        "unit_price": 5.5,
        "total_price": 55
      }
    ],
    "subtotal": 55,
    "tax": 4.4,
    "total": 59.4
  },
  "purchase_order": {
    "po_number": "PO-1001",
    "supplier_name": "Acme Supplies",
    "line_items": [
      {
        "sku": "SKU-001",
        "description": "Industrial bolts",
        "quantity": 10,
        "unit_price": 5.5,
        "total_price": 55
      }
    ]
  },
  "existing_invoice_numbers": [
    "INV-0999"
  ]
}
```
