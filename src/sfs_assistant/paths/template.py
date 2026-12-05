"""(a) Deterministic template path: answers straight from validated SQL rows, with citations.

No LLM writes facts here. Handlers return None when they cannot answer fully; the pipeline then falls
through to the RAG path (which may still use the rows as evidence).
"""

from __future__ import annotations

import re
from typing import Any

from ..core import codes
from ..core.types import Claim, EvidenceItem, Lang, Slots
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft


def _fmt_int(n: Any, lang: Lang) -> str:
    try:
        v = int(float(n))
    except (TypeError, ValueError):
        return str(n)
    sep = "." if lang in ("de", "it") else (" " if lang == "fr" else ",")
    return f"{v:,}".replace(",", sep)


def _fmt_mm(v: Any) -> str:
    try:
        f = float(v)
        return str(int(f)) if f.is_integer() else str(f).replace(".", ",")
    except (TypeError, ValueError):
        return str(v)


def _row_evidence(eid: str, row: dict[str, Any], table: str, text: str) -> EvidenceItem:
    src = facts.source_for(row["doc_id"], row.get("page"), row.get("page_pdf"))
    return EvidenceItem(id=eid, kind="row", source=src, text=text, table=table, row=row, score=1.0)


L = {
    "matno": {
        "de": "Die Artikelnummer {no} ist {code}{desc}{pu}",
        "en": "Article number {no} is {code}{desc}{pu}",
        "fr": "Le numéro d'article {no} correspond à {code}{desc}{pu}",
        "it": "Il codice articolo {no} corrisponde a {code}{desc}{pu}",
    },
    "pu": {"de": ", VPE {pu} St.", "en": ", PU {pu} pcs", "fr": ", UE {pu} pces", "it": ", confezione {pu} pz"},
    "row": {
        "de": "{code}: Länge {L} mm, Materialnummer {no}, VPE {pu} St.",
        "en": "{code}: length {L} mm, material no. {no}, PU {pu} pcs",
        "fr": "{code} : longueur {L} mm, n° matériel {no}, UE {pu} pces",
        "it": "{code}: lunghezza {L} mm, n. materiale {no}, confezione {pu} pz",
    },
    "row_nolen": {  # plates, tools: no length column
        "de": "{code}: Materialnummer {no}, VPE {pu} St.",
        "en": "{code}: material no. {no}, PU {pu} pcs",
        "fr": "{code} : n° matériel {no}, UE {pu} pces",
        "it": "{code}: n. materiale {no}, confezione {pu} pz",
    },
    "range": {
        "de": "Die {fam} gibt es von {lmin} mm bis {lmax} mm.",
        "en": "The {fam} is available from {lmin} mm to {lmax} mm.",
        "fr": "La {fam} est disponible de {lmin} mm à {lmax} mm.",
        "it": "La {fam} è disponibile da {lmin} mm a {lmax} mm.",
    },
    "nonexistent_single": {
        "de": "Eine {asked} ist in den SFS-Unterlagen nicht aufgeführt – die {fam} gibt es nur in {lmin} mm.",
        "en": "A {asked} is not listed in the SFS documents – the {fam} is only available in {lmin} mm.",
        "fr": "Une {asked} n'est pas listée dans la documentation SFS – la {fam} existe uniquement en {lmin} mm.",
        "it": "Una {asked} non è elencata nella documentazione SFS – la {fam} esiste solo da {lmin} mm.",
    },
    "range_single": {
        "de": "Die {fam} gibt es nur in {lmin} mm.",
        "en": "The {fam} is only available in {lmin} mm.",
        "fr": "La {fam} existe uniquement en {lmin} mm.",
        "it": "La {fam} esiste solo da {lmin} mm.",
    },
    "nonexistent": {
        "de": "Eine {asked} ist in den SFS-Unterlagen nicht aufgeführt – die {fam} gibt es von {lmin} mm bis {lmax} mm.",
        "en": "A {asked} is not listed in the SFS documents – the {fam} is available from {lmin} mm to {lmax} mm.",
        "fr": "Une {asked} n'est pas listée dans la documentation SFS – la {fam} existe de {lmin} mm à {lmax} mm.",
        "it": "Una {asked} non è elencata nella documentazione SFS – la {fam} esiste da {lmin} mm a {lmax} mm.",
    },
    # expert style (practice/synth gold answers): over the max -> "only up to", under the min -> "only from", a gap
    # between two lengths -> no range, the nearest lengths say it
    "nonexistent_over": {
        "de": "Eine {asked} ist in den SFS-Unterlagen nicht aufgeführt – die {fam} gibt es nur bis {lmax} mm.",
        "en": "A {asked} is not listed in the SFS documents – the {fam} is only available up to {lmax} mm.",
        "fr": "Une {asked} n'est pas listée dans la documentation SFS – la {fam} existe seulement jusqu'à {lmax} mm.",
        "it": "Una {asked} non è elencata nella documentazione SFS – la {fam} arriva solo fino a {lmax} mm.",
    },
    "nonexistent_under": {
        "de": "Eine {asked} ist in den SFS-Unterlagen nicht aufgeführt – die {fam} gibt es erst ab {lmin} mm.",
        "en": "A {asked} is not listed in the SFS documents – the {fam} is only available from {lmin} mm.",
        "fr": "Une {asked} n'est pas listée dans la documentation SFS – la {fam} existe seulement à partir de {lmin} mm.",
        "it": "Una {asked} non è elencata nella documentazione SFS – la {fam} esiste solo da {lmin} mm.",
    },
    "range_over": {
        "de": "Die {fam} gibt es nur bis {lmax} mm.",
        "en": "The {fam} is only available up to {lmax} mm.",
        "fr": "La {fam} existe seulement jusqu'à {lmax} mm.",
        "it": "La {fam} arriva solo fino a {lmax} mm.",
    },
    "range_under": {
        "de": "Die {fam} gibt es erst ab {lmin} mm.",
        "en": "The {fam} is only available from {lmin} mm.",
        "fr": "La {fam} existe seulement à partir de {lmin} mm.",
        "it": "La {fam} esiste solo da {lmin} mm.",
    },
    "nonexistent_gap": {
        "de": "Eine {asked} ist in den SFS-Unterlagen nicht aufgeführt.",
        "en": "A {asked} is not listed in the SFS documents.",
        "fr": "Une {asked} n'est pas listée dans la documentation SFS.",
        "it": "Una {asked} non è elencata nella documentazione SFS.",
    },
    "longest": {
        "de": "Längste Ausführung: {code}, Materialnummer {no}.",
        "en": "Longest version: {code}, material no. {no}.",
        "fr": "Version la plus longue : {code}, n° matériel {no}.",
        "it": "Versione più lunga: {code}, n. materiale {no}.",
    },
    "not_found": {
        "de": "Eine {asked} habe ich in den Unterlagen nicht gefunden.",
        "en": "I could not find a {asked} in the documents.",
        "fr": "Je n'ai pas trouvé de {asked} dans la documentation.",
        "it": "Non ho trovato una {asked} nella documentazione.",
    },
}


