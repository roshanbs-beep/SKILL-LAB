from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .models import LogSeverity

MAX_LINE_CHARS = 2000

NGINX_ACCESS_RE = re.compile(
    r'^(?P<ip>\d{1,3}(?:\.\d{1,3}){3})\s+\S+\s+\S+\s+\[(?P<ts>[^\]]+)\]\s+"(?P<method>[A-Z]+)\s+(?P<path>\S+)\s+[^"]+"\s+(?P<status>\d{3})\s+\d+.*$'
)
NGINX_ERROR_RE = re.compile(
    r"^(?P<ts>\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})\s+\[(?P<lvl>[a-zA-Z]+)\]\s+\d+#\d+:\s+(?:\*\d+\s+)?(?P<msg>.+)$"
)
PYTHON_APP_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?(?:Z|[+-]\d{2}:?\d{2})?)\s+\[?(?P<lvl>CRITICAL|FATAL|ERROR|ERR|WARN|WARNING|INFO|NOTICE|DEBUG)\]?:?\s+(?:\[(?P<svc>[a-zA-Z0-9._-]{2,50})\]\s+)?(?P<msg>.+)$",
    re.IGNORECASE,
)
DB_ERROR_HINT_RE = re.compile(
    r"(?:db timeout|PoolExhaustedError|lock wait timeout|statement timeout|psycopg2\.OperationalError|ECONNRESET|SQLSTATE|pg_wal|deadlock|too many clients)",
    re.IGNORECASE,
)

ISO_TS_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?(?:Z|[+-]\d{2}:?\d{2})?)\s+"
)
APACHE_TS_RE = re.compile(
    r"^\[?(?P<ts>\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2}(?:\s+[+-]\d{4})?)\]?\s+"
)
SYSLOG_TS_RE = re.compile(r"^(?P<ts>[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})\s+")
EPOCH_TS_RE = re.compile(r"^(?P<ts>1\d{9}(?:\.\d+)?|1\d{12})\s+")

SEVERITY_RE = re.compile(
    r"(?:^|\s|\[)(?P<lvl>CRITICAL|FATAL|ERROR|ERR|WARN|WARNING|INFO|NOTICE|DEBUG)(?:\]|:|\s|$)",
    re.IGNORECASE,
)
BRACKET_SERVICE_RE = re.compile(r"\[(?P<svc>[a-zA-Z0-9._-]{2,50})\]")
KV_SERVICE_RE = re.compile(r"\bservice=(?P<svc>[a-zA-Z0-9._-]{2,50})\b")
SYSLOG_PROC_RE = re.compile(r"^(?P<svc>[a-zA-Z0-9._-]{2,50})(?:\[\d+\])?:\s+")
HTTP_STATUS_RE = re.compile(r"\b(?:status[=:\s]+|HTTP/1\.[01]\"?\s+)(?P<code>[45]\d{2})\b")

TRACEBACK_START_RE = re.compile(r"^Traceback \(most recent call last\):$")
PY_FRAME_RE = re.compile(r'^\s+File ".*", line \d+')
STACK_INDENT_RE = re.compile(r"^(?:\s{2,}|\tat\s+|Caused by:\s+)")
EXCEPTION_LINE_RE = re.compile(r"^[A-Za-z_][\w.]*(?:Error|Exception|Failure|Timeout)(?::|\b)")


@dataclass
class LogEvent:
    line_number: int
    raw_line: str
    message: str
    timestamp: Optional[datetime] = None
    timestamp_str: Optional[str] = None
    level: LogSeverity = "INFO"
    service: Optional[str] = None
    source_format: str = "generic"
    stack_trace: list[str] = field(default_factory=list)


