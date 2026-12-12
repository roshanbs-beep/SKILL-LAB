# Engineering Decisions — LogLens

This document records the core architectural choices in LogLens. Every decision lists the chosen approach, the rationale in plain engineering language, one realistic alternative considered, and the resulting trade-off.

---

### 1. Why Python for log parsing and LLM integration
- **Decision**: Build the backend pipeline and server in Python 3.11.
- **Why**: Python provides `re`, `datetime`, and `dataclasses` in the standard library for deterministic log parsing, plus first-class official SDKs for both Gemini (`google-genai`) and Anthropic (`anthropic`), `tiktoken` for token estimation, `sqlite3` built in, and `pytest` for edge-case testing.
- **Alternative considered**: Node.js / TypeScript for the primary backend.
- **Trade-off**: Node.js matches frontend JS syntax and has strong async HTTP performance, but Python has stronger out-of-the-box support for `tiktoken`, data/text processing scripts (`evaluate.py`, `generate_samples.py`), and concise synchronous test tooling (`pytest`).

---

### 2. Why FastAPI over Flask or Django
- **Decision**: Use FastAPI (`backend/app/main.py`) with Pydantic v2 models.
- **Why**: FastAPI automatically validates incoming request bodies (`AnalyzeRequest`), file uploads (`UploadFile`), query parameters, and response schemas, returning structured `422` errors when fields violate constraints and generating interactive OpenAPI docs at `/docs`.
- **Alternative considered**: Flask (micro-framework) or Django (full-stack framework).
- **Trade-off**: Flask is simpler to initialize for tiny scripts, and Django ships an ORM and admin panel; however, Flask requires external extensions (Marshmallow/Flask-Pydantic) for schema enforcement, and Django adds heavy boilerplate for a focused stateless+SQLite API.

---

### 3. Why Pydantic for validating LLM output
- **Decision**: Validate parsed LLM JSON through `LLMAnalysisOutput` (`backend/app/models.py`), enforcing `timeline` entries (`time`, `severity`, `event`), `root_causes` (`rank` contiguous starting at 1, `confidence` in `High|Medium|Low`, `evidence` list), and `next_steps` (`list[str]`).
- **Why**: LLMs are probabilistic and occasionally wrap JSON in markdown fences, omit fields, invent confidence labels, or produce duplicate/non-sequential ranks. Pydantic turns malformed model responses into explicit `ValidationError` exceptions so `llm.py` can retry once and return a clean HTTP `502` instead of crashing the frontend.
- **Alternative considered**: Loose `dict.get(...)` dictionary access in route handlers.
- **Trade-off**: Strict Pydantic validation rejects partially malformed responses that might still contain readable text, slightly raising retry/error rates; the gain is guaranteed structural contracts for `validation.py`, SQLite storage, CSV/JSON export, and the UI.

---

### 4. Why vanilla HTML, CSS, and JS with no build step
- **Decision**: Build the primary frontend (`frontend/`) with plain HTML, CSS custom properties, and modular vanilla JS (`app.js`), calling the backend via a configurable `API_BASE`.
- **Why**: Eliminates Node/npm/Webpack/Vite build complexity for deployment and viva inspection, loads directly via `python3 -m http.server` or static hosting on Vercel, and guarantees XSS safety by rendering all untrusted data exclusively with DOM `textContent` instead of template HTML.
- **Alternative considered**: React + Vite + TypeScript SPA.
- **Trade-off**: Vanilla DOM assembly (`document.createElement`) is more verbose than JSX for complex state transitions, so future UI expansion takes slightly more boilerplate; in return, zero build tools are needed and static security auditing (`git grep innerHTML frontend/`) is trivial.

---

### 5. Why pre-process before the LLM instead of sending raw logs
- **Decision**: Run `parser.py` and `preprocess.py` locally before calling `llm.py`, sending only the compact `CondensedPayload` JSON (`patterns` + `timeline_hints`).
- **Why**: A 3,500-line incident log (~98,000 tokens) is noisy, hits context/latency limits, costs ~160x more per call, and buries rare triggering events (such as a deploy line or `ConnectionError`) inside thousands of identical HTTP 200 or retry lines. Deterministic compression cuts prompt input by **99.4%** across the 8 sample incidents while preserving every root-cause signal.
- **Alternative considered**: Sending raw log chunks directly to a large-context LLM (`1M` token window) or map-reduce summarizing chunks.
- **Trade-off**: Lossy compression risks discarding a subtle single-line clue if it receives an `INFO` severity without deploy keywords and sits outside `top_n`; however, pre-processing makes latency, token cost, and signal-to-noise ratio dramatically better.

---

