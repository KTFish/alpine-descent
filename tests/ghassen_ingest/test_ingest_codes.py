from src.common.codes import CodeMatch, CodeMatcher, display_code
from src.ingest.checks import _contains
from src.ingest.latest import _fm_scope


def test_exact_code_lookup_keeps_suffixes_and_dimensions() -> None:
    matcher = CodeMatcher(
        ("BS-6,1", "BS-6,7", "BS-6,8", "BS-S-6,1", "RP48", "RP48n", "FI-R-20n", "IF-IG-C-82×40", "FI-PAD"),
    )
    assert matcher.match_code("bs 6.1") == CodeMatch("exact", ("BS-6,1",))
    assert matcher.match_code("BS6,1") == CodeMatch("exact", ("BS-6,1",))
    assert matcher.match_code("BS-6_1") == CodeMatch("exact", ("BS-6,1",))
    assert matcher.match_code("bs-6,1x300") == CodeMatch("exact", ("BS-6,1",), 300)
    assert matcher.match_code("BS-S-6.1") == CodeMatch("exact", ("BS-S-6,1",))
    assert matcher.match_code("BS-6") == CodeMatch("candidates", ("BS-6,1", "BS-6,7", "BS-6,8"))
    assert matcher.match_code("RP48") == CodeMatch("exact", ("RP48",))
    assert matcher.match_code("RP48n") == CodeMatch("exact", ("RP48n",))
    assert matcher.match_code("RP48nn") == CodeMatch("none")
    assert matcher.match_code("FI-R-20×70n") == CodeMatch("exact", ("FI-R-20n",), 70)
    assert matcher.match_code("IF/IG-C-82x40") == CodeMatch("exact", ("IF-IG-C-82×40",))
    assert matcher.mentioned("Use RP48n with BS-6.1×300 or FI-PAD.") == ("BS-6,1", "FI-PAD", "RP48n")
    assert display_code("BS-6_1") == "BS-6,1"


def test_alias_can_be_ambiguous_and_length_anchoring_uses_whole_fact() -> None:
    matcher = CodeMatcher(
        ("IT260", "DT-4,8", "DT-6,3"),
        (("isotak260", "IT260"), ("SPIKE twister", "DT-4,8"), ("SPIKE twister", "DT-6,3")),
    )
    assert matcher.match_code("isotak 260") == CodeMatch("exact", ("IT260",))
    assert matcher.match_code("SPIKE twister") == CodeMatch("candidates", ("DT-4,8", "DT-6,3"))
    assert matcher.mentioned("SPIKE twister") == ()
    assert _contains("Product code: BS-6.1 x 300 | PU: 500", "BS-6,1×300")
    assert not _contains("Product code: BS-6,1×300 | PU: 500", "BS-6,1×30")
    assert _fm_scope("BS 6.1 Fastener and RP48n") == _fm_scope("RP48n, BS-6,1")
    assert _fm_scope("BS 6.1 Fastener and RP48n") != _fm_scope("RP48, BS-6,1")
