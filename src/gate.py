"""Two-stage pre-retrieval filter gate using an OpenAI-compatible LLM gateway (default: apertus-v1-5-8b)."""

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
from pydantic import BaseModel, Field, ValidationError
from src.doc_mapper import (
    DOC_CLASS_TAG_VALUES,
    FALLBACK_MAPPED_PATHS,
    MATERIAL_TAG_VALUES,
    PRODUCT_TAG_VALUES,
    DocClassTag,
    MaterialTag,
    ProductTag,
    Stage2Tags,
    extract_identifiers,
    map_tags_to_resources,
    resolve_mapped_paths,
)

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://gateway.keera.ch/api/v1"
DEFAULT_MODEL = "apertus-v1-5-8b"
DEFAULT_TIMEOUT_SECONDS = 5.0
LLM_NAME_ENV_VAR = "LLM_NAME"
LLM_BASE_URL_ENV_VAR = "LLM_BASE_URL"
LLM_API_KEY_ENV_VAR = "LLM_API_KEY"

Decision = Literal["handle", "reject", "clarify"]
ReasonCategory = Literal[
    "in_domain",
    "off_topic",
    "commercial",
    "wind_calc",
    "out_of_portfolio",
    "underspecified",
]


class ConfigurationError(RuntimeError):
    """Raised when required gateway configuration is missing."""


class FilterResult(BaseModel):
    """Structured output of the two-stage pre-retrieval filter gate."""

    decision: Decision
    reason_category: ReasonCategory
    tags: Stage2Tags | None = None
    mapped_paths: list[str] = Field(default_factory=list)
    resolved_files: list[str] = Field(default_factory=list)
    scope_weights: dict[str, float] = Field(default_factory=dict)
    fallback_triggered: bool = False
    failed_questions: list[str] = Field(default_factory=list)
    latency_ms: float


class _Stage1Payload(BaseModel):
    """Schema validated from Stage 1 (Q1 + Q2) tool-call arguments."""

    decision: Decision
    reason_category: ReasonCategory


class _Stage2RawPayload(BaseModel):
    """Raw Stage 2 (Q3-Q5) tool-call arguments prior to enum normalization."""

    product_tags: list[str] = Field(default_factory=list)
    material_tags: list[str] = Field(default_factory=list)
    doc_class_tags: list[str] = Field(default_factory=list)


STAGE1_SYSTEM_PROMPT = (
    "You are Stage 1 of the pre-retrieval intake gate for the SFS flat-roof fastening "
    "technical assistant.\n"
    "Queries may be in German (DE), English (EN), French (FR), or Italian (IT).\n"
    "Answer Q1 (scope) and Q2 (sufficiency) in one call to `classify_gate_stage1`.\n\n"
    "Precedence rule: Q1 (`reject`) ALWAYS overrides Q2 (`clarify`).\n\n"
    "1. Choose decision=\"reject\" ONLY when the query is clearly out of scope:\n"
    "- reason_category=\"commercial\": Prices, price lists, quotes, stock, lead times, "
    "orders, purchasing, or SAP/webshop requests.\n"
    "- reason_category=\"wind_calc\": Building wind-load calculations (e.g., kN/m2, "
    "building height, wind zones), handled by the SFS Roof Calculator.\n"
    "- reason_category=\"out_of_portfolio\": Non-SFS products such as insulation boards, "
    "roof membranes, competitor equivalents, or topics outside SFS flat-roof fastening.\n"
    "- reason_category=\"off_topic\": Random chatter unrelated to flat-roof construction.\n\n"
    "2. Choose decision=\"clarify\" and reason_category=\"underspecified\" ONLY when the "
    "query is in-domain AND asks about a specific compatibility/pairing or rule using ONLY "
    "generic nouns (e.g., 'die Tülle', 'unsere Schraube') with NO product code (like BS-6,1), "
    "NO system family (like isofast, isotak, isoweld), and NO board brand (like Aquapanel).\n\n"
    "3. Choose decision=\"handle\" and reason_category=\"in_domain\" for ALL other technical "
    "queries, including:\n"
    "- Queries naming an SFS product code, system family, or board brand.\n"
    "- Technical specification queries including lengths (mm, cm, m) or material/article numbers "
    "(Materialnummer, Artikelnummer) for SFS products (these are NOT commercial).\n"
    "- Broad system comparisons (e.g., difference between isofast, isotak, and isoweld).\n"
    "- Queries pairing an SFS fastener with a substrate (e.g., BS-6,1 on concrete), even if "
    "the pairing might be unsupported—downstream RAG verifies datasheets and refuses.\n\n"
    "Tie-break rule: If uncertain, ALWAYS choose decision=\"handle\" and "
    "reason_category=\"in_domain\"."
)

