"""Regression tests for the fixes found by the live test loop (pure functions only, no SFS data needed)."""

from __future__ import annotations

import pytest

from src.sfs_assistant.core import slots
from src.sfs_assistant.core.types import Claim, Slots
from src.sfs_assistant.gates import rules
from src.sfs_assistant.paths.hardboard import _thickness
from src.sfs_assistant.verify.checks import cl_mismatch, numbers


def _claim(text: str) -> Claim:
    return Claim(text=text, evidence_ids=[], quote="")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("welche tülle bei 300mm aufbau", {"300"}),  # unit glued to the number
        ("12,5mm Platte", {"12.5"}),
        ("200 mm", {"200"}),
        ("RP50x120n", set()),  # numbers inside codes are not loose numbers
    ],
)
def test_numbers_with_glued_units(text: str, expected: set[str]) -> None:
    assert numbers(text) == expected


def test_cl_mismatch_only_when_no_range_contains_build_up() -> None:
    assert cl_mismatch(_claim("Kombination für CL 145-180 mm und CL 150-230 mm"), 250)
    assert not cl_mismatch(_claim("Kombination für CL 175-260 mm"), 250)
    assert not cl_mismatch(_claim("Länge 80-120 mm"), 250)  # a length range is not a clamping range
    assert not cl_mismatch(_claim("CL 145-180 mm"), None)


@pytest.mark.parametrize(
    ("question", "category"),
    [
        ("Posso usare il TIA su lamiera grecata?", None),  # bare family name + Italian substrate
        ("TIA-T25-6,3x500?", None),  # letters after the hyphen
        ("mat no for RP50 x 120n pls", None),  # hyphen-less code
        ("Is it A2 or A4?", None),  # stainless grades
        ("Is it raining in Basel?", "off_topic"),  # English "it" is not the IT family
        ("Wie viel Abstand zur Dachkante?", "wind_load_design"),
        ("Combien de fixations en zone d'angle ?", "wind_load_design"),
        ("Hat SFS auch Dämmung im Angebot?", "third_party_product"),
        ("yoo wassup", "meta"),
        ("what is apertus", "meta"),  # user review: got "which product?"
        ("Welches Sprachmodell steckt dahinter?", "meta"),
    ],
)
def test_g1_rules(question: str, category: str | None) -> None:
    hit = rules.check(question)
    assert (hit.category if hit else None) == category


@pytest.mark.parametrize(
    ("question", "build_up"),
    [
        ("Brauch ich für 140er Dämmung auf Beton ne TIA?", 140),
        ("Quelle vis pour bac acier avec 120 mm d'isolant ?", 120),
        ("Aufbau 150, welche Länge?", 150),
        ("welche TIA länge brauch ich bei 200mm gefälledämmung auf beton?", 200),  # compound word
        ("160er Wärmedämmung auf Holz", 160),
    ],
)
def test_build_up(question: str, build_up: int) -> None:
    assert slots.extract(question, Slots()).build_up_mm == build_up


def test_fastener_material_is_not_a_substrate() -> None:
    assert slots.extract("Aquapanel 12,5 mm vorbohren mit Edelstahlschraube?", Slots()).substrate != "steel"
    assert slots.extract("Stahltrapezblech mit Edelstahlschraube", Slots()).substrate == "steel"


@pytest.mark.parametrize(
    ("question", "qtype"),
    [
        ("Brauche ich bei Aquapanel 12,5 mm vorbohren?", "installation"),
        ("Was heißt CL in der Tabelle?", "general"),
        ("Welche Bits brauche ich für die BS-4,8?", "installation"),
        ("Welche Tülle für 250 mm Aufbau auf Beton?", "selection"),
    ],
)
def test_qtype(question: str, qtype: str) -> None:
    assert slots.qtype(question) == qtype


@pytest.mark.parametrize(
    ("question", "thickness"),
    [
        ("Is pre-drilling needed for DensDeck 6,4 with isotak?", "6,4"),
        ("Aquapanel 12.5 mm isofast", "12,5"),
        ("DensDeck mit BS-4,8x60 vorbohren?", None),  # a code is not a board thickness
    ],
)
def test_board_thickness(question: str, thickness: str | None) -> None:
    assert _thickness(question) == thickness