def _cite(ev: EvidenceItem) -> str:
    return f"({ev.source.label})"


def premise_answer(pr: PremiseResult, lang: Lang) -> Draft | None:
    """Trap handling: the user asks for a product/length that does not exist."""
    issue = next((i for i in pr.issues if i.kind == "nonexistent"), None) or next(
        (i for i in pr.issues if i.kind == "not_found"), None
    )
    if issue is None or not issue.family_rows:
        return None
    # rows without a length (e.g. variants that differ by drive or coating only) cannot give a length range
    rows = sorted((r for r in issue.family_rows if r["length_mm"] is not None), key=lambda r: r["length_mm"])
    if not rows:
        return None
    lo, hi = rows[0], rows[-1]
    fam = hi["family_code"]
    e1 = _row_evidence("E1", lo, "product_range", L["row"]["en"].format(code=lo["product_code"], L=_fmt_mm(lo["length_mm"]), no=lo["material_no"], pu=lo["pu"]))
    e2 = _row_evidence("E2", hi, "product_range", L["row"]["en"].format(code=hi["product_code"], L=_fmt_mm(hi["length_mm"]), no=hi["material_no"], pu=hi["pu"]))
    asked = codes._TIMES.sub("×", codes.clean(issue.surface))  # "4,8x51" -> "4,8×51": one code token for the whitelist
    # the asked product is not documented: say so in the result's category too, the facts around it are pointers
    # (C35: SY-022/047/085/099/103 "R50-LN da 240 mm?" were scored as confident answers, i.e. FPs)
    d = Draft(route="template", evidence=[e1, e2], refusal_category="not_documented")
    single = lo["length_mm"] == hi["length_mm"]  # one documented length: "only in 38 mm", not "from 38 to 38"
    a_len = issue.length if getattr(issue, "length", None) is not None else codes.split(codes.key(issue.surface))[1]
    if issue.kind == "nonexistent":
        key = "nonexistent_single" if single else "nonexistent"
        if not single and a_len is not None:
            key = ("nonexistent_over" if a_len > hi["length_mm"] else "nonexistent_under" if a_len < lo["length_mm"]
                   else "nonexistent_gap")
        s1 = L[key][lang].format(asked=asked, fam=fam, lmin=_fmt_mm(lo["length_mm"]), lmax=_fmt_mm(hi["length_mm"]))
        d.confidence = "Hoch"
    else:
        rkey = "range_single" if single else "range"
        if not single and a_len is not None:
            rkey = "range_over" if a_len > hi["length_mm"] else "range_under" if a_len < lo["length_mm"] else ""
        s1 = L["not_found"][lang].format(asked=asked) + (" " + L[rkey][lang].format(
            fam=fam, lmin=_fmt_mm(lo["length_mm"]), lmax=_fmt_mm(hi["length_mm"])
        ) if rkey else "")
        d.confidence = "Mittel"
    # neighbouring documented lengths (below/above the asked length), like the SFS experts answer;
    # without an asked length: the longest version
    asked_len = issue.length if hasattr(issue, "length") else None
    if asked_len is None:
        _f, asked_len = codes.split(codes.key(issue.surface))
    below = [r for r in rows if asked_len is not None and r["length_mm"] < asked_len]
    above = [r for r in rows if asked_len is not None and r["length_mm"] > asked_len]
    neigh = ([below[-1]] if below else []) + ([above[0]] if above else [])
    # a variant letter that does not exist on an existing length ("BS-6,1×60-B"): the plain row of that length is the
    # documented article, not the lengths around it (which read as if ×60 did not exist)
    variant = re.search(r"-\s?(?:B|P|SP)$", asked)
    plain = [r for r in rows if asked_len is not None and r["length_mm"] == asked_len] if variant else []
    if plain:
        neigh = plain[:1]
    if neigh:
        e3 = _row_evidence("E3", neigh[0], "product_range", "\n".join(
            L["row"]["en"].format(code=r["product_code"], L=_fmt_mm(r["length_mm"]), no=r["material_no"], pu=r["pu"]) for r in neigh))
        d.evidence.append(e3)
        items = ", ".join(
            f"{r['product_code']} ({NO_WORD[lang]} {r['material_no']}, {PU_WORD[lang]} {_fmt_int(r['pu'], lang)})" for r in neigh
        )
        s2 = (PLAIN if plain else NEIGH)[lang].format(items=items)
        s2_ev = ["E3"]
    else:
        s2 = L["longest"][lang].format(code=hi["product_code"], no=hi["material_no"])
        s2_ev = ["E2"]
    d.sentences = [f"{s1} {s2.rstrip('.')} {_cite(e2)}."]
    d.claims = [
        Claim(text=s1, evidence_ids=["E1", "E2"], quote=e1.text + " | " + e2.text),
        Claim(text=s2, evidence_ids=s2_ev, quote=d.evidence[-1].text),
    ]
    # the asked length under the belted/loose sibling of the SAME material (-M- only; a carbon-steel sibling for a
    # stainless request misleads, C25 SY-202 "BS-S-6,1×120" got BS-6,1×120)
    if asked_len is not None:
        def stem(code: str) -> str:
            return codes.key(re.split(r"\s*[×x]\s*\d", code)[0])

        def base(code: str) -> str:
            return stem(re.sub(r"-M-", "-", code))

        sib = [dict(r) for r in facts._q("SELECT * FROM product_range WHERE length_mm=? AND valid=1 ORDER BY product_code",
                                         (asked_len,))
               if base(r["product_code"]) == base(asked) and stem(r["product_code"]) != stem(asked)]
        if sib:
            e4 = _row_evidence(f"E{len(d.evidence) + 1}", sib[0], "product_range", "\n".join(
                L["row"]["en"].format(code=r["product_code"], L=_fmt_mm(r["length_mm"]), no=r["material_no"], pu=r["pu"])
                for r in sib))
            d.evidence.append(e4)
            s3 = SIBLING[lang].format(L=_fmt_mm(asked_len), items=", ".join(
                f"{r['product_code']} ({NO_WORD[lang]} {r['material_no']})" for r in sib))
            d.sentences.append(f"{s3.rstrip('.')} {_cite(e4)}.")
            d.claims.append(Claim(text=s3, evidence_ids=[e4.id], quote=e4.text))
    return d


