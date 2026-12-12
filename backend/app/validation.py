from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

from .models import CondensedPayload, LLMAnalysisOutput, ValidationResult

FULL_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")
TOKEN_RE = re.compile(r"[a-z0-9_.-]{3,}")
STOPWORDS = {"the", "and", "for", "with", "from", "that", "this", "into", "after", "before", "error", "warn", "info"}


def _parse_ts(text: str) -> Optional[datetime]:
    cleaned = text.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(cleaned[:19], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _extract_input_timestamps(condensed: CondensedPayload) -> list[datetime]:
    found: list[datetime] = []
    for p in condensed.patterns:
        for raw_ts in (p.first_seen, p.last_seen):
            if raw_ts:
                dt = _parse_ts(raw_ts)
                if dt:
                    found.append(dt)
    return found


def _build_corpus(condensed: CondensedPayload) -> str:
    parts: list[str] = [condensed.service, condensed.window, *condensed.timeline_hints]
    for p in condensed.patterns:
        parts.extend([p.signature, p.example_raw, p.service or "", p.stack_trace or ""])
    return " ".join(parts).lower()


def _is_evidence_grounded(evidence: str, corpus: str) -> bool:
    ev_lower = evidence.strip().lower()
    if not ev_lower:
        return False
    if ev_lower in corpus:
        return True
    tokens = [t for t in TOKEN_RE.findall(ev_lower) if t not in STOPWORDS]
    if not tokens:
        return False
    hits = sum(1 for t in set(tokens) if t in corpus)
    needed = 1 if len(set(tokens)) <= 2 else 2
    return hits >= needed


def validate_analysis(output: LLMAnalysisOutput, condensed: CondensedPayload) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    input_ts = _extract_input_timestamps(condensed)
    min_ts = min(input_ts) if input_ts else None
    max_ts = max(input_ts) if input_ts else None
    input_ts_strs = {
        ts
        for p in condensed.patterns
        for ts in (p.first_seen, p.last_seen)
        if ts
    }

    parsed_timeline_ts: list[datetime] = []
    for idx, entry in enumerate(output.timeline, start=1):
        t_str = entry.time.strip()
        if not t_str:
            errors.append(f"Timeline entry #{idx} has an empty timestamp.")
            continue

        if min_ts is not None and max_ts is not None:
            dt = _parse_ts(t_str)
            if dt is not None:
                parsed_timeline_ts.append(dt)
                if dt < min_ts or dt > max_ts:
                    errors.append(
                        f"Timeline entry #{idx} timestamp '{t_str}' falls outside input range ({min_ts.strftime('%Y-%m-%d %H:%M:%S')} to {max_ts.strftime('%Y-%m-%d %H:%M:%S')})."
                    )
            elif not any(t_str in known for known in input_ts_strs):
                errors.append(
                    f"Timeline entry #{idx} timestamp '{t_str}' could not be matched to input timestamps."
                )

    for i in range(1, len(parsed_timeline_ts)):
        if parsed_timeline_ts[i] < parsed_timeline_ts[i - 1]:
            errors.append(
                f"Timeline is not chronologically ordered at index {i + 1} ({parsed_timeline_ts[i].strftime('%H:%M:%S')} precedes {parsed_timeline_ts[i - 1].strftime('%H:%M:%S')})."
            )
            break

    corpus = _build_corpus(condensed)
    for cause in output.root_causes:
        non_empty_ev = [e.strip() for e in cause.evidence if e and e.strip()]
        if cause.confidence == "High" and not non_empty_ev:
            warnings.append(
                f"Root cause #{cause.rank} is marked High confidence without supporting evidence (review recommended)."
            )
        elif not non_empty_ev:
            warnings.append(f"Root cause #{cause.rank} has no evidence listed.")

        for ev in non_empty_ev:
            if not _is_evidence_grounded(ev, corpus):
                warnings.append(
                    f"Root cause #{cause.rank} evidence could not be traced to condensed input: '{ev[:90]}'."
                )

    is_valid = len(errors) == 0
    status = "GROUNDED" if is_valid and len(warnings) == 0 else "REVIEW_REQUIRED"

    return ValidationResult(
        is_valid=is_valid,
        status=status,
        errors=errors,
        warnings=warnings,
    )
