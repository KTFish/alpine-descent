"""Self-hosted Kev-8B pre-retrieval filter gate client for kev.serve (/v1/systemone)."""

from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import urlparse

import httpx
from src.doc_mapper import (
    DEFAULT_KEV_TAU,
    compute_nested_prefix_weights,
    extract_identifiers,
)
from src.gate import (
    ConfigurationError,
    Decision,
    FilterResult,
    ReasonCategory,
    _hash_query,
    _log_result,
)

MAX_QUERY_CHARS = 4096
DEFAULT_KEV_MODEL = "kev-latest"
DEFAULT_KEV_TIMEOUT_SECONDS = 5.0

KEV_ENDPOINT_ENV_VAR = "KEV_ENDPOINT_URL"
KEV_API_KEY_ENV_VAR = "KEV_API_KEY"
KEV_MODEL_ENV_VAR = "KEV_MODEL"
KEV_TAU_ENV_VAR = "KEV_GATE_TAU"
KEV_TIMEOUT_ENV_VAR = "KEV_GATE_TIMEOUT_SECONDS"

REFUSAL_MASS_THRESHOLD = 0.90

_NON_TECHNICAL_CATEGORIES: tuple[ReasonCategory, ...] = (
    "commercial",
    "wind_calc",
    "out_of_portfolio",
    "off_topic",
    "underspecified",
)

KEV_CARDS: dict[str, dict[str, Any]] = {
    "gate_category": {
        "type": "choice",
        "instructions": "Classify the user query for the SFS flat-roof fastening assistant into one primary category.",
        "criteria": {
            "technical": (
                "Technical question about SFS flat-roof fastening products, substrates, "
                "installation, approvals, warranties, or product data."
            ),
            "commercial": (
                "Pricing, price lists, quotes, stock, delivery, ordering, EAN codes, or webshop/SAP requests."
            ),
            "wind_calc": "Building-specific wind-load calculations (kN/m2, building height, wind zones, fasteners/m2).",
            "out_of_portfolio": (
                "Non-SFS products such as insulation boards, roof membranes, competitor products, "
                "or topics outside SFS flat-roof fastening."
            ),
            "off_topic": "Random chatter or questions unrelated to flat-roof construction.",
            "underspecified": (
                "In-domain compatibility or rule question using only generic nouns (e.g., 'the sleeve', 'our screw') "
                "with no product code, system family, or cover-board brand."
            ),
        },
    },
    "about_fastener": {
        "type": "noul",
        "instructions": "Does the query ask about SFS fasteners / screws (e.g., BS-6,1, BS-4,8, DT-4,8, TI-T25-6,3)?",
    },
    "about_sleeve": {
        "type": "noul",
        "instructions": "Does the query ask about fastening sleeves / tubes (e.g., isotak, ASTL, RP50n, FI-R-20n)?",
    },
    "about_stress_plate": {
        "type": "noul",
        "instructions": "Does the query ask about stress plates / washers (e.g., FI-P, BSA-P)?",
    },
    "about_isoweld": {
        "type": "noul",
        "instructions": (
            "Does the query ask about the isoweld induction-welding field fastening system or pull-through?"
        ),
    },
    "about_tools": {
        "type": "noul",
        "instructions": (
            "Does the query ask about setting tools, screwdrivers, RPM, battery/wattage, or site installation?"
        ),
    },
    "about_sika": {
        "type": "noul",
        "instructions": "Does the query ask about Sika private-label fastening products?",
    },
    "needs_system_overview": {
        "type": "noul",
        "instructions": (
            "Does the query ask for a system comparison (isofast/isotak/isoweld), portfolio overview, "
            "or general steel/wood/concrete substrate compatibility?"
        ),
    },
    "needs_catalogues": {
        "type": "noul",
        "instructions": "Does the query ask for product catalogues or general range/packaging listings?",
    },
    "needs_operating_instructions": {
        "type": "noul",
        "instructions": "Does the query ask for tool operating manuals or device handling instructions?",
    },
    "needs_warranty": {
        "type": "noul",
        "instructions": "Does the query ask about product or system warranties (e.g., 10/15/20-year warranty)?",
    },
    "needs_compliance_dop_eta": {
        "type": "noul",
        "instructions": (
            "Does the query ask about Declarations of Performance (DoP) or European Technical Assessments (ETA)?"
        ),
    },
    "needs_fm_coc_epd": {
        "type": "noul",
        "instructions": "Does the query ask about FM Approvals (FM CoC) or Environmental Product Declarations (EPD)?",
    },
    "needs_hardboard": {
        "type": "noul",
        "instructions": (
            "Does the query ask about cover-board / hardboard pre-drilling rules "
            "(e.g., Knauf Aquapanel, DensDeck, PowerPanel H2O, Solarrock)?"
        ),
    },
    "needs_safety_factors_ym": {
        "type": "noul",
        "instructions": "Does the query ask about partial safety factors Ym or design resistance factors?",
    },
    "needs_fr_infos": {
        "type": "noul",
        "instructions": "Does the query ask about Flat Roofing (FR) technical bulletins or special application notes?",
    },
}

