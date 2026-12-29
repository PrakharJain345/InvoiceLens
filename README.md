# InvoiceLens

**ML-assisted invoice & expense reconciliation with exact integer paise arithmetic.**

**Live Demo:** https://invoicelens-production.up.railway.app · **API Docs:** https://invoicelens-production.up.railway.app/docs · **Health:** https://invoicelens-production.up.railway.app/health

InvoiceLens compares Purchase Orders against Vendor Invoices — or Receipt Registers against Bank Debits — by separating the *uncertain* step (matching differently worded line items) from the *deterministic* step (computing exact monetary differences). It ships as a single-service FastAPI app with a dependency-free UI, an interactive first-run App Guide, SQLite audit history, downloadable sample files, and Docker/cloud deployment configs.

---

## Key Features

- **Two reconciliation modes:**
  - **Order & Invoice:** Matches synonym descriptions (e.g., *Wireless keyboard* ↔ *Cordless keyboard*, *USB-C* ↔ *Type C*, *24 inch* ↔ *24in*), flags quantity changes, unit price changes, unordered/unbilled items, and historical price spikes (`>125%` of median across ≥ 3 prior references).
  - **Receipts & Bank Debits:** Matches normalized merchants within a ±3 day window and reports positive discrepancies separately from net difference so missing charges cannot hide behind missing receipts.
- **Interactive App Guide & onboarding:** First-visit welcome tour (`localStorage`-persisted) plus a dedicated **Guide** tab with a 4-step walkthrough, downloadable CSV/PDF test files, architecture pipeline diagram, benchmark table, keyboard shortcuts, and FAQ.
- **Human-in-the-loop controls:** Drag-and-drop PDF/CSV upload, editable intake rows with live subtotals, expandable skipped-line evidence, manual link overrides (reserved before the optimizer runs), row search/filter/sort, and decision tracking (`Open` / `Reviewed` / `Disputed` + audit notes).
- **Exact accounting & audit trail:** All currency math runs in integer paise (`Decimal` validated at API boundary). Snapshots persist in SQLite (`WAL` mode) with duplicate-reference detection, vendor spend breakdown, CSV export (with formula-injection neutralization), and print-ready report styling.
- **Deployment-ready:** `Dockerfile` (with Tesseract OCR included), `.dockerignore`, `render.yaml`, `Procfile`, `.env.example`, `/health` check endpoint, and security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`).

---

## Architecture

```mermaid
flowchart LR
    A["PDF / CSV / Scanned PDF"] --> B["extract.py<br/>PyMuPDF + Tesseract OCR"]
    B --> C["Normalized Rows + Source Snippets"]
    C --> D["matcher.py<br/>TF-IDF + LogisticRegression<br/>Digit-Conflict Guard"]
    D --> E["SciPy Hungarian Assignment<br/>0.55 Abstention Cutoff"]
    E --> F["app.py<br/>Exact Integer Paise Ledger<br/>Duplicate & Median Alerts"]
    F --> G["SQLite History<br/>WAL Mode"]
    F --> H["index.html<br/>Zero-Dependency UI + Guide"]
```

---

## Quick Start

### Option 1: Windows one-click (`start.bat`)
1. Install Python 3.12+ (64-bit) with the Python launcher and pip.
2. Double-click `start.bat`. It creates `.venv`, installs dependencies on first run, and opens `http://127.0.0.1:8000`.
3. Optional: install Tesseract OCR (`tesseract` with English data) on `PATH` for image-only scanned PDFs.

### Option 2: Manual CLI
```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port 8000
```
On macOS/Linux, use `python3 -m venv .venv` and `.venv/bin/python`.

### Option 3: Docker (includes Tesseract OCR)
```bash
docker build -t invoicelens .
docker run --rm -p 8000:8000 -v invoicelens_data:/data invoicelens
```
Open `http://127.0.0.1:8000`. Interactive API docs are at `http://127.0.0.1:8000/docs`.

---

## Cloud Deployment

| Platform | Config | Notes |
| --- | --- | --- |
| **Render** | [render.yaml](render.yaml) | Blueprint uses the `Dockerfile`, health check `/health`, and `LENS_DB=/data/reviews.db`. Attach a persistent disk at `/data` (paid plan) to keep SQLite history across deploys. |
| **Railway / Heroku-style** | [Dockerfile](Dockerfile) or [Procfile](Procfile) | Binds `0.0.0.0:$PORT` automatically; mount a volume at `/data` for persistent SQLite storage. |
| **Any Container Host** | [Dockerfile](Dockerfile) | Runs as non-root `appuser` with built-in `HEALTHCHECK` against `/health`. |

