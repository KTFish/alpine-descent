"""Pre-retrieval binary filter gate using the Keera gateway (apertus-v1-5-8b)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from typing import Any, Literal

from dotenv import load_dotenv
from openai import OpenAI
from openai.types.chat import (
    ChatCompletionFunctionToolParam,
    ChatCompletionMessageParam,
    ChatCompletionNamedToolChoiceParam,
)
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

KEERA_BASE_URL = "https://gateway.keera.ch/api/v1"
DEFAULT_MODEL = "apertus-v1-5-8b"
DEFAULT_TIMEOUT_SECONDS = 15.0
TOKEN_ENV_VAR = "KEERA_GATEWAT_TOKEN"

Decision = Literal["handle", "reject"]
ReasonCategory = Literal["in_domain", "off_topic", "commercial", "out_of_portfolio"]


class ConfigurationError(RuntimeError):
    """Raised when required gateway configuration is missing."""


class FilterResult(BaseModel):
    """Structured output of the pre-retrieval filter gate."""

    decision: Decision
    reason_category: ReasonCategory
    fallback_triggered: bool = False
    latency_ms: float


class _ToolPayload(BaseModel):
    """Schema validated from the model's tool-call arguments."""

    decision: Decision
    reason_category: ReasonCategory


SYSTEM_PROMPT = (
    "You are a pre-retrieval intake classifier for the SFS flat-roof fastening "
    "technical assistant.\n"
    "Queries may be in German (DE), English (EN), or Italian (IT).\n"
    "Your job is to classify each raw user query by information-source type into "
    "`handle` or `reject` using the `classify_query` tool.\n\n"
    'Choose decision="handle" and reason_category="in_domain" for:\n'
    "- Any technical question about SFS flat-roof fastening systems (e.g., isofast, "
    "isotak, isoweld), fasteners (e.g., BS-6,1), sleeves, stress plates, or "
    "installation tools.\n"
    "- Questions about lengths, dimensions, material numbers, packaging units, "
    "pre-drilling, RPM, power/battery requirements, pull-out/load specs, or "
    "system comparisons.\n"
    "- Underspecified technical fastening questions that need clarification "
    "(e.g., asking whether a sleeve fits a screw without naming product codes).\n"
    "- Questions pairing an SFS fastener or product with a specific substrate "
    "(e.g., concrete, steel, wood), even if the pairing might be "
    "unsupported—downstream RAG verifies datasheets.\n\n"
    'Choose decision="reject" ONLY when the query is clearly one of:\n'
    '1. reason_category="off_topic": Random chatter or topics completely unrelated '
    "to flat-roof construction or fastening.\n"
    '2. reason_category="commercial": Commercial, transactional, or ERP requests '
    "such as prices, price lists, quotes, stock levels, lead times, orders, or "
    'purchasing recommendations (e.g., "buy X for Y euro").\n'
    '3. reason_category="out_of_portfolio": Topics outside the SFS flat-roof '
    "fastening portfolio, such as third-party materials (insulation boards, "
    "membranes), competitor equivalents, legal/warranty advice, or building-level "
    "wind-load calculations.\n\n"
    "Tie-break rule: If you are uncertain or the query is ambiguous without clear "
    'commercial, off-topic, or third-party markers, ALWAYS choose decision="handle" '
    'and reason_category="in_domain".'
)


CLASSIFY_TOOL: ChatCompletionFunctionToolParam = {
    "type": "function",
    "function": {
        "name": "classify_query",
        "description": (
            "Classify whether a user query should be handled by the SFS flat-roof RAG pipeline or rejected."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "decision": {
                    "type": "string",
                    "enum": ["handle", "reject"],
                    "description": ("Binary routing decision: 'handle' to pass to RAG, 'reject' to block early."),
                },
                "reason_category": {
                    "type": "string",
                    "enum": ["in_domain", "off_topic", "commercial", "out_of_portfolio"],
                    "description": "Telemetry category explaining the routing decision.",
                },
            },
            "required": ["decision", "reason_category"],
            "additionalProperties": False,
        },
    },
}


