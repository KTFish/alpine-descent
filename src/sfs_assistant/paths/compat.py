"""Compatibility path: two named products -> the product sheets' "products to combine with" rows (SQL only).

Answers only positively, from a documented row ("FI-R-20 Tülle mit TIA kombinierbar?" -> the TIA-T25-6,3 sheet lists
"FI-R-20n + FI-P-16,0"). No row means nothing is claimed: the caller falls through to retrieval, never to "not
compatible" (a missing row is not proof; see gates/premise.py for the same rule on product existence).
"""

from __future__ import annotations

import re
from typing import Any

from ..core import codes
from ..core.types import Claim, EvidenceItem, Lang, Slots
from ..gates.premise import PremiseResult
from ..retrieval import facts
from .base import Draft
from .template import _cite, _row_evidence

ROW = {
    "de": "{a} ist im Produktdatenblatt als Kombinationsprodukt für {b} aufgeführt: {partner}",
    "en": "The {b} product sheet lists {a} as a product to combine with: {partner}",
    "fr": "La fiche produit {b} mentionne {a} parmi les produits à combiner : {partner}",
    "it": "La scheda prodotto {b} elenca {a} tra i prodotti da combinare: {partner}",
}


# another brand, or "instead of": the question is not about the documented pair (SY-149 "Hilti Dübel statt DT-4,8
# mit RP50n" would have been answered "DT-4,8 + RP50n combinable")
_NOT_PAIR = re.compile(r"statt|anstelle|instead|au lieu|invece|al posto|hilti|würth|wuerth|rawl|ejot|fischer|"
                       r"spit\b|etanco|faynot|berner|\bwind|spacing|abstand|calcul|berechn", re.I)


def _variants(r: codes.Resolved) -> set[str]:
    out = {r.key}
    if r.family:
        out.add(r.family)
    return out | {codes.strip_n(v) for v in out}


def compat_answer(question: str, pr: PremiseResult, lang: Lang) -> Draft | None:
    if _NOT_PAIR.search(question) or pr.issues:
        return None
    res = [r for r in pr.resolved if r.family_known]
    if len(res) < 2:
        return None
    rows: list[dict[str, Any]] = []
    for a in res:
        for b in res:
            if a is b:
                continue
            fa = _variants(a)
            fb = {codes.strip_n(v) for v in _variants(b)}
            for r in facts._q(f"SELECT * FROM combine_with WHERE family_key IN ({','.join('?' * len(fa))})", tuple(fa)):
                pk = codes.strip_n(r["partner_key"] or "")
                # the partner cell may be a combination ("FI-R-20n + FI-P-16,0"): match any of its parts
                parts = {codes.strip_n(p) for p in (r["partner_key"] or "").split("+")} | {pk}
                if any(p == v or p.startswith(v + "X") for p in parts for v in fb):
                    rows.append({**dict(r), "_asked": b.surface})
    if not rows:
        return _matrix_answer(res, lang)
    d = Draft(route="template", confidence="Hoch")
    by_sheet: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        lst = by_sheet.setdefault(r["family_code"], [])
        if r["partner_code"] not in {x["partner_code"] for x in lst} and len(lst) < 3:
            lst.append(r)
    for n, (fam, lst) in enumerate(by_sheet.items(), 1):
        r0 = lst[0]
        partners = "; ".join(x["partner_code"] for x in lst)
        txt = ROW[lang].format(a=r0["_asked"], b=fam, partner=partners)
        ev = _row_evidence(f"E{n}", r0, "combine_with", f"{fam} products to combine with: " + "; ".join(
            f"{x['partner_code']} ({x['partner_type']}). {x['description'] or ''}" for x in lst))
        d.evidence.append(ev)
        d.sentences.append(f"{txt} {_cite(ev)}.")
        d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d


MX_NO = {
    "de": "Nicht dokumentiert: In der System- und Produktübersicht ist {f} nicht mit {c} markiert. {f} ist markiert "
          "mit: {fl}. {c} ist markiert mit: {cl}",
    "en": "Not documented: the System and Product Overview does not mark {f} with {c}. {f} is marked with: {fl}. "
          "{c} is marked with: {cl}",
    "fr": "Non documenté : la vue d'ensemble des systèmes et produits ne marque pas {f} avec {c}. {f} est marqué "
          "avec : {fl}. {c} est marqué avec : {cl}",
    "it": "Non documentato: la panoramica sistemi e prodotti non indica {f} con {c}. {f} è indicato con: {fl}. "
          "{c} è indicato con: {cl}",
}