### Environment Variables
See [.env.example](.env.example):
- `PORT` — Listening port (default `8000`).
- `LENS_DB` — Path to SQLite DB file (default `./reviews.db`; `/data/reviews.db` in Docker). Parent directories are created automatically.
- `LENS_CORS_ORIGINS` — Optional comma-separated origins for cross-origin API access (disabled by default for same-origin security).

> **Security & Privacy Note:** User-entered vendor names, source snippets, and review notes are stored unencrypted in SQLite with no built-in authentication layer. For public demos, use fictional or redacted data. Do not upload sensitive financial records to a shared instance without adding authentication and TLS.

---

## API Reference

| Method & Path | Description |
| --- | --- |
| `GET /` | Web application UI (includes interactive App Guide) |
| `GET /health` | Readiness check returning version, DB status, and OCR availability |
| `GET /demo?bank=false\|true` | Load built-in PO/Invoice or Receipts/Debits demo payload |
| `GET /sample-csv/{kind}` | Download CSV templates (`po`, `invoice`, `invoice4col`, `receipts`, `statement`) |
| `GET /samples/{filename}` | Download allowlisted sample PDFs (`order.pdf`, `invoice.pdf`, `receipts.pdf`, `statement.pdf`, `scan.pdf`) |
| `POST /extract?bank=false\|true` | Parse uploaded PDF or UTF-8 CSV (≤ 6 MB, ≤ 10 pages, ≤ 100 rows) |
| `POST /compare?save=false\|true` | Match line items, compute exact paise differences, and optionally persist snapshot |
| `GET /history` | List saved reconciliation snapshots (newest first) |
| `PUT /history/{id}` | Update review status (`Open`, `Reviewed`, `Disputed`) and audit note |
| `DELETE /history/{id}` | Delete a saved snapshot |

---

## Input Contract

Simple single-line tables in PDF or UTF-8 CSV (up to 6 MB, 10 pages, 100 parsed rows per side). Quote CSV numbers containing commas.

**Purchase Order / Invoice (3-column):**
```csv
Item,Qty,Rate
Network router,100,5000
Ethernet switch,50,3000
```

**Optional 4-column table** (requires a header with `Qty`/`Quantity`, `Rate`/`Price`, and `Amount`/`Total`; rows whose `qty × rate ≠ amount` are sent to skipped lines):
```csv
Item,Quantity,Price,Amount
USB-C docking station,10,4800,48000
```

**Receipts / Bank Debits:**
```csv
Date,Merchant,Amount
2026-10-03,Lake Cafe,350.00
```

---

## ML Matching & Evaluation

- `matcher.py` trains a lightweight `LogisticRegression(C=5, class_weight='balanced')` at startup on 60 pairs generated from 20 training products in `pairs.csv` (positive alias, hard negative confuser, unrelated alias).
- **Features:** Character n-gram (`2–4`) TF-IDF cosine similarity, token Jaccard overlap, `SequenceMatcher` ratio, digit-sequence conflict indicator, exact token-set equality, and equal-length mismatch flag. Prices and quantities are intentionally excluded so price changes never hide a match.
- **Safeguards & abstention:** Zero shared normalized tokens or conflicting digit sequences force a score of `0`. SciPy's `linear_sum_assignment` solves one-to-one matching with dummy columns weighted at `0.55` so uncertain rows stay unlinked for human review. Scores below `0.75` trigger a review warning.
- **Recorded benchmark (`evaluation.txt`, 30 synthetic eval pairs):**

| Method | Precision | Recall | Positive F1 | Accuracy |
| --- | ---: | ---: | ---: | ---: |
| Raw exact equality | 0.00 | 0.00 | 0.00 | 0.67 |
| Normalized token sets | 1.00 | 0.50 | 0.67 | 0.83 |
| Guarded logistic regression | 1.00 | 0.90 | 0.95 | 0.97 |

*Caveat:* The synthetic 30-pair evaluation set was used as a regression check during development (one miss: `Desk organizer bamboo` vs `Bamboo desktop organiser`). It measures pair classification only, not OCR or end-to-end extraction accuracy.

---

## Verification

```bash
python -m unittest -v
python matcher.py
```
The OCR test (`test_scan`) runs automatically when `tesseract` is available on `PATH` (including inside the Docker image) and skips cleanly otherwise.
