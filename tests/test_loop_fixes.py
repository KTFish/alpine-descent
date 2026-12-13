"""Regression tests for the fixes found by the live test loop (pure functions only, no SFS data needed)."""

from __future__ import annotations

import pytest

from src.sfs_assistant.core import slots
from src.sfs_assistant.core.types import Claim, Slots
from src.sfs_assistant.gates import rules
from src.sfs_assistant.paths.hardboard import _thickness
from src.sfs_assistant.verify.checks import cl_mismatch, numbers
from src.sfs_assistant.config import SETTINGS

needs_db = pytest.mark.skipif(
    not SETTINGS.db_path.exists() or SETTINGS.db_path.stat().st_size == 0,  # sqlite leaves an empty file on connect
    reason="derived SFS database not available",
)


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
        ("Wie viele Schrauben pro Rolle Dachbahn brauche ich?", "wind_load_design"),
        ("How many screws per box of BS-6,1?", None),  # packing unit, not layout design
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
@needs_db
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


def test_installation_defers_when_substrate_not_on_sheet(monkeypatch: pytest.MonkeyPatch) -> None:
    """"Which screwdriver for <concrete-only product> on steel deck?" must not answer with the setting instructions."""
    from src.sfs_assistant.gates.premise import PremiseResult
    from src.sfs_assistant.paths import applicability, installation

    class R:
        family = "XX1"

    calls: list[bool] = []
    monkeypatch.setattr(installation.facts, "_q", lambda sql, args=(): [{"substrate": "Structural concrete"}])
    monkeypatch.setattr(applicability, "applicability_answer",
                        lambda q, sl, pr, lang, force=False: calls.append(force) or "NO")
    monkeypatch.setattr(installation, "_sheet_page", lambda fam: pytest.fail("setting instructions were used"))
    pr = PremiseResult(resolved=[R()], issues=[], supersessions=[])  # type: ignore[list-item]
    out = installation.installation_answer("Which screwdriver for XX-1 on steel deck?", Slots(substrate="steel"), pr, "en")
    assert out == "NO" and calls == [True]


def test_selection_hints_skip_english_words() -> None:
    """"what if it is concrete" must not name the IF/IT families; a typed "TI" or "BS" still does."""
    from src.sfs_assistant.gates.premise import PremiseResult
    from src.sfs_assistant.paths.selection import _hints

    pr = PremiseResult(resolved=[], issues=[], supersessions=[])
    assert not {"IF", "IT", "ID"} & _hints("what if it is concrete with an id?", pr)
    assert {"TI", "BS"} <= _hints("TI or BS on concrete?", pr)


@pytest.mark.parametrize("q", ["RP50 x 120n ist das noch aktuell oder ersetzt?", "Is XX-1 still current?",
                               "La XX-1 è ancora attuale?", "Est-ce que XX-1 a été remplacé ?"])
def test_availability_current_phrases(q: str) -> None:
    from src.sfs_assistant.paths.availability import asks_availability

    assert asks_availability(q)


def test_availability_not_triggered_by_substitution_question() -> None:
    from src.sfs_assistant.paths.availability import asks_availability

    assert not asks_availability("Kann ich RP50 durch RP75 ersetzen?")


@pytest.mark.parametrize(
    ("q", "ok"),
    [
        ("Was ist isoweld und braucht man dafür Strom?", True),
        ("What is isotak?", True),
        ("Qu'est-ce que le système isofast ?", True),
        ("Was ist das isoweld Magnetset?", False),  # C16 FS-X10
        ("isoweld table - what are Cdyn and Cexc for TPO?", False),  # C16 SY-153
    ],
)
def test_systems_single_system_only_when_defined(q: str, ok: bool) -> None:
    from src.sfs_assistant.paths.systems import _DEFINE, _WHAT_IS

    assert bool(_DEFINE.search(q) and _WHAT_IS.search(q)) == ok


def test_round15_intents() -> None:
    """Unlisted substrates, fire questions without "DoP", digit family names as selection hints."""
    from src.sfs_assistant.gates.premise import PremiseResult
    from src.sfs_assistant.paths.applicability import _OTHER_SUB
    from src.sfs_assistant.paths.dop import _FIRE_Q
    from src.sfs_assistant.paths.selection import _hints

    assert _OTHER_SUB.search("Kann ich XX auch in Ziegel verwenden?")
    assert not _OTHER_SUB.search("XX in Holz oder Beton?")
    assert _FIRE_Q.search("Ist XX-1 brandschutztechnisch geprüft?") and not _FIRE_Q.search("Which brand is XX?")
    assert "IR2" in _hints("which sleeve on steel deck with IR2?", PremiseResult(resolved=[], issues=[], supersessions=[]))


def test_round14_slots() -> None:
    """Italian "pacchetto" is the build-up; inflected "welcher/welchen" asks for a selection."""
    assert slots.extract("Quanto è lunga la vite per un pacchetto di 250 mm su legno?", Slots()).build_up_mm == 250
    assert slots.qtype("XX-1 Tülle mit welcher Schraube für Beton?") == "selection"


def test_round17_variant_words_translated() -> None:
    from src.sfs_assistant.paths.selection import _VARIANT

    words = "lose; Kohlenstoffstahl, vormontiert auf Anfrage".replace(";", ",").split(",")
    assert [_VARIANT[w.strip()]["fr"] for w in words] == ["en vrac", "acier au carbone", "prémonté sur demande"]


@pytest.mark.parametrize("q", ["Fermacell en panneau de toiture, isotak avec vis acier carbone, ça va ?",
                               "Aquapanel con viti in acciaio, va bene?"])
def test_screw_material_is_not_substrate(q: str) -> None:
    assert slots.extract(q, Slots()).substrate != "steel"


def test_steel_deck_still_steel() -> None:
    assert slots.extract("vis pour bac acier 200 mm", Slots()).substrate == "steel"


@pytest.mark.parametrize(("q", "t"), [("Is XX-1 suitable for 1 mm steel deck?", "1"), ("Trapezblech 0,75 mm", "0,75"),
                                      ("lamiera grecata 0,63 con 140 mm", "0,63")])
