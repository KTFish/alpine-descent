import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path, PurePosixPath

import pytest
from pypdf import PdfWriter
from src.ingest.manifest import FileEntry, PageFacts, PdfFacts, _page_decisions, _warranty_words, build_manifest
from src.ingest.metadata import PlanMismatch, document_metadata, warranty_metadata


def _blank_pdf(path: Path, pages: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(150, 150)
    writer.write(path)


def test_manifest_deduplicates_files_and_records_page_reasons(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    dop = root / "DoPs/Fasteners/AB-6.1_Declaration of Performance.pdf"
    _blank_pdf(dop, 21)
    attachment = root / "FR Infos/2021/2021_003 Revised warranty documents/Attachment.pdf"
    _blank_pdf(attachment.parent / "FR Info_2021_003.pdf", 1)
    attachment.write_bytes(dop.read_bytes())
    held_out = root / "practice_set/SFS_test_set_5.pdf"
    held_out.parent.mkdir()
    held_out.write_bytes(b"intentionally not a PDF")
    output = tmp_path / "index"

    assert build_manifest(root, output)
    with closing(sqlite3.connect(output / "sfs.sqlite")) as db:
        paths, pages, decisions = db.execute(
            "SELECT file_paths, page_count, path_decisions FROM documents WHERE doc_type = 'dop'"
        ).fetchone()
        reasons = dict(db.execute("SELECT reason, count(*) FROM pages GROUP BY reason"))
        assert json.loads(paths) == [dop.relative_to(root).as_posix(), attachment.relative_to(root).as_posix()]
        assert pages == 21
        assert json.loads(decisions)[attachment.relative_to(root).as_posix()] == {
            "status": "skipped",
            "reason": "fr_info_attachment",
        }
        assert reasons == {"dop_cover": 1, "ocr": 6, "other_language": 15}
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with (output / "manifest.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [(row["path"], row["page_range"], row["pages_under_50_chars"]) for row in rows] == [
        (dop.relative_to(root).as_posix(), "2-6", "5"),
        ("FR Infos/2021/2021_003 Revised warranty documents/FR Info_2021_003.pdf", "1", "1"),
    ]
    assert build_manifest(root, output)
    assert "fingerprint cache: 2" in (output / "reports/phase1.md").read_text(encoding="utf-8")


def test_unexpected_dop_layout_stops_before_publishing_manifest(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    _blank_pdf(root / "DoPs/Fasteners/Example.pdf", 2)
    output = tmp_path / "index"

    with pytest.raises(PlanMismatch, match=r"DoP .* has 2 pages"):
        build_manifest(root, output)

    assert "The rule expects 21" in (output / "reports/phase1.md").read_text(encoding="utf-8")
    assert not (output / "manifest.csv").exists()
    assert not (output / "sfs.sqlite").exists()


def test_operating_instruction_skip_requires_review() -> None:
    for approve, reason in ((False, "language_review_pending"), (True, "other_language")):
        path = PurePosixPath("Operating instructions/Example.pdf")
        facts = PdfFacts(pages=[PageFacts(chars=100, language="CS", confidence=0.98), PageFacts(chars=20)])
        entry = FileEntry([path], "1" * 64, "selected", facts)

        review = _page_decisions([entry], approve)

        assert review == [(path, 1, "CS", 0.98)]
        assert [(page.read, page.reason) for page in entry.pages] == [(not approve, reason), (True, "ocr")]


def test_identical_pages_in_different_files_stay_readable_with_their_own_citations() -> None:
    facts = PdfFacts(pages=[PageFacts(chars=250, text_hash="abc")])
    first = FileEntry([PurePosixPath("ETA/1.pdf")], "1" * 64, "selected", facts)
    second = FileEntry([PurePosixPath("ETA/2.pdf")], "2" * 64, "selected", facts)

    _page_decisions([first, second], False)

    assert first.pages[0].read
    assert second.pages[0].read
    assert second.pages[0].reason == "selected"
    assert second.pages[0].same_as == (first.doc_id, 1)


def test_warranty_metadata_and_word_comparison() -> None:
    current = warranty_metadata(PurePosixPath("Warranties/15 Years/Fasteners/WD-15_dt-en_1025_Fastener_AB-6_1.pdf"))
    old = warranty_metadata(PurePosixPath("Warranties/10 Years/Sleeves/WD-10_EX50_dt-en04-2022.pdf"))

    assert (current.years, current.edition, current.family) == (15, "2025-10", "fastener")
    assert (old.template_id, old.product) == ("WD-10_2022-04", "EX50")
    expected = _warranty_words("The AB-6,1 fas-\ntening component", current.product)
    assert expected == _warranty_words("The EX50 fastening component", old.product)
    assert expected != _warranty_words("The EX50 welding component", old.product)
    assert _warranty_words("WD-10_AB-82×40_dt-en", "AB-82x40") == ("WD-10_<PRODUCT>_dt-en",)
    assert _warranty_words("The AB/CD-82×40", "AB_CD-82×40") == ("The", "<PRODUCT>")


def test_filename_metadata_preserves_unknown_dates() -> None:
    sheet = document_metadata(
        PurePosixPath("Product Sheets/02 Fasteners/AB-6.1_Product Sheet_EN_V3.01.pdf"),
        signed_dates=[],
        footer="",
        warranty=None,
    )
    bulletin = document_metadata(
        PurePosixPath("FR Infos/2021/2021_011 Product/FR Info.pdf"),
        signed_dates=[],
        footer="Issued 28.05.2021",
        warranty=None,
    )

    assert (sheet.language, sheet.version, sheet.product_codes) == ("EN", "3.01", ["AB-6.1"])
    assert sheet.doc_date is None and sheet.date_source == "none"
    assert "doc_date" in sheet.notes
    assert (bulletin.doc_date, bulletin.date_source) == ("2021-05-28", "docx_footer")
