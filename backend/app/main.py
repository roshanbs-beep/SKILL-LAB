from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .config import Settings, parse_rate_limit
from .export import export_analysis_csv, export_analysis_json
from .llm import (
    LLMConfigError,
    LLMResponseFormatError,
    LLMTimeoutError,
    LLMUpstreamError,
    analyze_with_llm,
)
from .models import (
    AnalysisHistoryDetail,
    AnalysisHistorySummary,
    AnalyzeRequest,
    AnalyzeResponse,
    PreprocessResponse,
    SampleIncidentDetail,
    SampleIncidentSummary,
)
from .preprocess import NoMatchingLogsError, PipelineInputError, preprocess_logs
from .rate_limit import InMemoryRateLimiter
from .storage import AnalysisStorage
from .validation import validate_analysis

logger = logging.getLogger("loglens")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

ALLOWED_UPLOAD_EXTENSIONS = {".log", ".txt", ".out", ".json", ".ndjson"}
ALLOWED_UPLOAD_CONTENT_TYPES = {
    "",
    "text/plain",
    "application/octet-stream",
    "application/json",
    "text/x-log",
    "text/log",
}

ROOT_DIR = Path(__file__).resolve().parents[2]
SAMPLES_DIR = ROOT_DIR / "sample_logs"
EVAL_REPORT_PATH = SAMPLES_DIR / "evaluation_report.json"


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _load_ground_truth() -> list[dict]:
    gt_path = SAMPLES_DIR / "ground_truth.json"
    if not gt_path.exists():
        return []
    data = json.loads(gt_path.read_text(encoding="utf-8"))
    return data.get("incidents", [])


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    limit_count, window_seconds = parse_rate_limit(cfg.rate_limit)
    limiter = InMemoryRateLimiter(max_requests=limit_count, window_seconds=window_seconds)
    storage = AnalysisStorage(cfg.db_path)

    app = FastAPI(
        title="LogLens API",
        version="2.0.0",
        description="Log pre-processing, clustering, LLM triage, rule-based validation, and SQLite history API.",
    )
    app.state.settings = cfg
    app.state.limiter = limiter
    app.state.storage = storage

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    def _enforce_rate_limit(request: Request) -> None:
        allowed, retry_after = limiter.check(_client_ip(request))
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please wait before submitting another request.",
                headers={"Retry-After": str(retry_after)},
            )

    def _run_preprocess(
        raw_logs: str,
        service_filter: Optional[str],
        time_window_minutes: Optional[int],
        top_n: int,
    ) -> PreprocessResponse:
        try:
            return preprocess_logs(
                raw_logs=raw_logs,
                service_filter=service_filter,
                time_window_minutes=time_window_minutes,
                top_n=top_n,
            )
        except PipelineInputError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except NoMatchingLogsError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    def _run_full_analysis(
        raw_logs: str,
        service_filter: Optional[str],
        time_window_minutes: Optional[int],
        top_n: int,
    ) -> AnalyzeResponse:
        prep = _run_preprocess(raw_logs, service_filter, time_window_minutes, top_n)

        try:
            llm_output = analyze_with_llm(prep.condensed.model_dump_json(), cfg)
        except LLMConfigError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
        except LLMTimeoutError as exc:
            raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(exc)) from exc
        except (LLMResponseFormatError, LLMUpstreamError) as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

        validation = validate_analysis(llm_output, prep.condensed)
        analysis_id = uuid.uuid4().hex[:12]
        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        response = AnalyzeResponse(
            id=analysis_id,
            created_at=created_at,
            timeline=llm_output.timeline,
            root_causes=llm_output.root_causes,
            next_steps=llm_output.next_steps,
            validation=validation,
            condensed=prep.condensed,
            stats=prep.stats,
            warnings=prep.warnings,
            provider=cfg.llm_provider,
            model_used=cfg.model_name,
        )
        storage.save_analysis(response)

        logger.info(
            "analysis_saved id=%s provider=%s raw_tokens=%d condensed_tokens=%d reduction=%.1f status=%s",
            analysis_id,
            cfg.llm_provider,
            prep.stats.raw_tokens,
            prep.stats.condensed_tokens,
            prep.stats.reduction_pct,
            validation.status,
        )
        return response

    @app.get("/api/health")
    def health() -> dict[str, object]:
        key_configured = bool(
            cfg.anthropic_api_key if cfg.llm_provider == "anthropic" else cfg.gemini_api_key
        )
        return {
            "status": "ok",
            "provider": cfg.llm_provider,
            "model": cfg.model_name,
            "llm_configured": key_configured,
        }

    @app.post("/api/preprocess", response_model=PreprocessResponse)
    def preprocess_endpoint(payload: AnalyzeRequest, request: Request) -> PreprocessResponse:
        _enforce_rate_limit(request)
        if len(payload.raw_logs.encode("utf-8")) > cfg.max_input_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Input exceeds maximum allowed size of {cfg.max_input_bytes} bytes.",
            )
        return _run_preprocess(
            payload.raw_logs,
            payload.service_filter,
            payload.time_window_minutes,
            payload.top_n,
        )

    @app.post("/api/analyze", response_model=AnalyzeResponse)
    def analyze_text(payload: AnalyzeRequest, request: Request) -> AnalyzeResponse:
        _enforce_rate_limit(request)
        if len(payload.raw_logs.encode("utf-8")) > cfg.max_input_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Input exceeds maximum allowed size of {cfg.max_input_bytes} bytes.",
            )
        return _run_full_analysis(
            payload.raw_logs,
            payload.service_filter,
            payload.time_window_minutes,
            payload.top_n,
        )

    @app.post("/api/analyze/upload", response_model=AnalyzeResponse)
    async def analyze_upload(
        request: Request,
        file: UploadFile = File(...),
        service_filter: Optional[str] = Form(default=None),
        time_window_minutes: Optional[int] = Form(default=None),
        top_n: int = Form(default=15),
    ) -> AnalyzeResponse:
        _enforce_rate_limit(request)

        filename = (file.filename or "").strip()
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported file type. Upload a UTF-8 .log, .txt, .out, .json, or .ndjson file.",
            )

        content_type = (file.content_type or "").split(";")[0].strip().lower()
        if content_type not in ALLOWED_UPLOAD_CONTENT_TYPES:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported media type. Upload a plain text or JSON log file.",
            )

        raw_bytes = await file.read(cfg.max_input_bytes + 1)
        if len(raw_bytes) > cfg.max_input_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Uploaded file exceeds maximum allowed size of {cfg.max_input_bytes} bytes.",
            )

        if b"\x00" in raw_bytes:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Binary files are not supported. Upload a plain text log file.",
            )

        try:
            raw_logs = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="File must be valid UTF-8 text.",
            ) from exc

        validated = AnalyzeRequest(
            raw_logs=raw_logs,
            service_filter=service_filter,
            time_window_minutes=time_window_minutes,
            top_n=max(1, min(50, top_n)),
        )
        return _run_full_analysis(
            validated.raw_logs,
            validated.service_filter,
            validated.time_window_minutes,
            validated.top_n,
        )

    @app.get("/api/analyses", response_model=list[AnalysisHistorySummary])
    def list_analyses(
        q: Optional[str] = Query(default=None, max_length=120),
        status_filter: Optional[str] = Query(default=None, alias="status"),
        sort: str = Query(default="newest"),
    ) -> list[AnalysisHistorySummary]:
        return storage.list_analyses(search=q, status_filter=status_filter, sort=sort)

    @app.get("/api/analyses/{analysis_id}", response_model=AnalysisHistoryDetail)
    def get_analysis(analysis_id: str) -> AnalysisHistoryDetail:
        item = storage.get_analysis(analysis_id)
        if not item:
            raise HTTPException(status_code=404, detail="Analysis not found.")
        return item

    @app.delete("/api/analyses/{analysis_id}")
    def delete_analysis(analysis_id: str) -> dict[str, bool]:
        deleted = storage.delete_analysis(analysis_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Analysis not found.")
        return {"deleted": True}

    @app.get("/api/analyses/{analysis_id}/export/json")
    def export_json(analysis_id: str) -> Response:
        item = storage.get_analysis(analysis_id)
        if not item:
            raise HTTPException(status_code=404, detail="Analysis not found.")
        content = export_analysis_json(item.result)
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="loglens-{analysis_id}.json"'},
        )

    @app.get("/api/analyses/{analysis_id}/export/csv")
    def export_csv(analysis_id: str) -> Response:
        item = storage.get_analysis(analysis_id)
        if not item:
            raise HTTPException(status_code=404, detail="Analysis not found.")
        content = export_analysis_csv(item.result)
        return Response(
            content=content,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="loglens-{analysis_id}.csv"'},
        )

    @app.get("/api/samples", response_model=list[SampleIncidentSummary])
    def list_samples() -> list[SampleIncidentSummary]:
        return [
            SampleIncidentSummary(
                id=item["id"],
                title=item["title"],
                generated=bool(item.get("generated", True)),
                line_count=int(item.get("line_count", 0)),
                service_hint=item.get("service_hint"),
                root_cause_label=item["root_cause_label"],
                description=item["description"],
            )
            for item in _load_ground_truth()
        ]

    @app.get("/api/samples/{sample_id}", response_model=SampleIncidentDetail)
    def get_sample(sample_id: str) -> SampleIncidentDetail:
        for item in _load_ground_truth():
            if item["id"] == sample_id:
                log_path = (SAMPLES_DIR / item["file"]).resolve()
                if not log_path.is_file() or log_path.parent != SAMPLES_DIR.resolve():
                    raise HTTPException(status_code=404, detail="Sample file not found.")
                return SampleIncidentDetail(
                    id=item["id"],
                    title=item["title"],
                    generated=bool(item.get("generated", True)),
                    line_count=int(item.get("line_count", 0)),
                    service_hint=item.get("service_hint"),
                    root_cause_label=item["root_cause_label"],
                    description=item["description"],
                    raw_logs=log_path.read_text(encoding="utf-8"),
                )
        raise HTTPException(status_code=404, detail="Sample incident not found.")

    @app.get("/api/evaluation")
    def get_evaluation() -> dict:
        if EVAL_REPORT_PATH.exists():
            return json.loads(EVAL_REPORT_PATH.read_text(encoding="utf-8"))
        from evaluate import run_evaluation

        return run_evaluation(live=False, write_files=False)

    @app.exception_handler(ValueError)
    async def value_error_handler(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    return app


app = create_app()