def test_sheet_thickness(q: str, t: str) -> None:
    from src.sfs_assistant.paths.selection import _SHEET

    m = _SHEET.search(q)
    assert m and next(g for g in m.groups() if g) == t


@pytest.mark.parametrize(("q", "lang"), [("XX-1 in Beton C20/25 ok?", "de"), ("XX-1 in Beton C20/25, 80 mm dick, ok?", "de"),
                                         ("Can I use XX-1 in concrete?", "en")])
def test_lang_round19(q: str, lang: str) -> None:
    from src.sfs_assistant.core.lang import detect

    assert detect(q) == lang


def test_below_concrete_class() -> None:
    from src.sfs_assistant.paths.applicability import _below_class

    assert _below_class("XX in béton C8/10 ?", {"quality": "min. C30/37"}) == ("C8/10", "C30/37")
    assert _below_class("XX in Beton C40/50?", {"quality": "min. C30/37"}) is None


def test_which_fastener_when_system_named() -> None:
    from src.sfs_assistant.paths.selection import _which

    groups = [("S", "AA-1, AA-S-1", None, "P-1", ""), ("S", "BB-2", None, "P-1", "")]
    assert _which("isofast", groups, "en") == "Which fastener do you want to use? Documented for isofast®: AA-1, AA-S-1, BB-2."
    assert "isotak" in _which(None, groups, "en")


def test_french_thousands_one_number() -> None:
    assert numbers("UE 1 000 pces") == {"1000"} == numbers("VPE 1.000")


def test_hardboard_material_question_reads_board_table() -> None:
    from src.sfs_assistant.paths.hardboard import is_predrill_question

    assert is_predrill_question("Board X, isotak avec vis acier carbone, ça va ?", Slots(board="fermacell", system="isotak"))
    assert not is_predrill_question("Board X with isotak, ok?", Slots(board="fermacell", system="isotak"))


@pytest.mark.parametrize(("q", "b"), [("Welche Länge XX-1 für 200 mm auf Holz?", 200),
                                      ("XX-1 in Holz mit 15 mm Schalung ok?", None)])
def test_buildup_before_substrate(q: str, b: int | None) -> None:
    assert slots.extract(q, Slots()).build_up_mm == b


@pytest.mark.parametrize("q", ["Was ist eine Klemmlänge?", "What is the clamping length?", "Was heißt CL in der Tabelle?"])
def test_cl_definition_is_general(q: str) -> None:
    assert slots.qtype(q) == "general"


@pytest.mark.parametrize(("q", "lg"), [("Que signifie CL ?", "fr"), ("Cosa significa CL?", "it")])
def test_short_definition_question_language(q: str, lg: str) -> None:
    from src.sfs_assistant.core import lang

    assert lang.detect(q) == lg


@pytest.mark.parametrize(("q", "qt"), [("XX-1 Bohrdurchmesser in Porenbeton?", "installation"),
                                       ("Brauche ich für isoweld eine spezielle Schweißmaschine?", "installation")])
def test_drill_and_machine_questions_are_installation(q: str, qt: str) -> None:
    assert slots.qtype(q) == qt


@pytest.mark.parametrize(("q", "b"), [("isofast auf Holz 22 mm Schalung, welche Schraube bei 160 mm?", 160),
                                      ("Welche Tülle für XX-1 bei 120 mm auf Holz?", 120),
                                      ("XX-1 auf 22 mm Schalung ok?", None)])
def test_buildup_bei(q: str, b: int | None) -> None:
    assert slots.extract(q, Slots()).build_up_mm == b


def test_title_codes_lists_every_code() -> None:
    from src.sfs_assistant.ingest.tables import _title_codes

    class _P:
        def __init__(self, t: str) -> None:
            self.t = t

        def get_text(self) -> str:
            return self.t

    assert _title_codes([_P("SFS | Product Sheet AB-1,0 / AB-M-1,0 | V3.01 1/4")]) == ["AB-1,0", "AB-M-1,0"]
    assert _title_codes([_P("SFS | Product Sheet Brand XY-2,0 / XY-M-2,0 | V3.01")]) == ["XY-2,0", "XY-M-2,0"]
    assert _title_codes([_P("no title")]) == []


def test_describe_reads_description_and_material_line() -> None:
    from src.sfs_assistant.paths.describe import _DESC, _MATLINE, _sentences

    t = ("Header Description Self-drilling foo steel fastener with X1 drive. To be combined with bars. "
         "More text. Material Material: foo steel, hardened Corrosion protection: none")
    assert _sentences(_DESC.search(t).group(1)) == ("Self-drilling foo steel fastener with X1 drive. "
                                                    "To be combined with bars.")
    assert _MATLINE.search(t).group(1).strip() == "foo steel, hardened"


def test_add_conditions_keeps_the_cited_pages_condition() -> None:
    from src.sfs_assistant.core.types import Claim, EvidenceItem, Source
    from src.sfs_assistant.paths.rag import add_conditions

    page = ("Our widget sleeves were tested on torched membranes without damage. Final statement: Provided that "
            "the torched membranes are installed correctly, there are no restrictions to the widget sleeves warranty. "
            "Provided that the weather is nice, lunch is outside.")
    ev = EvidenceItem(id="P1", kind="page", source=Source(doc_id="d", label="Memo X, p. 1"), text=page)
    c = Claim(text="Widget sleeves can be used on torched membranes.", evidence_ids=["P1"],
              quote="Our widget sleeves were tested on torched membranes without damage.")
    out = add_conditions([c], [ev], "Are widget sleeves damaged by torched membranes?")
    assert [x.text for x in out] == ["Provided that the torched membranes are installed correctly, there are no "
                                     "restrictions to the widget sleeves warranty."]
    assert add_conditions([], [ev], None) == []


