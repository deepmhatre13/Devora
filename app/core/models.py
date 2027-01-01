from __future__ import annotations

import time
from typing import Any, Callable, List, Optional

from pydantic import BaseModel, Field


class NonRetryableProviderError(RuntimeError):
    """Raised on auth (401/403) or bad-request (400) errors that must not cascade."""


class RetryableProviderError(RuntimeError):
    """Raised on transient provider errors (429, 503, timeout) that allow fallback."""


class AllProvidersFailedError(RuntimeError):
    """Raised when every configured model in the fallback chain fails."""


class ModelCallRecord(BaseModel):
    model_id: str
    outcome: str  # "ok", "retryable_error", "non_retryable_error"
    latency_ms: int
    tokens_in: int = 0
    tokens_out: int = 0
    error: str = ""


class ModelResponse(BaseModel):
    model_id: str
    content: str
    finish_reason: Optional[str] = None
    tokens_in: int = 0
    tokens_out: int = 0
    attempts: List[ModelCallRecord] = Field(default_factory=list)


class ModelGateway:
    """Lazy, observable model gateway with explicit retryable vs non-retryable handling."""

    def __init__(self, providers: List[tuple[str, Callable[[str], Any]]]):
        if not providers:
            raise ValueError("At least one model provider is required")
        self.providers = providers

    def invoke(self, prompt: str) -> ModelResponse:
        attempts: List[ModelCallRecord] = []

        for model_id, fn in self.providers:
            t0 = time.monotonic_ns()
            try:
                res = fn(prompt)
                latency_ms = (time.monotonic_ns() - t0) // 1_000_000
                tokens_in = int(getattr(res, "tokens_in", 0) or 0)
                tokens_out = int(getattr(res, "tokens_out", 0) or 0)
                content = str(getattr(res, "content", res))
                finish_reason = getattr(res, "finish_reason", None)
                attempts.append(
                    ModelCallRecord(
                        model_id=model_id,
                        outcome="ok",
                        latency_ms=latency_ms,
                        tokens_in=tokens_in,
                        tokens_out=tokens_out,
                    )
                )
                return ModelResponse(
                    model_id=model_id,
                    content=content,
                    finish_reason=finish_reason,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    attempts=attempts,
                )
            except NonRetryableProviderError as exc:
                latency_ms = (time.monotonic_ns() - t0) // 1_000_000
                attempts.append(
                    ModelCallRecord(
                        model_id=model_id,
                        outcome="non_retryable_error",
                        latency_ms=latency_ms,
                        error=str(exc),
                    )
                )
                raise
            except RetryableProviderError as exc:
                latency_ms = (time.monotonic_ns() - t0) // 1_000_000
                attempts.append(
                    ModelCallRecord(
                        model_id=model_id,
                        outcome="retryable_error",
                        latency_ms=latency_ms,
                        error=str(exc),
                    )
                )
                continue

        raise AllProvidersFailedError(
            f"All {len(self.providers)} model providers failed: {[a.model_id for a in attempts]}"
        )


def _extract_text_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and "text" in block:
                parts.append(str(block["text"]))
        return "".join(parts)
    return str(content or "")


def _classify_provider_exception(exc: Exception) -> Exception:
    msg = str(exc).lower()
    non_retryable_markers = (
        "401",
        "403",
        "400",
        "404",
        "api_key_invalid",
        "api key not valid",
        "permission_denied",
        "invalid_argument",
        "not_found",
        "unauthenticated",
    )
    if any(m in msg for m in non_retryable_markers):
        return NonRetryableProviderError(f"Gemini non-retryable error: {exc}")
    return RetryableProviderError(f"Gemini transient error: {exc}")


def create_model_gateway(settings: Any) -> ModelGateway:
    """Lazily construct a Gemini-only ModelGateway from Settings."""
    from app.core.config import ConfigValidationError

    if not settings.google_api_key:
        raise ConfigValidationError("GOOGLE_API_KEY is required to initialize Gemini")

    from langchain_google_genai import ChatGoogleGenerativeAI

    model_id = getattr(settings, "model_name", "gemini-3.5-flash-lite")
    client = ChatGoogleGenerativeAI(
        model=model_id,
        google_api_key=settings.google_api_key.get_secret_value(),
        response_mime_type="application/json",
        max_output_tokens=getattr(settings, "max_output_tokens", 16384),
    )

    def _invoke_gemini(prompt: str) -> ModelResponse:
        import logging

        logger = logging.getLogger("devora.models")
        t0 = time.monotonic_ns()
        try:
            ai_msg = client.invoke(prompt)
        except Exception as exc:
            raise _classify_provider_exception(exc) from exc

        duration_ms = (time.monotonic_ns() - t0) // 1_000_000
        raw_content = getattr(ai_msg, "content", None)
        content = _extract_text_content(raw_content)
        usage = getattr(ai_msg, "usage_metadata", None) or {}
        meta = getattr(ai_msg, "response_metadata", None) or {}
        finish_reason = meta.get("finish_reason") or meta.get("finishReason")

        logger.info(
            "Gemini response: model=%s duration_ms=%d raw_type=%s len=%d finish_reason=%s tokens_in=%s tokens_out=%s",
            model_id,
            duration_ms,
            type(raw_content).__name__,
            len(content),
            finish_reason,
            usage.get("input_tokens", 0),
            usage.get("output_tokens", 0),
        )

        return ModelResponse(
            model_id=model_id,
            content=content,
            finish_reason=finish_reason,
            tokens_in=int(usage.get("input_tokens", 0) or 0),
            tokens_out=int(usage.get("output_tokens", 0) or 0),
        )

    return ModelGateway([(model_id, _invoke_gemini)])
