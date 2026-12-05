"""Unit tests for deterministic core pieces. Synthetic inputs only (no SFS documents, no test-set items)."""

from __future__ import annotations

import pytest

from src.sfs_assistant.core import codes, lang, slots
from src.sfs_assistant.core.types import Slots
from src.sfs_assistant.gates import rules
from src.sfs_assistant.verify import checks


@pytest.mark.parametrize(
    "a,b",
    [
        ("XY-6,1×300", "xy 6.1 x 300"),
        ("XY-6,1×300", "XY-6.1x300"),
        ("AB/CD-E-82×40", "AB_CD-E-82x40"),
        ("KLM82x40", "KLM-82×40"),
        ("QR-T25-6,3", "qr t25 6.3"),
    ],
)
def test_key_equivalence(a: str, b: str) -> None:
    assert codes.key(a) == codes.key(b)


def test_split_family_length() -> None:
    assert codes.split(codes.key("XY-6,1×120")) == ("XY6,1", 120)
    assert codes.split(codes.key("QR-T25-6,3")) == ("QRT256,3", None)


def test_resolve_nonexistent_length() -> None:
    ci = codes.CodeIndex()
    ci.extend([("XY-6,1×40", "XY-6,1"), ("XY-6,1×200", "XY-6,1")])
    res = {r.key: r for r in ci.resolve("Gibt es die XY-6,1×260 und die XY 6.1 x 200?")}
    assert res["XY6,1X260"].exists is False and res["XY6,1X260"].family == "XY6,1"
    assert res["XY6,1X200"].exists is True


def test_mat_nos() -> None:
    assert codes.mat_nos("Artikel 1234567 und 7654321, nicht 12345") == ["1234567", "7654321"]


@pytest.mark.parametrize(
    "q,cat",
    [
        ("Wie viel kostet die Schraube XY-6,1?", "commercial"),
        ("What does a box of sleeves cost in EUR?", "commercial"),
        ("Avez-vous le prix de la vis?", "commercial"),
        ("Quanto costa la boccola?", "commercial"),
        ("Gibt es eine Preisliste für Flachdachbefestiger?", "commercial"),
        ("Wie hoch ist der Windsog bei 30 m Gebäudehöhe?", "wind_load_design"),
        ("Liefert SFS auch Dämmplatten?", "third_party_product"),
        ("Who won the football match yesterday?", "off_topic"),
    ],
)
def test_rules_hit(q: str, cat: str) -> None:
    hit = rules.check(q)
    assert hit is not None and hit.category == cat


@pytest.mark.parametrize(
    "q",
    [
        "Welche Tülle passt auf die Schraube XY-4,8 auf Beton?",
        "Muss ich bei einer 15 mm Hartplatte vorbohren?",
        "What is the recommended rpm for setting into timber?",
        "Quelle douille pour une épaisseur de 200 mm?",
    ],
)
def test_rules_pass_technical(q: str) -> None:
    assert rules.check(q) is None


def test_lang_detect() -> None:
    assert lang.detect("Welche Länge brauche ich für Beton?") == "de"
    assert lang.detect("Which sleeve do I need for a concrete deck?") == "en"
    assert lang.detect("Quelle est la longueur de la douille?") == "fr"
    assert lang.detect("Qual è la lunghezza della boccola per il calcestruzzo?") == "it"


def test_slots_buildup_and_substrate() -> None:
    s = slots.extract("Welche Tülle für 180 mm Aufbau auf Holz mit isotak?", Slots())
    assert s.build_up_mm == 180 and s.substrate == "timber" and s.system == "isotak"


def test_numbers_normalisation() -> None:
    assert checks.numbers("VPE 1.500 St., Länge 6,1 mm") == {"1500", "6.1"}
    assert checks.numbers("PU 2,000 pcs, 0.75 mm") == {"2000", "0.75"}


def test_post_render_detects_invented_number() -> None:
    ok, extra = checks.post_render_ok("Die Mat.-Nr. ist 9999999 (Doc, p. 2).", "Doc row: 1111111 | p. 2")
    assert not ok and "9999999" in extra
    ok, _ = checks.post_render_ok("Die Mat.-Nr. ist 1111111 (Doc, p. 2).", "Doc row: 1111111 | p. 2")
    assert ok


def test_resolve_missing_n_suffix() -> None:
    ci = codes.CodeIndex()
    ci.extend([("QS-R-20×230n", "QS-R-20n"), ("QS-R-20×270n", "QS-R-20n")])
    res = ci.resolve("Tülle QS-R-20 x 230, wie viel Stück?")
    assert len(res) == 1 and res[0].exists is True and res[0].key == "QSR20X230N"