def get_keera_token() -> str:
    """Load and validate the Keera gateway token from environment or .env."""
    load_dotenv()
    token = os.getenv(TOKEN_ENV_VAR, "").strip()
    if not token:
        raise ConfigurationError(
            f"Missing required environment variable {TOKEN_ENV_VAR}. Set it in the environment or in .env."
        )
    return token


def create_client(
    api_key: str | None = None,
    base_url: str = KEERA_BASE_URL,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> OpenAI:
    """Create an OpenAI-compatible client configured for the Keera gateway."""
    resolved_key = api_key.strip() if api_key is not None else get_keera_token()
    if not resolved_key:
        raise ConfigurationError(
            f"Missing required environment variable {TOKEN_ENV_VAR}. Set it in the environment or in .env."
        )
    return OpenAI(api_key=resolved_key, base_url=base_url, timeout=timeout)


def _hash_query(query: str) -> str:
    """Return a short non-reversible identifier for structured logging."""
    return hashlib.sha256(query.encode("utf-8")).hexdigest()[:12]


def _extract_tool_payload(response: Any) -> _ToolPayload:
    """Extract and validate the classify_query tool call from a chat completion."""
    choices = getattr(response, "choices", None)
    if not choices:
        raise ValueError("Gateway response contained no choices.")

    message = choices[0].message
    tool_calls = getattr(message, "tool_calls", None)
    if not tool_calls:
        raise ValueError("Gateway response contained no tool calls.")

    for tool_call in tool_calls:
        function = getattr(tool_call, "function", None)
        if function is None or getattr(function, "name", None) != "classify_query":
            continue
        raw_args = getattr(function, "arguments", "")
        if isinstance(raw_args, str):
            parsed = json.loads(raw_args)
        elif isinstance(raw_args, dict):
            parsed = raw_args
        else:
            raise ValueError(f"Unsupported tool arguments type: {type(raw_args).__name__}")
        return _ToolPayload.model_validate(parsed)

    raise ValueError("Gateway response did not invoke 'classify_query'.")


def classify_query(
    query: str,
    *,
    client: OpenAI | None = None,
    model: str = DEFAULT_MODEL,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    query_id: str | None = None,
) -> FilterResult:
    """Classify a user query as 'handle' or 'reject', failing open on API/parse errors."""
    active_client = client if client is not None else create_client(timeout=timeout)
    log_id = query_id or _hash_query(query)
    start = time.perf_counter()

    try:
        messages: list[ChatCompletionMessageParam] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": query},
        ]
        tool_choice: ChatCompletionNamedToolChoiceParam = {
            "type": "function",
            "function": {"name": "classify_query"},
        }
        response = active_client.chat.completions.create(
            model=model,
            temperature=0,
            messages=messages,
            tools=[CLASSIFY_TOOL],
            tool_choice=tool_choice,
            timeout=timeout,
        )
        payload = _extract_tool_payload(response)
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        result = FilterResult(
            decision=payload.decision,
            reason_category=payload.reason_category,
            fallback_triggered=False,
            latency_ms=latency_ms,
        )
    except (json.JSONDecodeError, ValidationError, ValueError, Exception) as exc:
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        logger.warning(
            "Filter gate fallback triggered for query_id=%s (%s: %s)",
            log_id,
            type(exc).__name__,
            exc,
        )
        result = FilterResult(
            decision="handle",
            reason_category="in_domain",
            fallback_triggered=True,
            latency_ms=latency_ms,
        )

    logger.info(
        "gate_decision query_id=%s decision=%s reason_category=%s latency_ms=%.2f fallback_triggered=%s",
        log_id,
        result.decision,
        result.reason_category,
        result.latency_ms,
        result.fallback_triggered,
    )
    return result