### 6. Why signature normalization for clustering
- **Decision**: Replace high-cardinality dynamic values (ISO timestamps, UUIDs, IPv4 addresses/ports, prefixed IDs like `req_...`, hex addresses, durations, sizes, generic counters) with placeholders like `<TS>`, `<UUID>`, `<IP>`, `<NUM>` while explicitly preserving HTTP `4xx`/`5xx` status codes and semver release tags (`v2.14.0`).
- **Why**: Without normalization, 900 identical `db timeout after 312ms for req_8fa12` lines appear as 900 separate error messages instead of one pattern with `count=900`. Keeping status codes and semver tags ensures `HTTP 502` vs `HTTP 404` or `v2.14.0` deploy markers never collapse together.
- **Alternative considered**: Naive exact-line deduplication (`set(lines)`) or ML embedding clustering (`sentence-transformers`).
- **Trade-off**: Hand-written regex rules cannot semantically merge two differently worded messages describing the same failure (unlike embeddings), and dynamic URL paths with varied endpoints still stay separate unless normalized further; the benefit is microsecond deterministic execution with zero GPU/model overhead.

---

### 7. Why keeping `first_seen` and `last_seen` timestamps
- **Decision**: Store both `first_seen` and `last_seen` (plus `count`) on every `CondensedPattern` (`backend/app/preprocess.py`).
- **Why**: On-call triage depends on causality. If `[redis] ConnectionError` has `first_seen=14:04:01` and `[postgres] lock wait / overload` has `first_seen=14:04:08`, the model and engineer can tell Redis triggered the DB stampede rather than the reverse, while `last_seen` reveals whether the outage recovered or is still ongoing.
- **Alternative considered**: Keeping only `count` or a single representative timestamp per pattern.
- **Trade-off**: Adds ~25 bytes per pattern to the condensed JSON payload; without both bounds, duration and blast-radius onset order disappear.

---

### 8. Why Top-N selection
- **Decision**: Score clusters by severity weight (`ERROR=60`, `WARN=20`, `INFO=3`), sublinear frequency (`1 + min(count, 150)^0.35`), stack trace bonus (`+20`), and deploy/release `INFO` boost (`+45`), keep the top `N` (default `15`), and re-sort those `N` chronologically.
- **Why**: Sublinear scaling prevents 3,000 `WARN` lines from outranking a crucial stack-traced `ERROR` or `v2.14.0` deploy event, while capping at `N` bounds worst-case LLM prompt size even on huge logs with hundreds of minor patterns.
- **Alternative considered**: Sending every unique cluster unfiltered to the LLM.
- **Trade-off**: If a real incident has more than `N` distinct critical error types, lower-ranked patterns are dropped from the LLM prompt (though `unique_patterns` reports the full count so the engineer knows truncation occurred).

---

### 9. Why JSON-only output from the LLM
- **Decision**: Instruct the model to return strict JSON (`SYSTEM_INSTRUCTION` in `prompt.py`), enforce JSON mode where supported (`response_mime_type="application/json"` in Gemini), strip accidental markdown fences, parse with `json.loads`, and retry once on invalid JSON.
- **Why**: The UI needs discrete structured sections (severity-coded timeline, ranked hypotheses with confidence pills, interactive next-step checkboxes, and rule-based grounding checks) plus clean CSV/JSON export. Parsing free-form markdown prose with regexes is brittle.
- **Alternative considered**: Streaming plain-text Markdown from the LLM directly into the UI.
- **Trade-off**: Markdown streaming feels faster to read character-by-character, whereas strict JSON waits for completion before validating; however, JSON-only output enables programmatic schema enforcement, grounding validation, and exportable records.

---

### 10. Why rule-based validation after the LLM
- **Decision**: Run `validation.py` (`validate_analysis`) deterministically on every `LLMAnalysisOutput` before saving or returning it.
- **Why**: LLMs can pass JSON syntax and Pydantic type checks while still hallucinating out-of-window timestamps, reversing chronological order, or assigning `High` confidence with fabricated evidence. Independent checks verify timeline bounds against actual `first_seen`/`last_seen` timestamps, chronological order (flagging errors without silently reordering), and evidence grounding against the condensed corpus, attaching `GROUNDED` or `REVIEW_REQUIRED`.
- **Alternative considered**: Trusting Pydantic schema validation alone as proof of correctness.
- **Trade-off**: Token-overlap heuristics can flag a valid paraphrased evidence sentence as ungrounded (`REVIEW_REQUIRED` false warning), creating mild noise for operators; the safety gain is transparent verification of LLM claims before an on-call engineer acts on them.

---

### 11. Why SQLite for history and Render + Vercel for deployment
- **Decision**: Store analysis metadata and structured outputs (explicitly excluding raw pasted logs) in local SQLite via parameterized queries (`storage.py`), and deploy the Dockerized FastAPI backend on Render with the static `frontend/` on Vercel.
- **Why**: SQLite is built into Python's standard library (`sqlite3`), requires zero external database server during local development or exam grading, supports instant `q`/status/sort queries, and avoids storing raw PII/secrets from user logs. Splitting Render (Docker backend) and Vercel (static edge CDN frontend) matches each service's free-tier strengths.
- **Alternative considered**: Hosted PostgreSQL + single monolith container serving both frontend and backend.
- **Trade-off**: SQLite on Render's ephemeral disk resets on container redeploy unless paired with a persistent disk mount, and single-file SQLite limits high-concurrency writes; for a single-instance student/demo triage tool, zero-config portability outweighs multi-node replication.