def _matrix_answer(res: list[codes.Resolved], lang: Lang) -> Draft | None:
    """No sheet row for the pair: the System and Product Overview is a full grid (every fastener row x every
    sleeve/plate column), so an unmarked cell for two products that are both in it is a documented "not marked"
    (SY-087 "IR2-4,8 avec douille RP50n ?", SY-161 "DT-6,3 mit RP50n?"). Positive cells are left to the sheet rows."""
    if len(res) != 2:
        return None
    mx = [dict(r) for r in facts._q("SELECT * FROM system_matrix")]
    if not mx:
        return None

    def comp_parts(r: dict[str, Any]) -> set[str]:
        return {codes.strip_n(x) for x in (r["component_key"] or "").split("+")}

    fast = comp = None
    for a in res:
        va = {codes.strip_n(v) for v in _variants(a)}
        if any(codes.strip_n(r["fastener_key"]) in va for r in mx):
            fast = fast or (a, va)
        elif any(comp_parts(r) & va for r in mx):
            comp = comp or (a, va)
    if not fast or not comp:
        return None
    (fa, fv), (ca, cv) = fast, comp
    on = [r for r in mx if r["recommended"] and codes.strip_n(r["fastener_key"]) in fv]
    if not on or any(comp_parts(r) & cv for r in on):
        return None  # marked together (or the fastener has no marks): not this path's call
    c_on = [r for r in mx if r["recommended"] and comp_parts(r) & cv]
    fl = list(dict.fromkeys(r["component_code"] for r in on))
    cl = list(dict.fromkeys(r["fastener_code"] for r in c_on))
    if not cl:
        return None
    src = facts.source_for(on[0]["doc_id"], on[0]["page"], on[0]["page_pdf"])

    ev = EvidenceItem(id="E1", kind="row", source=src, table="system_matrix", score=1.0,
                      text=f"{fa.surface} marked: {' | '.join(fl)} || {ca.surface} marked: {' | '.join(cl)}",
                      row=on[0])
    more = ", …" if len(cl) > 6 else ""
    fmore = ", …" if len(fl) > 6 else ""  # loop round 22: 15 partners listed for DT-4,8
    txt = MX_NO[lang].format(f=fa.surface, c=ca.surface, fl=", ".join(fl[:6]) + fmore, cl=", ".join(cl[:6]) + more).replace("….", "…")
    d = Draft(route="template", confidence="Hoch", refusal_category="not_documented")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    return d