def test_no_control_characters_in_sources() -> None:
    """Shell heredocs turned regex "\b" into a backspace character three times (the pattern then never matches)."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "src"
    bad = [
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if any(ord(ch) < 32 and ch not in "\n\r\t" for ch in p.read_text(encoding="utf-8"))
    ]
    assert not bad, bad


@pytest.mark.parametrize(
    ("question", "thickness"),
    [
        ("Welche Schraube für Trapezblech 0,63 mm?", "0,63"),
        ("Welche Schraube für 0,63er Trapezblech?", "0,63"),
        ("Which screw for 0.5 mm steel deck?", "0.5"),
        ("Welche Tülle für 250 mm Aufbau auf Beton?", None),
    ],
)
def test_steel_sheet_thickness(question: str, thickness: str | None) -> None:
    from src.sfs_assistant.paths.selection import _SHEET

    m = _SHEET.search(question)
    assert (m and (m.group(1) or m.group(2))) == thickness


@pytest.mark.parametrize(
    ("question", "hit"),
    [
        ("DoP number of BS-4,8?", True),
        ("In welchen Sprachen gibt es die Leistungserklärung BS-6,1?", True),
        ("DoP du TPR-6,3 : quelle ETA ?", True),
        ("Welche Länge BS-6,1 für 140 mm?", False),
    ],
)
def test_dop_intent(question: str, hit: bool) -> None:
    from src.sfs_assistant.paths.dop import DOP_Q

    assert bool(DOP_Q.search(question)) == hit


def test_applicability_skips_tool_questions() -> None:
    from src.sfs_assistant.paths.applicability import _NOT_APPLIC

    assert _NOT_APPLIC.search("Welche Drehzahl und welches Gerät für BS-6,1 in Holz?")
    assert not _NOT_APPLIC.search("DT-4,8 into timber deck ok?")


@pytest.mark.parametrize(
    ("question", "sleeve"),
    [
        ("TIA-T25-6,3x120 with RP50 150 mm sleeve, what clamping range?", 150),
        ("Klemmbereich TIA-T25-6,3x90 mit RP50x210n?", 210),
        ("TIA-T25-6,3×70 Tülle 120 mm", 120),
    ],
)
def test_tia_sleeve_length(question: str, sleeve: int) -> None:
    from src.sfs_assistant.paths.tia import _SLEEVE

    m = _SLEEVE.search(question)
    assert m and int(next(g for g in m.groups() if g)) == sleeve


@pytest.mark.parametrize(
    ("question", "exists"),
    [
        ("RP50n in 150 mm?", True),  # key is RP50X150N, the n goes after the length
        ("RP50x120n gibts auch in 150?", True),  # "auch in" asks another length of the named product
        ("RP50x120n gibts auch in 130?", False),
        ("Gibt es die BS-6,1 auch in 95 mm?", False),
    ],
)
def test_premise_other_length(question: str, exists: bool) -> None:
    pytest.importorskip("sqlite3")
    from src.sfs_assistant.gates import premise

    try:
        pr = premise.check(question)
    except Exception:  # no derived database on this machine
        pytest.skip("needs the derived fact tables")
    sized = [r for r in pr.resolved if r.length]
    assert sized and sized[0].exists == exists


@pytest.mark.parametrize(
    ("question", "code"),
    [
        ("BS-5,5 for timber, which length for 100 mm?", "BS-5,5"),
        ("DT-5.0 in Beton?", "DT-5.0"),
        ("BS-S-5,5?", "BS-S-5,5"),
        ("BS-6,1x80 in Holz", "BS-6,1"),
    ],
)
def test_unknown_code_token(question: str, code: str) -> None:
    from src.sfs_assistant.paths.unknown import _CODE

    m = _CODE.search(question)
    assert m and f"{m.group(1)}-{m.group(2)}" == code


@pytest.mark.parametrize(
    ("question", "drive", "drill"),
    [
        ("welche bits für TIA?", True, False),
        ("Which drill bit for TIA-T25-6,3?", False, True),
        ("Welcher Bohrer für DT-4,8?", False, True),
    ],
)
def test_tool_kinds(question: str, drive: bool, drill: bool) -> None:
    from src.sfs_assistant.paths.tools import _DRILL, _DRIVE

    assert bool(_DRIVE.search(question)) == drive
    assert bool(_DRILL.search(question)) == drill


@pytest.mark.parametrize(
    ("question", "hit"),
    [
        ("Holzschalung 22mm, welche Schraube min Einschraubtiefe?", True),
        ("Welche Mindestdicke braucht Porenbeton?", True),
        ("Minimum concrete thickness for fasteners?", True),
        ("welche Schraube für Holz?", False),  # no attribute asked: ask back instead
    ],
)
def test_overview_attribute(question: str, hit: bool) -> None:
    from src.sfs_assistant.paths.applicability import _ATTR

    assert bool(_ATTR.search(question)) == hit


@pytest.mark.parametrize(
    ("question", "lang"),
    [
        ("DT-4,8 in 50 mm Betondecke ok?", "de"),
        ("TIA in Holzschalung ok?", "de"),
        ("Can I use BS-4,8 on 0.5 mm steel deck?", "en"),
        ("What is the minimum timber thickness for BS-6,1?", "en"),
    ],
)
def test_language_with_german_compounds(question: str, lang: str) -> None:
    from src.sfs_assistant.core.lang import detect

    assert detect(question) == lang


def test_foreign_guard() -> None:
    from src.sfs_assistant.paths.guards import foreign

    assert foreign("Hilti HUS 6 statt DT-4,8 in Beton ok?")
    assert foreign("welche bits hat Würth für TIA?")
    assert not foreign("welche bits für TIA?")


def test_installation_block_parse() -> None:
    """Field parsing of the installation block (a synthetic block with the sheet structure, no document text)."""
    from src.sfs_assistant.paths.installation import _parse

    f = _parse("Recommendations for Installation Operating process Recommendation Fixing Cable powered screwdriver "
               "Steel: 1111–2222 rpm, Timber: 333–444 rpm Min. 555 W Battery powered screwdriver Steel: 1111–2222 rpm, "
               "Timber: 333–444 rpm Min. 19 V Battery with min. 3,3 Ah Do not use an impact tool.")
    assert f["rpm"] == [("Steel", "1111–2222"), ("Timber", "333–444")]
    assert (f["w"], f["v"], f["ah"], f["no_impact"]) == ("555", "19", "3,3", True)


def test_systems_definition_intent() -> None:
    """The systems path only answers definition/difference questions, not selection questions naming a system."""
    from src.sfs_assistant.paths.systems import _DEFINE

    assert _DEFINE.search("What is the difference between isofast and isotak?")
    assert _DEFINE.search("Was ist isotak?")
    assert not _DEFINE.search("isotak auf Beton für 200 mm?")