STAGE2_SYSTEM_PROMPT = (
    "You are Stage 2 of the pre-retrieval document router for the SFS flat-roof fastening "
    "technical assistant.\n"
    "Queries may be in German (DE), English (EN), French (FR), or Italian (IT).\n"
    "Classify the query into document routing tags using `route_documents`.\n\n"
    "Select all applicable tags from each group:\n"
    "- product_tags:\n"
    "  * 'overview': System comparisons (isofast/isotak/isoweld), portfolio scope, or "
    "substrate compatibility overviews.\n"
    "  * 'fasteners': Screws/fasteners (e.g., BS-6,1, BS-4,8, DT-4,8, TI-T25-6,3).\n"
    "  * 'sleeves': Sleeves/tubes (e.g., isotak sleeves, Tülle, ASTL, RP50n, FI-R-20n).\n"
    "  * 'stress_plates': Stress plates / washers (e.g., FI-P, BSA-P).\n"
    "  * 'tools': Setting tools, screwdrivers, RPM, wattage/battery, installation tools.\n"
    "  * 'sika': Sika private-label products.\n"
    "  * 'catalogues': Product catalogues or general range listings.\n"
    "  * 'operating_instructions': Tool operating manuals.\n"
    "- material_tags:\n"
    "  * 'steel', 'wood', 'concrete': Substrate materials mentioned in the query.\n"
    "  * 'hardboard': Cover/hardboard pre-drilling rules (Aquapanel, DensDeck, PowerPanel, Solarrock).\n"
    "  * 'isoweld_pullthrough': isoweld pull-through load values.\n"
    "  * 'safety_factors_ym': Partial safety factors Ym.\n"
    "- doc_class_tags:\n"
    "  * 'product_sheets': Technical product datasheets or system overviews.\n"
    "  * 'design_rules': Hardboard pre-drilling, isoweld pull-through, or Ym safety factors.\n"
    "  * 'catalogues', 'operating_instructions', 'dops', 'eta', 'fm_coc', 'epds', "
    "'warranties', 'fr_infos': Specific compliance, approval, warranty, or bulletin classes."
)

STAGE1_TOOL: ChatCompletionFunctionToolParam = {
    "type": "function",
    "function": {
        "name": "classify_gate_stage1",
        "description": (
            "Classify whether a query should be handled, rejected early, or clarified."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "decision": {
                    "type": "string",
                    "enum": ["handle", "reject", "clarify"],
                    "description": "Three-way gate decision.",
                },
                "reason_category": {
                    "type": "string",
                    "enum": [
                        "in_domain",
                        "off_topic",
                        "commercial",
                        "wind_calc",
                        "out_of_portfolio",
                        "underspecified",
                    ],
                    "description": "Telemetry category explaining the gate decision.",
                },
            },
            "required": ["decision", "reason_category"],
            "additionalProperties": False,
        },
    },
}

STAGE2_TOOL: ChatCompletionFunctionToolParam = {
    "type": "function",
    "function": {
        "name": "route_documents",
        "description": "Select product, material, and document-class tags for pre-retrieval narrowing.",
        "parameters": {
            "type": "object",
            "properties": {
                "product_tags": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(PRODUCT_TAG_VALUES)},
                },
                "material_tags": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(MATERIAL_TAG_VALUES)},
                },
                "doc_class_tags": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(DOC_CLASS_TAG_VALUES)},
                },
            },
            "required": ["product_tags", "material_tags", "doc_class_tags"],
            "additionalProperties": False,
        },
    },
}


def _load_env_str(var_name: str) -> str:
    """Load and strip an environment variable after reading .env."""
    load_dotenv()
    return (os.getenv(var_name) or "").strip()


def get_llm_api_key() -> str:
    """Load and validate LLM_API_KEY from environment or .env."""
    api_key = _load_env_str(LLM_API_KEY_ENV_VAR)
    if not api_key:
        raise ConfigurationError(
            f"Missing required environment variable {LLM_API_KEY_ENV_VAR}. "
            "Set it in the environment or in .env."
        )
    return api_key


