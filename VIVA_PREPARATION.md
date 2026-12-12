# Viva Preparation Guide — LogLens

This guide explains every module in LogLens in clear language so it can be explained and defended in an oral examination (viva), followed by honest limitations observed during testing.

---

## Component-by-Component Walkthrough

### 1. Log Parser (`backend/app/parser.py`)
- **What it does**: Converts raw multi-line log text into structured `LogEvent` objects with timestamp (`datetime` + formatted UTC string), severity (`ERROR`, `WARN`, `INFO`), optional `service`, `source_format`, `message`, and attached `stack_trace` lines.
- **Why it is needed**: Real outage logs mix formats (Nginx access logs, Nginx error logs, Python timestamps, syslog headers, Unix epochs) and span stack traces across 5–15 lines that would otherwise be misclassified as unrelated events.
- **How it works**: `parse_logs()` iterates line by line, skips blanks, truncates lines >2,000 chars (`MAX_LINE_CHARS`), detects Python `Traceback (most recent call last):` blocks and indented `File "..."` / `at ` lines to attach them to the preceding `LogEvent`, and otherwise runs specialized regex matchers (`_parse_nginx_access`, `_parse_nginx_error`, `_parse_python_or_db`, `_parse_generic`).
- **Key functions**: `parse_logs`, `_parse_iso_dt`, `_parse_clf_dt`, `_parse_nginx_access`, `_parse_nginx_error`, `_parse_python_or_db`, `_parse_generic`.
- **One failure case**: An Apache/Syslog timestamp without a year (e.g., `Dec 02 14:04:01`) assumes `reference_year` (current UTC year), so analyzing an archived log from last year will misalign that year if mixed with ISO timestamps.
- **One improvement**: Add JSON-line (`ndjson`) structured log parsing (`json.loads` per line) so Kubernetes/cloud structured logs extract `level`, `timestamp`, and `service` directly without regex guessing.

### 2. Log Pre-Processor & Clustering (`backend/app/preprocess.py`)
- **What it does**: Filters events by service and time window, strips routine healthcheck noise when errors exist, normalizes volatile variables into placeholders, groups identical error signatures with `count`, `first_seen`, and `last_seen`, scores them, and keeps the top `N` in chronological order.
- **Why it is needed**: Raw incident logs contain thousands of repetitive errors and `200 OK` health checks that waste tokens and drown out early trigger events.
- **How it works**: `normalize_signature()` runs ordered regex substitutions (`<TS>`, `<UUID>`, `<IP>`, `<ID>`, `<HEX>`, `/<ID>`, `retry <N> of <N>`, `<SIZE>`, `<DUR>`, `<NUM>`) while preserving `4xx`/`5xx` HTTP codes and semver tags (`v2.14.0`). `preprocess_logs()` aggregates into an `OrderedDict`, boosts deploy `INFO` lines (`DEPLOY_INFO_RE`) and stack traces so causes aren't dropped, takes top `N`, sorts by `first_seen`, and packages `CondensedPayload`.
- **Key functions**: `normalize_signature`, `preprocess_logs`, `_dedupe_stack_trace`, `_pick_higher_level`.
- **One failure case**: Two HTTP 500 errors on different dynamic URL segments that start with non-numeric slugs (e.g., `/api/checkout/itemA` vs `/api/checkout/itemB`) stay separate patterns unless normalized, slightly reducing cluster compression.
- **One improvement**: Allow configurable noise-filter patterns or add path-parameter folding for non-numeric IDs (e.g., base64 tokens).