# "Welche Teller passen zur IR2-4,8?" (one product, no build-up) got the sizing clarify (loop round 26): the product
# sheet's "products to combine with" rows, else the System and Product Overview marks, of the asked kind
_USE_Q = re.compile(r"membran|bahn|insulation|dämm|isolant|isolam|isolation|wofür|what for|used for", re.I)
USE = {
    "de": "Laut Produktdatenblatt {p}: \"{q}\"",
    "en": "Per the {p} product sheet: \"{q}\"",
    "fr": "Selon la fiche produit {p} : « {q} »",
    "it": "Secondo la scheda prodotto {p}: \"{q}\"",
}
_LEN_W = re.compile(r"läng|length|longueur|lunghezz|wie lang|how long|größe|sizes", re.I)
_PLATE_W = re.compile(r"teller|scheibe|stress plate|\bplates?\b|washer|plaquette|rondelle|piastr|rondell", re.I)
_SLEEVE_W = re.compile(r"tülle|sleeve|douille|boccol|hülse", re.I)
_WHICH_GOES = re.compile(r"(?:welche|which|what|quel|quale)\w*\b.{0,40}(?:pass|fit|go(?:es)? with|combin|kombin|"
                         r"\bzu[rm]?\b|\bwith\b|avec|\bcon\b|abbin|va\b|vont|vanno|gehör)"
                         # "Teller für BS-4,8x140 auf Stahl 120 mm?" (loop round 89 got an RAG thread-length answer)
                         r"|^\W*(?:teller|lastverteilteller|tülle\w*|sleeves?|stress plates?|plates?|plaquettes?|douilles?|"
                         r"piastr[ae]|boccol[ae])\s+(?:für|zu[rm]?|for|pour|per)\b"
                         # "Quale piastra per IR2-4,8?" (loop round 95 asked for substrate and build-up)
                         r"|\b(?:welche\w*|which|what|quel\w*|quale)\s+(?:teller|lastverteilteller|tülle\w*|sleeves?|"
                         r"stress plates?|plates?|plaquettes?|douilles?|piastr[ae]|boccol[ae])\s+(?:für|zu[rm]?|for|pour|"
                         r"per)\b"
                         # "Can the IR2-4,8 be used with sleeves?" asked "which product?" (fresh v2, 5 Dec)
                         r"|\b(?:used|use|usable|verwend\w*|einsetz\w*|utilis\w*|usa\w*|utilizz\w*)\s+(?:with|mit|avec|"
                         r"con)\s+(?:a\s+|an\s+|einer\s+|une\s+|una\s+|des\s+|delle\s+)?(?:sleeves?|tüllen?|douilles?|"
                         r"boccol[ae]|stress plates?|plates?|tellern?|plaquettes?|piastr[ae])(?![a-z])", re.I)
PARTNERS = {
    "de": "{p} ist kombinierbar mit: {lst}",
    "en": "{p} can be combined with: {lst}",
    "fr": "{p} se combine avec : {lst}",
    "it": "{p} si combina con: {lst}",
}
_SUB_MX = {"steel": "steel", "timber": "timber", "concrete": "concrete", "aerated": "aerated"}

NO_KIND = {
    "de": "Nicht dokumentiert: Im Produktdatenblatt von {p} ist keine {k} aufgeführt; dort genannte Kombinationsprodukte: {lst}",
    "en": "Not documented: the product sheet of {p} lists no {k}; the products it lists to combine with: {lst}",
    "fr": "Non documenté : la fiche produit de {p} ne mentionne aucune {k} ; produits à combiner indiqués : {lst}",
    "it": "Non documentato: la scheda prodotto di {p} non indica alcuna {k}; prodotti da combinare indicati: {lst}",
}
_KIND_W = {"sleeve": {"de": "Tülle", "en": "sleeve", "fr": "douille", "it": "boccola"},
           "stress plate": {"de": "Teller", "en": "stress plate", "fr": "plaquette", "it": "piastra"}}


def _no_kind(a: Any, va: list[str], want: str, lang: Lang) -> Draft | None:
    """The sheet lists partners, but none of the asked kind ("Welche Tülle für TPR-6,3?" asked for substrate and
    build-up, loop round 112: the rivet's sheet lists stress plates only)."""
    rows = [dict(r) for r in facts._q(f"SELECT * FROM combine_with WHERE family_key IN ({','.join('?' * len(va))})",
                                      tuple(va))]
    parts = [r for r in rows if (r["partner_type"] or "") in ("sleeve", "stress plate")]
    if not parts or any((r["partner_type"] or "") == want for r in rows):
        return None
    ev = _row_evidence("E1", rows[0], "combine_with", f"{rows[0]['family_code']} products to combine with: "
                       + "; ".join(f"{r['partner_code']} ({r['partner_type']})" for r in rows))
    lst = ", ".join(dict.fromkeys(r["partner_code"] for r in parts))
    txt = NO_KIND[lang].format(p=rows[0]["family_code"], k=_KIND_W[want][lang], lst=lst)
    d = Draft(route="template", confidence="Mittel")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} {_cite(ev)}.")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    d.refusal_category = "not_documented"
    return d


