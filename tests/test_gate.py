"""Deterministic unit tests for src/gate.py, src/doc_mapper.py, and resources.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from resources import get_path
from src.doc_mapper import (
    FALLBACK_MAPPED_PATHS,
    Identifiers,
    Stage2Tags,
    extract_identifiers,
    map_tags_to_resources,
)
from src.gate import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    LLM_API_KEY_ENV_VAR,
    LLM_BASE_URL_ENV_VAR,
    LLM_NAME_ENV_VAR,
    ConfigurationError,
    FilterResult,
    classify_query,
    create_client,
    get_llm_api_key,
    get_llm_base_url,
    get_llm_model,
)


def _mock_response(
    arguments: str | dict[str, Any] | None,
    *,
    tool_name: str = "classify_gate_stage1",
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
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=[tool_call]))])


def _make_mock_client(responses_or_exc: object) -> MagicMock:
    client = MagicMock()
    if isinstance(responses_or_exc, (Exception, list)):
        client.chat.completions.create.side_effect = responses_or_exc
    else:
        client.chat.completions.create.return_value = responses_or_exc
    return client


def test_classify_query_handle_success() -> None:
    stage1_resp = _mock_response(
        '{"decision": "handle", "reason_category": "in_domain"}',
        tool_name="classify_gate_stage1",
    )
    stage2_resp = _mock_response(
        json.dumps(
            {
                "product_tags": ["fasteners"],
                "material_tags": [],
                "doc_class_tags": ["product_sheets"],
            }
        ),
        tool_name="route_documents",
    )
    client = _make_mock_client([stage1_resp, stage2_resp])

    result = classify_query(
        "Bis zu welcher Länge gibt es die BS-6,1?",
        client=client,
        query_id="FS-003",
        check_disk=False,
    )

    assert isinstance(result, FilterResult)
    assert result.decision == "handle"
    assert result.reason_category == "in_domain"
    assert result.fallback_triggered is False
    assert result.failed_questions == []
    assert result.latency_ms >= 0.0
    assert result.tags is not None
    assert result.tags.product_tags == ["fasteners"]
    assert result.tags.identifiers.language == "DE"
    assert "BS-6,1" in result.tags.identifiers.product_codes
    assert result.mapped_paths == ["Product Sheets/02 Fasteners"]
    assert client.chat.completions.create.call_count == 2

    first_call_kwargs = client.chat.completions.create.call_args_list[0].kwargs
    assert first_call_kwargs["model"] == DEFAULT_MODEL
    assert first_call_kwargs["temperature"] == 0
    assert first_call_kwargs["tool_choice"] == {
        "type": "function",
        "function": {"name": "classify_gate_stage1"},
    }
    second_call_kwargs = client.chat.completions.create.call_args_list[1].kwargs
    assert second_call_kwargs["tool_choice"] == {
        "type": "function",
        "function": {"name": "route_documents"},
    }


@pytest.mark.parametrize(
    ("query", "category"),
    [
        ("Was kostet die BS-6,1×100 pro 100 Stück?", "commercial"),
        ("Welche Windsoglast habe ich auf einem 24 m hohen Gebäude in Zone 2?", "wind_calc"),
        ("Does SFS supply the insulation boards as well?", "out_of_portfolio"),
        ("What is the weather in Basel today?", "off_topic"),
    ],
)
def test_classify_query_reject_skips_stage2(query: str, category: str) -> None:
    stage1_resp = _mock_response(
        json.dumps({"decision": "reject", "reason_category": category}),
        tool_name="classify_gate_stage1",
    )
    client = _make_mock_client([stage1_resp])

    result = classify_query(query, client=client, check_disk=False)

    assert result.decision == "reject"
    assert result.reason_category == category
    assert result.tags is None
    assert result.mapped_paths == []
    assert result.resolved_files == []
    assert result.fallback_triggered is False
    assert client.chat.completions.create.call_count == 1


def test_classify_query_clarify_skips_stage2() -> None:
    stage1_resp = _mock_response(
        '{"decision": "clarify", "reason_category": "underspecified"}',
        tool_name="classify_gate_stage1",
    )
    client = _make_mock_client([stage1_resp])

    result = classify_query(
        "Passt die Tülle auf unsere Schraube?",
        client=client,
        query_id="FS-036",
        check_disk=False,
    )

    assert result.decision == "clarify"
    assert result.reason_category == "underspecified"
    assert result.tags is None
    assert result.mapped_paths == []
    assert result.resolved_files == []
    assert result.fallback_triggered is False
    assert client.chat.completions.create.call_count == 1


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError("request timed out"),
        RuntimeError("HTTP 502 Bad Gateway"),
    ],
)
def test_classify_query_stage1_api_errors_fail_open(exc: Exception) -> None:
    client = _make_mock_client(exc)

    result = classify_query(
        "What is the difference between isofast, isotak and isoweld?",
        client=client,
        check_disk=False,
    )

    assert result.decision == "handle"
    assert result.reason_category == "in_domain"
    assert result.fallback_triggered is True
    assert result.failed_questions == ["stage1"]
    assert result.mapped_paths == ["."]
    assert client.chat.completions.create.call_count == 1


@pytest.mark.parametrize(
    "bad_response",
    [
        _mock_response(None, include_choices=False),
        _mock_response(None, include_tool_calls=False),
        _mock_response(
            '{"decision": "handle", "reason_category": "in_domain"}',
            tool_name="other_tool",
        ),
        _mock_response("not-json"),
        _mock_response('{"decision": "maybe", "reason_category": "in_domain"}'),
        _mock_response('{"decision": "reject"}'),
    ],
)
def test_classify_query_malformed_stage1_output_fails_open(
    bad_response: SimpleNamespace,
) -> None:
    client = _make_mock_client(bad_response)

    result = classify_query(
        "Bis zu welcher Länge gibt es die BS-6,1?",
        client=client,
        check_disk=False,
    )

    assert result.decision == "handle"
    assert result.reason_category == "in_domain"
    assert result.fallback_triggered is True
    assert result.failed_questions == ["stage1"]
    assert result.mapped_paths == FALLBACK_MAPPED_PATHS


def test_classify_query_stage2_failure_widens_to_fallback() -> None:
    stage1_resp = _mock_response(
        '{"decision": "handle", "reason_category": "in_domain"}',
        tool_name="classify_gate_stage1",
    )
    client = _make_mock_client([stage1_resp, TimeoutError("stage2 timeout")])

    result = classify_query(
        "Welche Drehzahl empfiehlt SFS für BS-6,1 in Holz?",
        client=client,
        check_disk=False,
    )

    assert result.decision == "handle"
    assert result.fallback_triggered is True
    assert result.failed_questions == ["stage2"]
    assert result.mapped_paths == FALLBACK_MAPPED_PATHS


def test_classify_query_stage2_empty_tags_widens_with_fallback() -> None:
    stage1_resp = _mock_response(
        '{"decision": "handle", "reason_category": "in_domain"}',
        tool_name="classify_gate_stage1",
    )
    stage2_resp = _mock_response(
        '{"product_tags": ["unknown_tag"], "material_tags": [], "doc_class_tags": []}',
        tool_name="route_documents",
    )
    client = _make_mock_client([stage1_resp, stage2_resp])

    result = classify_query("Some SFS query", client=client, check_disk=False)

    assert result.decision == "handle"
    assert result.fallback_triggered is True
    assert result.failed_questions == []
    assert result.mapped_paths == FALLBACK_MAPPED_PATHS


def test_scoped_q6_narrowing_preserves_overview_for_fs032(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus = tmp_path / "raw" / "SFS_HackApertus_Basel_2026"
    overview_dir = corpus / "Product Sheets" / "01 System & Product Overview"
    fasteners_dir = corpus / "Product Sheets" / "02 Fasteners"
    overview_dir.mkdir(parents=True)
    fasteners_dir.mkdir(parents=True)
    (overview_dir / "System and Product Overview_FR fastening systems_EN_V4.01.pdf").write_text("ok")
    (fasteners_dir / "BS-6.1_Product Sheet_EN_V3.01.pdf").write_text("ok")
    (fasteners_dir / "DT-4.8_Product Sheet_EN_V3.01.pdf").write_text("ok")

    monkeypatch.setattr("src.doc_mapper.get_path", lambda element: str(tmp_path / element))

    tags = Stage2Tags(
        product_tags=["overview", "fasteners"],
        material_tags=["concrete"],
        doc_class_tags=["product_sheets"],
        identifiers=extract_identifiers("Qual è il valore di estrazione della BS-6,1 su calcestruzzo?"),
    )
    mapped_paths, resolved_files = map_tags_to_resources(tags, check_disk=True)

    assert mapped_paths == [
        "Product Sheets/01 System & Product Overview",
        "Product Sheets/02 Fasteners",
    ]
    assert resolved_files == [
        (
            "resources/raw/SFS_HackApertus_Basel_2026/Product Sheets/"
            "01 System & Product Overview/System and Product Overview_FR fastening systems_EN_V4.01.pdf"
        ),
        "resources/raw/SFS_HackApertus_Basel_2026/Product Sheets/02 Fasteners/BS-6.1_Product Sheet_EN_V3.01.pdf",
    ]


def test_doc_mapper_returns_empty_resolved_files_when_raw_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("src.doc_mapper.get_path", lambda element: str(tmp_path / element))

    tags = Stage2Tags(
        product_tags=["fasteners"],
        material_tags=["wood"],
        doc_class_tags=["product_sheets"],
        identifiers=Identifiers(language="DE", product_codes=["BS-6,1×300"], board_brands=[]),
    )
    mapped_paths, resolved_files = map_tags_to_resources(tags, check_disk=True)

    assert mapped_paths == [
        "Product Sheets/02 Fasteners",
        "Product Sheets/01 System & Product Overview",
    ]
    assert resolved_files == []


def test_resources_get_path_is_cwd_independent() -> None:
    expected = Path(get_path("raw/SFS_HackApertus_Basel_2026"))
    assert expected.is_absolute()

    repo_root = Path(__file__).resolve().parent.parent
    output = subprocess.check_output(
        [
            sys.executable,
            "-c",
            (
                f"import sys; sys.path.insert(0, {str(repo_root)!r}); "
                "from resources import get_path; "
                "print(get_path('raw/SFS_HackApertus_Basel_2026'))"
            ),
        ],
        cwd="/tmp",
        text=True,
    ).strip()
    assert Path(output) == expected


def test_missing_llm_api_key_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.gate.load_dotenv", lambda: None)
    monkeypatch.delenv(LLM_API_KEY_ENV_VAR, raising=False)

    with pytest.raises(ConfigurationError, match=LLM_API_KEY_ENV_VAR):
        get_llm_api_key()

    with pytest.raises(ConfigurationError, match=LLM_API_KEY_ENV_VAR):
        classify_query("Any query")


def test_llm_env_vars_configure_client_and_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.gate.load_dotenv", lambda: None)
    monkeypatch.delenv(LLM_NAME_ENV_VAR, raising=False)
    monkeypatch.delenv(LLM_BASE_URL_ENV_VAR, raising=False)
    assert get_llm_model() == DEFAULT_MODEL
    assert get_llm_base_url() == DEFAULT_BASE_URL

    monkeypatch.setenv(LLM_NAME_ENV_VAR, "custom-model")
    monkeypatch.setenv(LLM_BASE_URL_ENV_VAR, "https://example.invalid/v1")
    monkeypatch.setenv(LLM_API_KEY_ENV_VAR, "test-key")

    assert get_llm_model() == "custom-model"
    assert get_llm_base_url() == "https://example.invalid/v1"
    assert get_llm_api_key() == "test-key"

    client = create_client()
    assert str(client.base_url).rstrip("/") == "https://example.invalid/v1"
    assert client.api_key == "test-key"

    stage1_resp = _mock_response(
        '{"decision": "reject", "reason_category": "off_topic"}',
        tool_name="classify_gate_stage1",
    )
    mock_client = _make_mock_client(stage1_resp)
    classify_query("What is the weather?", client=mock_client)
    assert mock_client.chat.completions.create.call_args.kwargs["model"] == "custom-model"