### 3. Token Counter (`backend/app/tokens.py`)
- **What it does**: Estimates token counts before and after compression and calculates the reduction percentage (`X`).
- **Why it is needed**: Proves quantitatively how much prompt budget was saved (`raw_tokens` vs `condensed_tokens`) without relying on guesses.
- **How it works**: Attempts to load `tiktoken.get_encoding("cl100k_base")`. When the `tiktoken` BPE cache or package is unavailable (for example, an offline air-gapped container), it falls back cleanly to `max(1, (len(text) + 3) // 4)` and sets `token_counting_method` honestly so the caller knows which estimator ran.
- **Key functions**: `count_tokens`, `compute_reduction_pct`.
- **One failure case**: Different LLM tokenizers (Gemini SentencePiece vs OpenAI `cl100k_base` vs Claude BPE) count punctuation and JSON whitespace differently, so `cl100k_base` is only a close approximation of actual billed provider tokens.
- **One improvement**: Query the active provider's native token counting endpoint or SDK helper (`client.models.count_tokens` for Gemini) during live runs and log exact billed input tokens from API usage metadata.

### 4. Prompt Design & Untrusted Input Wrapper (`backend/app/prompt.py`)
- **What it does**: Defines `SYSTEM_INSTRUCTION` and `build_user_prompt()` wrapping the condensed JSON in `<untrusted_logs>...</untrusted_logs>`.
- **Why it is needed**: Establishes SRE reasoning priorities (cause vs symptom, cascades, no invented facts, strict JSON schema) and isolates user-controlled log text from system instructions to defend against prompt injection.
- **How it works**: `SYSTEM_INSTRUCTION` states 8 explicit rules and the exact output JSON schema; `build_user_prompt` injects serialized `condensed_json` inside `<untrusted_logs>` tags.
- **Key functions**: `build_user_prompt`, constant `SYSTEM_INSTRUCTION`.
- **One failure case**: A clever prompt injection inside a log message that closes `</untrusted_logs>` literally could attempt to confuse weaker models.
- **One improvement**: Escape or strip literal `</untrusted_logs>` / `<untrusted_logs>` strings inside log messages during `preprocess.py` before wrapping.

### 5. Dual LLM Provider Adapter (`backend/app/llm.py`)
- **What it does**: Sends the prompt to either Google Gemini (`google-genai`) or Anthropic Claude (`anthropic`) depending on `LLM_PROVIDER`, parses JSON strictly, and retries once if JSON is invalid.
- **Why it is needed**: Decouples business logic from a single vendor SDK and guarantees malformed LLM text does not crash the server.
- **How it works**: Defines a Python `Protocol` (`LLMAdapter`) implemented by `GeminiAdapter` and `AnthropicAdapter`. `analyze_with_llm()` calls `client.generate()`, strips markdown code fences (`strip_code_fences`), runs `json.loads` + `LLMAnalysisOutput.model_validate()`, and retries once with a corrective prompt on `LLMResponseFormatError`. Timeouts map to `LLMTimeoutError` (`504`), missing keys to `LLMConfigError` (`503`), and upstream errors to `LLMUpstreamError` (`502`).
- **Key functions**: `get_llm_adapter`, `GeminiAdapter.generate`, `AnthropicAdapter.generate`, `strip_code_fences`, `parse_llm_json`, `analyze_with_llm`.
- **One failure case**: If the model omits a valid timeline or hits `max_tokens` truncation mid-JSON twice in a row, the second attempt raises `LLMResponseFormatError` (`502`).
- **One improvement**: Add configurable `max_tokens` / timeout settings per provider and optional deterministic JSON repair for trailing commas before retrying.