def _parse_iso_dt(ts_text: str) -> Optional[datetime]:
    normalized = ts_text.strip().replace(",", ".")
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    elif re.search(r"[+-]\d{4}$", normalized):
        normalized = normalized[:-2] + ":" + normalized[-2:]
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _parse_clf_dt(ts_text: str) -> Optional[datetime]:
    for fmt in ("%d/%b/%Y:%H:%M:%S %z", "%d/%b/%Y:%H:%M:%S"):
        try:
            dt = datetime.strptime(ts_text.strip(), fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def _map_level(token: str) -> LogSeverity:
    upper = token.upper()
    if upper in ("CRITICAL", "FATAL", "ERROR", "ERR", "ALERT", "EMERG"):
        return "ERROR"
    if upper in ("WARN", "WARNING"):
        return "WARN"
    return "INFO"


def _extract_generic_ts(line: str, reference_year: int) -> tuple[Optional[datetime], Optional[str], str]:
    match = ISO_TS_RE.match(line)
    if match:
        dt = _parse_iso_dt(match.group("ts"))
        if dt is not None:
            return dt, dt.strftime("%Y-%m-%d %H:%M:%S"), line[match.end():]

    match = APACHE_TS_RE.match(line)
    if match:
        dt = _parse_clf_dt(match.group("ts"))
        if dt is not None:
            return dt, dt.strftime("%Y-%m-%d %H:%M:%S"), line[match.end():]

    match = SYSLOG_TS_RE.match(line)
    if match:
        cleaned = re.sub(r"\s+", " ", match.group("ts").strip())
        try:
            dt = datetime.strptime(f"{reference_year} {cleaned}", "%Y %b %d %H:%M:%S").replace(
                tzinfo=timezone.utc
            )
            return dt, dt.strftime("%Y-%m-%d %H:%M:%S"), line[match.end():]
        except ValueError:
            pass

    match = EPOCH_TS_RE.match(line)
    if match:
        raw_num = float(match.group("ts"))
        if raw_num > 1e11:
            raw_num /= 1000.0
        try:
            dt = datetime.fromtimestamp(raw_num, tz=timezone.utc)
            return dt, dt.strftime("%Y-%m-%d %H:%M:%S"), line[match.end():]
        except (OSError, OverflowError, ValueError):
            pass

    return None, None, line


def _parse_nginx_access(line: str, idx: int) -> Optional[LogEvent]:
    match = NGINX_ACCESS_RE.match(line)
    if not match:
        return None
    dt = _parse_clf_dt(match.group("ts"))
    ts_str = dt.strftime("%Y-%m-%d %H:%M:%S") if dt else None
    code = int(match.group("status"))
    level: LogSeverity = "ERROR" if code >= 500 else ("WARN" if code >= 400 else "INFO")
    msg = f'{match.group("method")} {match.group("path")} HTTP {code}'
    return LogEvent(
        line_number=idx,
        raw_line=line,
        message=msg,
        timestamp=dt,
        timestamp_str=ts_str,
        level=level,
        service="nginx",
        source_format="nginx_access",
    )


def _parse_nginx_error(line: str, idx: int) -> Optional[LogEvent]:
    match = NGINX_ERROR_RE.match(line)
    if not match:
        return None
    try:
        dt = datetime.strptime(match.group("ts"), "%Y/%m/%d %H:%M:%S").replace(tzinfo=timezone.utc)
        ts_str: Optional[str] = dt.strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        dt = None
        ts_str = None
    return LogEvent(
        line_number=idx,
        raw_line=line,
        message=match.group("msg").strip(),
        timestamp=dt,
        timestamp_str=ts_str,
        level=_map_level(match.group("lvl")),
        service="nginx",
        source_format="nginx_error",
    )


def _parse_python_or_db(line: str, idx: int) -> Optional[LogEvent]:
    match = PYTHON_APP_RE.match(line)
    if not match:
        return None
    dt = _parse_iso_dt(match.group("ts"))
    ts_str = dt.strftime("%Y-%m-%d %H:%M:%S") if dt else None
    msg = match.group("msg").strip()
    svc = match.group("svc")
    if not svc:
        kv = KV_SERVICE_RE.search(msg)
        svc = kv.group("svc") if kv else None
    fmt = "db" if DB_ERROR_HINT_RE.search(msg) else "python_app"
    return LogEvent(
        line_number=idx,
        raw_line=line,
        message=msg,
        timestamp=dt,
        timestamp_str=ts_str,
        level=_map_level(match.group("lvl")),
        service=svc,
        source_format=fmt,
    )


def _parse_generic(line: str, idx: int, reference_year: int) -> LogEvent:
    dt, ts_str, body = _extract_generic_ts(line, reference_year)
    cleaned = body.strip()
    service: Optional[str] = None
    level: LogSeverity = "INFO"

    syslog_match = SYSLOG_PROC_RE.match(cleaned)
    if syslog_match:
        cand = syslog_match.group("svc")
        if cand.upper() not in ("CRITICAL", "FATAL", "ERROR", "WARN", "WARNING", "INFO", "DEBUG"):
            service = cand
            cleaned = cleaned[syslog_match.end():].strip()

    sev_match = SEVERITY_RE.search(cleaned)
    if sev_match:
        level = _map_level(sev_match.group("lvl"))
    else:
        http_match = HTTP_STATUS_RE.search(cleaned)
        if http_match:
            level = "ERROR" if int(http_match.group("code")) >= 500 else "WARN"
        elif EXCEPTION_LINE_RE.match(cleaned) or DB_ERROR_HINT_RE.search(cleaned):
            level = "ERROR"

    for bracket in BRACKET_SERVICE_RE.finditer(cleaned):
        cand = bracket.group("svc")
        if cand.upper() not in ("CRITICAL", "FATAL", "ERROR", "ERR", "WARN", "WARNING", "INFO", "NOTICE", "DEBUG"):
            service = service or cand
            break

    if not service:
        kv = KV_SERVICE_RE.search(cleaned)
        if kv:
            service = kv.group("svc")

    msg = re.sub(
        r"^\[?(?:CRITICAL|FATAL|ERROR|ERR|WARN|WARNING|INFO|NOTICE|DEBUG)\]?:?\s+",
        "",
        cleaned,
        count=1,
        flags=re.IGNORECASE,
    )
    if service:
        msg = re.sub(rf"^\[{re.escape(service)}\]\s*", "", msg, count=1)

    fmt = "db" if DB_ERROR_HINT_RE.search(msg) else "generic"
    return LogEvent(
        line_number=idx,
        raw_line=line,
        message=msg.strip() or cleaned,
        timestamp=dt,
        timestamp_str=ts_str,
        level=level,
        service=service,
        source_format=fmt,
    )


def parse_logs(raw_logs: str, reference_year: int | None = None) -> tuple[list[LogEvent], int]:
    year = reference_year or datetime.now(timezone.utc).year
    events: list[LogEvent] = []
    truncated_count = 0
    in_traceback = False

    for idx, original in enumerate(raw_logs.splitlines(), start=1):
        if not original.strip():
            in_traceback = False
            continue

        line = original
        if len(line) > MAX_LINE_CHARS:
            line = line[:MAX_LINE_CHARS] + " ... [truncated]"
            truncated_count += 1

        stripped = line.strip()

        if TRACEBACK_START_RE.match(stripped):
            in_traceback = True
            if events:
                events[-1].stack_trace.append(stripped)
            else:
                events.append(
                    LogEvent(
                        line_number=idx,
                        raw_line=line,
                        message=stripped,
                        level="ERROR",
                        source_format="python_app",
                        stack_trace=[stripped],
                    )
                )
            continue

        if in_traceback and (PY_FRAME_RE.match(line) or STACK_INDENT_RE.match(line)):
            if events:
                events[-1].stack_trace.append(line.rstrip())
                continue

        if in_traceback and EXCEPTION_LINE_RE.match(stripped) and not ISO_TS_RE.match(stripped):
            if events:
                events[-1].stack_trace.append(stripped)
                events[-1].level = "ERROR"
                in_traceback = False
                continue

        if STACK_INDENT_RE.match(line) and events and not ISO_TS_RE.match(stripped):
            events[-1].stack_trace.append(line.rstrip())
            continue

        in_traceback = False
        event = (
            _parse_nginx_access(stripped, idx)
            or _parse_nginx_error(stripped, idx)
            or _parse_python_or_db(stripped, idx)
            or _parse_generic(stripped, idx, year)
        )
        events.append(event)

    return events, truncated_count