NOUL_CARD_IDS: tuple[str, ...] = tuple(k for k in KEV_CARDS if k != "gate_category")


class KevServiceError(RuntimeError):
    """Raised when the self-hosted kev.serve endpoint fails or is unreachable."""


def _resolve_endpoint_url(endpoint_url: str | None) -> str:
    raw = (endpoint_url if endpoint_url is not None else os.getenv(KEV_ENDPOINT_ENV_VAR, "")).strip().rstrip("/")
    if not raw:
        raise ConfigurationError(f"Missing required environment variable {KEV_ENDPOINT_ENV_VAR}.")
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ConfigurationError(f"Invalid {KEV_ENDPOINT_ENV_VAR}: {raw!r}")
    is_local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if parsed.scheme != "https" and not is_local:
        raise ConfigurationError(
            f"Non-localhost {KEV_ENDPOINT_ENV_VAR} must use HTTPS (got {parsed.scheme}://{parsed.hostname})."
        )
    return raw


def _resolve_api_key(api_key: str | None) -> str:
    raw = (api_key if api_key is not None else os.getenv(KEV_API_KEY_ENV_VAR, "")).strip()
    if not raw:
        raise ConfigurationError(f"Missing required environment variable {KEV_API_KEY_ENV_VAR}.")
    return raw


def _resolve_timeout(timeout: float | None) -> float:
    if timeout is not None:
        return timeout
    raw = os.getenv(KEV_TIMEOUT_ENV_VAR, "").strip()
    if not raw:
        return DEFAULT_KEV_TIMEOUT_SECONDS
    try:
        return float(raw)
    except ValueError:
        return DEFAULT_KEV_TIMEOUT_SECONDS


def _resolve_tau(tau: float | None) -> float:
    if tau is not None:
        return tau
    raw = os.getenv(KEV_TAU_ENV_VAR, "").strip()
    if not raw:
        return DEFAULT_KEV_TAU
    try:
        return float(raw)
    except ValueError:
        return DEFAULT_KEV_TAU


