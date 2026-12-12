# Student Improvements & Ownership Log — LogLens

This document separates the AI-generated scaffold from concrete verification/modifications and lists engineering improvements students can implement and defend cleanly in a viva.

---

## AI-Generated Base vs. Student Verification & Ownership

| Layer | Initial Generated Implementation | Verification / Customization Performed |
| :--- | :--- | :--- |
| Parsing & Clustering (`parser.py`, `preprocess.py`) | Multi-format regex parsers (`nginx`, `python_app`, `db`, `generic`), stack trace grouping, signature normalization | Verified regex compatibility in Python 3.11 (fixed variable-width lookbehind error in `KV_NUM_RE`); verified deploy `INFO` preservation and `8/8` signal survival across 3,200–3,735-line logs |
| Dual LLM Adapter & Validation (`llm.py`, `prompt.py`, `validation.py`) | Gemini & Anthropic adapters behind `LLMAdapter`, `<untrusted_logs>` wrapper, Pydantic retry-once, rule-based grounding checker | Tuned `_is_evidence_grounded()` stopword/token-overlap checks and ensured `validation.py` never silently mutates LLM timeline order |
| Benchmark Dataset (`generate_samples.py`, `evaluate.py`) | Seeded (`seed=42`) 8-incident generator and offline/live evaluator | Ran real offline evaluation across all 8 generated incidents (787k+ total raw tokens -> 5,093 condensed tokens, **99.4% mean reduction**); kept live `Y` explicitly `null` / `Not run` instead of fabricating results |
| Frontend & Security (`frontend/`, `tests/`, ops configs) | Vanilla no-build console (`textContent` only), pytest edge-case & API suite, non-root Dockerfile, Render/Vercel configs, CI workflow | Verified zero `innerHTML` usage across `frontend/` and verified all secrets stay backend-only |

---

## Five Concrete Improvements to Implement Next

1. **Structured JSON (`ndjson`) Log Parser in `backend/app/parser.py`**
   - *What to change*: Before falling back to `_parse_generic`, try `json.loads(stripped)` when a line starts with `{` and ends with `}`, mapping common keys (`timestamp`/`ts`/`time`, `level`/`severity`, `service`/`logger`, `message`/`msg`, `err.stack`).
   - *Why*: Cloud platforms (Kubernetes, AWS CloudWatch, GCP Cloud Logging) emit JSON-lines logs natively; regex parsing currently leaves JSON punctuation in `normalize_signature()`, splitting clusters that differ only by extra JSON fields.

2. **Hybrid Regex + Embedding Clustering (`backend/app/preprocess.py`)**
   - *What to change*: After deterministic regex clustering reduces 3,500 lines down to ~40 unique signatures, run a lightweight cosine-similarity merge on those signatures (using `text-embedding-004` or local TF-IDF bigrams) before `top_n` selection.
   - *Why*: Deterministic regex catches identical formats cleanly, while lightweight similarity merges slightly reworded variants of the same failure (e.g., `"timeout waiting for pool"` vs `"connection pool acquire timed out"`) so `top_n=15` covers broader incident context.

3. **SSE Streaming & Large-File Upload UX (`backend/app/main.py` + `frontend/app.js`)**
   - *What to change*: Stream stage progress (`Server-Sent Events`) from `/api/analyze` so `"Parsing logs..."` -> `"Asking the model..."` -> `"Validating response..."` reflects real backend milestones instead of a timer, and avoid copying 4–5 MB `.log` files into the `<textarea>` DOM node.
   - *Why*: Improves perceived responsiveness on 5 MB uploads and prevents the browser main thread from freezing on huge DOM textareas.

4. **LLM-as-a-Judge & Raw-vs-Condensed Ablation in `evaluate.py`**
   - *What to change*: Extend `evaluate.py --live` with a `--baseline` flag that runs an uncondensed truncated-tail prompt alongside `preprocess_logs` and scores both outputs against `ground_truth.json` with a rubric prompt (0–3 scale on root cause, cascade ordering, and actionability).
   - *Why*: Proves empirically in the viva not only that compression reduces tokens by `99.4%`, but also whether condensed input improves root-cause accuracy over naive tail truncation.

5. **Persistent Redis Rate Limiter & Optional Auth/API Quota Guard (`backend/app/rate_limit.py`, `storage.py`)**
   - *What to change*: Support an optional `REDIS_URL` backend in `InMemoryRateLimiter` plus optional `X-API-Token` / OIDC authentication for team deployments, and configure a persistent Render disk (`mountPath: /var/data`) for `DB_PATH`.
   - *Why*: Prevents single-worker memory resets on rate limits, protects expensive live LLM quotas from abuse on public deployments, and ensures SQLite incident history survives Render deploys.