def partners_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    from .template import _SCREW_TOO

    if sl.build_up_mm is not None or pr.issues or _NOT_PAIR.search(question):
        return None
    res = [r for r in pr.resolved if r.family_known]
    # a plate or sleeve named + "which screw?" (SY-089 "IF-70x70 plate – which screws?", SY-139 "MW-40-LBS – zu
    # welcher Schraube?" asked back for the substrate): the sheet's own fastener partners
    screw_rows = []
    # not with a length question ("R50-LN sleeve - what lengths and which screw?", C40 SY-194): the range path answers both
    if _SCREW_TOO.search(question) and len(res) == 1 and not sl.substrate and not _LEN_W.search(question):
        va0 = _variants(res[0])
        screw_rows = [dict(r) for r in facts._q(
            f"SELECT * FROM combine_with WHERE family_key IN ({','.join('?' * len(va0))})", tuple(va0))
            if (r["partner_type"] or "") == "fastener"]
    if not screw_rows and not _WHICH_GOES.search(question):
        return None
    want = "fastener" if screw_rows else \
        "stress plate" if _PLATE_W.search(question) else "sleeve" if _SLEEVE_W.search(question) else None
    if want is None or len(res) != 1:
        return None
    a = res[0]
    va = _variants(a)
    rows = [dict(r) for r in facts._q(f"SELECT * FROM combine_with WHERE family_key IN ({','.join('?' * len(va))})",
                                      tuple(va)) if (r["partner_type"] or "") == want]
    if rows:
        lst = list(dict.fromkeys(r["partner_code"] for r in rows))
        ev = _row_evidence("E1", rows[0], "combine_with", f"{rows[0]['family_code']} products to combine with: "
                           + "; ".join(f"{r['partner_code']} ({r['partner_type']})" for r in rows))
        label = _cite(ev)
    else:
        sv = {codes.strip_n(v) for v in va}
        kind = "Stress plate" if want == "stress plate" else "/ Sleeve"
        mx = [dict(r) for r in facts._q("SELECT * FROM system_matrix WHERE recommended")
              if codes.strip_n(r["fastener_key"] or "") in sv and (r["kind"] or "").endswith(kind)]
        if sl.substrate in _SUB_MX:
            mx = [r for r in mx if _SUB_MX[sl.substrate] in (r["substrate"] or "").lower()]
        if not mx:
            return _no_kind(a, va, want, lang)
        lst = list(dict.fromkeys(r["component_code"] for r in mx))
        src = facts.source_for(mx[0]["doc_id"], mx[0]["page"], mx[0]["page_pdf"])

        ev = EvidenceItem(id="E1", kind="row", source=src, table="system_matrix", score=1.0, row=mx[0],
                          text=f"{a.surface} marked: " + " | ".join(f"{r['substrate']}: {r['component_code']}" for r in mx))
        label = f"({src.label})"
    # the sheet's partners hold for the family: "BS-4,8 …", not "BS-4,8x140 …" (loop round 89)
    fam_code = (rows[0]["family_code"] if rows else None) or a.surface
    txt = PARTNERS[lang].format(p=fam_code, lst=", ".join(lst[:8]) + (", …" if len(lst) > 8 else ""))
    d = Draft(route="template", confidence="Hoch")
    if screw_rows:
        d.notes.append("no_buildup_question")  # a plate's screw list needs no CL (C40 SY-089, SY-139)
    d.evidence.append(ev)
    d.sentences.append(f"{txt} {label}.")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    if screw_rows and _USE_Q.search(question):
        # "IF-70x70 plate - membrane or just insulation?": the sheet's own Description sentence, quoted (C40 SY-089)
        doc = screw_rows[0].get("doc_id")
        pg = facts._q("SELECT doc_id, page_printed AS page, page_pdf, text FROM pages WHERE doc_id=? AND page_pdf=1",
                      (doc,)) if doc else []
        if pg:
            m = re.search(r"Description\s+(.+?\.)\s", " ".join(pg[0]["text"].split()))
            if m and len(m.group(1)) < 300:
                src2 = facts.source_for(pg[0]["doc_id"], pg[0]["page"] or 1, 1)
                ev2 = EvidenceItem(id="E2", kind="page", source=src2, text=m.group(1), score=1.0)
                t2 = USE[lang].format(p=fam_code, q=m.group(1))
                d.evidence.append(ev2)
                d.sentences.insert(0, f"{t2} ({src2.label}).")
                d.claims.insert(0, Claim(text=t2, evidence_ids=[ev2.id], quote=ev2.text))
    return d


