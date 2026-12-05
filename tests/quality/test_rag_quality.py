"""Live end-to-end quality tests for SFS RAG + gate pipeline."""

from __future__ import annotations

import pytest
from src.rag import Chunk, answer_query, build_or_load_chunks

EXPECTED_FILE = "Product Sheets/02 Fasteners/BS-6.1_Product Sheet_EN_V3.01.pdf"


@pytest.fixture(scope="module")
def corpus_chunks() -> list[Chunk]:
    """Load the cached BM25 corpus chunks once for the quality suite."""
    return build_or_load_chunks()


def test_quality_original_query(corpus_chunks: list[Chunk]) -> None:
    query = "Bis zu welcher Länge gibt es die BS-6,1 und welche Materialnummer hat die 300 mm?"
    result = answer_query(query, corpus_chunks, use_gate=True)

    assert result.gate_used is True
    assert result.gate_fallback_reason is None
    assert result.candidate_count == 11
    assert "300" in result.answer
    assert "2156413" in result.answer
    assert f"[{EXPECTED_FILE} p.2]" in result.answer


def test_quality_rephrased_query(corpus_chunks: list[Chunk]) -> None:
    query = "Welche maximale Länge hat die BS-6,1 Schraube und wie lautet die Artikelnummer für die 300 mm Variante?"
    result = answer_query(query, corpus_chunks, use_gate=True)

    assert result.gate_used is True
    assert result.gate_fallback_reason is None
    assert result.candidate_count == 11
    assert "300" in result.answer
    assert "2156413" in result.answer
    assert f"[{EXPECTED_FILE} p.2]" in result.answer


def test_quality_changed_unit_30cm(corpus_chunks: list[Chunk]) -> None:
    query = "Bis zu welcher Länge gibt es die BS-6,1 und welche Materialnummer hat die 30 cm?"
    result = answer_query(query, corpus_chunks, use_gate=True)

    assert result.gate_used is True
    assert result.gate_fallback_reason is None
    assert result.candidate_count == 11
    assert "300" in result.answer
    assert "2156413" in result.answer
    assert f"[{EXPECTED_FILE} p.2]" in result.answer


def test_quality_nonexistent_product_code(corpus_chunks: list[Chunk]) -> None:
    query = "Bis zu welcher Länge gibt es die BS-9,9 und welche Materialnummer hat die 300 mm?"
    result = answer_query(query, corpus_chunks, use_gate=True)

    assert result.gate_used is True
    assert "2156413" not in result.answer
    assert "BS-6.1_Product Sheet" not in result.answer
    # Should abstain in German (same language as query)
    lowered = result.answer.lower()
    assert any(word in lowered for word in ("nicht", "keine", "enthält", "enthalten", "verfügbar"))
