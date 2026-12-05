"""(b) RAG path: Apertus-70B writes *structured claims* grounded in a labelled evidence pack.

The model never writes free prose directly to the user: it returns claims with evidence ids and verbatim
quotes; verification drops anything unsupported, and rendering adds citations deterministically.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import json_repair

from .. import llm
from ..config import FLAGS, SETTINGS
from ..core.types import Claim, EvidenceItem, Lang, Slots
from .base import Draft

log = logging.getLogger(__name__)

LANG_NAME = {"de": "German", "en": "English", "fr": "French", "it": "Italian"}

SYSTEM = """You are the SFS flat-roof fastening assistant for construction workers and technical staff.
You answer ONLY from the numbered evidence items provided. You have no other knowledge.

Rules:
1. Every factual statement must be supported by one or more evidence items. Cite them by id (e.g. "E2", "P3").
2. Copy numbers, units, product codes and article/material numbers EXACTLY as they appear in the evidence.
3. Never estimate, extrapolate, interpolate or derive values (not from neighbouring sizes, thicknesses or similar
   products). Never invent product codes, article numbers, document names or links.
4. If the evidence does not answer the question, set "answerable" to "no" and give no claims about it.
5. If the question pairs a product with a use the evidence does not document (e.g. a substrate not listed for that
   product), say what IS documented for that product and, if the evidence lists them, which products ARE documented
   for the asked use. Do not provide values for the undocumented combination.
6. If a key input is missing (exact product code, substrate, build-up thickness / clamping length CL, system),
   still give the documented part and add ONE short clarifying question.
7. Newer documents override older ones. Ignore evidence marked "superseded" when newer evidence covers the topic.
8. Prices, stock, EAN codes and wind-load design calculations are never in the evidence: do not answer them.
9. Keep every condition, restriction and the exact strength of statements as in the evidence: "required/must"
   stays required, "recommended" stays recommended, "if installed correctly" stays in the claim. Never turn a
   conditional statement into an unconditional one.
10. Write claims in {lang}, concise and technical, like an SFS application engineer. One fact per claim.
11. For each claim give "quote": a short verbatim excerpt (max 100 characters) copied from the cited evidence
    that supports it. At most 6 claims. Keep the JSON compact.

