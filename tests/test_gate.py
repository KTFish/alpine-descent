"""Deterministic unit tests for src/gate.py (zero network calls)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.gate import (
    DEFAULT_MODEL,
    TOKEN_ENV_VAR,
    ConfigurationError,
    FilterResult,
    classify_query,
    get_keera_token,
)


def _mock_response(
    arguments: str | dict | None,
    *,
    tool_name: str = "classify_query",
    include_tool_calls: bool = True,
    include_choices: bool = True,
) -> SimpleNamespace:
    if not include_choices:
        return SimpleNamespace(choices=[])
    if not include_tool_calls:
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=[]))])
    tool_call = SimpleNamespace(
        function=SimpleNamespace(name=tool_name, arguments=arguments),
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=[tool_call]))]
    )


def _make_mock_client(response_or_exc: object) -> MagicMock:
    client = MagicMock()
    if isinstance(response_or_exc, Exception):
        client.chat.completions.create.side_effect = response_or_exc
    else:
        client.chat.completions.create.return_value = response_or_exc
    return client


def test_classify_query_handle_success() -> None:
    client = _make_mock_client(
        _mock_response('{"decision": "handle", "reason_category": "in_domain"}')
    )

    result = classify_query(
        "Bis zu welcher Länge gibt es die BS-6,1?",
        client=client,
        query_id="FS-003",
    )

    assert isinstance(result, FilterResult)
    assert result.decision == "handle"
    assert result.reason_category == "in_domain"
    assert result.fallback_triggered is False
    assert result.latency_ms >= 0.0

    call_kwargs = client.chat.completions.create.call_args.kwargs
    assert call_kwargs["model"] == DEFAULT_MODEL
    assert call_kwargs["temperature"] == 0
    assert call_kwargs["tool_choice"] == {
        "type": "function",
        "function": {"name": "classify_query"},
    }


@pytest.mark.parametrize(
    "category",
    ["commercial", "out_of_portfolio", "off_topic"],
)
def test_classify_query_reject_success(category: str) -> None:
    client = _make_mock_client(
        _mock_response(f'{{"decision": "reject", "reason_category": "{category}"}}')
    )

    result = classify_query("Was kostet die BS-6,1?", client=client)

    assert result.decision == "reject"
    assert result.reason_category == category
    assert result.fallback_triggered is False


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError("request timed out"),
        RuntimeError("HTTP 502 Bad Gateway"),
    ],
)
def test_classify_query_api_errors_fail_open(exc: Exception) -> None:
    client = _make_mock_client(exc)

    result = classify_query("What is the difference between isofast and isotak?", client=client)

    assert result.decision == "handle"
    assert result.reason_category == "in_domain"
    assert result.fallback_triggered is True


@pytest.mark.parametrize(
    "bad_response",
    [
        _mock_response(None, include_choices=False),
        _mock_response(None, include_tool_calls=False),
        _mock_response('{"decision": "handle", "reason_category": "in_domain"}', tool_name="other_tool"),
        _mock_response("not-json"),
        _mock_response('{"decision": "maybe", "reason_category": "in_domain"}'),
        _mock_response('{"decision": "reject"}'),
    ],
)
def test_classify_query_malformed_tool_output_fails_open(bad_response: SimpleNamespace) -> None:
    client = _make_mock_client(bad_response)

    result = classify_query("Passt die Tülle auf unsere Schraube?", client=client)

    assert result.decision == "handle"
    assert result.reason_category == "in_domain"
    assert result.fallback_triggered is True


def test_missing_keera_token_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.gate.load_dotenv", lambda: None)
    monkeypatch.delenv(TOKEN_ENV_VAR, raising=False)

    with pytest.raises(ConfigurationError, match=TOKEN_ENV_VAR):
        get_keera_token()

    with pytest.raises(ConfigurationError, match=TOKEN_ENV_VAR):
        classify_query("Any query")
