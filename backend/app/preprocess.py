from __future__ import annotations

import json
import re
import time
from collections import OrderedDict
from datetime import timedelta
from typing import Optional

from .models import (
    CondensedPattern,
    CondensedPayload,
    LogSeverity,
    PreprocessResponse,
    TokenStats,
)
from .parser import LogEvent, parse_logs
from .tokens import TOKEN_METHOD, compute_reduction_pct, count_tokens

SEVERITY_WEIGHT: dict[LogSeverity, int] = {
    "ERROR": 60,
    "WARN": 20,
    "INFO": 3,
}

EMBEDDED_TS_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?(?:Z|[+-]\d{2}:?\d{2})?\b"
)
UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
IPV4_PORT_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
DURATION_RE = re.compile(r"\b\d+(?:\.\d+)?(?:ms|us|ns|s|m|h)\b", re.IGNORECASE)
MEM_SIZE_RE = re.compile(r"\b\d+(?:\.\d+)?(?:kb|mb|gb|tb)\b", re.IGNORECASE)
PREFIXED_ID_RE = re.compile(r"\b(?:req|ord|ch|sess|job|cust|usr|tx|inv|pod|node|rid)_[a-zA-Z0-9_-]+\b", re.IGNORECASE)
HEX_RE = re.compile(r"\b0x[0-9a-f]+\b", re.IGNORECASE)
RETRY_RE = re.compile(r"\bretry\s+\d+\s+of\s+\d+\b", re.IGNORECASE)
PATH_ID_RE = re.compile(r"(/\S*?)/\d+(?=/|\s|$)")
KV_NUM_RE = re.compile(
    r"\b(pid|port|line|depth|waiting|active|idle|rss_memory|anon-rss|total-vm|failure_count|rate|latency|duration|loss|rtt|concurrency|active_queries|free)=\d+(?:\.\d+)?",
    re.IGNORECASE,
)
SEMVER_RE = re.compile(r"\bv\d+\.\d+\.\d+\b")
STANDALONE_NUM_RE = re.compile(r"\b\d+\b")
PRESERVED_CODES = {"400", "401", "403", "404", "408", "429", "500", "502", "503", "504"}
DEPLOY_INFO_RE = re.compile(r"\b(deploy|rollout|release|migration|starting deployment|re-established)\b", re.IGNORECASE)
NOISE_HEALTH_RE = re.compile(r"\b(health|healthz|status=200|HTTP 200|deprecation)\b", re.IGNORECASE)


class PipelineInputError(ValueError):
    pass


class NoMatchingLogsError(ValueError):
    pass


def normalize_signature(message: str, service: Optional[str] = None) -> str:
    sig = message.strip()
    sig = EMBEDDED_TS_RE.sub("<TS>", sig)
    sig = UUID_RE.sub("<UUID>", sig)
    sig = IPV4_PORT_RE.sub("<IP>", sig)
    sig = PREFIXED_ID_RE.sub("<ID>", sig)
    sig = HEX_RE.sub("<HEX>", sig)
    sig = PATH_ID_RE.sub(r"\1/<ID>", sig)
    sig = RETRY_RE.sub("retry <N> of <N>", sig)
    sig = MEM_SIZE_RE.sub("<SIZE>", sig)
    sig = DURATION_RE.sub("<DUR>", sig)
    sig = KV_NUM_RE.sub(r"\1=<NUM>", sig)

    semvers: list[str] = []

    def _stash_semver(m: re.Match[str]) -> str:
        semvers.append(m.group(0))
        return f"__SEMVER_{len(semvers) - 1}__"

    sig = SEMVER_RE.sub(_stash_semver, sig)
    sig = STANDALONE_NUM_RE.sub(lambda m: m.group(0) if m.group(0) in PRESERVED_CODES else "<NUM>", sig)
    for idx, sv in enumerate(semvers):
        sig = sig.replace(f"__SEMVER_{idx}__", sv)

    sig = re.sub(r"\s+", " ", sig).strip()
    prefix = f"[{service}] " if service else ""
    return f"{prefix}{sig}"[:240]


def _pick_higher_level(a: LogSeverity, b: LogSeverity) -> LogSeverity:
    return a if SEVERITY_WEIGHT[a] >= SEVERITY_WEIGHT[b] else b


def _dedupe_stack_trace(stack_lines: list[str]) -> Optional[str]:
    if not stack_lines:
        return None
    if len(stack_lines) <= 6:
        return "\n".join(stack_lines)
    return "\n".join([stack_lines[0], stack_lines[1], "  ...", *stack_lines[-4:]])


