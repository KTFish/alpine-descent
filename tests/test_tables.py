"""Unit tests for the table-ingest helpers on synthetic tables (no SFS data)."""

from __future__ import annotations

from src.sfs_assistant.ingest.tables import (
    column_roles,
    fill_down,
    fill_right,
    header_roles,
    join_lines,
    parse_int,
    parse_num,
    row_record,
)
from src.sfs_assistant.ingest.validate import cl_violations, is_matno, looks_truncated


# ---------------------------------------------------------------- fill-down of merged cells
def test_fill_down_replaces_none_but_keeps_empty():
    rows = [
        ["AB-1×10", "10", "8", "", "100", "1000001"],
        ["AB-1×20", "20", None, "", None, "1000002"],
        ["AB-1×30", "30", None, "", "50", "1000003"],
    ]
    out = fill_down(rows)
    assert out[1] == ["AB-1×20", "20", "8", "", "100", "1000002"]
    assert out[2][2] == "8" and out[2][4] == "50"
    assert out[1][3] == ""  # truly empty stays empty


def test_fill_down_first_row_none_stays_none():
    assert fill_down([[None, "x"], [None, None]]) == [[None, "x"], [None, "x"]]


def test_fill_right_header():
    assert fill_right(["Sys A", None, None, "Sys B", None]) == ["Sys A", "Sys A", "Sys A", "Sys B", "Sys B"]


# ---------------------------------------------------------------- PU / number parsing
def test_parse_int_pack_units():
    assert parse_int("2.000") == 2000
    assert parse_int("1 000") == 1000
    assert parse_int("1,500") == 1500
    assert parse_int("250") == 250
    assert parse_int("250*") == 250
    assert parse_int("10/\n100") is None  # ambiguous, kept raw by the caller
    assert parse_int("") is None and parse_int(None) is None
    assert parse_int("–") is None


def test_parse_num():
    assert parse_num("75") == 75.0
    assert parse_num("0,6") == 0.6
    assert parse_num(" 430") == 430.0
    assert parse_num("–") is None


# ---------------------------------------------------------------- material no. truncation detection
def test_matno_format():
    assert is_matno("1234567") and is_matno("123456")
    assert not is_matno("12345") and not is_matno("12345678") and not is_matno("12a4567") and not is_matno(None)


def test_looks_truncated():
    assert looks_truncated("123456", ["1234567"])  # clipped last digit
    assert looks_truncated("12345")  # too short
    assert looks_truncated("")
    assert not looks_truncated("1234567", ["7654321"])
    assert not looks_truncated("1234567")


# ---------------------------------------------------------------- header roles / merged header cells
def test_header_roles_merged_label():
    assert header_roles("PU Material no.") == ["pu", "mat"]
    assert header_roles("Material n") == ["mat"]  # clipped header
    assert header_roles("L\nmm") == ["l"] and header_roles("TL\nmm") == ["tl"]
    assert header_roles("Bezeichnung") == ["code"]
    assert header_roles("CL [mm]\nmax.") == ["cl_max"]


def test_column_roles_spread_over_none_cells():
    hdr = [
        "Product code",
        "Clamping length CL\nmin. max.",
        None,
        "Sleeve length Fastener length PU Material no.",
        None,
        None,
        None,
    ]
    roles = column_roles(hdr)
    assert [r[0] for r in roles] == ["code", "cl_min", "cl_max", "sleeve_len", "fastener_len", "pu", "mat"]


def test_row_record_splits_merged_cell_tokens():
    roles = column_roles(["Product code", "L\nmm", "", "PU Material no."])
    rec = row_record(["AB-1×38", "38", "", "500 1234567"], roles)
    assert rec == {"code": "AB-1×38", "l": "38", "pu": "500", "mat": "1234567"}


def test_join_lines_dehyphenates():
    assert join_lines(["metal plate for non-rigid sur-", "faces and membranes."]) == (
        "metal plate for non-rigid surfaces and membranes."
    )


# ---------------------------------------------------------------- CL monotonic check
def test_cl_monotonic_ok_and_equal_values():
    assert cl_violations([75, 85, 95, 95, 105]) == []


def test_cl_monotonic_detects_drop():
    assert cl_violations([75, 85, 65, 95]) == [2]


def test_cl_monotonic_ignores_missing_and_allows_series_restart():
    assert cl_violations([None, 5, 15, 25, None, 5, 15]) == []
    assert cl_violations([10, 20, 30, 15]) == [3]
