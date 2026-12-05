"""Tools and accessories: "Was ist das isoweld Magnetset?" (FS-X10), "FI-H wofür?", "ZH-12-RING c'est quoi ?".

FS-X10 went through the RAG writer and flipped between correct and FP from run to run (C39-C42); the 70B writer
did not make it stable either. The DE flat-roof catalogue's tools chapter (printed pages 230-235; the drill-bit tables after them are multi-column and not parsed) lists every tool and
accessory as a block: designation, description, PU, article number. This path parses those blocks from the page text
at runtime and quotes the description, with PU and article number, cited to the page. Only for "what is it / what is
it for" questions that name one listed accessory. SQL + text parsing only, no LLM.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from ..core import codes
from ..core.types import Claim, EvidenceItem, Lang
from ..retrieval import facts
from .base import Draft

_WHAT = re.compile(r"was ist|was sind|wofür|wozu|what is|what are|what's|what does|used for|purpose|c'est quoi|"
                   r"qu'est-ce|qu'est ce|à quoi sert|a quoi sert|sert à quoi|cos'è|cos'é|cosa è|che cos|a cosa serve|"
                   r"a che serve|erklär|explain|beschreib|describe", re.I)
# a number / availability / compatibility question is not a description question
_OTHER = re.compile(r"preis|price|prix|prezzo|kost|cost|lieferbar|available|disponib|bestell|order|passt|fit|"
                    r"kombin|combin|länge|length|longueur|lunghezz|wie viel|how many|combien|quant|unterschied|differen|"
                    r"versus|(?<![a-z])vs(?![a-z])", re.I)
# the German catalogue names, as users write them in other languages
_SYN = {
    "FI-Magnetset": r"magnet|aimant",
    "FI-Saugnapf": r"saugnapf|suction cup|ventouse|ventosa",
    "FI-H": r"handinduktor|hand[- ]?induct|inducteur manuel|induttore manuale",
}
_HEAD = {"Bezeichnung", "Abbildung", "Beschreibung", "VPE [St.]", "Art.-Nr.", "Produkt", "Seite"}
_ART = re.compile(r"\d{6,7}")
_MERGED = re.compile(r"(?<![\w,.])\d{1,3}(?:\.\d{3})?\s+\d{4,7}(?!\d)|(?<![\w,.])\d{6,7}(?!\d)")
_PU = re.compile(r"\d{1,3}(?:\.\d{3})?")

LEAD = {
    "de": "Laut Flachdach-Katalog: {n} – „{d}“ (Art.-Nr. {a}, VPE {pu})",
    "en": "Per the flat roof catalogue: {n} – \"{d}\" (art. no. {a}, PU {pu})",
    "fr": "Selon le catalogue toitures plates : {n} – « {d} » (n° d'article {a}, UE {pu})",
    "it": "Secondo il catalogo tetti piani: {n} – \"{d}\" (n. art. {a}, conf. {pu})",
}
ON_REQUEST = {"de": "auf Anfrage", "en": "on request", "fr": "sur demande", "it": "su richiesta"}


def _join(lines: list[str]) -> str:
    out = ""
    for ln in lines:
        ln = ln.replace("­", "").strip()
        bullet = ln.startswith("•")
        ln = re.sub(r"^•\s*", "", ln)
        if not ln:
            continue
        if bullet and out and not out.endswith((".", ":", ";")):
            out += ";"  # one bullet item per clause
        if out.endswith("-") and ln[:1].islower() and not re.match(r"(?:und|oder|sowie)(?![a-zäöü])", ln):
            out = out[:-1] + ln  # "Induk-" + "tionsschweißverfahren"
        elif (out.endswith("-") and ln[:1].isupper() and out[-2:-1].isalnum()) or out.endswith("/"):
            out += ln  # "FI-R-20n-" + "Tüllen", "IF/" + "IG-C-82×40"
        else:
            out = f"{out} {ln}" if out else ln
    return re.sub(r"\s+", " ", out).strip()


@lru_cache(maxsize=1)
def _blocks() -> list[dict[str, Any]]:
    rows = facts._q(
        "SELECT p.doc_id, p.page_printed AS page, p.page_pdf, p.text FROM pages p JOIN docs d ON d.doc_id = p.doc_id "
        "WHERE p.doc_id LIKE 'catalogues-de-%flachdach-katalog-2025%' AND p.page_printed BETWEEN 230 AND 235 "
        "ORDER BY p.page_pdf")
    out: list[dict[str, Any]] = []
    for r in rows:
        lines = [ln.strip() for ln in (r["text"] or "").split("\n")]
        cur: list[str] = []
        i = 0
        while i < len(lines):
            ln = lines[i]
            if ln == "Auf" and i + 1 < len(lines) and lines[i + 1] == "Anfrage":
                art, i = None, i + 2
            elif _ART.fullmatch(ln):
                art, i = ln, i + 1
            else:
                if ln and ln not in _HEAD and not (ln.isdigit() and int(ln) == r["page"]) and "SFS |" not in ln \
                        and "| SFS" not in ln:
                    cur.append(ln)
                i += 1
                continue
            # end of a block: [name, desc..., (pu)]
            pu = cur.pop() if cur and _PU.fullmatch(cur[-1]) else None
            # drop chapter titles before the first designation ("isoweld® Induktionsschweißgeräte und Zubehör")
            while len(cur) > 2 and ("Zubehör" in cur[0] or "Setzgeräte" in cur[0]):
                cur.pop(0)
            # a description with another row's PU / number glued in ("… 1 7645 E3") or a table header is a parsing
            # artefact: never quoted (a wrong article number would itself be a false positive)
            clean = len(cur) >= 2 and not _MERGED.search(" ".join(cur[1:])) and "[mm]" not in " ".join(cur)
            if clean and len(cur[0]) <= 40:
                out.append({"name": cur[0], "desc": _join(cur[1:]), "pu": pu, "art_no": art, "doc_id": r["doc_id"],
                            "page": r["page"], "page_pdf": r["page_pdf"]})
            cur = []
    return out


def _find(question: str) -> list[dict[str, Any]]:
    qk = codes.key(question)
    hits: dict[str, dict[str, Any]] = {}
    for b in _blocks():
        nk = codes.key(b["name"])
        alt = nk[2:] if nk.startswith("FI") else ""
        syn = _SYN.get(b["name"])
        exact = re.search(rf"(?<![\w-]){re.escape(b['name'])}(?![\w-])", question, re.I)  # "FI-H" as written
        if exact or (len(nk) >= 4 and nk in qk) or (len(alt) >= 6 and alt in qk)                 or (syn and re.search(syn, question, re.I)):
            hits.setdefault(b["name"], b)  # the same block can appear on two pages: keep the first
    # "T25-32-M6-RINGn" also contains "T25-32-M6": keep the longest designation only
    keys = {n: codes.key(n) for n in hits}
    return [b for n, b in hits.items() if not any(keys[n] != k and keys[n] in k for k in keys.values())]


def accessory_answer(question: str, lang: Lang) -> Draft | None:
    if not _WHAT.search(question) or _OTHER.search(question):
        return None
    hits = _find(question)
    if len(hits) != 1:
        return None
    b = hits[0]
    desc = b["desc"]
    if len(desc) > 420:  # long machine descriptions: whole sentences up to the limit
        cut = desc[:420].rfind(". ")
        desc = desc[: cut + 1] if cut > 80 else desc[:420]
    src = facts.source_for(b["doc_id"], b["page"], b["page_pdf"])
    ev = EvidenceItem(id="E1", kind="page", source=src, score=1.0,
                      text=f"{b['name']} {b['desc']} PU {b['pu'] or '-'} Art.-Nr. {b['art_no'] or 'Auf Anfrage'}")
    txt = LEAD[lang].format(n=b["name"], d=desc, a=b["art_no"] or ON_REQUEST[lang], pu=b["pu"] or "–")
    if not b["pu"]:
        txt = re.sub(r",\s*(?:VPE|PU|UE|conf\.)\s*–", "", txt)
    d = Draft(route="template", confidence="Hoch")
    d.notes.append("no_buildup_question")  # what a tool is needs no clamping length
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d