def get_llm_base_url() -> str:
    """Load LLM_BASE_URL from environment or .env, falling back to DEFAULT_BASE_URL."""
    return _load_env_str(LLM_BASE_URL_ENV_VAR) or DEFAULT_BASE_URL


def get_llm_model() -> str:
    """Load LLM_NAME from environment or .env, falling back to DEFAULT_MODEL."""
    return _load_env_str(LLM_NAME_ENV_VAR) or DEFAULT_MODEL


def create_client(
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_retries: int = 0,
) -> OpenAI:
    """Create an OpenAI-compatible client configured from LLM_* env vars or arguments."""
    resolved_key = api_key.strip() if api_key is not None else get_llm_api_key()
    if not resolved_key:
        raise ConfigurationError(
            f"Missing required environment variable {LLM_API_KEY_ENV_VAR}. "
            "Set it in the environment or in .env."
        )
    resolved_base_url = base_url.strip() if base_url is not None else get_llm_base_url()
    if not resolved_base_url:
        raise ConfigurationError(
            f"Missing required environment variable {LLM_BASE_URL_ENV_VAR}. "
            "Set it in the environment or in .env."
        )
    return OpenAI(
        api_key=resolved_key,
        base_url=resolved_base_url,
        timeout=timeout,
        max_retries=max_retries,
    )


def _hash_query(query: str) -> str:
    """Return a short non-reversible identifier for structured logging."""
    return hashlib.sha256(query.encode("utf-8")).hexdigest()[:12]


def _extract_tool_args(response: Any, expected_tool_name: str) -> dict[str, Any]:
    """Extract raw JSON arguments for a named tool call from a chat completion."""
    choices = getattr(response, "choices", None)
    if not choices:
        raise ValueError("Gateway response contained no choices.")

    message = choices[0].message
    tool_calls = getattr(message, "tool_calls", None)
    if not tool_calls:
        raise ValueError("Gateway response contained no tool calls.")

    for tool_call in tool_calls:
        function = getattr(tool_call, "function", None)
        if function is None or getattr(function, "name", None) != expected_tool_name:
            continue
        raw_args = getattr(function, "arguments", "")
        if isinstance(raw_args, str):
            parsed = json.loads(raw_args)
        elif isinstance(raw_args, dict):
            parsed = raw_args
        else:
            raise ValueError(f"Unsupported tool arguments type: {type(raw_args).__name__}")
        if not isinstance(parsed, dict):
            raise ValueError("Tool arguments must decode to a JSON object.")
        return parsed

    raise ValueError(f"Gateway response did not invoke '{expected_tool_name}'.")


def _call_forced_tool(
    client: OpenAI,
    *,
    model: str,
    timeout: float,
    system_prompt: str,
    query: str,
    tool: ChatCompletionFunctionToolParam,
    tool_name: str,
) -> dict[str, Any]:
    """Invoke a single forced tool call against the Keera gateway."""
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": query},
    ]
    tool_choice: ChatCompletionNamedToolChoiceParam = {
        "type": "function",
        "function": {"name": tool_name},
    }
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=messages,
        tools=[tool],
        tool_choice=tool_choice,
        timeout=timeout,
    )
    return _extract_tool_args(response, tool_name)


def _normalize_enum_list(values: list[str], allowed: tuple[str, ...]) -> list[Any]:
    """Lowercase and filter tool tag outputs against allowed Literal enum values."""
    allowed_set = set(allowed)
    normalized: list[str] = []
    for item in values:
        candidate = item.strip().lower()
        if candidate in allowed_set and candidate not in normalized:
            normalized.append(candidate)
    return normalized


def _normalize_stage2_tags(raw: _Stage2RawPayload, query: str) -> Stage2Tags:
    """Normalize Stage 2 LLM tag enums and attach deterministic Q6 identifiers."""
    product_tags: list[ProductTag] = _normalize_enum_list(raw.product_tags, PRODUCT_TAG_VALUES)
    material_tags: list[MaterialTag] = _normalize_enum_list(raw.material_tags, MATERIAL_TAG_VALUES)
    doc_class_tags: list[DocClassTag] = _normalize_enum_list(raw.doc_class_tags, DOC_CLASS_TAG_VALUES)
    return Stage2Tags(
        product_tags=product_tags,
        material_tags=material_tags,
        doc_class_tags=doc_class_tags,
        identifiers=extract_identifiers(query),
    )