def score_query_kev(
    query: str,
    *,
    endpoint_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    timeout: float | None = None,
    client: httpx.Client | None = None,
) -> tuple[dict[str, float], dict[str, float], float]:
    """Call POST /v1/systemone and return (group_a_probs, noul_probs, latency_ms)."""
    if len(query) > MAX_QUERY_CHARS:
        raise ValueError(f"Query length {len(query)} exceeds MAX_QUERY_CHARS ({MAX_QUERY_CHARS}).")

    resolved_url = _resolve_endpoint_url(endpoint_url)
    resolved_key = _resolve_api_key(api_key)
    resolved_model = (model if model is not None else os.getenv(KEV_MODEL_ENV_VAR, "")).strip() or DEFAULT_KEV_MODEL
    resolved_timeout = _resolve_timeout(timeout)

    payload: dict[str, Any] = {
        "model": resolved_model,
        "state": {"query": query},
        "questions": KEV_CARDS,
    }
    headers = {
        "Authorization": f"Bearer {resolved_key}",
        "Content-Type": "application/json",
    }

    owns_client = client is None
    active_client = client if client is not None else httpx.Client(timeout=resolved_timeout)
    t0 = time.perf_counter()

    try:
        last_exc: Exception | None = None
        response: httpx.Response | None = None
        for attempt in range(2):
            try:
                response = active_client.post(
                    f"{resolved_url}/v1/systemone",
                    json=payload,
                    headers=headers,
                    timeout=resolved_timeout,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt == 0:
                    continue
                raise KevServiceError(f"kev.serve request failed after retry: {exc}") from exc

            if response.status_code in (401, 403, 422):
                raise KevServiceError(
                    f"kev.serve returned HTTP {response.status_code}: {response.text[:300]}"
                )
            if response.status_code >= 500:
                last_exc = KevServiceError(
                    f"kev.serve returned HTTP {response.status_code}: {response.text[:300]}"
                )
                if attempt == 0:
                    continue
                raise last_exc
            if response.status_code >= 400:
                raise KevServiceError(
                    f"kev.serve returned HTTP {response.status_code}: {response.text[:300]}"
                )
            break

        if response is None:
            raise KevServiceError(f"kev.serve request failed: {last_exc}")

        try:
            body = response.json()
            answers = body["answers"]
            gate_ans = answers["gate_category"]
            raw_group_a = gate_ans["probabilities"]
            group_a_probs = {str(k): float(v) for k, v in raw_group_a.items()}
            noul_probs = {
                card_id: float(answers[card_id]["noul"])
                for card_id in NOUL_CARD_IDS
                if card_id in answers
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise KevServiceError(f"Malformed kev.serve response payload: {exc}") from exc

        latency_ms = (time.perf_counter() - t0) * 1000.0
        return group_a_probs, noul_probs, latency_ms
    finally:
        if owns_client:
            active_client.close()


def classify_query_kev(
    query: str,
    *,
    query_id: str | None = None,
    endpoint_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    timeout: float | None = None,
    tau: float | None = None,
    check_disk: bool = True,
    client: httpx.Client | None = None,
) -> FilterResult:
    """Evaluate Group A + Group B/C Kev cards and return a canonical FilterResult."""
    group_a_probs, noul_probs, latency_ms = score_query_kev(
        query,
        endpoint_url=endpoint_url,
        api_key=api_key,
        model=model,
        timeout=timeout,
        client=client,
    )
    identifiers = extract_identifiers(query)

    p_technical = group_a_probs.get("technical", 0.0)
    non_technical_mass = 1.0 - p_technical

    decision: Decision = "handle"
    reason_category: ReasonCategory = "in_domain"

    if non_technical_mass >= REFUSAL_MASS_THRESHOLD:
        top_non_tech = max(_NON_TECHNICAL_CATEGORIES, key=lambda c: group_a_probs.get(c, 0.0))
        if top_non_tech == "underspecified":
            has_q6 = bool(
                identifiers.product_codes or identifiers.system_families or identifiers.board_brands
            )
            if not has_q6:
                decision = "clarify"
                reason_category = "underspecified"
        else:
            decision = "reject"
            reason_category = top_non_tech

    if decision in ("reject", "clarify"):
        result = FilterResult(
            decision=decision,
            reason_category=reason_category,
            tags=None,
            mapped_paths=[],
            resolved_files=[],
            scope_weights={},
            fallback_triggered=False,
            failed_questions=[],
            latency_ms=latency_ms,
        )
    else:
        resolved_tau = _resolve_tau(tau)
        scope_weights = compute_nested_prefix_weights(
            noul_probs,
            identifiers,
            tau=resolved_tau,
            check_disk=check_disk,
        )
        mapped_paths = sorted(scope_weights.keys())
        resolved_files = [p for p in mapped_paths if p.lower().endswith(".pdf")]
        result = FilterResult(
            decision="handle",
            reason_category="in_domain",
            tags=None,
            mapped_paths=mapped_paths,
            resolved_files=resolved_files,
            scope_weights=scope_weights,
            fallback_triggered=False,
            failed_questions=[],
            latency_ms=latency_ms,
        )

    _log_result(query_id or _hash_query(query), result)
    return result
