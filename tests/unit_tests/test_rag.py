"""Deterministic unit tests for src/rag.py."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import fitz
from src.gate import FilterResult
from src.rag import (
    Chunk,
    RagResult,
    _build_length_verification_note,
    answer_query,
    build_or_load_chunks,
    retrieve,
    tokenize,
)


def _create_pdf(path: Path, pages: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_textbox(fitz.Rect(72, 72, 520, 720), text)
    doc.save(path)
    doc.close()


def _make_mock_chat_client(content: str | None) -> MagicMock:
    client = MagicMock()
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )
    return client


def test_tokenize_preserves_compounds_and_unicode() -> None:
    tokens = tokenize("IF240-C-M und BS-6,1 für Flachdächer, ETA 23-0859 äöüß éà!")
    assert "if240-c-m" in tokens
    assert "if240" in tokens
    assert "bs-6,1" in tokens
    assert "bs" in tokens
    assert "23-0859" in tokens
    assert "flachdächer" in tokens
    assert "äöüß" in tokens
    assert "éà" in tokens


def test_build_or_load_chunks_overlap_posix_and_invalidation(tmp_path: Path) -> None:
    pdf_path = tmp_path / "Product Sheets" / "02 Fasteners" / "BS-6,1.pdf"
    long_text = " ".join(f"word{i}" for i in range(40))
    _create_pdf(pdf_path, [long_text, ""])

    cache_path = tmp_path / "cache" / "chunks.jsonl"
    chunks = build_or_load_chunks(
        include_dirs=("Product Sheets",),
        chunk_size=100,
        overlap=20,
        cache_path=cache_path,
        corpus_root=tmp_path,
    )

    assert len(chunks) >= 2
    assert all(chunk.file == "Product Sheets/02 Fasteners/BS-6,1.pdf" for chunk in chunks)
    assert all(chunk.page == 1 for chunk in chunks)
    # Overlap check: end of first chunk overlaps start of second chunk
    assert chunks[0].text[-15:] in chunks[1].text or chunks[1].text[:15] in chunks[0].text

    # Modify PDF on disk and verify cache hit returns old chunks when params match
    _create_pdf(pdf_path, ["completely different content"])
    reloaded = build_or_load_chunks(
        include_dirs=("Product Sheets",),
        chunk_size=100,
        overlap=20,
        cache_path=cache_path,
        corpus_root=tmp_path,
    )
    assert reloaded == chunks

    # Changing chunk_size invalidates manifest and triggers rebuild
    rebuilt = build_or_load_chunks(
        include_dirs=("Product Sheets",),
        chunk_size=150,
        overlap=20,
        cache_path=cache_path,
        corpus_root=tmp_path,
    )
    assert len(rebuilt) == 1
    assert "completely different content" in rebuilt[0].text

    first_line = json.loads(cache_path.read_text(encoding="utf-8").splitlines()[0])
    assert first_line["_meta"] == {
        "include_dirs": ["Product Sheets"],
        "chunk_size": 150,
        "overlap": 20,
    }


def test_retrieve_ranking_empty_guard_and_prefix_masking() -> None:
    assert retrieve("BS-6,1", []) == ([], 0, None)
    assert retrieve("BS-6,1", [Chunk(file="a.pdf", page=1, text="---")]) == ([], 0, None)

    chunks = [
        Chunk(file="Catalogues/cat.pdf", page=1, text="General overview of SFS flat roof fasteners."),
        Chunk(file="Product Sheets/02 Fasteners/BS-6,1.pdf", page=1, text="BS-6,1 fastener length range 40-300 mm."),
        Chunk(file="Product Sheets/03 Sleeves/RP50n.pdf", page=2, text="RP50n sleeve for concrete substrates."),
    ]

    ranked, count, fallback = retrieve("BS-6,1 length range", chunks, top_k=2)
    assert count == 3
    assert fallback is None
    assert ranked[0].file == "Product Sheets/02 Fasteners/BS-6,1.pdf"

    masked, masked_count, masked_fallback = retrieve(
        "BS-6,1 length range",
        chunks,
        top_k=2,
        allowed_prefixes=["Product Sheets/03 Sleeves"],
    )
    assert masked_count == 1
    assert masked_fallback is None
    assert [c.file for c in masked] == ["Product Sheets/03 Sleeves/RP50n.pdf"]

    # Prefixes with CORPUS_ROOT_REL (as returned by FilterResult.resolved_files) also match
    rel_masked, rel_count, rel_fallback = retrieve(
        "BS-6,1 length range",
        chunks,
        top_k=2,
        allowed_prefixes=["resources/raw/SFS_HackApertus_Basel_2026/Product Sheets/02 Fasteners/BS-6,1.pdf"],
    )
    assert rel_count == 1
    assert rel_fallback is None
    assert [c.file for c in rel_masked] == ["Product Sheets/02 Fasteners/BS-6,1.pdf"]

    # Prefix outside indexed subset falls back to full corpus
    fb_chunks, fb_count, fb_reason = retrieve(
        "BS-6,1 length range",
        chunks,
        top_k=2,
        allowed_prefixes=["DoPs"],
    )
    assert fb_count == 3
    assert fb_reason == "empty_prefix_match"
    assert fb_chunks[0].file == "Product Sheets/02 Fasteners/BS-6,1.pdf"


def test_answer_query_normal_and_gate_modes() -> None:
    chunks = [
        Chunk(file="Product Sheets/02 Fasteners/BS-6,1.pdf", page=1, text="BS-6,1 length is 40 to 300 mm."),
        Chunk(file="Catalogues/overview.pdf", page=5, text="isofast and isotak system comparison."),
    ]
    client = _make_mock_chat_client("The BS-6,1 length is 40 to 300 mm [Product Sheets/02 Fasteners/BS-6,1.pdf p.1].")

    result = answer_query("BS-6,1 length?", chunks, client=client, model="apertus-v1-5-8b", top_k=1)
    assert isinstance(result, RagResult)
    assert result.gate_used is False
    assert result.candidate_count == 2
    assert "40 to 300 mm" in result.answer
    assert len(result.chunks) == 1
    assert client.chat.completions.create.call_args.kwargs["temperature"] == 0

    # Gate reject short-circuits without calling completions.create
    client.chat.completions.create.reset_mock()
    reject_gate = FilterResult(decision="reject", reason_category="commercial", latency_ms=1.0)
    with patch("src.rag.classify_query", return_value=reject_gate):
        rejected = answer_query("Price of BS-6,1?", chunks, client=client, model="apertus-v1-5-8b", use_gate=True)
    assert rejected.gate_used is True
    assert rejected.chunks == []
    assert rejected.candidate_count == 0
    assert "rejected" in rejected.answer
    client.chat.completions.create.assert_not_called()

    # Gate clarify short-circuits
    clarify_gate = FilterResult(decision="clarify", reason_category="underspecified", latency_ms=1.0)
    with patch("src.rag.classify_query", return_value=clarify_gate):
        clarified = answer_query("Welche Schraube?", chunks, client=client, model="apertus-v1-5-8b", use_gate=True)
    assert clarified.chunks == []
    assert "clarification" in clarified.answer

    # Gate handle prefers resolved_files over mapped_paths
    handle_gate = FilterResult(
        decision="handle",
        reason_category="in_domain",
        mapped_paths=["Catalogues"],
        resolved_files=["Product Sheets/02 Fasteners/BS-6,1.pdf"],
        latency_ms=1.0,
    )
    with patch("src.rag.classify_query", return_value=handle_gate):
        handled = answer_query("BS-6,1?", chunks, client=client, model="apertus-v1-5-8b", use_gate=True)
    assert handled.candidate_count == 1
    assert handled.chunks[0].file == "Product Sheets/02 Fasteners/BS-6,1.pdf"

    # Gate handle falls back to mapped_paths when resolved_files is empty
    handle_mapped = FilterResult(
        decision="handle",
        reason_category="in_domain",
        mapped_paths=["Catalogues"],
        resolved_files=[],
        latency_ms=1.0,
    )
    with patch("src.rag.classify_query", return_value=handle_mapped):
        handled_mapped = answer_query("isofast?", chunks, client=client, model="apertus-v1-5-8b", use_gate=True)
    assert handled_mapped.candidate_count == 1
    assert handled_mapped.chunks[0].file == "Catalogues/overview.pdf"


def test_length_verification_note() -> None:
    table_chunk = Chunk(
        file="Product Sheets/02 Fasteners/BS-6.1_Product Sheet_EN_V3.01.pdf",
        page=2,
        text=(
            "| Product code | L mm | PU | Material no. |\n"
            "| --- | --- | --- | --- |\n"
            "| BS-6,1×35 | 35 | 1000 | 2154925 |\n"
            "| BS-6,1×300 | 300 | 500 | 2156413 |"
        ),
    )
    missing_note = _build_length_verification_note("What about 320 mm?", [table_chunk])
    assert missing_note is not None
    assert "320 mm" in missing_note
    assert "35–300 mm" in missing_note

    cm_note = _build_length_verification_note("Material no. for 30 cm?", [table_chunk])
    assert cm_note is not None
    assert "300 mm" in cm_note

    assert _build_length_verification_note("Material no. for 300 mm?", [table_chunk]) is None
    assert _build_length_verification_note("Material no. 2156413?", [table_chunk]) is None


def test_retrieve_prioritizes_product_sheets_over_catalogues() -> None:
    chunks = [
        Chunk(
            file="Catalogues/DE/katalog.pdf",
            page=10,
            text="Schwarze EPDM Variante Materialnummer 1326164 Länge Variante",
        ),
        Chunk(
            file="Product Sheets/04 Stress Plates/FI-P-16.0_Product Sheet_EN_V3.01.pdf",
            page=2,
            text="FI-P-16,0-EPDM-BLACK black 200 2147944 EPDM",
        ),
        Chunk(
            file="Catalogues/FR/catalogue.pdf",
            page=1,
            text="Système de fixation pour toitures plates",
        ),
    ]
    ranked, _, _ = retrieve("schwarze EPDM Variante FI-P-16,0", chunks, top_k=2)
    assert ranked[0].file.startswith("Product Sheets/")

    ranked_id, _, _ = retrieve("Materialnummer 1326164", chunks, top_k=2)
    assert ranked_id[0].file == "Catalogues/DE/katalog.pdf"