SIBLING = {
    "de": "In {L} mm dokumentiert ist: {items}.",
    "en": "Documented in {L} mm: {items}.",
    "fr": "Documenté en {L} mm : {items}.",
    "it": "Documentato in {L} mm: {items}.",
}


NEIGH = {
    "de": "Nächste dokumentierte Längen: {items}.",
    "en": "Nearest documented lengths: {items}.",
    "fr": "Longueurs documentées les plus proches : {items}.",
    "it": "Lunghezze documentate più vicine: {items}.",
}
PLAIN = {
    "de": "Dokumentiert ist diese Länge ohne Variante: {items}.",
    "en": "This length is documented without the variant: {items}.",
    "fr": "Cette longueur est documentée sans la variante : {items}.",
    "it": "Questa lunghezza è documentata senza la variante: {items}.",
}
NO_WORD = {"de": "Mat.-Nr.", "en": "material no.", "fr": "n° matériel", "it": "n. materiale"}
PU_WORD = {"de": "VPE", "en": "PU", "fr": "UE", "it": "conf."}


def matno_answer(mat_nos: list[str], lang: Lang) -> Draft | None:
    for no in mat_nos:
        rows = facts.by_material_no(no)
        if not rows:
            continue
        # prefer catalogue rows in DE for DE questions (expert answers cite the catalogue), else product sheet
        rows.sort(key=lambda r: (0 if (r["_table"] == "cat_article") == (lang == "de") else 1))
        r = rows[0]
        code = r.get("product_code")
        pu = r.get("pu")
        desc = ""
        if r.get("description"):
            desc = f" – {r['description']}"
        elif r.get("length_mm"):
            desc = {"de": f" – Länge {_fmt_mm(r['length_mm'])} mm", "en": f" – length {_fmt_mm(r['length_mm'])} mm",
                    "fr": f" – longueur {_fmt_mm(r['length_mm'])} mm", "it": f" – lunghezza {_fmt_mm(r['length_mm'])} mm"}[lang]
        pu_s = L["pu"][lang].format(pu=_fmt_int(pu, lang)) if pu else ""
        ev = _row_evidence("E1", r, r["_table"], f"{code} | no {no} | L {r.get('length_mm')} | PU {pu} | {r.get('description') or ''}")
        s = L["matno"][lang].format(no=no, code=code, desc=desc, pu=pu_s)
        d = Draft(route="template", evidence=[ev])
        d.sentences = [f"{s} {_cite(ev)}."]
        d.claims = [Claim(text=s, evidence_ids=["E1"], quote=ev.text)]
        return d
    return None


