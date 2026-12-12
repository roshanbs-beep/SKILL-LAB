# LogLens — AI-Powered Incident Log Analyzer

LogLens helps on-call engineers triage outages faster by parsing noisy multi-format logs, clustering repeated errors locally before any LLM call, generating a validated incident timeline and confidence-ranked root-cause hypotheses, and measuring token compression and evaluation accuracy.

---

## Architecture Overview

- **Backend (`backend/app/`)**: Python 3.11 + FastAPI + Pydantic v2 + `tiktoken` + SQLite (`storage.py`), supporting both Google Gemini (`google-genai`, default) and Anthropic Claude (`anthropic`) via `LLM_PROVIDER`.
- **Pre-processing (`parser.py`, `preprocess.py`)**: Extracts ISO-8601, Nginx, Apache CLF, Syslog, and Unix epoch timestamps; attaches multiline stack traces; filters by service and window; strips health-check noise; normalizes volatile IDs/IPs/timestamps while keeping HTTP `4xx`/`5xx` codes and semver tags; keeps `first_seen` / `last_seen` bounds; and selects Top-N clusters.
- **Validation (`validation.py`)**: Independently audits LLM output for in-range timestamps, chronological order, and grounded evidence (`GROUNDED` vs `REVIEW_REQUIRED`).
- **Frontend (`frontend/`)**: Zero-build vanilla HTML, CSS, and JS single-page console (Analyze, History, Sample Incidents, Evaluation, Settings) using `textContent` strictly (no `innerHTML`) and calling a configurable `API_BASE`.
- **Benchmarking (`sample_logs/`, `evaluate.py`)**: 8 seeded generated outage logs (3,200–3,735 lines each) testing diverse failure modes.

---

## Quick Start (Clean Clone)

### 1. Clone and install dependencies

```bash
git clone YOUR_GITHUB_REPOSITORY_URL
cd loglens
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure environment variables

```bash
cp .env.example .env
# Edit .env:
#   LLM_PROVIDER=gemini           # or anthropic
#   GEMINI_API_KEY=...            # required when LLM_PROVIDER=gemini
#   ANTHROPIC_API_KEY=...         # required when LLM_PROVIDER=anthropic
```

### 3. Start the backend (one command)

```bash
uvicorn backend.app.main:app --reload --port 8000
```

### 4. Open the frontend (one command)

In a second terminal:

```bash
python3 -m http.server 5500 --directory frontend
```

Open **http://localhost:5500** in your browser. (Use the **Settings** tab in the sidebar if your backend runs on a different `API_BASE` URL.)

---

## Sample Incidents & Evaluation

Eight synthetic incident logs (`seed=42`, clearly marked `"generated_sample_data": true`) live in `sample_logs/`:

| ID | Lines | Scenario | Planted Root Cause |
| :--- | ---: | :--- | :--- |
| `01_db_pool_exhausted` | 3,735 | Payments checkout 500s | DB connection pool exhausted |
| `02_slow_query_deploy` | 3,400 | Post-release `v2.14.0` latency | Slow query after a deploy |
| `03_db_network_interruption` | 3,500 | Orders TCP reset spike | Short network interruption to the DB |
| `04_memory_leak_oom` | 3,300 | Export Nginx 502s | Memory leak leading to OOM kill |
| `05_expired_tls_cert` | 3,400 | Edge gateway x509 503s | Expired TLS certificate on an upstream |
| `06_redis_cache_stampede` | 3,500 | Catalog DB overload | Redis cache outage causing a DB stampede |
| `07_bad_config_deploy` | 3,200 | Webhook worker crash loop | Bad config in a deploy (missing env var) |
| `08_disk_full_volume` | 3,400 | Ledger WAL ENOSPC failures | Disk full on a log or DB volume |

Run the evaluation benchmark:

```bash
# Offline compression & signal-survival evaluation across all 8 incidents
python evaluate.py

# Full live evaluation with configured LLM_PROVIDER + API key
python evaluate.py --live
```

Measured offline benchmark (`results.md` / `sample_logs/evaluation_report.json`):
> **Pre-processing reduced input tokens by `99.4%` (`X = 99.4%`) across all 8 generated incidents (`787,113 -> 5,093` total tokens) while retaining `8 / 8` planted root-cause signals.**
> Live LLM accuracy (`Y / 8`) is `Not run` until executed with an active API key (`python evaluate.py --live`).

---

## Running Tests

```bash
pytest -v
```

`tests/test_edge_cases.py` and `tests/test_api.py` cover empty/whitespace input, single-line logs, malformed lines, logs without errors or timestamps, mixed timestamps, 2,000+ char truncation, duplicate timestamps, 5 MB+ rejection, invalid file extensions/binary uploads, empty service/window filters, invalid LLM JSON + retry recovery, LLM timeouts/API failures, rule-based validation errors, SQLite persistence, and JSON/CSV exports.

---

## Documentation Index

- `ENGINEERING_DECISIONS.md` — 11 architecture decisions, alternatives, and trade-offs.
- `VIVA_PREPARATION.md` — Plain-language walkthrough of all 10 modules + honest limitations & failure modes.
- `STUDENT_IMPROVEMENTS.md` — AI-generated base vs. student ownership + 5 concrete next improvements.
- `SECURITY.md` — Security controls, prompt-injection/XSS protections, and pre-push secret scan checklist.
- `results.md` — Generated offline/live evaluation summary table.

---

## Deploying to Render (Backend) + Vercel (Frontend)

1. **Backend on Render**:
   - Create a New Blueprint or Web Service on Render connected to your GitHub repo (`render.yaml` uses `Dockerfile`, non-root user, port `8000`).
   - In Render Dashboard -> Environment, configure `LLM_PROVIDER`, `GEMINI_API_KEY` (or `ANTHROPIC_API_KEY`), `MODEL_NAME`, and `ALLOWED_ORIGINS` (set to your Vercel URL).
2. **Frontend on Vercel**:
   - Update `vercel.json` rewrite destination to your live Render URL (`https://<your-render-service>.onrender.com/api/:path*`), or configure `API_BASE` directly in the Settings UI.
   - Import the repo in Vercel with root/output directory `frontend` and no build command.

---

## Publishing to a Public GitHub Repository

```bash
git init
git add .
git commit -m "Initial LogLens implementation"
git branch -M main
git remote add origin YOUR_GITHUB_REPOSITORY_URL
git push -u origin main
```
