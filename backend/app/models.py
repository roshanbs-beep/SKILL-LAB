from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, field_validator


LogSeverity = Literal["ERROR", "WARN", "INFO"]
ConfidenceLevel = Literal["High", "Medium", "Low"]
ValidationStatus = Literal["GROUNDED", "REVIEW_REQUIRED"]


class AnalyzeRequest(BaseModel):
    raw_logs: str = Field(..., min_length=1)
    service_filter: str | None = Field(default=None, max_length=120)
    time_window_minutes: int | None = Field(default=None, ge=1, le=43200)
    top_n: int = Field(default=15, ge=1, le=50)

    @field_validator("raw_logs")
    @classmethod
    def check_not_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Log input is empty or contains only whitespace.")
        return value

    @field_validator("service_filter")
    @classmethod
    def normalize_service_filter(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class CondensedPattern(BaseModel):
    signature: str
    level: LogSeverity
    service: str | None = None
    count: int = Field(ge=1)
    first_seen: str | None = None
    last_seen: str | None = None
    example_raw: str
    stack_trace: str | None = None


class CondensedPayload(BaseModel):
    window: str
    service: str
    total_lines: int = Field(ge=0)
    patterns: list[CondensedPattern]
    timeline_hints: list[str]


class TokenStats(BaseModel):
    raw_lines: int = Field(ge=0)
    filtered_lines: int = Field(ge=0)
    unique_patterns: int = Field(ge=0)
    patterns_kept: int = Field(ge=0)
    raw_tokens: int = Field(ge=0)
    condensed_tokens: int = Field(ge=0)
    reduction_pct: float = Field(ge=0.0, le=100.0)
    token_counting_method: str
    truncated_long_lines: int = Field(default=0, ge=0)
    processing_ms: int = Field(default=0, ge=0)


class PreprocessResponse(BaseModel):
    condensed: CondensedPayload
    stats: TokenStats
    warnings: list[str] = Field(default_factory=list)


class TimelineEntry(BaseModel):
    time: str
    severity: LogSeverity
    event: str


class RootCauseEntry(BaseModel):
    rank: int = Field(ge=1)
    hypothesis: str = Field(..., min_length=1)
    confidence: ConfidenceLevel
    evidence: list[str] = Field(default_factory=list)


class LLMAnalysisOutput(BaseModel):
    timeline: list[TimelineEntry] = Field(default_factory=list)
    root_causes: list[RootCauseEntry] = Field(..., min_length=1)
    next_steps: list[str] = Field(default_factory=list)

    @field_validator("root_causes")
    @classmethod
    def check_ranks_unique_from_one(cls, causes: list[RootCauseEntry]) -> list[RootCauseEntry]:
        ranks = [c.rank for c in causes]
        if len(set(ranks)) != len(ranks):
            raise ValueError("Root cause ranks must be unique.")
        if sorted(ranks) != list(range(1, len(ranks) + 1)):
            raise ValueError("Root cause ranks must start at 1 and be contiguous.")
        return sorted(causes, key=lambda c: c.rank)


class ValidationResult(BaseModel):
    is_valid: bool
    status: ValidationStatus
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AnalyzeResponse(BaseModel):
    id: str
    created_at: str
    timeline: list[TimelineEntry]
    root_causes: list[RootCauseEntry]
    next_steps: list[str]
    validation: ValidationResult
    condensed: CondensedPayload
    stats: TokenStats
    warnings: list[str] = Field(default_factory=list)
    provider: str
    model_used: str


class AnalysisHistorySummary(BaseModel):
    id: str
    created_at: str
    service: str
    window: str
    raw_tokens: int
    condensed_tokens: int
    reduction_pct: float
    status: ValidationStatus
    top_hypothesis: str
    processing_ms: int
    provider: str
    model_used: str


class AnalysisHistoryDetail(AnalysisHistorySummary):
    result: AnalyzeResponse


class SampleIncidentSummary(BaseModel):
    id: str
    title: str
    generated: bool = True
    line_count: int = 0
    service_hint: str | None = None
    root_cause_label: str
    description: str


class SampleIncidentDetail(SampleIncidentSummary):
    raw_logs: str