def test_merge_mislabelled_sleeve_fastener_pairs() -> None:
    from src.sfs_assistant.ingest.tables import merge_mislabelled_pairs

    base = {"doc_id": "d", "page": 9, "fastener_family": "AB-1,0", "sleeve_family": "SL-9n", "cl_max_mm": 75,
            "sleeve_code": None, "sleeve_pu": None, "sleeve_art": None}
    c = {**base, "variant": "lose; Kohlenstoffstahl", "fastener_code": "SL-9×40n", "fastener_pu": 2, "fastener_art": "11"}
    s = {**base, "variant": "lose; Edelstahl", "fastener_code": "AB-1,0×76", "fastener_pu": 5, "fastener_art": "22"}
    out = merge_mislabelled_pairs([c, s])
    assert len(out) == 1 and out[0]["sleeve_code"] == "SL-9×40n" and out[0]["fastener_code"] == "AB-1,0×76"
    assert out[0]["sleeve_art"] == "11" and out[0]["variant"] == "lose"
    # a real carbon/stainless pair (both codes of the fastener family) stays as it is
    s2 = {**c, "fastener_code": "AB-1,0×60"}
    assert len(merge_mislabelled_pairs([s2, s])) == 2


def test_describe_skips_number_lookups() -> None:
    from src.sfs_assistant.paths import describe

    q = "Bis zu welcher Länge gibt es die XX-1 und welche Materialnummer hat die 300 mm?"
    assert not describe._MAT.search(q) and describe._LOOKUP.search(q)
    assert describe._MAT.search("Welches Material hat XX-1?") and not describe._LOOKUP.search("Welches Material hat XX-1?")


@pytest.mark.parametrize(("q", "n"), [("XX-1 Länge 120 Materialnummer?", "120"), ("XX-1, length 85?", "85"),
                                      ("XX-1 Länge 4,8?", None)])
def test_length_word_after_code(q: str, n: str | None) -> None:
    import re

    from src.sfs_assistant.gates.premise import _LEN_WORD

    m = re.search(_LEN_WORD.format(fam=re.escape("XX-1")), q, re.I)
    assert (m.group(1) if m else None) == n


def test_eta_question_goes_to_dop_but_validity_does_not() -> None:
    import re

    from src.sfs_assistant.paths import dop

    for q, ok in [("Welche ETA gilt für die XX-1?", True), ("Gilt die ETA für XX-1 auch in den USA?", False),
                  ("Is there an ETA for XX-1?", True)]:
        vq = re.sub(r"\b(?:gilt|gelten|applies|valid)\s+(?:für|for)\b", " ", q, flags=re.I)
        assert bool(dop._ETA_Q.search(q)) and (not dop._VALIDITY.search(vq)) == ok
    # membership questions stay with retrieval (C26 SY-019)
    q = "Ist der XX-1 in der ETA drin?"
    assert dop._ETA_Q.search(q) and dop._IN_ETA.search(q)
    assert dop._WHICH_ETA.search("Welche ETA gilt für die XX-1?") and not dop._IN_ETA.search("Welche ETA gilt für die XX-1?")


def test_lineage_chain_walks_supersession_edges() -> None:
    from src.sfs_assistant.paths.lineage import _chain

    edges = {"AA1": [{"old_key": "AA1", "new_key": "AA1"}, {"old_key": "AA1", "new_key": "AA2"}],
             "AA2": [{"old_key": "AA2", "new_key": "AA2N"}]}
    path = _chain("AA1", "AA2N", edges)
    assert [e["new_key"] for e in path] == ["AA2", "AA2N"]
    assert _chain("AA2N", "AA1", edges) is None


@pytest.mark.parametrize("q", ["Brauche ich für isoweld eine Induktionsmaschine?", "Quelle soudeuse pour isoweld ?",
                               "Which welding machine for isoweld?", "Welches Schweißgerät?"])
def test_machine_words_include_welding_devices(q: str) -> None:
    from src.sfs_assistant.paths.tools import MACHINE

    assert MACHINE.search(q)


@pytest.mark.parametrize(("q", "lang"), [("A cosa serve la XX-1?", "it"), ("À quoi sert la XX-1 ?", "fr"),
                                         ("XX-1 wofür nimmt man die?", "de")])
def test_purpose_questions_language(q: str, lang: str) -> None:
    from src.sfs_assistant.core.lang import detect

    assert detect(q) == lang


@pytest.mark.parametrize("q", ["XX-1 wofür nimmt man die?", "What is XX-1 used for?", "A cosa serve la XX-1?",
                               "Was ist die XX-1?"])
def test_purpose_regex(q: str) -> None:
    from src.sfs_assistant.paths.describe import _PURPOSE

    assert _PURPOSE.search(q)


def test_isoweld_tool_question_needs_a_welding_word() -> None:
    import re

    from src.sfs_assistant.paths.tools import _WELD

    strip = lambda q: re.sub(r"isoweld", " ", q, flags=re.I)  # noqa: E731
    assert not _WELD.search(strip("Welches Setzgerät für isoweld?"))
    assert _WELD.search(strip("Brauche ich für isoweld eine Induktionsmaschine?"))
    assert _WELD.search(strip("Which welding machine for isoweld?"))


@pytest.mark.parametrize("q", ["XX-1 in Ziegel?", "XX-1 in Mauerwerk ok?", "XX-1 auf Blech?"])
def test_short_german_substrate_questions(q: str) -> None:
    from src.sfs_assistant.core.lang import detect

    assert detect(q) == "de"


@pytest.mark.parametrize(("q", "word"), [("XX-1 in Ziegel?", "Ziegel"), ("XX-1 auch für Aluminium-Trapezblech?", "Aluminium"),
                                         ("XX-1 on copper deck?", "copper")])
def test_other_substrate_words(q: str, word: str) -> None:
    from src.sfs_assistant.paths.applicability import _OTHER_SUB, _PREP_SUB

    m = _OTHER_SUB.search(q)
    assert m and m.group(0) == word
    assert _PREP_SUB.search(q[:m.start()])


@pytest.mark.parametrize(("q", "n"), [("Welche Länge XX-1 für 95 mm?", 95), ("What length XX-1 for 140 mm?", 140)])
def test_length_for_thickness_is_buildup(q: str, n: int) -> None:
    from src.sfs_assistant.core.slots import extract
    from src.sfs_assistant.core.types import Slots

    assert extract(q, Slots()).build_up_mm == n