def preprocess_logs(
    raw_logs: str,
    service_filter: Optional[str] = None,
    time_window_minutes: Optional[int] = None,
    top_n: int = 15,
) -> PreprocessResponse:
    started = time.perf_counter()
    if not raw_logs or not raw_logs.strip():
        raise PipelineInputError("Log input is empty or contains only whitespace.")

    raw_line_count = len([ln for ln in raw_logs.splitlines() if ln.strip()])
    events, truncated_long_lines = parse_logs(raw_logs)
    if not events:
        raise PipelineInputError("No readable log lines were found in the input.")

    warnings: list[str] = []
    if truncated_long_lines > 0:
        warnings.append(
            f"{truncated_long_lines} very long line(s) exceeded 2000 characters and were truncated."
        )

    timestamps_present = [ev.timestamp for ev in events if ev.timestamp is not None]
    if not timestamps_present:
        warnings.append("No recognizable timestamps detected; timeline order reflects line order.")

    filtered = events
    if service_filter:
        needle = service_filter.lower()
        filtered = [
            ev
            for ev in filtered
            if (ev.service and needle in ev.service.lower())
            or needle in ev.raw_line.lower()
        ]
        if not filtered:
            raise NoMatchingLogsError(f"No log lines matched service filter '{service_filter}'.")

    if time_window_minutes is not None:
        if not timestamps_present:
            warnings.append(
                f"Time window ({time_window_minutes}m) requested, but no timestamps were detected; window filter skipped."
            )
        else:
            anchor = max(timestamps_present)
            cutoff = anchor - timedelta(minutes=time_window_minutes)
            windowed = [
                ev
                for ev in filtered
                if ev.timestamp is not None and cutoff <= ev.timestamp <= anchor
            ]
            if not windowed:
                raise NoMatchingLogsError(
                    f"No log lines fell within the last {time_window_minutes} minute(s)."
                )
            filtered = windowed

    if any(ev.timestamp is not None for ev in filtered):
        max_ts = max(ev.timestamp for ev in filtered if ev.timestamp is not None)
        filtered = sorted(
            filtered,
            key=lambda ev: (ev.timestamp if ev.timestamp is not None else max_ts, ev.line_number),
        )

    has_errors_or_warns = any(ev.level in ("ERROR", "WARN") for ev in filtered)
    if not has_errors_or_warns:
        warnings.append("No ERROR or WARN entries detected; summarizing general log activity.")

    groups: OrderedDict[str, dict] = OrderedDict()
    for ev in filtered:
        if has_errors_or_warns and ev.level == "INFO" and NOISE_HEALTH_RE.search(ev.message):
            continue
        sig = normalize_signature(ev.message, ev.service)
        entry = groups.get(sig)
        if entry is None:
            groups[sig] = {
                "signature": sig,
                "level": ev.level,
                "service": ev.service,
                "count": 1,
                "first_seen": ev.timestamp_str,
                "last_seen": ev.timestamp_str,
                "first_line": ev.line_number,
                "example_raw": ev.message[:220],
                "stack_trace": list(ev.stack_trace),
            }
        else:
            entry["count"] += 1
            entry["level"] = _pick_higher_level(entry["level"], ev.level)
            if ev.timestamp_str:
                if entry["first_seen"] is None:
                    entry["first_seen"] = ev.timestamp_str
                entry["last_seen"] = ev.timestamp_str
            if not entry["stack_trace"] and ev.stack_trace:
                entry["stack_trace"] = list(ev.stack_trace)

    if not groups:
        for ev in filtered:
            sig = normalize_signature(ev.message, ev.service)
            entry = groups.get(sig)
            if entry is None:
                groups[sig] = {
                    "signature": sig,
                    "level": ev.level,
                    "service": ev.service,
                    "count": 1,
                    "first_seen": ev.timestamp_str,
                    "last_seen": ev.timestamp_str,
                    "first_line": ev.line_number,
                    "example_raw": ev.message[:220],
                    "stack_trace": list(ev.stack_trace),
                }
            else:
                entry["count"] += 1
                if ev.timestamp_str:
                    entry["last_seen"] = ev.timestamp_str

    scored: list[tuple[float, int, CondensedPattern]] = []
    for item in groups.values():
        lvl: LogSeverity = item["level"]
        score = SEVERITY_WEIGHT[lvl] * (1.0 + min(item["count"], 150) ** 0.35)
        if item["stack_trace"]:
            score += 20.0
        if lvl == "INFO" and DEPLOY_INFO_RE.search(item["signature"]):
            score += 45.0
        pattern = CondensedPattern(
            signature=item["signature"],
            level=lvl,
            service=item["service"],
            count=item["count"],
            first_seen=item["first_seen"],
            last_seen=item["last_seen"],
            example_raw=item["example_raw"],
            stack_trace=_dedupe_stack_trace(item["stack_trace"]),
        )
        scored.append((score, item["first_line"], pattern))

    top_scored = sorted(scored, key=lambda x: (-x[0], x[1]))[:top_n]
    top_chronological = [
        item[2] for item in sorted(top_scored, key=lambda x: (x[2].first_seen or "", x[1]))
    ]

    timeline_hints = [
        f"{p.first_seen or 'no-ts'} [{p.level}] x{p.count} {p.signature}"
        for p in top_chronological
    ]

    window_label = f"last {time_window_minutes}m" if time_window_minutes else "all"
    condensed = CondensedPayload(
        window=window_label,
        service=service_filter or "all",
        total_lines=len(filtered),
        patterns=top_chronological,
        timeline_hints=timeline_hints,
    )

    condensed_json = condensed.model_dump_json()
    raw_tokens = count_tokens(raw_logs)
    condensed_tokens = count_tokens(condensed_json)
    elapsed_ms = max(1, int((time.perf_counter() - started) * 1000))

    stats = TokenStats(
        raw_lines=raw_line_count,
        filtered_lines=len(filtered),
        unique_patterns=len(groups),
        patterns_kept=len(top_chronological),
        raw_tokens=raw_tokens,
        condensed_tokens=condensed_tokens,
        reduction_pct=compute_reduction_pct(raw_tokens, condensed_tokens),
        token_counting_method=TOKEN_METHOD,
        truncated_long_lines=truncated_long_lines,
        processing_ms=elapsed_ms,
    )

    return PreprocessResponse(condensed=condensed, stats=stats, warnings=warnings)
