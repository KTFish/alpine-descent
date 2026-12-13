import hashlib
import json
from contextlib import closing
from pathlib import Path, PurePosixPath

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Inches
from openpyxl import Workbook  # type: ignore[import-untyped]
from src.ingest.db import open_index
from src.ingest.metadata import PlanMismatch
from src.ingest.phase3 import build_phase3
from src.ingest.readers import NO_NARRATION, docx_issue_dates, read_docx, read_image_name, read_srt, read_xlsx


def test_docx_story_order_tables_controls_and_issue_dates(tmp_path: Path) -> None:
    path = tmp_path / "memo.docx"
    doc = Document()
    section = doc.sections[0]
    section.header.paragraphs[0].text = "Memo header"
    footer_cell = section.footer.add_table(1, 1, Inches(5)).cell(0, 0)
    footer_cell.text = "FR INFO, Issue No. 004/2021, 21. September 2021"
    doc.add_paragraph("Before")
    doc.add_table(1, 2).rows[0].cells[1].text = "One row"
    paragraph = doc.add_paragraph("After ")
    control = OxmlElement("w:sdt")
    content = OxmlElement("w:sdtContent")
    content.append(paragraph.add_run("with a control")._r)
    control.append(content)
    paragraph._p.append(control)
    doc.add_section()
    doc.add_paragraph("Second section")
    doc.save(str(path))

    pieces = list(read_docx(path))
    assert [piece.text for piece in pieces] == [
        "Memo header",
        "Before",
        " | One row",
        "After with a control",
        "FR INFO, Issue No. 004/2021, 21. September 2021",
        "Second section",
    ]
    assert pieces[2].location == "section=1;body;block=2;row=1"
    assert ";footer=default;" in pieces[4].location
    assert docx_issue_dates(pieces[4].text) == {"2021-09-21"}
    assert docx_issue_dates("The product was tested on 15.01.2021.") == set()


def test_xlsx_rows_keep_sheet_coordinates_and_use_supported_headers(tmp_path: Path) -> None:
    path = tmp_path / "rows.xlsx"
    workbook = Workbook()
    labelled = workbook.create_sheet("Packing")
    labelled.auto_filter.ref = "A1:C4"
    labelled.append(["Code", "Pack\nunit", "Code"])
    labelled.append(["A48", 0, "B48"])
    labelled.append([])
    labelled.append([None, "=1+2"])
    workbook.remove(workbook["Sheet"])
    bare = workbook.create_sheet("Without labels")
    bare.append(["First item", "PVC"])
    bare.append(["Second item", None, "TPO"])
    workbook.save(path)

    pieces = list(read_xlsx(path))
    assert [(piece.location, piece.text) for piece in pieces] == [
        ("sheet=Packing;row=1", "A: Code | B: Pack unit | C: Code"),
        ("sheet=Packing;row=2", "Code (A): A48 | Pack unit: 0 | Code (C): B48"),
        ("sheet=Packing;row=4", "Pack unit: not stated (formula has no cached value)"),
        ("sheet=Without labels;row=1", "A: First item | B: PVC"),
        ("sheet=Without labels;row=2", "A: Second item | C: TPO"),
    ]


def test_srt_passages_use_source_times_and_skip_only_exact_placeholder(tmp_path: Path) -> None:
    path = tmp_path / "training.srt"
    path.write_text(
        "1\n00:00:03,123 --> 00:00:19,000\nFirst cue\n\n"
        "2\n00:00:40,200 --> 00:01:11,000\nSecond cue\n\n"
        "3\n00:01:13,240 --> 00:01:37,000\nThird cue\n\n"
        "4\n00:01:59,000 --> 00:02:10,000\nFourth cue\n",
        encoding="utf-8-sig",
    )
    pieces = read_srt(path)
    assert pieces is not None
    assert [(piece.location, piece.text) for piece in pieces] == [
        ("00:00:03.123", "First cue Second cue"),
        ("00:01:13.240", "Third cue Fourth cue"),
    ]
    path.write_text(NO_NARRATION + "\n", encoding="utf-8")
    assert read_srt(path) is None
    path.write_text(NO_NARRATION.replace("this video.", "this clip."), encoding="utf-8")
    assert read_srt(path)
    path.write_text("1\n00:01:03,123 --> 00:00:19,000\nOut of order\n", encoding="utf-8")
    with pytest.raises(ValueError, match="timing order"):
        read_srt(path)