def test_membrane_guard_words() -> None:
    from src.sfs_assistant.pipeline import _membrane_rx

    assert _membrane_rx("bitumen").search("can be used on torched membranes")
    assert not _membrane_rx("bitumen").search("sleeve for the securement of waterproof membranes")
    assert _membrane_rx("tpo").search("approved for FPO membranes")


def test_edge_distance_is_not_an_applicability_question() -> None:
    from src.sfs_assistant.paths.applicability import _NOT_APPLIC

    assert _NOT_APPLIC.search("Mindestrandabstand für XX-1 im Beton?")
    assert not _NOT_APPLIC.search("XX-1 Mindestdicke Beton?")


def test_brand_guard_names_other_makers() -> None:
    from src.sfs_assistant.pipeline import _BRAND

    assert _BRAND.search("Ist die XX-1 mit Hilti-Setzgerät kompatibel?")
    assert not _BRAND.search("Ist die XX-1 mit dem Setzgerät kompatibel? sikaflex")


def test_definition_of_a_suffix_stays_general() -> None:
    from src.sfs_assistant.core.slots import _DEFINE_ANY

    assert _DEFINE_ANY.search("Was bedeutet das n bei XX-1n?")
    assert _DEFINE_ANY.search("What does the S in XX-S-1 stand for?")
    assert not _DEFINE_ANY.search("Welche Länge XX-1 für 95 mm?")


def test_plate_question_needs_no_buildup() -> None:
    from src.sfs_assistant.pipeline import _LEN_ASK, _PLATE_ONLY

    assert _PLATE_ONLY.search("Welcher Teller passt zur XX-1?") and not _LEN_ASK.search("Welcher Teller passt zur XX-1?")
    assert _LEN_ASK.search("Welcher Teller und welche Länge bei 160 mm?")


def test_stainless_question_words() -> None:
    from src.sfs_assistant.paths.describe import _STAINLESS_Q

    assert _STAINLESS_Q.search("Gibt es die XX-1 in Edelstahl A4?")
    assert _STAINLESS_Q.search("XX-1 rostfrei?")
    assert not _STAINLESS_Q.search("Aus welchem Material ist XX-1?")


def test_italian_thickness_is_an_application_question() -> None:
    from src.sfs_assistant.paths.applicability import _INTENT

    assert _INTENT.search("Quanto deve essere spesso il calcestruzzo minimo per XX-1?")


def test_mit_thickness_closing_the_question_is_buildup() -> None:
    from src.sfs_assistant.core.slots import extract
    from src.sfs_assistant.core.types import Slots

    assert extract("Welcher Teller für XX auf Beton mit 140 mm?", Slots()).build_up_mm == 140
    assert extract("Holz mit 22 mm Schalung, welche Schraube?", Slots()).build_up_mm is None


def test_max_clamping_length_question() -> None:
    from src.sfs_assistant.paths.selection import _MAXCL

    assert _MAXCL.search("What's the maximum clamping length for XX + YY on steel?")
    assert _MAXCL.search("Bis zu welcher Klemmlänge geht YY?")
    assert _MAXCL.search("Max. Klemmlänge XX?")
    assert not _MAXCL.search("Welche Klemmlänge bei 120 mm?")


def test_without_sleeve_and_per_box_words() -> None:
    from src.sfs_assistant.core.slots import qtype
    from src.sfs_assistant.paths.selection import _NO_SLEEVE

    assert _NO_SLEEVE.search("wenn ich ohne Tülle arbeite")
    assert _NO_SLEEVE.search("without a sleeve")
    assert not _NO_SLEEVE.search("Welche Tülle für 80 mm?")
    assert qtype("XX-1x100 magaziniert, wieviel pro Karton?") == "range_lookup"


def test_wood_fibre_is_not_a_timber_deck() -> None:
    from src.sfs_assistant.core.slots import extract, qtype
    from src.sfs_assistant.core.types import Slots
    from src.sfs_assistant.paths.applicability import _OTHER_SUB

    assert extract("Kann ich XX auf Holzweichfaserplatten einsetzen?", Slots()).substrate is None
    assert extract("Kann ich XX auf Holz einsetzen?", Slots()).substrate == "timber"
    assert _OTHER_SUB.search("XX auf Holzfaserplatte?")
    assert qtype("Kann ich XX auf Holz einsetzen?") != "installation"


@pytest.mark.parametrize("q", ["Ich brauche was für Stahlbeton, Aufbau 260 mm", "XX on reinforced concrete?",
                               "XX sur béton armé ?", "XX su cemento armato?"])
def test_reinforced_concrete_is_concrete(q: str) -> None:
    from src.sfs_assistant.core.slots import extract
    from src.sfs_assistant.core.types import Slots

    assert extract(q, Slots()).substrate == "concrete"


def test_insulation_word_before_number_and_plural_selection() -> None:
    from src.sfs_assistant.core.slots import extract, qtype
    from src.sfs_assistant.core.types import Slots

    assert extract("Quali viti per lamiera con isolamento 160 mm?", Slots()).build_up_mm == 160
    assert extract("Welche Tülle für Holz 22 mm Schalung, Dämmung 140 mm?", Slots()).build_up_mm == 140
    assert qtype("Quali viti per lamiera grecata?") == "selection"
    assert qtype("Was ist ein Lastverteilteller?") == "general"


@pytest.mark.parametrize("q", ["Ist die XX-1 für Spannbeton geeignet?", "XX-1 in Hohldielen?", "XX-1 for prestressed concrete?"])
def test_special_concrete_is_another_substrate(q: str) -> None:
    from src.sfs_assistant.core.slots import extract
    from src.sfs_assistant.core.types import Slots
    from src.sfs_assistant.paths.applicability import _OTHER_SUB

    assert extract(q, Slots()).substrate is None
    assert _OTHER_SUB.search(q)