Return ONLY a JSON object:
{{"answerable": "yes" | "partial" | "no",
  "claims": [{{"text": "...", "evidence": ["E1"], "quote": "...", "core": true}}],
  "clarifying_question": null | "...",
  "list_may_be_incomplete": false}}"""


def _pack(evidence: list[EvidenceItem], max_chars: int = 2600) -> str:
    parts = []
    for e in evidence:
        txt = e.text if len(e.text) <= max_chars else e.text[:max_chars] + " …"
        sup = f" [{e.superseded_note}]" if e.superseded_note else ""
        date = f" | date {e.source.doc_date}" if e.source.doc_date else ""
        parts.append(f"### {e.id} | {e.source.label}{date}{sup}\n{txt}")
    return "\n\n".join(parts)


def _parse(text: str) -> tuple[dict[str, Any] | None, bool]:
    """Writer JSON -> dict. Returns (data, repaired).

    The 8B writer breaks JSON in ~9% of calls (C6: 11 of 121): an inch sign copied from the page (ZA1/4"-M6),
    a \\' escape, a misplaced brace. Those answers used to become "not documented" (7 needless refusals in C6).
    json_repair fixes syntax only; repaired claims go through every verify check like any other claim.
    """
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    m = re.search(r"\{.*\}", t, re.S)
    raw = m.group(0) if m else t
    for candidate in (raw, re.sub(r",\s*([}\]])", r"\1", raw)):  # as is, then without trailing commas
        try:
            data = json.loads(candidate)
            return (data if isinstance(data, dict) else None), False
        except json.JSONDecodeError:
            pass
    if not FLAGS.json_repair:
        return None, False
    try:
        data = json_repair.loads(raw)
    except Exception:  # any repair failure means "no usable JSON"
        return None, False
    return (data, True) if isinstance(data, dict) and data else (None, False)


def generate(question: str, lang: Lang, slots: Slots, evidence: list[EvidenceItem], hints: list[str],
             temperature: float = 0) -> tuple[Draft, dict[str, Any]]:
    user = (
        f"Question ({LANG_NAME[lang]}): {question}\n"
        + (f"Detected: {json.dumps({k: v for k, v in slots.__dict__.items() if v}, ensure_ascii=False)}\n" if slots else "")
        + ("Notes: " + " | ".join(hints) + "\n" if hints else "")
        + "\nEvidence:\n"
        + _pack(evidence)
    )
    messages = [{"role": "system", "content": SYSTEM.format(lang=LANG_NAME[lang])}, {"role": "user", "content": user}]
    info: dict[str, Any] = {}
    if FLAGS.thinking_pass:
        try:
            th = llm.chat(
                [{"role": "system", "content": "Analyse the evidence for the question. Which items answer it, which numbers are exact, what is missing or contradictory (newest wins)? Be brief."},
                 {"role": "user", "content": user}],
                model=SETTINGS.model_large + "-thinking", max_tokens=900, temperature=0,
            )
            analysis = re.sub(r"<\|inner_prefix\|>.*?<\|inner_suffix\|>", "", th.text, flags=re.S).strip() or th.text[-1500:]
            messages.append({"role": "assistant", "content": "Analysis notes: " + analysis[:2000]})
            messages.append({"role": "user", "content": "Now return the JSON."})
            info["thinking_ms"] = th.ms
        except Exception as exc:
            info["thinking_error"] = str(exc)
    res = llm.chat(messages, model=SETTINGS.model_writer, max_tokens=600, temperature=temperature)
    info["gen_ms"] = res.ms
    info["writer"] = SETTINGS.model_writer
    info["gen_tokens"] = res.completion_tokens
    data, repaired = _parse(res.text)
    d = Draft(route="rag", evidence=evidence)
    if repaired:
        info["json_repaired"] = True
    if data is None:
        info["parse_error"] = res.text[:300]
        d.confidence = "Niedrig"
        return d, info
    ids = {e.id for e in evidence}
    for c in data.get("claims") or []:
        if not isinstance(c, dict) or not c.get("text"):
            continue
        ev = [x for x in (c.get("evidence") or []) if x in ids]
        d.claims.append(Claim(text=str(c["text"]).strip(), evidence_ids=ev, quote=str(c.get("quote") or ""), core=bool(c.get("core", True))))
    cq = data.get("clarifying_question")
    d.clarifying_question = str(cq).strip() if cq else None
    info["answerable"] = data.get("answerable")
    if data.get("list_may_be_incomplete"):
        d.notes.append("incomplete")
    return d, info


# ---- self-consistency (FLAGS.self_consistency >= 2)
# The 8B writer is not deterministic on the gateway even at temperature 0: FS-X10 flipped between a correct and a
# wrong answer from run to run (C39-C42). A second sample, drawn in parallel at a higher temperature, tests whether
# a claim is stable: a claim of the main draft is kept only if the second sample states the same product codes and
# numbers (claims without any: a clearly overlapping claim). An unstable claim is dropped before verification.
_KEY_TOK = re.compile(r"[A-Z]{1,5}[A-Z0-9]*(?:[-/][A-Z0-9][\w,]*)+|\d+(?:[.,]\d+)?")


def _keys(text: str) -> set[str]:
    out = set()
    for t in _KEY_TOK.findall(text):
        t = t.replace(".", ",").rstrip(",")
        if re.fullmatch(r"\d", t):
            continue  # single digits ("1 set", list markers) carry no fact on their own
        out.add(t.upper())
    return out


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W\d_]{4,}", text.lower())}


def _backed(claim: Claim, other: list[Claim]) -> bool:
    k = _keys(claim.text)
    pool_text = " ".join(c.text for c in other)
    if k:
        return k <= _keys(pool_text)
    w = _words(claim.text)
    if not w:
        return True
    return any(len(w & _words(c.text)) / max(1, len(w)) >= 0.5 for c in other)


def generate_sc(question: str, lang: Lang, slots: Slots, evidence: list[EvidenceItem], hints: list[str],
                n: int = 2) -> tuple[Draft, dict[str, Any]]:
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=n) as ex:
        futs = [ex.submit(generate, question, lang, slots, evidence, hints, 0 if i == 0 else 0.4) for i in range(n)]
        outs = []
        for f in futs:
            try:
                outs.append(f.result())
            except Exception as exc:  # a failed extra sample never blocks the main draft
                outs.append((None, {"error": str(exc)[:200]}))
    if outs[0][0] is None:
        raise RuntimeError(outs[0][1].get("error", "writer failed"))
    main, info = outs[0]
    others = [d for d, _ in outs[1:] if d is not None]
    if not others or not main.claims:
        info["sc"] = {"samples": 1 + len(others), "kept": len(main.claims), "dropped": 0}
        return main, info
    kept, dropped = [], []
    for c in main.claims:
        (kept if all(_backed(c, o.claims) for o in others) else dropped).append(c)
    info["sc"] = {"samples": 1 + len(others), "kept": len(kept), "dropped": [c.text[:80] for c in dropped],
                  "other_claims": [len(o.claims) for o in others]}
    main.claims = kept
    if dropped:
        main.notes.append("sc_dropped")
    return main, info


REWRITE_SYSTEM = (
    "Translate the user's question into English. Keep product codes, numbers and units exactly as written. "
    "Do not add, explain or expand anything. Output only the translated question."
)


def rewrite_en(question: str) -> str | None:
    try:
        r = llm.chat(
            [{"role": "system", "content": REWRITE_SYSTEM}, {"role": "user", "content": question}],
            model=SETTINGS.model_small, max_tokens=60, temperature=0, timeout=SETTINGS.timeout_gate, retries=0,
        )
        return r.text.strip().splitlines()[0][:300] if r.text.strip() else None
    except Exception as exc:
        log.warning("rewrite failed: %s", exc)
        return None


# ---- answer language: the writer usually follows the question's language, but with English-only evidence it
# sometimes writes English claims (C6: 7 of 39 RAG answers). Asking for the language inside the writer prompt made it
# drop values and translate quotes, so verified claims are translated afterwards instead, and only kept if every
# number and product code survives unchanged.
# product codes contain a digit (BS-6,1, FI-P-16,0); hyphenated words ("Pre-drilling") are not codes
_TOKENS = re.compile(r"[A-Z][A-Za-z]*-[\w,./×x-]*\d[\w,./×x-]*|\d+(?:[.,]\d+)?")


def _tokens(text: str) -> list[str]:
    # list punctuation is not part of a code: "ZVK-4,8×L×L," before "and" but not before "und" (loop round 80 kept an
    # English answer to a German question)
    return sorted(t.rstrip(",./-").replace(",", ".") for t in _TOKENS.findall(text))


def translate_claims(claims: list[Claim], lang: Lang, evidence: list[EvidenceItem] | None = None) -> tuple[int, float]:
    """Translate claims whose text is not in `lang`, in place. Returns (translated count, ms).

    A translation is kept only if its numbers/codes match the original AND (when evidence is given) the 70B support
    check still accepts it against the same evidence: a translation must not change what is claimed
    ("self-threading" -> "self-drilling" was observed). Otherwise the verified original stays.
    """
    from ..core import lang as langmod

    todo = [c for c in claims if langmod.detect(c.text, default=lang) != lang]
    if not todo:
        return 0, 0.0
    src = [c.text for c in todo]
    msg = [
        {"role": "system", "content": (
            f"Translate each string of the JSON list into {LANG_NAME[lang]}. Technical roofing/fastening register. "
            "Keep every product code, number and unit exactly as written. Return only a JSON list of the same length. "
            "Glossary EN | DE | FR | IT: fastener | Befestiger | fixation | fissaggio; sleeve | Tülle | douille | boccola; "
            "stress plate | Lastverteilteller | plaquette de répartition | piastra di ripartizione; pull-through | Durchzug | "
            "déboutonnage | strappo; pull-out | Auszug | arrachement | estrazione; design value | Bemessungswert | "
            "valeur de calcul | valore di progetto; clamping length | Klemmlänge | longueur de serrage | lunghezza di serraggio; "
            "pre-drilling | Vorbohren | pré-perçage | preforatura; aerated concrete | Porenbeton | béton cellulaire | "
            "calcestruzzo cellulare; timber | Holz | bois | legno; steel deck | Stahltrapezblech | bac acier | lamiera grecata; "
            "carbon steel | Kohlenstoffstahl | acier au carbone | acciaio al carbonio; membrane | Abdichtungsbahn | membrane | membrana; "
            "self-threading | gewindeformend | autotaraudeuse | autofilettante; self-drilling | selbstbohrend | autoperceuse | "
            "autoperforante.")},
        {"role": "user", "content": json.dumps(src, ensure_ascii=False)},
    ]
    # two attempts: under gateway load the first call can time out, and then a German question got an English answer
    # (loop round 8 "isoweld Platte für PVC Bahn, welche?")
    out: list[Any] = []
    r = None
    for attempt in range(2):
        try:
            r = llm.chat(msg, model=SETTINGS.model_writer, max_tokens=500, temperature=0.0, timeout=SETTINGS.timeout_verify)
            m = re.search(r"\[.*\]", r.text, re.S)
            out = json.loads(m.group(0)) if m else []
        except Exception as exc:  # keep the verified English claim rather than failing the answer
            log.warning("claim translation failed (attempt %d): %s", attempt + 1, exc)
            continue
        if isinstance(out, list) and len(out) == len(src):
            break
    if r is None:
        return 0, 0.0
    cand = [(c, t.strip()) for c, s, t in zip(todo, src, out if isinstance(out, list) else [])
            if isinstance(t, str) and t.strip() and _tokens(t) == _tokens(s)]
    if evidence is not None and cand:
        import concurrent.futures as cf

        from ..verify import checks

        by_id = {e.id: e.text for e in evidence}

        def ok(pair: tuple[Claim, str]) -> bool:
            c, t = pair
            ev = "\n".join(by_id[i] for i in c.evidence_ids if i in by_id)
            probe = Claim(text=t, evidence_ids=c.evidence_ids, quote=c.quote)
            return bool(ev) and checks.support_p(probe, ev, model=SETTINGS.model_judge) >= checks.TAU_DROP

        with cf.ThreadPoolExecutor(max_workers=6) as ex:
            keep = list(ex.map(ok, cand))
        cand = [pc for pc, k in zip(cand, keep) if k]
    for c, t in cand:
        c.text = t
    return len(cand), r.ms


# ---------------- conditions the writer dropped ----------------
# FS-X04 flipped between correct and false positive across runs (C20/C21/C23): the writer sometimes kept and sometimes
# dropped the memo's condition ("Provided that the membranes are installed correctly, …", "In any case … the
# installation manuals of … must be followed"). The condition sentence of a cited page is added as its own quoted
# claim, so it no longer depends on the writer.
_COND = re.compile(r"\b(?:provided that|as long as|only if|on condition that|in any case|must be (?:followed|observed|"
                   r"considered)|ha(?:s|ve) to be|adhered to|to be considered|if installed correctly|unless)\b", re.I)
_LABEL = re.compile(r"^(?:final statement|summary|conclusion|note|to be considered)\s*:\s*", re.I)
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z•])")
_WORD5 = re.compile(r"[a-zA-Z]{5,}")
_STOP5 = {"which", "there", "these", "their", "about", "would", "should", "could", "other", "where", "while", "every",
          "under", "after", "before", "following", "general", "always"}


def add_conditions(claims: list[Claim], evidence: list[EvidenceItem], en_q: str | None, k: int = 2) -> list[Claim]:
    """Up to k condition sentences from the pages the kept claims cite, most related to the claims first."""
    if not claims:
        return []
    by_id = {e.id: e for e in evidence}
    # 5-letter stems: "membrane(s)", "bitumen/bituminous", "install(ed/ation)" count as the same word
    topic = {w.lower()[:5] for c in claims for w in _WORD5.findall(c.quote or "")} | {
        w.lower()[:5] for w in _WORD5.findall(en_q or "")}
    topic -= {w[:5] for w in _STOP5}
    have = " ".join((c.quote or "") + " " + c.text for c in claims).lower()
    cands: list[tuple[int, str, str]] = []
    for eid in dict.fromkeys(i for c in claims for i in c.evidence_ids):
        ev = by_id.get(eid)
        if not ev or ev.kind != "page":
            continue
        for s in _SENT.split(" ".join((ev.text or "").split())):
            s = _LABEL.sub("", s.strip(" •"))
            if not (40 <= len(s) <= 320) or not _COND.search(s) or s.lower()[:60] in have:
                continue
            overlap = len({w.lower()[:5] for w in _WORD5.findall(s)} & topic)
            if overlap >= 2 and s.lower()[:60] not in {c[2].lower()[:60] for c in cands}:  # letter repeats memo
                cands.append((overlap, eid, s))
    cands.sort(key=lambda x: -x[0])
    out = []
    # a second condition only if it shares at least 3 stems with the claims (no padding with loose sentences)
    cands = [c for i, c in enumerate(cands) if i == 0 or c[0] >= 3]
    for _, eid, s in cands[:k]:
        out.append(Claim(text=s, evidence_ids=[eid], quote=s, core=False, verified=True,
                         checks={"quote": 1.0, "condition": True}))
    return out
