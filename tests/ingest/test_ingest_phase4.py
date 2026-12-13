import csv
import hashlib
import json
from contextlib import closing
from pathlib import Path, PurePosixPath

import pytest
from src.ingest.db import open_index
from src.ingest.pdf_tables import TableRows
from src.ingest.phase4 import ReviewPage, Source, Summary, _choose_tables, _clean_node, build_phase4
from src.ingest.pieces import Piece
from src.ingest.repeated_pdf import RepeatedLine


def test_phase4_preserves_text_and_selected_table_on_rerun(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    index = tmp_path / "index"
    parsed = index / "parsed"
    parsed.mkdir(parents=True)
    path = "Product Sheets/Fasteners/Fixture.pdf"
    sha = "1" * 64
    doc = sha[:16]
    repeat = hashlib.sha256(b"Repeat me").hexdigest()
    monkeypatch.setattr(
        "src.ingest.phase4.read_repeated_lines", lambda *_: [RepeatedLine(repeat, "Repeat me", 1, 3, (0, 10, 25, 18))]
    )
    monkeypatch.setattr("src.ingest.phase4.render_table_sample", lambda *_: 0)
    with (index / "manifest.csv").open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream).writerows([["sha256", "path", "page_range"], [sha, path, "1-2"]])
    with closing(open_index(index / "sfs.sqlite")) as db, db:
        db.execute(
            """
            INSERT INTO documents (doc_id,file_paths,sha256,doc_type,title,status,note,path_decisions)
            VALUES (?, ?, ?, 'product_sheet','Fixture','read','selected',?)
            """,
            (doc, json.dumps([path]), sha, json.dumps({path: {"status": "read"}})),
        )
        db.executemany(
            "INSERT INTO pages (doc_id,page,decision,reason,language) VALUES (?, ?, 'read', 'selected','EN')",
            [(doc, i) for i in (1, 2)],
        )
        db.execute("INSERT INTO repeated_lines VALUES (?, ?, 1, 3)", (doc, repeat))
        db.execute(
            """
            INSERT INTO text_pieces (piece_id,doc_id,location,order_no,kind,text,read_by)
            VALUES ('non_pdf_fixture',?,'fixture',1,'image','saved earlier','filename')
            """,
            (doc,),
        )
    table = {
        "bbox": [0, 30, 80, 60],
        "rows": [["Product code", "PU"], ["BS-6,1×300", "500"], ["BS-6,1×400", ""]],
        "read_by": "pdfplumber",
        "header_rows": 1,
        "heading_path": ["Fasteners", "Product range"],
    }
    node_table = dict(table, read_by="docling", rows=[["Product code", "PU"], ["BS-6,1×300", ""]])
    texts = [
        {
            "page": page,
            "kind": "text",
            "text": value,
            "heading_path": ["Fasteners", "Product range"],
            "heading": "Fasteners > Product range",
            "bbox": [0, top, 25, top + 8],
            "order_no": i,
            "read_by": "docling",
        }
        for i, (page, top, value) in enumerate([(1, 10, "Repeat me"), (2, 10, "Repeat me"), (2, 40, "500")], 1)
    ]
    empty: dict[str, object] = {
        "review_required": False,
        "manual_csv": None,
        "selected": [],
        "pdfplumber": [],
        "docling": [],
    }
    reference = {
        "path": path,
        "pages": [
            dict(empty, page=1),
            dict(empty, page=2, review_required=True, pdfplumber=[table], docling=[node_table]),
        ],
        "text_pieces": texts,
    }
    for suffix, payload in (
        (".json", {"pages": {n: {"size": {"width": 100, "height": 100}} for n in (1, 2)}}),
        (".ocr.json", {1: [], 2: []}),
        (".review.json", reference),
    ):
        (parsed / f"{sha}{suffix}").write_text(json.dumps(payload), encoding="utf-8")

    assert build_phase4(root, index)
    with closing(open_index(index / "sfs.sqlite")) as db:
        assert db.execute("SELECT read_by,text FROM text_pieces WHERE kind='paragraph'").fetchall() == [
            ("docling", "500"),
        ]
        assert db.execute("SELECT text FROM text_pieces WHERE kind='image'").fetchone() == ("saved earlier",)
        assert db.execute("SELECT text FROM text_pieces WHERE kind='repeated_text'").fetchone() == ("Repeat me",)
    with closing(open_index(index / "sfs.sqlite")) as db, db:
        db.execute("UPDATE text_pieces SET product_codes='[\"BS-6,1\"]' WHERE location='table=1;row=2'")
        before = db.execute("SELECT * FROM text_pieces ORDER BY piece_id").fetchall()
        row = db.execute("SELECT heading,text,bbox,language FROM text_pieces WHERE location='table=1;row=2'").fetchone()
        assert row[:2] == ("Fasteners > Product range", "Product code: BS-6,1×300 | PU: 500")
        assert json.loads(row[2]) == [0, 30, 80, 60]
        assert row[3] == "EN"
        assert db.execute("SELECT text FROM text_pieces WHERE location='table=1;row=3'").fetchone() == (
            "Product code: BS-6,1×400 | PU: not stated",
        )
    assert build_phase4(root, index)
    with closing(open_index(index / "sfs.sqlite")) as db:
        assert db.execute("SELECT * FROM text_pieces ORDER BY piece_id").fetchall() == before


