"""Unit tests for ingest.doc_rules and the page-text helpers. Synthetic paths and fake codes only (no SFS text)."""

from __future__ import annotations

import pytest
from src.sfs_assistant.ingest import doc_rules as dr
from src.sfs_assistant.ingest.build_pages import _printed_numbers, _warranty_template_key, clean_page_text
from src.sfs_assistant.ingest.ids import doc_id_for


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("2023-002", "2023_002"),
        ("005/2020", "2020_005"),
        ("02/2021", "2021_002"),
        ("No. 2015/001", "2015_001"),
        ("FR Info 001_2021 something", "2021_001"),
        ("no id here", None),
    ],
)
def test_norm_memo_id(raw: str, want: str | None) -> None:
    assert dr.norm_memo_id(raw) == want


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("23rd of November 2018", "2018-11-23"),
        ("6st of August 2015", "2015-08-06"),
        ("10th of Oct. 2017", "2017-10-10"),
        ("Date: 14.01.2021", "2021-01-14"),
        ("22. February 2021", "2021-02-22"),
        ("12, May 2023", "2023-05-12"),
        ("3rd Febr. 2022", "2022-02-03"),
        ("valid from 2026-04-14", "2026-04-14"),
        ("nothing", None),
    ],
)
def test_parse_date(text: str, want: str | None) -> None:
    assert dr.parse_date(text) == want


def test_memo_date_prefers_date_label_and_no_line() -> None:
    p1_new = "FR INFO\nTitle\nIssue:\nNo. 001/2099\nDate:\n9th Dec. 2022\nmentions 1st of May 2010 later"
    assert dr.memo_date_from_text(p1_new) == "2022-12-09"
    p1_old = "No. 2016/099\n17th of February 2016\nSee FR Info of 3rd of March 2015"
    assert dr.memo_date_from_text(p1_old) == "2016-02-17"


def test_date_from_filename() -> None:
    assert dr.date_from_filename("Memo_Something_2015_08_06.pdf") == "2015-08-06"
    assert dr.date_from_filename("FM CoC_9999_20220606_XX-1,0.pdf") == "2022-06-06"
    assert dr.date_from_filename("no date.pdf") is None


def test_comma_code() -> None:
    assert dr.comma_code("ZZ-9.9") == "ZZ-9,9"
    assert dr.comma_code("ZZ-9_9") == "ZZ-9,9"
    assert dr.comma_code("QA_QB-C-11x22") == "QA/QB-C-11×22"


def test_classify_main_memo_and_attachment() -> None:
    m = dr.classify("FR Infos/2099/2099_007 Some topic/FR_Info 2099_007 Some topic.pdf")
    assert (m.role, m.family, m.memo_id, m.title, m.memo_topic) == (
        "memo",
        "fr_info",
        "2099_007",
        "FR Info 2099_007",
        "Some topic",
    )
    # memo whose filename starts with the id (no 'FR Info')
    m2 = dr.classify("FR Infos/2099/2099_008_Topic/2099_008_Topic.pdf")
    assert m2.is_main_memo
    a = dr.classify("FR Infos/2099/2099_007 Some topic/Attachments/Flyer ZZ_EN.pdf")
    assert a.role == "attachment" and a.memo_id == "2099_007" and a.title.endswith("(FR Info 2099_007)")
    assert a.doc_id == doc_id_for(a.rel)


def test_classify_folders() -> None:
    cat = dr.classify("Catalogues/DE/Some_Katalog_2099_DE.pdf")
    assert (cat.family, cat.role, cat.lang, cat.title) == ("catalogue", "core", "de", "Flachdach-Katalog 2099")
    ps = dr.classify("Product Sheets/02 Fasteners/ZZ-9.9_Product Sheet_EN_V9.99.pdf")
    assert (ps.family, ps.role, ps.title, ps.version) == ("product_sheet", "core", "Product Sheet ZZ-9,9", "V9.99")
    dop = dr.classify("DoPs/Fasteners/ZZ-9,9_Declaration of Performance.pdf")
    assert (dop.family, dop.role, dop.title) == ("dop", "cert", "DoP ZZ-9,9")
    wd = dr.classify("Warranties/15 Years/Fasteners/WD-15_dt-en_1099_Fastener_ZZ-9_9.pdf")
    assert (wd.family, wd.title, wd.version) == ("warranty", "Warranty ZZ-9,9 (15 years)", "10/2099")
    hb = dr.classify("Hardboard recommendations/2099_01_06 Hardboard pre-drilling recommendations_Acme_Board_en.pdf")
    assert hb.title == "Hardboard pre-drilling recommendations Acme Board" and hb.doc_date == "2099-01-06"
    eta = dr.classify("ETA/ETA 99-1234-v3-2099-01-02.pdf")
    assert (eta.title, eta.version, eta.role) == ("ETA-99/1234 v3", "v3", "cert")