### 6. Rule-Based Output Validator (`backend/app/validation.py`)
- **What it does**: Independently audits the LLM's output against the condensed input before returning it to the user.
- **Why it is needed**: Schema validity alone does not stop an LLM from inventing timestamps outside the log window, scrambling timeline order, or claiming `High` confidence with unsupported evidence.
- **How it works**: `_extract_input_timestamps` calculates `min_ts` and `max_ts` from input patterns. `validate_analysis` flags any timeline entry with an empty timestamp, out-of-range timestamp, or non-chronological timestamp as a validation `error` (never reordering silently). It then checks each root cause's `evidence` strings via `_is_evidence_grounded()` against a lowercase corpus of condensed patterns/raw samples/stack traces, adding `warnings` for ungrounded claims or empty-evidence High-confidence causes. Status is `GROUNDED` only if both `errors` and `warnings` are empty; otherwise `REVIEW_REQUIRED`.
- **Key functions**: `validate_analysis`, `_extract_input_timestamps`, `_is_evidence_grounded`, `_build_corpus`.
- **One failure case**: If the LLM summarizes evidence using synonyms not present in the log text (e.g., `"connection saturation"` when the log says `"PoolExhaustedError waiting=18"`), token overlap may flag a warning (`REVIEW_REQUIRED`) even though the reasoning is sound.
- **One improvement**: Support fuzzy/stem matching or explicit `pattern_id` citations in the LLM schema so evidence maps directly to pattern indices `[0..N-1]`.