def _log_result(log_id: str, result: FilterResult) -> None:
    """Emit structured observability log for a gate invocation."""
    logger.info(
        "gate_decision query_id=%s decision=%s reason_category=%s latency_ms=%.2f "
        "fallback_triggered=%s failed_questions=%s mapped_paths_count=%d resolved_files_count=%d",
        log_id,
        result.decision,
        result.reason_category,
        result.latency_ms,
        result.fallback_triggered,
        result.failed_questions,
        len(result.mapped_paths),
        len(result.resolved_files),
    )


def classify_query(
    query: str,
    *,
    client: OpenAI | None = None,
    model: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    query_id: str | None = None,
    check_disk: bool = True,
) -> FilterResult:
    """Run two-stage gate (Stage 1 early exit + Stage 2 document routing on handle)."""
    active_client = client if client is not None else create_client(timeout=timeout)
    active_model = model.strip() if model is not None else get_llm_model()
    log_id = query_id or _hash_query(query)
    start = time.perf_counter()

    try:
        raw_stage1 = _call_forced_tool(
            active_client,
            model=active_model,
            timeout=timeout,
            system_prompt=STAGE1_SYSTEM_PROMPT,
            query=query,
            tool=STAGE1_TOOL,
            tool_name="classify_gate_stage1",
        )
        stage1 = _Stage1Payload.model_validate(raw_stage1)
    except (json.JSONDecodeError, ValidationError, ValueError, Exception) as exc:
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        logger.warning(
            "Stage 1 fallback triggered for query_id=%s (%s: %s)",
            log_id,
            type(exc).__name__,
            exc,
        )
        identifiers = extract_identifiers(query)
        has_identifiers = bool(identifiers.product_codes or identifiers.board_brands)
        mapped_paths = list(FALLBACK_MAPPED_PATHS) if has_identifiers else ["."]
        resolved_files = resolve_mapped_paths(mapped_paths, identifiers, check_disk=check_disk)
        result = FilterResult(
            decision="handle",
            reason_category="in_domain",
            tags=Stage2Tags(identifiers=identifiers),
            mapped_paths=mapped_paths,
            resolved_files=resolved_files,
            fallback_triggered=True,
            failed_questions=["stage1"],
            latency_ms=latency_ms,
        )
        _log_result(log_id, result)
        return result

    if stage1.decision in ("reject", "clarify"):
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        result = FilterResult(
            decision=stage1.decision,
            reason_category=stage1.reason_category,
            tags=None,
            mapped_paths=[],
            resolved_files=[],
            fallback_triggered=False,
            failed_questions=[],
            latency_ms=latency_ms,
        )
        _log_result(log_id, result)
        return result

    try:
        raw_stage2 = _call_forced_tool(
            active_client,
            model=active_model,
            timeout=timeout,
            system_prompt=STAGE2_SYSTEM_PROMPT,
            query=query,
            tool=STAGE2_TOOL,
            tool_name="route_documents",
        )
        parsed_stage2 = _Stage2RawPayload.model_validate(raw_stage2)
        tags = _normalize_stage2_tags(parsed_stage2, query)
        has_any_tag = bool(tags.product_tags or tags.material_tags or tags.doc_class_tags)
        mapped_paths, resolved_files = map_tags_to_resources(tags, check_disk=check_disk)
        fallback_triggered = not has_any_tag
        failed_questions: list[str] = []
    except (json.JSONDecodeError, ValidationError, ValueError, Exception) as exc:
        logger.warning(
            "Stage 2 fallback triggered for query_id=%s (%s: %s)",
            log_id,
            type(exc).__name__,
            exc,
        )
        identifiers = extract_identifiers(query)
        tags = Stage2Tags(identifiers=identifiers)
        mapped_paths = list(FALLBACK_MAPPED_PATHS)
        resolved_files = resolve_mapped_paths(mapped_paths, identifiers, check_disk=check_disk)
        fallback_triggered = True
        failed_questions = ["stage2"]

    latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
    result = FilterResult(
        decision="handle",
        reason_category=stage1.reason_category,
        tags=tags,
        mapped_paths=mapped_paths,
        resolved_files=resolved_files,
        fallback_triggered=fallback_triggered,
        failed_questions=failed_questions,
        latency_ms=latency_ms,
    )
    _log_result(log_id, result)
    return result