# ---- "Quali fissaggi per calcestruzzo cellulare?" (C37 SY-056: the writer listed 2 of 3 fasteners from plate sheets):
# the System and Product Overview matrix lists every fastener per substrate and material
_WHICH_FASTENER = re.compile(
    r"(?<![^\W\d_])(?:welche[rns]?|which|what|quel(?:le)?s?|qual[ei]|che|alle|all|tutti|toutes|tous|liste?)\s+(?:\w+\s+){0,2}?(?:schraube|befestiger|befestigung|"
    r"fastener|screw|fixation|fixations|vis\b|fissagg|vit[ei]\b)", re.I)
_ALSO_PART = re.compile(r"tülle|tuelle|hülse|sleeve|douille|boccol|tulle|teller|plate|plaquette|rondell|piastr|"
                        r"isotak|isofast|isoweld|membran|bahn|pvc|tpo|fpo|epdm", re.I)
_FAST_SUB = {"steel": "Steel substrate", "timber": "Timber substrate", "concrete": "Concrete substrate",
             "aerated": "Aerated concrete substrate"}
_SUB_NAME = {
    "steel": {"de": "Stahltrapezblech", "en": "steel deck", "fr": "tôle d'acier", "it": "lamiera grecata in acciaio"},
    "timber": {"de": "Holz", "en": "timber", "fr": "bois", "it": "legno"},
    "concrete": {"de": "Beton", "en": "concrete", "fr": "béton", "it": "calcestruzzo"},
    "aerated": {"de": "Porenbeton", "en": "aerated concrete", "fr": "béton cellulaire", "it": "calcestruzzo cellulare"},
}
_MAT_NAME = {"Carbon steel": {"de": "Kohlenstoffstahl", "en": "carbon steel", "fr": "acier au carbone", "it": "acciaio al carbonio"},
             "Stainless steel": {"de": "Edelstahl", "en": "stainless steel", "fr": "acier inoxydable", "it": "acciaio inox"}}
SUB_FAST = {
    "de": "Laut System- und Produktübersicht sind für {sub} diese Befestiger aufgeführt: {lst}",
    "en": "Per the System and Product Overview, these fasteners are listed for {sub}: {lst}",
    "fr": "Selon la vue d'ensemble des systèmes et produits, ces fixations sont indiquées pour {sub} : {lst}",
    "it": "Secondo la panoramica sistemi e prodotti, per {sub} sono indicati questi fissaggi: {lst}",
}


