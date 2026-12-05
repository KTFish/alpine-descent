"""Unit tests for Kev-8B predicate gate, nested union scope weights, and BM25 soft-boost."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from src.doc_mapper import (
    Identifiers,
    compute_nested_prefix_weights,
    extract_identifiers,
)
from src.gate import ConfigurationError
from src.kev_gate import (
    KEV_CARDS,
    MAX_QUERY_CHARS,
    NOUL_CARD_IDS,
    KevServiceError,
    classify_query_kev,
    score_query_kev,
)
from src.rag import Chunk, retrieve


def _build_kev_response(
    *,
    group_a: dict[str, float] | None = None,
    noul_overrides: dict[str, float] | None = None,
) -> dict[str, Any]:
    probs = {
        "technical": 0.95,
        "commercial": 0.01,
        "wind_calc": 0.01,
        "out_of_portfolio": 0.01,
        "off_topic": 0.01,
        "underspecified": 0.01,
    }
    if group_a:
        probs.update(group_a)
    top_cat = max(probs, key=lambda k: probs[k])
    answers: dict[str, Any] = {
        "gate_category": {
            "type": "choice",
            "choice": top_cat,
            "confidence": 0.9,
            "probabilities": probs,
        }
    }
    for card_id in NOUL_CARD_IDS:
        val = 0.05
        if noul_overrides and card_id in noul_overrides:
            val = noul_overrides[card_id]
        answers[card_id] = {"type": "noul", "noul": val}
    return {"model": "kev-latest", "answers": answers, "latency_ms": 12.5}


def test_kev_cards_schema_matches_design() -> None:
    assert "gate_category" in KEV_CARDS
    assert KEV_CARDS["gate_category"]["type"] == "choice"
    assert len(KEV_CARDS["gate_category"]["criteria"]) == 6
    assert len(NOUL_CARD_IDS) == 15
    for card_id in NOUL_CARD_IDS:
        assert KEV_CARDS[card_id]["type"] == "noul"


def test_score_query_kev_payload_and_response() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json=_build_kev_response(noul_overrides={"about_fastener": 0.92}))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    group_a, noul, latency_ms = score_query_kev(
        "BS-6,1 length?",
        endpoint_url="http://localhost:8000",
        api_key="test-key",
        client=client,
    )
    assert captured["url"] == "http://localhost:8000/v1/systemone"
    assert captured["auth"] == "Bearer test-key"
    assert captured["body"]["state"] == {"query": "BS-6,1 length?"}
    assert len(captured["body"]["questions"]) == 16
    assert group_a["technical"] == pytest.approx(0.95)
    assert noul["about_fastener"] == pytest.approx(0.92)
    assert latency_ms >= 0.0


@pytest.mark.parametrize("status_code", [401, 422])
def test_score_query_kev_no_retry_on_401_422(status_code: int) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, text="error")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(KevServiceError):
        score_query_kev(
            "test",
            endpoint_url="https://kev.example.com",
            api_key="bad",
            client=client,
        )
    assert calls == 1


def test_score_query_kev_retries_once_on_5xx_then_fails() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, text="unavailable")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(KevServiceError):
        score_query_kev(
            "test",
            endpoint_url="https://kev.example.com",
            api_key="key",
            client=client,
        )
    assert calls == 2


def test_score_query_kev_retries_once_on_timeout_then_succeeds() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(200, json=_build_kev_response())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    group_a, _, _ = score_query_kev(
        "test",
        endpoint_url="https://kev.example.com",
        api_key="key",
        client=client,
    )
    assert calls == 2
    assert group_a["technical"] == pytest.approx(0.95)


def test_security_and_length_guards() -> None:
    with pytest.raises(ValueError, match="MAX_QUERY_CHARS"):
        score_query_kev("x" * (MAX_QUERY_CHARS + 1), endpoint_url="http://localhost:8000", api_key="k")

    with pytest.raises(ConfigurationError, match="HTTPS"):
        score_query_kev("hello", endpoint_url="http://remote-gpu.example.com:8000", api_key="k")

    with pytest.raises(ConfigurationError, match="KEV_API_KEY"):
        score_query_kev("hello", endpoint_url="http://localhost:8000", api_key="")


def test_classify_query_kev_no_keera_fallback_on_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with (
        patch("src.gate.classify_query") as mock_keera,
        pytest.raises(KevServiceError),
    ):
        classify_query_kev(
            "BS-6,1 length?",
            endpoint_url="http://localhost:8000",
            api_key="k",
            client=client,
        )
    mock_keera.assert_not_called()


def test_classify_query_kev_underspecified_and_q6_override() -> None:
    non_tech_group_a = {
        "technical": 0.05,
        "commercial": 0.01,
        "wind_calc": 0.01,
        "out_of_portfolio": 0.01,
        "off_topic": 0.01,
        "underspecified": 0.91,
    }
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json=_build_kev_response(group_a=non_tech_group_a))
        )
    )

    # Generic nouns -> clarify
    res_clarify = classify_query_kev(
        "Passt die Tülle auf unsere Schraube?",
        endpoint_url="http://localhost:8000",
        api_key="k",
        check_disk=False,
        client=client,
    )
    assert res_clarify.decision == "clarify"
    assert res_clarify.reason_category == "underspecified"

    # System family (isotak) overrides underspecified -> handle
    res_override = classify_query_kev(
        "Passt die isotak Tülle auf unsere Schraube?",
        endpoint_url="http://localhost:8000",
        api_key="k",
        check_disk=False,
        client=client,
    )
    assert res_override.decision == "handle"
    assert res_override.reason_category == "in_domain"


def test_classify_query_kev_reject_never_overridden_by_q6() -> None:
    commercial_group_a = {
        "technical": 0.04,
        "commercial": 0.92,
        "wind_calc": 0.01,
        "out_of_portfolio": 0.01,
        "off_topic": 0.01,
        "underspecified": 0.01,
    }
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json=_build_kev_response(group_a=commercial_group_a))
        )
    )
    res = classify_query_kev(
        "Was kostet die BS-6,1x100?",
        endpoint_url="http://localhost:8000",
        api_key="k",
        check_disk=False,
        client=client,
    )
    assert res.decision == "reject"
    assert res.reason_category == "commercial"


def test_extract_identifiers_detects_system_families() -> None:
    ids = extract_identifiers("Difference between isofast, isotak, and isoweld with BS-6,1?")
    assert ids.system_families == ["isofast", "isotak", "isoweld"]
    assert ids.product_codes == ["BS-6,1"]


def test_compute_nested_prefix_weights_and_fallback() -> None:
    ids = Identifiers(product_codes=["BS-6,1"], board_brands=["Knauf Aquapanel"], system_families=["isofast"])
    # Below tau -> {}
    assert compute_nested_prefix_weights({"about_fastener": 0.49}, ids, tau=0.5, check_disk=False) == {}

    # Max aggregation for overlapping paths
    weights = compute_nested_prefix_weights(
        {"about_isoweld": 0.65, "needs_system_overview": 0.88},
        ids,
        tau=0.5,
        check_disk=False,
    )
    assert weights["Product Sheets/01 System & Product Overview"] == pytest.approx(0.88)
    assert weights["isoweld Pull-through Values"] == pytest.approx(0.65)


def test_retrieve_soft_boost_prioritizes_matched_scope() -> None:
    chunks = [
        Chunk(file="Catalogues/General.pdf", page=1, text="BS-6,1 fastener length table"),
        Chunk(file="Warranties/BS-6,1_warranty.pdf", page=2, text="BS-6,1 fastener length table"),
        Chunk(file="Other/A.pdf", page=1, text="unrelated roofing membrane topic"),
        Chunk(file="Other/B.pdf", page=1, text="another unrelated insulation topic"),
        Chunk(file="Other/C.pdf", page=1, text="third unrelated waterproofing topic"),
    ]
    top_chunks, count, fallback = retrieve(
        "BS-6,1 fastener length",
        chunks,
        top_k=2,
        scope_weights={"Warranties/BS-6,1_warranty.pdf": 0.9},
        alpha=1.0,
    )
    assert count == 5
    assert fallback is None
    assert top_chunks[0].file == "Warranties/BS-6,1_warranty.pdf"