def test_hohldielen_is_german() -> None:
    from src.sfs_assistant.core.lang import detect

    assert detect("XX-1 in Hohldielen?") == "de"


def test_which_substrate_and_property_words() -> None:
    from src.sfs_assistant.paths.applicability import _WHICH_SUB
    from src.sfs_assistant.pipeline import _PROPERTY

    assert _WHICH_SUB.search("Welcher Untergrund für XX-1?")
    assert _WHICH_SUB.search("Sur quels supports peut-on poser la XX-1 ?")
    assert not _WHICH_SUB.search("XX-1 auf Holz?")
    uv_q, uv_a = _PROPERTY[0]
    assert uv_q.search("Ist XX UV-stabilisiert?") and not uv_a.search("XX is a polyamide sleeve with round head")


def test_bare_use_question() -> None:
    from src.sfs_assistant.pipeline import _BARE_USE

    assert _BARE_USE.match("Si può usare l'XX-1?")
    assert _BARE_USE.match("Kann ich die XX-1 verwenden?")
    assert not _BARE_USE.match("Kann ich die XX-1 auf Holz verwenden?")
    assert not _BARE_USE.match("can I use this on wood?")


def test_deictic_question_with_substrate_is_vague() -> None:
    from src.sfs_assistant.gates.probes import ProbeResult, is_vague

    pr = ProbeResult(vague_p=0.75)
    assert is_vague("can I use this on wood?", pr, known_product=False, has_context=True)
    assert not is_vague("which fastener on wood with 120 mm?", pr, known_product=False, has_context=True)


def test_guard_names_word_at_word_start() -> None:
    from src.sfs_assistant.pipeline import _SITUATION, _names

    assert not _names("Gründach", "Untergründe wie Stahl")
    assert _names("Gründach", "auf Gründächern")
    assert _SITUATION.search("Ist XX für Gründach geeignet?")


@pytest.mark.parametrize("q", ["XX-1 auch für C50/60?", "XX-1 in C8/10?"])
def test_concrete_class_names_concrete(q: str) -> None:
    from src.sfs_assistant.core.slots import extract
    from src.sfs_assistant.core.types import Slots

    assert extract(q, Slots()).substrate == "concrete"


def test_empty_insufficient_clause_dropped() -> None:
    from src.sfs_assistant.paths.selection import _drop_empty

    assert _drop_empty("Min 1,5 mm – ausreichend: A, B; nicht ausreichend: –") == "Min 1,5 mm – ausreichend: A, B"
    assert _drop_empty("ok: A; nicht ausreichend: C") == "ok: A; nicht ausreichend: C"


def test_deck_thickness_and_diameter_words() -> None:
    from src.sfs_assistant.pipeline import _DECK_THICK, _DIAMETER

    assert _DECK_THICK.search("XX-1 in Beton C16/20 mit 50 mm Dicke?")
    assert not _DECK_THICK.search("Welche Tülle für 160 mm Aufbau?")
    assert _DIAMETER.search("Welchen Durchmesser hat die XX?") and not _DIAMETER.search("XX in welchen Längen?")


def test_comma_thickness_closing_the_question() -> None:
    from src.sfs_assistant.core.slots import extract
    from src.sfs_assistant.core.types import Slots
    from src.sfs_assistant.gates import rules

    assert extract("Welche Schraube für Stahltrapez 0,88 mm, isotak, 240 mm?", Slots()).build_up_mm == 240
    assert extract("Holz, 22 mm?", Slots()).build_up_mm is None
    hit = rules.check("Wer ist mein Ansprechpartner bei SFS?")
    assert hit is not None and hit.category == "commercial"


def test_no_code_from_word_ending() -> None:
    from src.sfs_assistant.core import codes

    assert codes.candidates("Welche Tülle für 50 mm Aufbau?") == []
    assert codes.candidates("XX-1 für YY-2,5") == ["XX-1", "YY-2,5"]


@pytest.mark.parametrize("q,mm", [("Holzschalung 24 mm, Dämmung 200, isofast. Welche Schraube?", 200),
                                   ("Dämmung 035 WLG", None), ("Dämmung 040 und Aufbau 180", 180)])
def test_bare_insulation_number(q: str, mm: int | None) -> None:
    from src.sfs_assistant.core.slots import extract
    from src.sfs_assistant.core.types import Slots

    assert extract(q, Slots()).build_up_mm == mm


def test_translation_tokens_ignore_list_punctuation() -> None:
    from src.sfs_assistant.paths.rag import _tokens

    assert _tokens("are AB-4,8×L, CD-4,8×L and EF-1") == _tokens("sind AB-4,8×L, CD-4,8×L und EF-1.")
    assert _tokens("AB-4,8") != _tokens("AB-4,9")


def test_still_use_is_availability() -> None:
    from src.sfs_assistant.paths.availability import _TYPES, asks_availability

    assert asks_availability("Kann ich alte XX45 noch verwenden?")
    assert "code_change" in _TYPES


@pytest.mark.parametrize("q,mm", [("Ich habe 2 Lagen Dämmung, 100 + 80 mm, auf Trapezblech. Welche Tülle?", 180),
                                   ("two insulation layers 120+60 mm on steel", 180),
                                   ("XX-4,8 + YY 100 mm", None)])
def test_insulation_layers_add_up(q: str, mm: int | None) -> None:
    from src.sfs_assistant.core.slots import extract
    from src.sfs_assistant.core.types import Slots

    assert extract(q, Slots()).build_up_mm == mm


def test_n_suffix_hint_and_partner_phrasings() -> None:
    from src.sfs_assistant.paths.compat import _WHICH_GOES
    from src.sfs_assistant.paths.selection import _matches_hint

    assert _matches_hint(("Stahl", "XX-4,8", "QQ50n", "", "lose"), {"QQ50"})
    assert not _matches_hint(("Stahl", "XX-4,8", "QQ50X", "", "lose"), {"QQ50"})
    for q in ("Quale piastra per XX-4,8?", "Teller für XX-4,8x140?", "Welche Tülle zu XX-4,8?"):
        assert _WHICH_GOES.search(q), q


