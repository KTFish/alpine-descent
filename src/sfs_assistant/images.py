"""Product/system pictures for an answer, from SFS's own image library (FR Images/).

The file names encode what is in the picture, e.g.
    PSI_Steel_RP50_BS-4,8.jpg                    product & system image: steel deck, RP50 sleeve + BS-4,8 fastener
    AI_Timber_IF_IG-C-82x40_TS-T25-6,0_low.jpg   application image: timber, IF/IG-C-82x40 plate + TS-T25-6,0
so matching is deterministic: no vision model, no guessing.

The pictures are illustrations, never evidence: they are not cited and do not change the answer. To keep them
from suggesting a wrong combination they are only shown when
  * the answer is a real answer (not a refusal or a clarifying question),
  * the answer text names every product in the picture, and
  * the picture's substrate is one the question/answer talks about (if any substrate is named at all).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from .config import SETTINGS
from .core import codes

IMG_DIR = "FR Images"
_SUBSTRATE_WORD = {
    "steel": "steel",
    "concrete": "concrete",
    "timber": "timber",
    "aerated": "aerated",
    "critical": "critical",
    "critial": "critical",  # sic, one file name has the typo
}
# substrate mentions in the question/answer, all four languages; aerated concrete is checked (and removed) first
_AERATED = re.compile(
    r"porenbeton|gasbeton|aerated\s+concrete|aerated|b[ée]ton\s+cellulaire|calcestruzzo\s+cellulare|ytong", re.I
)
_TEXT_SUBSTRATE = {
    "steel": re.compile(r"stahl|trapez|steel|acier|t[ôo]le|acciaio|lamiera", re.I),
    "concrete": re.compile(r"(?<![a-zäöü])beton|concrete|b[ée]ton|calcestruzzo|cemento", re.I),
    "timber": re.compile(r"holz|timber|wood|bois|legno|osb|schalung", re.I),
}


@dataclass(frozen=True)
class Picture:
    path: str  # relative to the data dir, served by /doc; the low-res copy when there is one
    thumb: str  # file for the strip (currently the same as path)
    kind: str  # "system" (product & system image) or "application" (roof build-up)
    substrate: str
    variant: str  # "thick insulation" / "thin insulation" / ""
    codes: tuple[str, ...]  # human-readable product codes from the file name
    keys: tuple[str, ...]  # canonical keys of those codes


def _parse(stem: str) -> tuple[str, str, list[str]] | None:
    """'PSI_Steel_Thick insu_BSA-P-50_FI-R-20_BSA-N-4,8' -> ('steel', 'thick insulation', ['BSA-P-50', ...])."""
    parts = stem.split("_")[1:]
    if not parts:
        return None
    head = parts[0].split()
    substrate = _SUBSTRATE_WORD.get(head[0].lower())
    if not substrate:
        return None
    rest = [w for w in head[1:] if re.search(r"\d", w)] + parts[1:]  # 'Concrete ID-70x70' carries a code
    variant, out, pending = "", [], ""
    for tok in rest:
        low = tok.lower()
        if low in ("thick insu", "thin insu"):
            variant = low.replace("insu", "insulation")
        elif low == "concrete" or low == "deck":
            continue
        elif not re.search(r"\d", tok):  # 'IF' + 'IG-C-82x40' = IF/IG-C-82x40, 'IRC' + 'W-82x40' = IRC-W-82x40
            pending = tok
        else:
            out.append(f"{pending}/{tok}" if pending == "IF" else f"{pending}-{tok}" if pending else tok)
            pending = ""
    return substrate, variant, out


@lru_cache(maxsize=1)
def library() -> tuple[Picture, ...]:
    root = SETTINGS.data_dir / IMG_DIR
    if not root.is_dir():
        return ()
    seen: dict[str, Picture] = {}
    files = sorted(root.rglob("*.jp*g"), key=lambda p: ("New folder" in p.parts, "High resolution" in p.parts, str(p)))
    for f in files:
        stem = re.sub(r"_(low|high)$", "", f.stem)
        if stem in seen or "Low resolution" in f.parts:
            continue  # duplicates in 'New folder'; low-res copies are picked up as thumbnails below
        parsed = _parse(stem)
        if not parsed:
            continue
        substrate, variant, found = parsed
        rel = f.relative_to(SETTINGS.data_dir).as_posix()
        thumb = rel
        low = f.parent.parent / "Low resolution" / f"{stem}_low{f.suffix}"
        if low.is_file():
            thumb = low.relative_to(SETTINGS.data_dir).as_posix()
        seen[stem] = Picture(
            # the low-res copy is ~1400 px, plenty for a screen (the originals are ~13 MB)
            path=thumb,
            thumb=thumb,
            kind="system" if stem.startswith("PSI_") else "application",
            substrate=substrate,
            variant=variant,
            codes=tuple(found),
            keys=tuple(codes.key(c) for c in found),
        )
    return tuple(seen.values())


def _mentioned_keys(text: str) -> set[str]:
    out: set[str] = set()
    for c in codes.candidates(text):
        k = codes.key(c)
        fam, _ = codes.split(k)
        out |= {k, fam, codes.strip_n(k), codes.strip_n(fam)}
    return out


def _mentioned_substrates(text: str) -> set[str]:
    found = set()
    if _AERATED.search(text):
        found.add("aerated")
        text = _AERATED.sub(" ", text)
    found |= {s for s, rx in _TEXT_SUBSTRATE.items() if rx.search(text)}
    return found


def for_answer(question: str, answer: str, route: str, refusal: str | None, limit: int = 3) -> list[dict]:
    """Pictures that show products the answer names, on a substrate the conversation is about. [] if unsure.

    Never raises: a picture problem must not cost the user the answer."""
    try:
        return _for_answer(question, answer, route, refusal, limit)
    except Exception:  # noqa: BLE001
        return []


def _for_answer(question: str, answer: str, route: str, refusal: str | None, limit: int) -> list[dict]:
    if route in ("refuse", "clarify") or refusal:
        return []
    named = _mentioned_keys(answer)
    if not named:
        return []
    substrates = _mentioned_substrates(question + "\n" + answer)
    scored = []
    for p in library():
        hits = [c for c, k in zip(p.codes, p.keys, strict=True) if k in named]
        # every product in the picture must be named in the answer: a picture of R48 + TI-T25-6,3 next to an
        # answer that lists RP48n would show a combination the answer never documented
        if len(hits) < len(p.codes) or (substrates and p.substrate not in substrates):
            continue
        # most products in common first, then pictures that show nothing else, then the close-up before the roof
        scored.append((-len(hits), len(p.keys) - len(hits), p.kind != "system", p.path, p, hits))
    scored.sort(key=lambda t: t[:4])
    # one close-up and one whole roof read better than three near-identical close-ups
    roof = next((i for i, t in enumerate(scored) if t[4].kind == "application"), None)
    if roof is not None and roof > 1:
        scored.insert(1, scored.pop(roof))
    return [
        {
            "path": p.path,
            "thumb": p.thumb,
            "kind": p.kind,
            "substrate": p.substrate,
            "variant": p.variant,
            "codes": list(p.codes),
            "hits": hits,
        }
        for *_, p, hits in scored[:limit]
    ]
