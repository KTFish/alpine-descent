from src.common.codes import CodeMatcher
from src.ingest.facts_v3 import _cat_groups
from src.ingest.index_v3 import _glyphs, _product_links, _sections, normalized


def test_normalize_fact_text_without_collapsing_kind() -> None:
    assert normalized("  Ｔest \n  value ") == normalized("test value")


def test_section_repeats_across_consecutive_pages_but_can_restart() -> None:
    entries = [
        {"piece_id": str(i), "doc_id": "doc", "page": page, "kind": kind, "heading": heading, "text": ""}
        for i, (page, kind, heading) in enumerate(
            [
                (1, "heading", "Setup"),
                (1, "paragraph", "Setup"),
                (2, "heading", "Setup"),
                (2, "table_row", "Setup"),
                (2, "heading", "Setup"),
                (2, "paragraph", "Setup"),
                (4, "paragraph", "Setup"),
            ]
        )
    ]
    sections = _sections(entries)
    assert len({sections[str(i)] for i in range(4)}) == 1
    assert sections["4"] == sections["5"] != sections["3"]
    assert sections["6"] != sections["5"]


def test_link_cell_and_font_disambiguation() -> None:
    matcher = CodeMatcher(["AB-20"])
    assert _product_links("Column 1", "AB-20 AB-25", matcher) == ["AB-20", "AB-25"]
    assert _glyphs("\uf03c \uf03d", "Catalogues/FR") == "● ●"
    assert _glyphs("\uf03c \uf03d", "Other") == "< ="


def test_catalogue_article_stays_with_original_column_group() -> None:
    groups = _cat_groups(
        {
            "Bezeichnung (column 1)": "AB-20",
            "VPE [St.] (column 2)": "50",
            "Art.-Nr.": "1111111",
            "Bezeichnung (column 4)": "BT-14",
            "VPE [St.] (column 5)": "100",
        }
    )
    assert groups[""] == {"code": "AB-20", "pu": "50", "art": "1111111"}
    assert groups["Bezeichnung (column 4)"] == {"code": "BT-14", "pu": "100"}