### 7. SQLite History Storage (`backend/app/storage.py`)
- **What it does**: Saves completed analyses to SQLite (`analyses` table) and supports searching, filtering, sorting, inspecting, and deleting records.
- **Why it is needed**: Lets on-call engineers review past incidents without re-paying LLM tokens or exposing raw user logs in persistent storage.
- **How it works**: `AnalysisStorage` creates the table on startup and uses parameterized `?` SQL queries (`save_analysis`, `list_analyses`, `get_analysis`, `delete_analysis`). Crucially, it stores `condensed`, `stats`, `validation`, and LLM results (`result_json`)—never raw input logs.
- **Key functions**: `AnalysisStorage.save_analysis`, `list_analyses`, `get_analysis`, `delete_analysis`.
- **One failure case**: On container platforms with ephemeral disks (such as Render's free tier), the SQLite file is wiped whenever a new container deploys.
- **One improvement**: Add optional PostgreSQL / SQLAlchemy URL support (`DATABASE_URL`) for durable production storage across restarts.

### 8. FastAPI Routes & Middleware (`backend/app/main.py` & `rate_limit.py`)
- **What it does**: Exposes the REST API (`/api/health`, `/api/preprocess`, `/api/analyze`, `/api/analyze/upload`, `/api/analyses*`, `/api/samples*`, `/api/evaluation`), enforces CORS from `ALLOWED_ORIGINS`, enforces `MAX_INPUT_BYTES` (`413`), validates file extensions/UTF-8 (`415`), and applies per-IP sliding-window rate limiting (`429`).
- **Why it is needed**: Enforces security boundaries before any expensive parsing or LLM calls occur and provides clean HTTP error contracts.
- **How it works**: `create_app()` wires `CORSMiddleware`, `InMemoryRateLimiter` (protected by `threading.Lock`), and route handlers returning Pydantic response models (`PreprocessResponse`, `AnalyzeResponse`) or file downloads (`export.py` JSON/CSV).
- **Key functions**: `create_app`, `_enforce_rate_limit`, `_run_preprocess`, `_run_full_analysis`, `InMemoryRateLimiter.check`.
- **One failure case**: `InMemoryRateLimiter` tracks requests in process memory, so running multiple Uvicorn workers (`--workers 4`) splits counters per worker and resets limits on restart.
- **One improvement**: Back `rate_limit.py` with Redis (`INCR` + `EXPIRE`) when `REDIS_URL` is set.

### 9. Vanilla JS Frontend (`frontend/index.html`, `styles.css`, `app.js`)
- **What it does**: Provides a single-page triage console with 5 views (`Analyze`, `History`, `Sample Incidents`, `Evaluation`, `Settings`), dark/light mode, file upload, multi-stage loading indicator, severity-coded collapsible timeline, ranked root causes, interactive debugging checklist, `"What the model saw"` JSON drawer, and JSON/CSV export buttons.
- **Why it is needed**: Gives engineers an immediate no-build interface without XSS exposure.
- **How it works**: Uses CSS variables with `[data-theme="dark"]`, calls `fetch(getApiBase() + ...)` reading `API_BASE` from `localStorage`, and builds every DOM node via `document.createElement` + `el.textContent = ...` with zero `innerHTML`.
- **Key functions**: `runAnalyze`, `runCondensePreview`, `renderTimeline`, `renderCauses`, `renderValidation`, `loadHistory`, `loadEvaluation`.
- **One failure case**: Very large uploads pasted into `<textarea>` (near 5 MB) can feel sluggish in browser text rendering before submission.
- **One improvement**: For large local `.log` files selected via `<input type="file">`, skip stuffing megabytes into the `<textarea>` DOM node and display a byte/line summary instead while uploading via `FormData`.

### 10. Benchmark Evaluation & Sample Suite (`sample_logs/generate_samples.py` & `evaluate.py`)
- **What it does**: Generates 8 realistic 3,200–3,735-line incident logs with a fixed RNG seed (`seed=42`) and measures compression (`X%`), signal retention, and (when `--live` + API key are supplied) LLM top-1 (`Y/Z`) and top-3 accuracy, writing `results.md` and `sample_logs/evaluation_report.json`.
- **Why it is needed**: Prevents cherry-picking a tiny 10-line happy path by testing compression and accuracy reproducibly across diverse outage modes.
- **How it works**: `generate_samples.py` writes interleaved noise + outage bursts into `sample_logs/01_*.log` through `08_*.log` plus `ground_truth.json`. `evaluate.py` runs `preprocess_logs` on each file, checks if the planted keywords survive into `condensed`, optionally runs `analyze_with_llm` under `--live`, and never fabricates `Y` when live calls weren't run.
- **Key functions**: `generate_incident` (`generate_samples.py`), `run_evaluation`, `_matches_cause` (`evaluate.py`).
- **One failure case**: Keyword matching (`_matches_cause`) in automated evaluation can underscore a valid LLM explanation if the model uses slightly different wording than the 6 expected keywords.
- **One improvement**: Pair keyword checks with a blind LLM-as-a-judge rubric score across all 8 incidents and compare against a no-compression baseline.

---

## Limitations and Failure Modes

Based on building and running the offline benchmark on LogLens:

1. **Regex normalization misses unseen dynamic formats**: Non-standard identifiers (like arbitrary CamelCase class tokens or variable query parameter values outside standard `req_`/`UUID`/`IP` patterns) can create duplicate clusters instead of collapsing cleanly.
2. **Syslog timestamp year ambiguity**: Standard BSD syslog lines (`Dec 02 14:04:01`) lack a year, forcing `parser.py` to infer `reference_year`; cross-year logs around New Year's Eve or archived logs from previous years can drift.
3. **Top-N truncation on noisy multi-fault incidents**: Keeping `top_n=15` cuts input tokens by **99.4%** across the 8 sample incidents (`90k–100k` tokens down to `510–753`), but if an outage simultaneously triggers >15 distinct `ERROR`/`WARN` clusters plus deploy notices, lower-scoring patterns are excluded from `CondensedPayload`.
4. **Offline token fallback approximation**: When `tiktoken`'s `cl100k_base` BPE data cannot be downloaded or imported in an offline container, `tokens.py` falls back to `ceil(chars / 4)`, which differs slightly (~5–15%) from exact Gemini or Claude subword tokenizers.
5. **Unmeasured live LLM `Y/Z` without API credentials**: Offline execution confirms **99.4% mean token reduction (`X`)** and **8/8 planted root-cause signal survival** inside the condensed JSON, while live end-to-end LLM accuracy (`Y/8`) remains `"Not run"` until executed with a live `GEMINI_API_KEY` or `ANTHROPIC_API_KEY` via `python evaluate.py --live`.
6. **Single-worker rate limiting & ephemeral SQLite on free hosting**: `InMemoryRateLimiter` resets on restart and is per-process; SQLite on Render without a persistent volume resets on redeploy.