def range_answer(pr: PremiseResult, question: str, slots: Slots, lang: Lang) -> Draft | None:
    """Material number / packaging unit / length range for named products and families."""
    import re as _re

    # "Welche Länge TIA für RP50x150n?": a sized product + another family asks for the documented pairing
    from .selection import pair_answer

    pair = pair_answer(question, slots, pr, lang)
    if pair is not None:
        return pair

    # an exact code without a length (a plate variant "FI-P-16,0-EPDM") is its own row too: the writer otherwise
    # read the packing unit as a length (loop round 19: "Welche Länge hat FI-P-16,0-EPDM?" -> "200 mm")
    exact_nolen = [r for r in pr.resolved if r.exists and r.length is None and facts.product_rows(r.key)]
    exist = [r for r in pr.resolved if r.exists and r.length is not None] + exact_nolen
    fams = [r for r in pr.resolved if r.length is None and (r.family_known or r.exists) and r not in exact_nolen]
    d = Draft(route="template")
    n = 0

    def _key(row: dict[str, Any]) -> str:
        return "row" if row.get("length_mm") is not None else "row_nolen"

    def row_text(row: dict[str, Any]) -> str:
        return L[_key(row)]["en"].format(code=row["product_code"], L=_fmt_mm(row["length_mm"]), no=row["material_no"], pu=row["pu"])

    def add_row(row: dict[str, Any]) -> None:
        nonlocal n
        n += 1
        txt = L[_key(row)][lang].format(code=row["product_code"], L=_fmt_mm(row["length_mm"]), no=row["material_no"], pu=_fmt_int(row["pu"], lang))
        ev = _row_evidence(f"E{n}", row, "product_range", row_text(row))
        d.evidence.append(ev)
        d.sentences.append(f"{txt} {_cite(ev)}.")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))

    for r in exist[:3]:
        rows = facts.product_rows(r.key)
        if rows:
            add_row(rows[0])
    asks_range = any(w in question.lower() for w in ("bis zu welcher", "welche längen", "which lengths", "longest", "längste", "range", "longueurs", "lunghezze", "available lengths", "gibt es", "lengths",
                                                       # "DT-6,3 : quelle est la longueur la plus grande ?" (C35 SY-172)
                                                       "plus grande", "plus long", "più lung", "più grande", "maximal",
                                                       "maximum", "max."))
    asked_lengths = {float(x) for x in _re.findall(r"(\d{2,3})\s*mm", question)}
    for r in fams[:2]:
        rows = facts.range_rows(r.family or r.key)
        if not rows:
            continue
        # a length named in the question ("die 300 mm") -> that exact row
        for row in rows:
            if row["length_mm"] in asked_lengths and not any(row["product_code"] == c.text.split(":")[0] for c in d.claims):
                add_row(row)
        if not (asks_range or not asked_lengths):
            continue
        if all(row.get("length_mm") is None for row in rows):
            # no length dimension (stress plates, tools): list the variants instead of a length range. A membrane
            # named in the question picks its variant; a membrane with no variant is "not documented", never the
            # whole list (bench PQ-034: "FI-P-16,0 für Bitumenbahnen" got the PVC row at High)
            memb = _membranes(question)
            if memb:
                picked = [row for row in rows if _row_membrane(row, memb)]
                if not picked:
                    n += 1
                    e_all = _row_evidence(f"E{n}", rows[0], "product_range", "\n".join(row_text(row) for row in rows))
                    s_ = NO_VARIANT[lang].format(fam=rows[0]["family_code"], m="/".join(sorted(memb)).upper()
                                                 .replace("BIT", "Bitumen").replace("BLACK", "EPDM (schwarz)"),
                                                 lst=", ".join(row["product_code"] for row in rows))
                    d.evidence.append(e_all)
                    d.sentences.append(f"{s_} {_cite(e_all)}.")
                    d.claims.append(Claim(text=s_, evidence_ids=[e_all.id], quote=e_all.text))
                    d.notes.append("not_documented")
                    continue
                rows = picked
            for row in rows[:4]:
                add_row(row)
            continue
        rows = [row for row in rows if row.get("length_mm") is not None]
        lo, hi = rows[0], rows[-1]
        n += 1
        # one evidence item holding the whole range table (all rows), so every number is whitelisted against it
        e_all = _row_evidence(f"E{n}", hi, "product_range", "\n".join(row_text(row) for row in rows))
        s_ = L["range"][lang].format(fam=hi["family_code"], lmin=_fmt_mm(lo["length_mm"]), lmax=_fmt_mm(hi["length_mm"]))
        pu_note = ""
        if len({row["pu"] for row in rows if row.get("pu")}) > 1:
            parts = []
            prev = None
            for row in rows:
                if row["pu"] != prev:
                    parts.append((row["length_mm"], row["pu"]))
                    prev = row["pu"]
            pu_note = {"de": " VPE: ", "en": " PU: ", "fr": " UE : ", "it": " Confezione: "}[lang] + ", ".join(
                f"{_fmt_int(pu, lang)} {'St.' if lang == 'de' else 'pcs' if lang == 'en' else 'pces' if lang == 'fr' else 'pz'} ({'ab' if lang == 'de' else 'from' if lang == 'en' else 'dès' if lang == 'fr' else 'da'} {_fmt_mm(lm)} mm)"
                for lm, pu in parts
            ) + "."
        d.evidence.append(e_all)
        d.sentences.append(f"{(s_ + pu_note).rstrip('.')} {_cite(e_all)}.")
        d.claims.append(Claim(text=s_ + pu_note, evidence_ids=[e_all.id], quote=e_all.text))
        if asks_range:
            s2 = L["longest"][lang].format(code=hi["product_code"], no=hi["material_no"])
            d.sentences.append(f"{s2.rstrip('.')} {_cite(e_all)}.")
            d.claims.append(Claim(text=s2, evidence_ids=[e_all.id], quote=e_all.text))
        if _SCREW_TOO.search(question):
            # "R50-LN sleeve - what lengths and which screw goes with it?" (C35 SY-194 answered the lengths only)
            cw = [dict(x) for x in facts._q("SELECT * FROM combine_with WHERE family_key=?", (codes.key(hi["family_code"]),))]
            fx = list(dict.fromkeys(x["partner_code"] for x in cw if x["partner_type"] in ("fastener", "sleeve")))
            if fx:
                n += 1
                ev = _row_evidence(f"E{n}", cw[0], "combine_with", f"{cw[0]['family_code']} products to combine with: "
                                   + "; ".join(f"{x['partner_code']} ({x['partner_type']})" for x in cw))
                d.evidence.append(ev)
                s3 = SCREWS[lang].format(fam=hi["family_code"], lst=", ".join(fx))
                d.sentences.append(f"{s3} {_cite(ev)}.")
                d.claims.append(Claim(text=s3, evidence_ids=[ev.id], quote=ev.text))
    return d if d.claims else None


