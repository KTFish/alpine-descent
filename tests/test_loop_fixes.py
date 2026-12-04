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