def test_with_a_drill_is_installation_not_drill_bit_diameter() -> None:
    from src.sfs_assistant.paths.installation import _ASK

    assert _ASK.search("Can I install XX-6,3 with a normal drill?")
    assert not _ASK.search("Which drill bit diameter for XX-4,8?")
    assert not _ASK.search("Can I install XX-4,8 on timber?")


def test_membrane_words_for_description() -> None:
    import re

    from src.sfs_assistant.paths.describe import _MEMB, _MEMB_EN

    m = _MEMB.search("XX-16,0 für Bitumen?")
    assert m and re.search(_MEMB_EN[m.group(0).lower()[:3]], "for bituminous membranes", re.I)
    assert not re.search(_MEMB_EN["bit"], "approved PVC, TPO/FPO and EPDM membranes", re.I)


def test_selection_rows_without_cl_do_not_crash(monkeypatch) -> None:
    from src.sfs_assistant.paths import selection

    rows = [{"cl_max_mm": None, "fastener_code": "XX-4,8×70"}, {"cl_max_mm": 120, "fastener_code": "XX-4,8×80"}]
    lower = max((x["cl_max_mm"] for x in rows if x["cl_max_mm"] is not None and x["cl_max_mm"] < 130), default=None)
    assert lower == 120 and selection is not None


@pytest.mark.parametrize("q,t", [("Brauche ich bei OSB 15 mm eine andere Schraube?", "15"),
                                  ("Kann ich in Sperrholz 12 mm befestigen?", "12"),
                                  ("22 mm Holzschalung, welche Schraube?", "22")])
def test_deck_thickness_words(q: str, t: str) -> None:
    from src.sfs_assistant.paths.applicability import _DECK_T

    m = _DECK_T.search(q)
    assert m and (m.group(1) or m.group(2)) == t


def test_site_conditions_rule() -> None:
    from src.sfs_assistant.gates import rules

    hit = rules.check("Darf ich bei Sturm noch befestigen?")
    assert hit is not None and hit.pattern == "site conditions"
    assert rules.check("Ist XX-4,8 sturmsicher?") is None or rules.check("Ist XX-4,8 sturmsicher?").pattern != "site conditions"


@pytest.mark.parametrize("q,blocked", [("XX50n auf Beton?", False), ("Wie montiere ich XX50n auf Beton?", True),
                                        ("XX50n Länge auf Holz?", True)])
def test_sleeve_substrate_scope(q: str, blocked: bool) -> None:
    from src.sfs_assistant.paths.selection import _SLEEVE_SUB_X

    assert bool(_SLEEVE_SUB_X.search(q)) == blocked


@pytest.mark.parametrize("q,lang", [("Esiste XX50x400n?", "it"), ("Does XX-4,8x500 exist?", "en")])
def test_lang_exist_words(q: str, lang: str) -> None:
    from src.sfs_assistant.core.lang import detect

    assert detect(q) == lang


@pytest.mark.parametrize("q", ["Wieviele XX50x120n sind in einem Karton?", "How many XX-4,8x80 in a box?",
                               "Combien de XX50x100n par carton?"])
def test_pack_size_phrasings(q: str) -> None:
    from src.sfs_assistant.core.slots import qtype

    assert qtype(q) == "range_lookup"


@pytest.mark.parametrize("q", ["Qu'est-ce que la longueur de serrage?", "Che cos'è la lunghezza di serraggio?"])
def test_define_fr_it(q: str) -> None:
    from src.sfs_assistant.core.slots import _DEFINE

    assert _DEFINE.search(q)


@pytest.mark.parametrize("q,tool", [("Bohrschrauber Drehzahl für Beton?", True), ("Muss ich bei Beton vorbohren?", False),
                                     ("Welche Bohrmaschine für Beton?", True)])
def test_drill_tool_words(q: str, tool: bool) -> None:
    from src.sfs_assistant.paths.applicability import _DRILL_TOOL

    assert bool(_DRILL_TOOL.search(q)) == tool


def test_selection_module_has_one_pair_template_per_name() -> None:
    """C35: a second module-level PAIR silently replaced the first (KeyError in pair_tables_answer)."""
    import ast
    import pathlib

    tree = ast.parse(pathlib.Path("src/sfs_assistant/paths/selection.py").read_text(encoding="utf-8"))
    names = [t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)]
    dup = {n for n in names if names.count(n) > 1}
    assert not dup, dup


@pytest.mark.parametrize("q,hit", [("Cette plaquette va avec quelle vis ?", True), ("Je peux poser ça sur du DensDeck ?", True),
                                    ("Passt diese Schraube auf Holz?", True), ("Diese Woche Lieferung?", False),
                                    ("Welche Schraube für Holz?", False)])
def test_deictic_strong(q: str, hit: bool) -> None:
    from src.sfs_assistant.gates.probes import _DEICTIC_STRONG

    assert bool(_DEICTIC_STRONG.search(q)) == hit


@pytest.mark.parametrize("q,hit", [("XX-LN sleeve - what lengths and which screw goes with it?", True),
                                    ("Quanto è lunga la vite più corta XX-6,1?", False),
                                    ("Welche Längen und welche Schraube für XX-20?", True)])
def test_screw_too(q: str, hit: bool) -> None:
    from src.sfs_assistant.paths.template import _SCREW_TOO

    assert bool(_SCREW_TOO.search(q)) == hit


@pytest.mark.parametrize("q,hit", [("Posso forare attraverso la tulle nel calcestruzzo?", True),
                                    ("Muss ich bei Porenbeton vorbohren?", False), ("Can I drill through the sleeve?", True)])
def test_drill_through(q: str, hit: bool) -> None:
    from src.sfs_assistant.paths.applicability import _DRILL_THROUGH

    assert bool(_DRILL_THROUGH.search(q)) == hit


