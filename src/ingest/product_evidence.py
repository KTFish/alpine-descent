"""Source-backed FR Info changes approved in the Phase 7 human review."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ChangeEvidence:
    issue: str
    page: int
    marker: str
    codes: tuple[str, ...]
    change: str
    detail: str


CHANGES = (
    ChangeEvidence("2015_004", 1, "decided to phase out", ("SOL-F",), "discontinued", "SOL-F system phase-out."),
    ChangeEvidence("2016_006", 1, "260 into IT260", ("IT260",), "renamed", "isotak 260 renamed to IT260."),
    ChangeEvidence("2016_014", 1, "prune the R45x195", ("R45×195",), "discontinued", "195 mm sleeve, SAP 527607."),
    ChangeEvidence(
        "2016_019",
        1,
        "following products will be pruned",
        ("TPS", "TPP", "TPP-FM", "TPP-FM-L", "LB-45×80", "BSP-8×50"),
        "discontinued",
        "Only the listed products and explicitly named sleeve lengths.",
    ),
    ChangeEvidence(
        "2016_017",
        1,
        "SPIKE twister for our DT and DT-S",
        ("DT-4,8", "DT-6,3", "DT-S-4,8", "DT-S-6,3"),
        "renamed",
        "SPIKE twister branding removed for these four variants.",
    ),
    ChangeEvidence(
        "2017_003",
        1,
        "New generation IR2-4,8",
        ("IR2-4,8", "IR2-M-4,8", "IR2-C-4,8", "BS-4,8"),
        "new_generation",
        "New generation; same product names.",
    ),
    ChangeEvidence(
        "2017_003",
        1,
        "adapted the center hole",
        ("IR-82×40", "IRC-W-82×40", "IF-70×70"),
        "new_generation",
        "Centre hole adapted for the optimised thread.",
    ),
    ChangeEvidence(
        "2017_008",
        1,
        "product pruning of the following FR hand setting tools",
        ("IF80-S", "IF80-L", "IT19", "FI80-S", "FI80-L", "FI80-T19"),
        "discontinued",
        "Hand setting tools expressly listed by the circular.",
    ),
    ChangeEvidence(
        "2017_011",
        1,
        'The old codes had "-3N"',
        ("R48", "RP48"),
        "renamed",
        "Removed the -3N suffix from the sleeve codes. Preassembled combinations were unchanged.",
    ),
    ChangeEvidence(
        "2017_012",
        1,
        "decided to prune all DT-S-6,3",
        ("DT-S-6,3",),
        "discontinued",
        "Removed from the international range. "
        "Finland kept lengths 152, 203, 254 and 292 mm locally for one more year.",
    ),
    ChangeEvidence("2018_005", 1, "keep the existing sleeve name", ("R45",), "new_generation", "Revised R45 sleeve."),
    ChangeEvidence("2018_006", 1, "keep the existing sleeve name", ("RP45",), "new_generation", "Revised RP45 sleeve."),
    ChangeEvidence(
        "2018_007",
        1,
        "changing the design of all FI-P-16,0",
        ("FI-P-16,0",),
        "new_generation",
        "The centre-hole diameter was revised. The SAP identifiers were retained.",
    ),
    ChangeEvidence(
        "2018_009",
        1,
        "New generation IR2-S-4,8",
        ("IR2-S-4,8", "IR2-S-M-4,8", "BS-S-4,8"),
        "new_generation",
        "Stainless fastener update.",
    ),
    ChangeEvidence(
        "2018_011",
        1,
        "will be replaced by our existing IWF-5,2",
        ("IW-T-5,0",),
        "replaced",
        "Replaced by IWF-5,2.",
    ),
    ChangeEvidence(
        "2019_006",
        1,
        "The sleeve ranges effected are",
        ("FI-R-20", "TPA50", "Sarnabar Tube SBT-20"),
        "new_generation",
        "New PA sleeve range.",
    ),
    ChangeEvidence(
        "2019_006",
        1,
        "Sarnafast SBT-50xL",
        ("Sarnafast Tube SFT-50",),
        "new_generation",
        "Printed SBT-50 in the circular. FR Info 2021/001 p. 2 names it Sarnafast Tube SFT-50.",
    ),
    ChangeEvidence(
        "2021_001",
        2,
        "Change of sleeve codes in SAP",
        ("R50", "RP50", "RG50", "RH50"),
        "renamed",
        "R45 → R50, RP45 → RP50, RG45 → RG50, RH45 → RH50. SAP material numbers were retained.",
    ),
    ChangeEvidence(
        "2021_001",
        2,
        "Change of codes for combinations IWF-T-B40",
        ("MW-40-FH/IWF-5,2×L",),
        "renamed",
        "IWF-T-B40-5,2×L → MW-40-FH/IWF-5,2×L. SAP material numbers were retained.",
    ),
    ChangeEvidence(
        "2022_002",
        2,
        "decided to prune the IG-6,0",
        ("IG-6,0",),
        "replaced",
        "The whole IG-6,0 family was pruned. The circular specifies TS-T25-6,0 as its successor.",
    ),
    ChangeEvidence(
        "2022_005",
        3,
        "tools with FEIN screwdrivers will no longer be offered",
        ("IF240", "IT260"),
        "new_generation",
        "Makita-equipped tools replace the FEIN offering from January 2023.",
    ),
    ChangeEvidence(
        "2024_002",
        2,
        "New harmonised sleeves RP48, RP50, RP75",
        ("RP48", "RP50", "RP75"),
        "renamed",
        "The ETA omits the n suffix. The circular says the suffix will be removed after phase-in.",
    ),
    ChangeEvidence(
        "2024_002",
        2,
        "New hole diameter for following stress plates",
        ("IRD-82×40", "IF-IG-C-82×40", "MW-40-LBS", "ID-70×70", "Sarnafast KTL-82×40", "Sarnafast DTL-70×70"),
        "new_generation",
        "Centre hole changes from 7.5 mm to 7 mm.",
    ),
)

REVIEWED_DATES = {
    "2017_003": "2017-04-07",
    "2017_008": "2017-07-27",
    "2017_011": "2017-10-10",
    "2017_012": "2017-10-16",
    "2018_005": "2018-06-15",
    "2018_006": "2018-07-12",
    "2018_007": "2018-07-17",
    "2018_009": "2018-10-31",
    "2018_011": "2018-11-23",
    "2019_006": "2019-08-27",
    "2021_001": "2021-01-14",
    "2022_002": "2022-03-08",
    "2022_005": "2022-12-09",
    "2024_002": "2024-03-21",
}

FR_ALIASES = (
    ("2016_006", "isotak 260", "IT260"),
    ("2016_017", "SPIKE twister", "DT-4,8"),
    ("2016_017", "SPIKE twister", "DT-6,3"),
    ("2016_017", "SPIKE twister", "DT-S-4,8"),
    ("2016_017", "SPIKE twister", "DT-S-6,3"),
    ("2017_011", "R48-3N", "R48"),
    ("2017_011", "RP48-3N", "RP48"),
    ("2015_003", "Sarnafast SFT-50", "Sarnafast Tube SFT-50"),
    ("2021_001", "R45", "R50"),
    ("2021_001", "RP45", "RP50"),
    ("2021_001", "RG45", "RG50"),
    ("2021_001", "RH45", "RH50"),
    ("2021_001", "IWF-T-B40-5,2×L", "MW-40-FH/IWF-5,2×L"),
    ("2024_002", "RP48", "RP48n"),
    ("2024_002", "RP48n", "RP48"),
    ("2024_002", "RP50", "RP50n"),
    ("2024_002", "RP50n", "RP50"),
    ("2024_002", "RP75", "RP75n"),
    ("2024_002", "RP75n", "RP75"),
)