def test_phase4_table_preference_fallback_and_eta_hold(tmp_path: Path) -> None:
    box = (0.0, 0.0, 20.0, 20.0)
    pdf = TableRows(box, [["digital"]], "pdfplumber")
    node = TableRows(box, [["node"]], "docling")
    page = ReviewPage(page=3, review_required=True, manual_csv=None, selected=[], pdfplumber=[pdf], docling=[node])
    catalog = Source("x", PurePosixPath("Catalogues/FR/sample.pdf"), "x", {}, {}, False)
    dop = Source("y", PurePosixPath("DoPs/sample.pdf"), "y", {}, {}, False)
    eta = Source("z", PurePosixPath("ETA/ETA 23-0859-v2-2026-04-14.pdf"), "z", {}, {}, False)
    assert _choose_tables(catalog, page, tmp_path, (100, 100)) == ([pdf], None)
    assert _choose_tables(dop, page, tmp_path, (100, 100)) == ([node], None)
    assert _choose_tables(dop, page.model_copy(update={"docling": []}), tmp_path, (100, 100)) == ([pdf], None)
    assert _choose_tables(catalog, page.model_copy(update={"pdfplumber": []}), tmp_path, (100, 100)) == ([node], None)
    assert _choose_tables(eta, page.model_copy(update={"page": 33}), tmp_path, (100, 100)) == (
        [],
        "ETA Annex 2 OCR row placement differs between runs",
    )


def test_phase4_merges_bullets_and_deduplicates_ocr_labels() -> None:
    box = (5.0, 10.0, 25.0, 15.0)
    items = [
        Piece(1, "text", "●", "", (), box, 1, "docling_ocr"),
        Piece(1, "list_item", "A list entry", "", (), (10, 10, 40, 15), 2, "docling"),
        Piece(1, "text", "SFS", "", (), box, 3, "docling_ocr"),
        Piece(2, "text", "SFS", "", (), box, 4, "docling_ocr"),
        Piece(3, "text", "SFS", "", (), box, 5, "docling_ocr"),
        Piece(4, "text", "·", "", (), box, 6, "docling_ocr"),
        Piece(4, "text", "NOTICE", "", (), box, 7, "docling_ocr"),
    ]
    stats = Summary()
    cleaned = _clean_node(items, 4, stats)
    assert [(p.text, p.kind) for p in cleaned] == [
        ("● A list entry", "list_item"),
        ("SFS", "repeated_text"),
        ("NOTICE", "text"),
    ]
    assert cleaned[0].bbox == (5, 10, 40, 15)
    assert stats.inputs["standalone bullet pieces removed"] == 2
    assert stats.inputs["bullet markers attached to a list item"] == 1
    assert stats.inputs["repeated OCR copies removed"] == 2