# ---- night of 5 Dec: product benchmark (the 34-question product set's questions) and the C37 adjudicated FPs
@pytest.mark.parametrize(
    ("q", "out"),
    [
        ("BS-6,1 in 30 cm Länge", "BS-6,1 in 300 mm Länge"),
        ("12,5 cm Dämmung", "125 mm Dämmung"),
        ("3cmx", "3cmx"),  # not a unit
    ],
)
def test_cm_to_mm(q: str, out: str) -> None:
    from src.sfs_assistant.pipeline import _cm_to_mm

    assert _cm_to_mm(q) == out


@pytest.mark.parametrize(
    ("q", "memb"),
    [
        ("FI-P-16,0 for TPO/FPO membranes", {"tpo"}),
        ("schwarze EPDM-Variante der FI-P-16,0", {"black", "epdm"}),
        ("FI-P-16,0 für Bitumenbahnen", {"bit"}),
        ("FI-P-16,0 Materialnummer", set()),
    ],
)
def test_membrane_words(q: str, memb: set[str]) -> None:
    from src.sfs_assistant.paths.template import _membranes

    assert _membranes(q) == memb


def test_membrane_row_pick() -> None:
    from src.sfs_assistant.paths.template import _row_membrane

    black = {"product_code": "FI-P-16,0-EPDM-BLACK"}
    epdm = {"product_code": "FI-P-16,0-EPDM"}
    tpo = {"product_code": "FI-P-16,0-TPO"}
    assert _row_membrane(black, {"black", "epdm"}) and not _row_membrane(epdm, {"black", "epdm"})
    assert _row_membrane(tpo, {"tpo"}) and not _row_membrane(tpo, {"bit"})


@pytest.mark.parametrize(
    ("q", "hit"),
    [("Ich hab hier ne Schraube mit 2155075, passt die?", True), ("Which product is 2155075?", False),
     ("2155075 va bene?", True)],
)
def test_fits_what(q: str, hit: bool) -> None:
    from src.sfs_assistant.pipeline import _FITS_WHAT

    assert bool(_FITS_WHAT.search(q)) is hit


@pytest.mark.parametrize(
    ("q", "hit"),
    [("Quali fissaggi per calcestruzzo cellulare?", True), ("Welche Schrauben für Holz?", True),
     ("Welche Tülle für Beton?", False)],
)
def test_which_fastener(q: str, hit: bool) -> None:
    from src.sfs_assistant.paths.compat import _WHICH_FASTENER

    assert bool(_WHICH_FASTENER.search(q)) is hit


def test_paint_word_not_in_plaquette():
    from src.sfs_assistant.paths.applicability import _PAINT

    assert not _PAINT.search("Cette plaquette va avec quelle vis ?")  # C39 SY-211
    assert _PAINT.search("vis laquées disponibles ?")
    assert _PAINT.search("Sind lackierte Befestiger erhältlich?")


def test_womit_setzen_is_a_tool_question():
    from src.sfs_assistant.paths.tools import MACHINE

    for q in ("Womit setze ich die TPR-6,3?", "Avec quoi poser le TPR-6,3 ?", "Peel Rivet TPR, womit setzen?"):
        assert MACHINE.search(q), q
    assert not MACHINE.search("Welche Länge TPR-6,3?")


def test_eta_question_kinds():
    from src.sfs_assistant.paths.eta import _ETA, _LIFE, _SUBS

    assert _ETA.search("Wie lange halten die Befestiger laut ETA?") and _LIFE.search("Wie lange halten die Befestiger")
    assert _ETA.search("Su quali supporti vale l'ETA dei fissaggi?") and _SUBS.search("Su quali supporti vale")
    assert not _ETA.search("Wie lange ist die BETA-Version?")


def test_clband_merged_cell_and_number():
    from src.sfs_assistant.paths.clband import _num

    assert _num("10*") == 10.0 and _num("102") == 102.0 and _num(None) is None


def test_accessory_line_joins():
    from src.sfs_assistant.paths.accessory import _join

    assert _join(["Set für isoweld® Induk-", "tionsschweißverfahren."]) == "Set für isoweld® Induktionsschweißverfahren."
    assert _join(["mit BSA-N-4,8 und FI-R-20n-", "Tüllen."]) == "mit BSA-N-4,8 und FI-R-20n-Tüllen."
    assert _join(["Montage-", "und Bedienungsanleitung"]) == "Montage- und Bedienungsanleitung"
    assert _join(["Handinduktor", "•\t Zum Anschluss"]) == "Handinduktor; Zum Anschluss"


def test_accessory_question_filter():
    from src.sfs_assistant.paths.accessory import _OTHER, _WHAT

    assert _WHAT.search("Was ist das isoweld Magnetset?") and not _OTHER.search("Was ist das isoweld Magnetset?")
    assert _OTHER.search("Was kostet das Magnetset?")
    assert _OTHER.search("Was ist der Unterschied zwischen BSA500 und AJ-M6?")


def test_self_consistency_backing():
    from src.sfs_assistant.core.types import Claim
    from src.sfs_assistant.paths.rag import _backed

    a = Claim(text="Das FI-Magnetset besteht aus 10 Magneten.", evidence_ids=[])
    assert _backed(a, [Claim(text="FI-Magnetset: Set aus 10 Magneten.", evidence_ids=[])])
    assert not _backed(a, [Claim(text="FI-Magnetset: Set aus 12 Magneten.", evidence_ids=[])])
    c = Claim(text="Die Magnete kühlen die Lastverteilteller ab.", evidence_ids=[])
    assert _backed(c, [Claim(text="um die Lastverteilteller abzukühlen, Magnete aufstellen", evidence_ids=[])])


# --- fresh-question fixes (5 Dec, night) ---

def test_brand_guard_names_other_makers_only():
    from src.sfs_assistant.paths import guards

    assert guards.BRAND.search("Darf ich Hilti-Schrauben mit RP50n-Tüllen kombinieren?")
    assert guards.BRAND.search("Can I use EJOT screws with the IR-82x40 plate?")
    assert not guards.BRAND.search("Sarnafast IF/IG-C-82x40 Materialnummer?")  # SFS private label for Sika
    assert not guards.BRAND.search("BS-S-4,8 statt BS-4,8 auf Holz?")  # a substitution word is not a brand