def test_image_name_resolution_substrate_and_application() -> None:
    high = next(read_image_name(PurePosixPath("FR Images/AI_Concrete FI-P-6,8_DT-6,3_high.jpg")))
    low = next(read_image_name(PurePosixPath("FR Images/AI_Concrete_FI-P-6,8_DT-6,3_low.jpg")))
    assert high == low
    assert low.text == "Application image. Substrate: Concrete. Products: FI-P-6,8, DT-6,3."
    for qualifier in ("Thick insu", "Thin insu"):
        name = PurePosixPath(f"FR Images/PSI_Steel_{qualifier}_RP48_BS-4.8.jpg")
        piece = next(read_image_name(name))
        assert f"Application: {qualifier}." in piece.text
        assert "BS-4.8" in piece.text
        assert piece.product_codes == ("RP48", "BS-4,8")
    with pytest.raises(PlanMismatch, match="unrecognized"):
        next(read_image_name(PurePosixPath("FR Images/AI_Steel_RP48_low_high.jpg")))


def test_phase3_is_idempotent_preserves_aliases_and_stops_on_changed_fingerprint(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    output = tmp_path / "index"
    output.mkdir()
    assets = {
        "FR Images/AI_Steel_RP48_high.jpg": b"high",
        "FR Images/AI_Steel_RP48_low.jpg": b"low",
        "FR Infos/001.transcript.srt": NO_NARRATION.encode("utf-8"),
    }
    with closing(open_index(output / "sfs.sqlite")) as db, db:
        for rel, content in assets.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            digest = hashlib.sha256(content).hexdigest()
            alias = rel.replace("/", "/copy/", 1)
            decisions = {
                rel: {"status": "read", "reason": "selected"},
                alias: {"status": "skipped", "reason": "same_file"},
            }
            db.execute(
                """
                INSERT INTO documents (doc_id, file_paths, sha256, doc_type, title, status, note, path_decisions)
                VALUES (?, ?, ?, 'fixture', 'Fixture', 'read', 'selected', ?)
                """,
                (digest[:16], json.dumps([rel, alias]), digest, json.dumps(decisions)),
            )

    assert build_phase3(root, output)
    assert build_phase3(root, output)
    report = (output / "reports/phase3.md").read_text(encoding="utf-8")
    assert "Reused pieces for 2" in report
    with closing(open_index(output / "sfs.sqlite")) as db:
        before = db.execute("SELECT * FROM text_pieces ORDER BY piece_id").fetchall()
        assert len(before) == 2
        (aliases,) = db.execute("SELECT file_paths FROM documents WHERE note='no_spoken_narration'").fetchone()
        assert json.loads(aliases) == ["FR Infos/001.transcript.srt", "FR Infos/copy/001.transcript.srt"]

    image = root / "FR Images/AI_Steel_RP48_high.jpg"
    image.unlink()
    assert not build_phase3(root, output)
    with closing(open_index(output / "sfs.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM text_pieces").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM documents WHERE note LIKE 'phase3_error: %'").fetchone() == (1,)
    image.write_bytes(b"high")
    assert build_phase3(root, output)
    with closing(open_index(output / "sfs.sqlite")) as db:
        assert db.execute("SELECT * FROM text_pieces ORDER BY piece_id").fetchall() == before

    image.write_bytes(b"changed")
    with pytest.raises(PlanMismatch, match="Source fingerprint differs"):
        build_phase3(root, output)
    with closing(open_index(output / "sfs.sqlite")) as db:
        assert db.execute("SELECT * FROM text_pieces ORDER BY piece_id").fetchall() == before
