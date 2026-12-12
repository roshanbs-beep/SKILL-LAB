from __future__ import annotations

import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*_args: object, **_kwargs: object) -> bool:
        return False

load_dotenv()


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    gemini_api_key: str
    anthropic_api_key: str
    model_name: str
    allowed_origins: list[str]
    max_input_bytes: int
    rate_limit: str
    llm_timeout_seconds: float
    db_path: str

    @classmethod
    def from_env(cls) -> "Settings":
        provider = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
        if provider not in ("gemini", "anthropic"):
            provider = "gemini"

        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()

        default_model = (
            "gemini-2.5-flash" if provider == "gemini" else "claude-3-5-haiku-20241022"
        )
        model_name = os.getenv("MODEL_NAME", default_model).strip() or default_model

        raw_origins = os.getenv(
            "ALLOWED_ORIGINS",
            "http://localhost:5500,http://127.0.0.1:5500,http://localhost:3000,http://127.0.0.1:3000",
        )
        allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]

        try:
            max_input_bytes = int(os.getenv("MAX_INPUT_BYTES", str(5 * 1024 * 1024)))
        except ValueError:
            max_input_bytes = 5 * 1024 * 1024
        if max_input_bytes <= 0:
            max_input_bytes = 5 * 1024 * 1024

        rate_limit = os.getenv("RATE_LIMIT", "20/minute").strip() or "20/minute"

        try:
            timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
        except ValueError:
            timeout = 30.0

        db_path = os.getenv("DB_PATH", "data/loglens.db").strip() or "data/loglens.db"

        return cls(
            llm_provider=provider,
            gemini_api_key=gemini_key,
            anthropic_api_key=anthropic_key,
            model_name=model_name,
            allowed_origins=allowed_origins,
            max_input_bytes=max_input_bytes,
            rate_limit=rate_limit,
            llm_timeout_seconds=timeout,
            db_path=db_path,
        )


def parse_rate_limit(spec: str) -> tuple[int, int]:
    cleaned = (spec or "20/minute").strip().lower()
    parts = cleaned.split("/", 1)
    try:
        limit = max(1, int(parts[0].strip()))
    except (ValueError, IndexError):
        limit = 20

    unit = parts[1].strip() if len(parts) > 1 else "minute"
    unit_map = {
        "s": 1,
        "sec": 1,
        "second": 1,
        "seconds": 1,
        "m": 60,
        "min": 60,
        "minute": 60,
        "minutes": 60,
        "h": 3600,
        "hr": 3600,
        "hour": 3600,
        "hours": 3600,
    }
    return limit, unit_map.get(unit, 60)