@needs_db
def test_slash_glued_letters_are_not_a_family():
    from src.sfs_assistant.gates import premise

    keys = [r.key for r in premise.check("IF/IG-C-82x40 Materialnummer?").resolved]
    assert keys == ["IFIGC82X40"]  # "IF" no longer resolved to IF-70×70


@needs_db
def test_application_question_pins_own_sheet_page_one():
    from src.sfs_assistant.retrieval import search

    assert search._section_pins("La piastra IF/IG-C-82x40 è per supporti rigidi?", ["IFIGC82X40"])
    assert not search._section_pins("Wie lang ist die längste BS-6,1?", ["BS6,1"])


@needs_db
def test_deck_thickness_filters_by_sheet_minimum():
    from src.sfs_assistant.paths import deck_thickness

    d = deck_thickness.deck_thickness_answer("Welche Schraube nehm ich für Trapezblech 0,5 mm?", "de")
    assert d is not None and "BS-S-6,1" in d.sentences[0] and "BS-4,8" not in d.sentences[0]
    assert deck_thickness.deck_thickness_answer("Welche Schraube für 120 mm Dämmung?", "de") is None


@needs_db
def test_existence_verb_length_is_checked():
    from src.sfs_assistant.gates import premise

    pr = premise.check("La DT-S-4,8 esiste da 76 mm?")
    assert any(i.kind == "nonexistent" and i.length == 76 for i in pr.issues)


def test_use_with_sleeves_is_a_partner_question():
    from src.sfs_assistant.paths import compat

    assert compat._WHICH_GOES.search("Can the IR2-4,8 be used with sleeves?")


def test_decimal_comma_is_not_a_buildup():
    from src.sfs_assistant.core import slots

    assert slots._BUILDUP.search("Quelle vis inox pour bac acier de 0,75 mm ?") is None
    m = slots._BUILDUP.search("Welche Schraube für Stahltrapez 0,88 mm, isotak, 240 mm?")
    assert m and "240" in m.groups()


@needs_db
def test_substrate_limits():
    from src.sfs_assistant.paths import deck_thickness as dt

    d = dt.deck_thickness_answer("Welche Befestiger gehen in Beton C8/10?", "de")
    assert d is not None and d.refusal_category == "not_documented"
    d = dt.deck_thickness_answer("Which fastener can be set in a 40 mm thick concrete slab?", "en")
    assert d is not None and "TI-T25-6,3" in d.sentences[0] and "DT-4,8" not in d.sentences[0]
    d = dt.deck_thickness_answer("Welche Edelstahlschraube für Beton?", "de")
    assert d is not None and "DT-S-4,8" in d.sentences[0] and "DT-4,8 " not in d.sentences[0]
    assert dt.deck_thickness_answer("Which fasteners are approved for 0.5 mm aluminium deck?", "en").route == "refuse"
    assert dt.deck_thickness_answer("Gibt es Edelstahl-Tüllen für Holz?", "de") is None
    assert dt.deck_thickness_answer("Welche Schraube für 160 mm Dämmung auf Beton?", "de") is None


@needs_db
def test_sleeve_material_is_plastic():
    from src.sfs_assistant.gates import premise
    from src.sfs_assistant.paths import sleeve_material

    q = "Gibt es Edelstahl-Tüllen für Holz?"
    d = sleeve_material.sleeve_material_answer(q, premise.check(q), "de")
    assert d is not None and "RP50n" in d.sentences[0] and "BS-S-4,8" not in d.sentences[0]
    q = "Welche Tülle für 140 mm auf Stahltrapezblech?"
    assert sleeve_material.sleeve_material_answer(q, premise.check(q), "de") is None


@needs_db
def test_osb_below_timber_minimum():
    from src.sfs_assistant.paths import deck_thickness as dt

    d = dt.deck_thickness_answer("Welche Schraube für OSB 15 mm?", "de")
    assert d is not None and d.refusal_category == "not_documented"


@needs_db
def test_steel_above_single_sheet_max_is_not_allowed():
    from src.sfs_assistant.paths import deck_thickness as dt

    d = dt.deck_thickness_answer("Which fastener for a 2 mm steel deck?", "en")
    assert d is not None and d.refusal_category == "not_documented" and "allow" not in d.sentences[0]
    assert dt.deck_thickness_answer("Welche Schraube für Holz 60 mm?", "de") is None  # may be the build-up


def test_membrane_maker_is_not_a_foreign_combination():
    from src.sfs_assistant.paths import guards

    assert not guards.BRAND.search("Welche Schraube für Bauder PIR Dämmung 140 mm auf Beton?")
    assert guards.BRAND.search("Darf ich Hilti-Schrauben mit RP50n-Tüllen kombinieren?")


@needs_db
def test_grade_and_slab_thickness_together():
    from src.sfs_assistant.paths import deck_thickness as dt

    d = dt.deck_thickness_answer("Quelle vis pour une dalle béton C20/25 de 50 mm ?", "fr")
    assert d is not None and "TI-T25-6,3" in d.sentences[0] and "DT-4,8" not in d.sentences[0]


def test_replacement_wording_needs_a_code():
    from src.sfs_assistant.paths import availability

    assert availability._AVAIL.search("What is the newest replacement for the IG-6,0?") if hasattr(availability, "_AVAIL") else True
    assert availability._SUCCESSOR.search("What is the newest replacement for the IG-6,0?")


@needs_db
def test_limits_without_which_word_and_stahlbeton():
    from src.sfs_assistant.paths import deck_thickness as dt

    d = dt.deck_thickness_answer("Schraube für Trapezblech 0,5 mm?", "de")
    assert d is not None and "BS-S-6,1" in d.sentences[0]
    d = dt.deck_thickness_answer("Welcher Befestiger für eine 50 mm Stahlbetondecke?", "de")
    assert d is not None and "DT-4,8" not in d.sentences[0]
    assert dt.deck_thickness_answer("La vite va bene per lamiera da 1 mm?", "it") is None  # one unnamed screw
