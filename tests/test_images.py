"""Product pictures: file-name parsing and the guards that keep pictures off doubtful answers."""

import pytest
from src.sfs_assistant import images


def test_parse_file_names():
    assert images._parse("PSI_Steel_RP50_BS-4,8") == ("steel", "", ["RP50", "BS-4,8"])
    assert images._parse("PSI_Concrete ID-70x70_TI-6,3") == ("concrete", "", ["ID-70x70", "TI-6,3"])
    assert images._parse("AI_Timber_IF_IG-C-82x40_TS-T25-6,0") == ("timber", "", ["IF/IG-C-82x40", "TS-T25-6,0"])
    assert images._parse("AI_Timber_IRC_W-82x40_IW-S-5,2") == ("timber", "", ["IRC-W-82x40", "IW-S-5,2"])
    assert images._parse("PSI_Steel_Thick insu_BSA-P-50_FI-R-20_BSA-N-4,8")[1] == "thick insulation"
    assert images._parse("AI_Critial deck_IRD-82x40_ID-70x70_TPR-L-6,3")[0] == "critical"


def test_substrates_aerated_is_not_concrete():
    assert images._mentioned_substrates("auf Porenbeton") == {"aerated"}
    assert images._mentioned_substrates("on aerated concrete") == {"aerated"}
    assert images._mentioned_substrates("Betondecke, OSB") == {"concrete", "timber"}


def test_no_pictures_for_refusals_or_clarifications():
    a = "Use R50 with TI-T25-6,3 on concrete (p. 4)."
    assert images.for_answer("q", a, "refuse", None) == []
    assert images.for_answer("q", a, "clarify", None) == []
    assert images.for_answer("q", a, "template", "not_documented") == []


@pytest.mark.skipif(not images.library(), reason="SFS image library not available")
def test_pictures_follow_products_and_substrate():
    got = images.for_answer("Tülle für TI-T25-6,3 auf Beton?", "R50 mit TI-T25-6,3 (S. 4).", "rag", None)
    assert [p["codes"] for p in got] == [["R50", "TI-T25-6,3"]] and got[0]["substrate"] == "concrete"
    # the answer lists RP sleeves only: pictures with R48/R50/R75 sleeves would show an undocumented combination
    rp = "TI-T25-6,3 ist kombinierbar mit: RP48n, RP50n, RP75n, TPA50n (Product Sheet TI-T25-6,3, p. 4)."
    assert images.for_answer("Welche Tülle passt zur TI-T25-6,3 auf Beton?", rp, "template", None) == []
    # BS-6,1 only exists as a steel-deck picture: an answer about timber must not show it
    assert images.for_answer("BS-6,1 auf Holz?", "BS-6,1 ist für Holz (S. 1).", "template", None) == []
    # a trap code that only looks like a real one gets nothing
    assert images.for_answer("DT-14-4,8x51?", "DT-14-4,8×38 (S. 2).", "template", None) == []
