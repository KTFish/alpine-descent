from pathlib import PurePosixPath

from docling_core.types.doc.document import DoclingDocument
from src.ingest.catalogue_columns import row_codes, table_codes
from src.ingest.pdf_tables import TableRows, fill_product_spans, split_catalogue_row, tables_disagree
from src.ingest.phase4 import _table_pieces
from src.ingest.pieces import clean_ocr_text, items_with_headings
from src.ingest.table_headers import with_table_headers


def test_product_merges_propagate_until_own_empty_cell() -> None:
    assert fill_product_spans([["1000", "57"], [None, ""], ["500", None], [None, "75"]]) == [
        ["1000", "57"],
        ["1000", "not stated"],
        ["500", "not stated"],
        ["500", "75"],
    ]


def test_catalogue_split_and_row_disagreement() -> None:
    bbox = (0.0, 0.0, 100.0, 50.0)
    row = split_catalogue_row(["225 FI-R-20×200n", "250", "1234567"])
    assert row == ["225", "FI-R-20×200n", "250", "1234567"]
    correct = [TableRows(bbox, [row], "pdfplumber")]
    shifted = [TableRows(bbox, [["225", "FI-R-20×200n", "1234567", "250"]], "docling")]
    assert tables_disagree(correct, shifted)
    assert not tables_disagree(correct, [])


def test_catalogue_links_use_only_the_printed_product_column() -> None:
    row = "Beschreibung: For IT260 or other tools | Bezeichnung: IF/IG-C-82×40; IRD-82×40"
    assert row_codes(row) == {"IF/IG-C-82×40", "IRD-82×40"}
    full = "Désignation | Description | Code\nIF/IG-C-82×40 | Compatible with IT260 | 1756723"
    assert table_codes(full) == {"IF/IG-C-82×40"}


def test_native_header_and_wingdings_mark_are_serialized_with_row_citation() -> None:
    row_box = (1.0, 15.0, 90.0, 22.0)
    native = TableRows(
        (0, 0, 100, 30),
        [["Bezeichnung", "Beton", "Seite"], ["TI-6,3", "\uf06c", "98"]],
        "pdfplumber",
        header_rows=1,
        row_bboxes=(row_box,),
    )
    full, row = _table_pieces(12, 1, native)
    assert "\uf06c" not in full.text
    assert row.text == "Bezeichnung: TI-6,3 | Beton: ● | Seite: 98"
    assert row.bbox == row_box


def test_dop_performance_uses_printed_nested_headers() -> None:
    original = TableRows(
        (0, 0, 100, 50),
        [
            ["1.", "Product identifier", "BS-6,1"],
            ["7.", "Declared performance", "Declared performance"],
            ["not stated", "Essential characteristics", "Performance"],
            ["not stated", "Resistance to unwinding", "Pass"],
        ],
        "docling",
    )
    form, performance = with_table_headers(original, declaration=True)
    assert "Declaration field: Product identifier" in _table_pieces(3, 1, form)[1].text
    assert (
        "Declared performance / Essential characteristics: Resistance to unwinding"
        in _table_pieces(3, 2, performance)[1].text
    )


def test_peer_header_aligns_to_selected_body_columns() -> None:
    box = (0, 0, 100, 50)
    body = [["20", "1111111"], ["30", "1111112"], ["40", "1111113"]]
    native = TableRows(box, body, "pdfplumber")
    peer = TableRows(
        box,
        [["Length", "Description", "Article no."], *[[left, "same", right] for left, right in body]],
        "docling",
        header_rows=1,
    )
    [selected] = with_table_headers(native, peers=(peer,))
    assert selected.rows[0] == ["Length", "Article no."]
    assert selected.rows[1:] == body
    assert selected.read_by == "pdfplumber"


def test_cjk_cleanup_requires_ocr_and_list_boundaries() -> None:
    chars = {"大", "中"}
    assert clean_ocr_text("大 Load 中 verified 大", list_item=True, ocr_characters=chars) == (
        "* Load 中 verified *",
        2,
        ["U+4E2D"],
    )
    assert clean_ocr_text("大 Load", list_item=False, ocr_characters=chars) == ("大 Load", 0, ["U+5927"])
    assert clean_ocr_text("大 Load", list_item=True, ocr_characters=set()) == ("大 Load", 0, [])


def test_heading_path_uses_reviewed_parents_for_flat_fr_info_headings() -> None:
    document = DoclingDocument(name="sample")
    picture = document.add_picture()
    for title in ("Old definition (SFS)", "Seam fastening"):
        document.add_heading(text=title, level=1, parent=picture)
    for title in ("New definition (SFS and Guardian)", "Seam fastening"):
        document.add_heading(text=title, level=1)
    source = PurePosixPath("FR Infos/2024/2024-003 Example/FR_Info 2024-003_Example.pdf")

    assert [path for _, path in items_with_headings(document, source)] == [
        ("Old definition (SFS)",),
        ("Old definition (SFS)", "Seam fastening"),
        ("New definition (SFS and Guardian)",),
        ("New definition (SFS and Guardian)", "Seam fastening"),
    ]