def substrate_fasteners_answer(question: str, sl: Slots, pr: PremiseResult, lang: Lang) -> Draft | None:
    """Which fasteners for a substrate, nothing else named: the overview matrix's fastener list per material."""
    if pr.resolved or sl.build_up_mm is not None or sl.board or sl.substrate not in _FAST_SUB \
            or not _WHICH_FASTENER.search(question) or _ALSO_PART.search(question):
        # "Which screws and sleeve … on concrete?" (FS-X01): the selection tables' combinations answer both parts
        return None
    from .selection import _PUMICE_Q

    if _PUMICE_Q.search(question):
        # "pumice concrete deck – which fastener?" (C38 SY-034): the slot says concrete, but Bimsbeton is its own
        # catalogue substrate and the overview matrix does not list it
        return _pumice_fasteners(lang)
    rows = [dict(r) for r in facts._q("SELECT * FROM system_matrix WHERE substrate=? ORDER BY id",
                                      (_FAST_SUB[sl.substrate],))]
    if not rows:
        return None
    by_mat: dict[str, list[str]] = {}
    for r in rows:
        by_mat.setdefault(r["fastener_material"] or "", [])
        if r["fastener_code"] not in by_mat[r["fastener_material"] or ""]:
            by_mat[r["fastener_material"] or ""].append(r["fastener_code"])
    lst = "; ".join(f"{', '.join(v)} ({_MAT_NAME.get(k, {}).get(lang, k)})" for k, v in by_mat.items())

    src = facts.source_for(rows[0]["doc_id"], rows[0]["page"], rows[0]["page_pdf"])
    ev = EvidenceItem(id="E1", kind="row", source=src, table="system_matrix", score=1.0, row=rows[0],
                      text=f"{_FAST_SUB[sl.substrate]} fasteners: "
                           + " | ".join(f"{k}: {', '.join(v)}" for k, v in by_mat.items()))
    txt = SUB_FAST[lang].format(sub=_SUB_NAME[sl.substrate][lang], lst=lst)
    # the overview is not the whole range (FS-X07 gold: the catalogue's product index adds TI-6,3 for concrete), so
    # add the catalogue index's extra fasteners for this substrate and say the list may be incomplete (Mittel)
    d = Draft(route="template", confidence="Mittel")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    have = {codes.key(c) for v in by_mat.values() for c in v}
    extra = [dict(r) for r in facts._q("SELECT * FROM cat_product_index WHERE substrate=? ORDER BY cat_page",
                                       (sl.substrate,)) if codes.key(r["code"]) not in have]
    if extra:
        src2 = facts.source_for(extra[0]["doc_id"], extra[0]["page_pdf"], extra[0]["page_pdf"])
        ev2 = EvidenceItem(id="E2", kind="row", source=src2, table="cat_product_index", score=1.0, row=extra[0],
                           text=f"Catalogue product index, {sl.substrate}: "
                                + ", ".join(f"{r['code']} (p. {r['cat_page']})" for r in extra))
        txt2 = CAT_EXTRA[lang].format(sub=_SUB_NAME[sl.substrate][lang], lst=", ".join(r["code"] for r in extra))
        d.evidence.append(ev2)
        d.sentences.append(f"{txt2} ({src2.label}).")
        d.claims.append(Claim(text=txt2, evidence_ids=[ev2.id], quote=ev2.text))
    d.sentences.append(INCOMPLETE[lang])
    return d


PUMICE = {
    "de": "Für Bimsbeton führt der Flachdach-Katalog diese Befestiger: {lst}; die System- und Produktübersicht führt "
          "Bimsbeton nicht",
    "en": "For pumice concrete the flat roof catalogue lists these fasteners: {lst}; the System and Product Overview "
          "does not cover pumice concrete",
    "fr": "Pour le béton de ponce, le catalogue toiture plate indique ces fixations : {lst} ; la vue d'ensemble des "
          "systèmes ne couvre pas le béton de ponce",
    "it": "Per il calcestruzzo di pomice il catalogo tetti piani indica questi fissaggi: {lst}; la panoramica sistemi "
          "non copre il calcestruzzo di pomice",
}


def _pumice_fasteners(lang: Lang) -> Draft | None:

    rows = [dict(r) for r in facts._q("SELECT * FROM cat_product_index WHERE substrate='pumice' ORDER BY cat_page")]
    if not rows:
        return None
    src = facts.source_for(rows[0]["doc_id"], rows[0]["page_pdf"], rows[0]["page_pdf"])
    ev = EvidenceItem(id="E1", kind="row", source=src, table="cat_product_index", score=1.0, row=rows[0],
                      text="Catalogue product index, pumice: " + ", ".join(f"{r['code']} (p. {r['cat_page']})"
                                                                         for r in rows))
    txt = PUMICE[lang].format(lst=", ".join(r["code"] for r in rows))
    d = Draft(route="template", confidence="Mittel")
    d.evidence.append(ev)
    d.sentences.append(f"{txt} ({src.label}).")
    d.claims.append(Claim(text=txt, evidence_ids=[ev.id], quote=ev.text))
    d.sentences.append(INCOMPLETE[lang])
    return d


CAT_EXTRA = {
    "de": "Der Flachdach-Katalog führt für {sub} zusätzlich: {lst}",
    "en": "The flat roof catalogue additionally lists for {sub}: {lst}",
    "fr": "Le catalogue toiture plate indique en plus pour {sub} : {lst}",
    "it": "Il catalogo tetti piani indica inoltre per {sub}: {lst}",
}
INCOMPLETE = {
    "de": "Die Liste ist möglicherweise nicht vollständig.",
    "en": "The list may not be complete.",
    "fr": "La liste n'est peut-être pas complète.",
    "it": "L'elenco potrebbe non essere completo.",
}