def test_exclusion_rules() -> None:
    assert dr.classify("DISCLAIMER_READ_FIRST.txt").role == "excluded"
    assert dr.classify("FR Images/Product- and system images/New folder/PSI_X.jpg").role == "excluded"
    assert dr.classify("FR Images/Application images/High resolution/AI_X_high.jpg").role == "excluded"
    assert dr.classify("Roof Calculator FM calculations/deck.pdf").role == "excluded"
    third = dr.classify("FR Infos/2099/2099_001 Tools/Makita Documentations/Data sheet.pdf")
    assert third.role == "excluded" and "third-party" in (third.exclude_reason or "")
    # the main memo is never excluded, even if its folder matches an exclusion pattern
    memo = dr.classify("FR Infos/2099/2099_002 Flat Roof Catalogue version 1/FR Info_2099_002.pdf")
    assert memo.role == "memo"
    # low-weight attachment
    assert dr.classify("FR Infos/2099/2099_003 X/Brochure wind uplift facility_en.pdf").role == "low"


def test_inventory_rules_duplicates_and_fm() -> None:
    metas = [
        dr.classify("FR Infos/2099/2099_004 X/FR Info 004_2099 X.pdf"),
        dr.classify("FR Infos/2099/2099_004 X/FR Info 004_2099 X.docx"),
        dr.classify("FR Infos/2099/2099_004 X/clip.transcript.txt"),
        dr.classify("FR Infos/2099/2099_004 X/clip.transcript.srt"),
        dr.classify("FM CoC documents/FM CoC_1234_20100101_ZZ-9,9_QQ1.pdf"),
        dr.classify("FM CoC documents/FM CoC_1234_20200101_RR1_ZZ-9,9.pdf"),
        dr.classify("FM CoC documents/FM CoC_1234_20210101_YY7.pdf"),
    ]
    dr.apply_inventory_rules(metas)
    docx, srt = metas[1], metas[3]
    assert docx.role == "excluded" and srt.role == "excluded"
    assert metas[2].role != "excluded"
    old, new, other = metas[4], metas[5], metas[6]
    assert old.superseded_by == new.doc_id and old.role == "low"
    assert new.superseded_by is None and other.superseded_by is None  # no product overlap -> not superseded


def test_empty_transcript() -> None:
    assert dr.is_empty_transcript("[No spoken narration in this video.]\n")
    assert dr.is_empty_transcript("1\n00:00:00,000 --> 00:00:02,000\n[No spoken narration]\n")
    assert not dr.is_empty_transcript("Hello, this is how you set the tool.")


def test_detect_lang() -> None:
    en = "The fastener is used for the fixing of the membrane and it is not to be used with this tool."
    de = "Der Befestiger ist für die Befestigung der Bahn und wird nicht mit dem Gerät von oben verwendet."
    assert dr.detect_lang(en) == "en"
    assert dr.detect_lang(de) == "de"
    assert dr.detect_lang("ZZ-9,9 100 200") is None


def test_clean_page_text_drops_logo_noise_only() -> None:
    raw = "Header\nT\nE\n \nS\nT\nBody line\n1\n2\n3\n•\nEnd"
    out = clean_page_text(raw).split("\n")
    assert out == ["Header", "Body line", "1", "2", "3", "•", "End"]


def test_printed_numbers_per_page() -> None:
    pages = [f"Title\n{i}\ntext" for i in range(1, 11)]
    printed, off = _printed_numbers(pages)
    assert printed == list(range(1, 11)) and off == 0
    shifted = [f"Title\n{i - 2}\ntext" if i > 2 else "cover" for i in range(1, 11)]
    printed, off = _printed_numbers(shifted)
    assert off == 2 and printed[2:] == list(range(1, 9)) and printed[0] == 1


def test_warranty_template_key_ignores_code_and_hyphenation() -> None:
    a = _warranty_template_key("Warranty for the ZZ-9,9 fasten-\ning component. 10/2099", "Warranty ZZ-9,9 (10 years)")
    b = _warranty_template_key("Warranty for the QQ-1,2 fastening component. 10/2099", "Warranty QQ-1,2 (10 years)")
    c = _warranty_template_key("Different text for the QQ-1,2 sleeve.", "Warranty QQ-1,2 (10 years)")
    assert a == b != c