NO_VARIANT = {
    "de": "Für {m} ist keine Variante der {fam} dokumentiert; dokumentierte Varianten: {lst}",
    "en": "No {fam} variant for {m} is documented; documented variants: {lst}",
    "fr": "Aucune variante {fam} pour {m} n'est documentée ; variantes documentées : {lst}",
    "it": "Nessuna variante {fam} per {m} è documentata; varianti documentate: {lst}",
}
_MEMB_Q = (("pvc", r"\bPVC\b"), ("tpo", r"\b(?:TPO|FPO)\b"), ("epdm", r"\bEPDM\b"),
           ("black", r"schwarz|\bblack\b|\bnoire?\b|\bner[oa]\b"), ("bit", r"bitum"))


def _membranes(question: str) -> set[str]:
    return {k for k, rx in _MEMB_Q if re.search(rx, question, re.I)}


def _row_membrane(row: dict[str, Any], memb: set[str]) -> bool:
    """Does this variant row belong to the membrane(s) named? 'black' alone or with EPDM picks the black EPDM row;
    plain EPDM picks the EPDM rows (both colours)."""
    code = (row.get("product_code") or "").upper()
    desc = (row.get("description") or "").upper()
    if "black" in memb:
        return "BLACK" in code or "SCHWARZ" in desc
    for m in memb:
        if m == "tpo" and ("TPO" in code or "FPO" in code):
            return True
        if m in ("pvc", "epdm") and m.upper() in code:
            return True
        if m == "bit" and "BIT" in code:
            return True
    return False


# asks WHICH screw ("…and which screw goes with it?"); a bare "vite" is just the noun ("la vite più corta", L1 diff)
_SCREW_TOO = re.compile(r"\b(?:welche[rn]?|which|what|quelles?|quels?|quale|quali)\s+(?:\w+\s+)?(?:schraube|befestiger|"
                        r"screw|fastener|vis\b|fixation|vite\b|fissaggi)", re.I)
SCREWS = {
    "de": "Laut Produktdatenblatt ist {fam} kombinierbar mit: {lst}",
    "en": "Per the product sheet, {fam} combines with: {lst}",
    "fr": "Selon la fiche produit, {fam} se combine avec : {lst}",
    "it": "Secondo la scheda prodotto, {fam} si combina con: {lst}",
}
