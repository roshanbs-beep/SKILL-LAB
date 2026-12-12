from __future__ import annotations

import json
import re
from typing import Any, Protocol

from pydantic import ValidationError

from .config import Settings
from .models import LLMAnalysisOutput
from .prompt import SYSTEM_INSTRUCTION, build_user_prompt


class LLMConfigError(RuntimeError):
    pass


class LLMTimeoutError(RuntimeError):
    pass


class LLMUpstreamError(RuntimeError):
    pass


class LLMResponseFormatError(ValueError):
    pass


class LLMAdapter(Protocol):
    def generate(self, system_prompt: str, user_prompt: str) -> str: ...


class GeminiAdapter:
    def __init__(self, api_key: str, model_name: str, timeout_seconds: float) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        if not self.api_key:
            raise LLMConfigError("GEMINI_API_KEY is not configured on the server.")
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise LLMUpstreamError("google-genai SDK is not installed on the server.") from exc

        client = genai.Client(api_key=self.api_key)
        try:
            response = client.models.generate_content(
                model=self.model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.1,
                    response_mime_type="application/json",
                ),
            )
        except TimeoutError as exc:
            raise LLMTimeoutError("Gemini request timed out.") from exc
        except Exception as exc:
            msg = str(exc).lower()
            if "timeout" in msg or "timed out" in msg:
                raise LLMTimeoutError("Gemini request timed out.") from exc
            raise LLMUpstreamError("Gemini API request failed.") from exc

        return (getattr(response, "text", None) or "").strip()


class AnthropicAdapter:
    def __init__(self, api_key: str, model_name: str, timeout_seconds: float) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        if not self.api_key:
            raise LLMConfigError("ANTHROPIC_API_KEY is not configured on the server.")
        try:
            import anthropic
        except ImportError as exc:
            raise LLMUpstreamError("Anthropic SDK is not installed on the server.") from exc

        client = anthropic.Anthropic(api_key=self.api_key, timeout=self.timeout_seconds)
        try:
            response = client.messages.create(
                model=self.model_name,
                max_tokens=1600,
                temperature=0.1,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
        except anthropic.APITimeoutError as exc:
            raise LLMTimeoutError("Anthropic request timed out.") from exc
        except anthropic.APIError as exc:
            raise LLMUpstreamError("Anthropic API request failed.") from exc
        except TimeoutError as exc:
            raise LLMTimeoutError("Anthropic request timed out.") from exc
        except Exception as exc:
            raise LLMUpstreamError("Unexpected upstream Anthropic error.") from exc

        blocks = getattr(response, "content", None) or []
        parts: list[str] = []
        for block in blocks:
            text = getattr(block, "text", None)
            if isinstance(text, str):
                parts.append(text)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts).strip()


def get_llm_adapter(settings: Settings) -> LLMAdapter:
    if settings.llm_provider == "anthropic":
        return AnthropicAdapter(
            api_key=settings.anthropic_api_key,
            model_name=settings.model_name,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    return GeminiAdapter(
        api_key=settings.gemini_api_key,
        model_name=settings.model_name,
        timeout_seconds=settings.llm_timeout_seconds,
    )


def strip_code_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else cleaned


def parse_llm_json(raw_text: str) -> LLMAnalysisOutput:
    if not raw_text or not raw_text.strip():
        raise LLMResponseFormatError("Model returned an empty response.")
    cleaned = strip_code_fences(raw_text)
    try:
        parsed: Any = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LLMResponseFormatError("Model returned invalid JSON output.") from exc
    if not isinstance(parsed, dict):
        raise LLMResponseFormatError("Model JSON output must be an object.")
    try:
        return LLMAnalysisOutput.model_validate(parsed)
    except ValidationError as exc:
        raise LLMResponseFormatError("Model JSON output failed schema validation.") from exc


def analyze_with_llm(
    condensed_json: str,
    settings: Settings,
    adapter: LLMAdapter | None = None,
) -> LLMAnalysisOutput:
    client = adapter or get_llm_adapter(settings)
    user_prompt = build_user_prompt(condensed_json)

    last_err: LLMResponseFormatError | None = None
    for attempt in range(2):
        prompt_to_send = (
            user_prompt
            if attempt == 0
            else user_prompt + "\n\nPrevious response was invalid JSON. Return ONLY valid JSON matching the schema."
        )
        raw_text = client.generate(SYSTEM_INSTRUCTION, prompt_to_send)
        try:
            return parse_llm_json(raw_text)
        except LLMResponseFormatError as exc:
            last_err = exc
    raise last_err or LLMResponseFormatError("Model returned invalid JSON output.")
