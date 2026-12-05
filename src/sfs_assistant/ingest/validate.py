"""Validators for the structured fact tables (run after parsing, before writing).

Every finding is appended to `validation_log`. Failing product_range rows are kept with valid=0 and an
`issues` text; failing rows of other tables are skipped. Nothing is dropped silently.

Pure helpers (`is_matno`, `looks_truncated`, `cl_violations`) are unit-tested on synthetic data.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from ..core import codes

MATNO_OK = re.compile(r"\d{6,7}")
MATNO_ANY = re.compile(r"\d{5,7}")


# ---------------------------------------------------------------- pure helpers
def is_matno(s: str | None) -> bool:
    """Material / article number: 6–7 digits."""
    return bool(s) and bool(MATNO_OK.fullmatch(str(s)))


def looks_truncated(s: str | None, others: list[str] | tuple[str, ...] = ()) -> bool:
    """A number that is too short, or a strict prefix of another number seen for the same item."""
    if not s:
        return True
    s = str(s)
    if not s.isdigit() or len(s) < 6:
        return True
    return any(o != s and str(o).startswith(s) for o in others)


def cl_violations(values: list[int | None]) -> list[int]:
    """Indices where CL max decreases within a selection table.

    Equal values are allowed (two fastener variants for the same CL). None (row without CL) is ignored. A drop back
    to the first value of the current run starts a new run (the same CL series repeated, e.g. for another pack
    size) and is not a violation."""
    bad: list[int] = []
    prev: int | None = None
    run_start: int | None = None
    for i, v in enumerate(values):
        if v is None:
            continue
        if prev is None:
            prev = run_start = v
            continue
        if v < prev:
            if v == run_start:
                prev = v
                continue
            bad.append(i)
            continue
        prev = v
    return bad


# ---------------------------------------------------------------- log collector
@dataclass
class Log:
    entries: list[dict[str, Any]] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)

    def add(
        self,
        tbl: str,
        doc_id: str | None,
        page: int | None,
        severity: str,
        rule: str,
        message: str,
        payload: Any = None,
    ) -> None:
        self.entries.append(
            {
                "tbl": tbl,
                "doc_id": doc_id,
                "page": page,
                "severity": severity,
                "message": f"[{rule}] {message}",
                "payload": json.dumps(payload, ensure_ascii=False, default=str) if payload is not None else None,
            }
        )
        self.counts[(tbl, rule, severity)] += 1


def _flag(row: dict, msg: str) -> None:
    row["valid"] = 0
    row["issues"] = (row.get("issues") + "; " if row.get("issues") else "") + msg


def _warn(row: dict, msg: str) -> None:
    row["issues"] = (row.get("issues") + "; " if row.get("issues") else "") + msg


# ---------------------------------------------------------------- product_range
def validate_product_range(rows: list[dict], meta: list[dict], log: Log) -> None:
    # material no. format
    for r in rows:
        m = r.get("material_no")
        if is_matno(m):
            continue
        if m and MATNO_ANY.fullmatch(m) and r.get("_matno_reread"):
            # 5-digit number confirmed by re-reading the words at the right margin: genuine short number
            _warn(r, "5-digit material no. (confirmed from text layer)")
            log.add(
                "product_range",
                r["doc_id"],
                r["page"],
                "warn",
                "matno_5digit",
                f"{r['product_code']}: 5-digit material no. kept",
                {"material_no": m},
            )
            continue
        _flag(r, f"material no. not 6-7 digits: {m!r}")
        log.add(
            "product_range",
            r["doc_id"],
            r["page"],
            "error",
            "matno_format",
            f"{r['product_code']}: material no. {m!r}",
            None,
        )

    # duplicate mat-no within one source table
    by_tbl: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_tbl[r["_table"]].append(r)
    for tid, rs in by_tbl.items():
        cnt = Counter(r["material_no"] for r in rs if r.get("material_no"))
        for r in rs:
            if r.get("material_no") and cnt[r["material_no"]] > 1:
                _flag(r, "duplicate material no. in table")
                log.add(
                    "product_range",
                    r["doc_id"],
                    r["page"],
                    "error",
                    "matno_duplicate",
                    f"{r['product_code']}: {r['material_no']} repeated in table {tid}",
                )

    # code ×L equals L column (single products only; sets 'A/B' and ranges are skipped)
    for r in rows:
        code = r["product_code"]
        if "/" in code or r.get("length_mm") is None:
            continue
        _fam, ln = codes.split(r["code_key"])
        if ln is None:
            continue
        if abs(float(ln) - float(r["length_mm"])) > 0.01:
            _flag(r, f"code length {ln} != L column {r['length_mm']}")
            log.add(
                "product_range", r["doc_id"], r["page"], "error", "code_length", f"{code}: ×{ln} vs L={r['length_mm']}"
            )

    # PU positive int
    for r in rows:
        pu = r.get("pu")
        if pu is None:
            raw = json.loads(r.get("extra") or "{}").get("pu_raw")
            log.add(
                "product_range",
                r["doc_id"],
                r["page"],
                "warn",
                "pu_missing",
                f"{r['product_code']}: PU not parsed (raw {raw!r})",
            )
        elif not (isinstance(pu, int) and pu > 0):
            _flag(r, f"PU not a positive int: {pu!r}")
            log.add("product_range", r["doc_id"], r["page"], "error", "pu_format", f"{r['product_code']}: PU {pu!r}")

    # row count vs regex hits inside the table region
    for m in meta:
        n_rows = sum(1 for r in by_tbl.get(m["table"], []) if "×" in r["product_code"] or "x" in r["product_code"])
        if m["expected"] != n_rows:
            log.add(
                "product_range",
                m["doc_id"],
                m["page"],
                "warn",
                "row_count",
                f"table {m['table']}: parsed {n_rows} coded rows, text layer has {m['expected']} CODE×L hits",
            )


# ---------------------------------------------------------------- cat_article / cat_selection
def validate_cat_article(rows: list[dict], log: Log) -> list[dict]:
    keep = []
    for r in rows:
        pu = r.get("pu")
        if r.get("art_no") and not MATNO_ANY.fullmatch(r["art_no"]):
            log.add(
                "cat_article",
                r["doc_id"],
                r["page"],
                "error",
                "artno_format",
                f"{r['product_code']}: art. no. {r['art_no']!r} skipped",
            )
            continue
        if r.get("art_no") and not is_matno(r["art_no"]):
            log.add(
                "cat_article",
                r["doc_id"],
                r["page"],
                "warn",
                "artno_5digit",
                f"{r['product_code']}: 5-digit art. no. {r['art_no']}",
            )
        if pu is not None and pu <= 0:
            log.add("cat_article", r["doc_id"], r["page"], "error", "pu_format", f"{r['product_code']}: PU {pu}")
            continue
        keep.append(r)
    return keep


def validate_cat_selection(rows: list[dict], log: Log) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["_seq"]].append(r)
    for seq, rs in groups.items():
        # one CL value per source row (carbon/stainless layouts emit two output rows per source row)
        src_order: list[tuple] = []
        first_of: dict[tuple, dict] = {}
        for r in rs:
            if r["_src"] not in first_of:
                first_of[r["_src"]] = r
                src_order.append(r["_src"])
        vals = [first_of[s]["cl_max_mm"] for s in src_order]
        for i in cl_violations(vals):
            s = src_order[i]
            r0 = first_of[s]
            log.add(
                "cat_selection",
                r0["doc_id"],
                r0["page"],
                "error",
                "cl_monotonic",
                f"table {seq}: CL max {vals[i]} after {vals[i - 1] if i else None}; row skipped",
                {"fastener": r0.get("fastener_code"), "sleeve": r0.get("sleeve_code")},
            )
            for r in rs:
                if r["_src"] == s:
                    r["_drop"] = True
    for r in rows:
        for k in ("fastener_art", "sleeve_art"):
            v = r.get(k)
            if v and not MATNO_ANY.fullmatch(v):
                log.add("cat_selection", r["doc_id"], r["page"], "error", "artno_format", f"{k}={v!r}; row skipped")
                r["_drop"] = True
        for k in ("fastener_pu", "sleeve_pu"):
            v = r.get(k)
            if v is not None and v <= 0:
                log.add("cat_selection", r["doc_id"], r["page"], "error", "pu_format", f"{k}={v!r}; row skipped")
                r["_drop"] = True
    return [r for r in rows if not r.get("_drop")]


# ---------------------------------------------------------------- cross-check sheet vs catalogue
def cross_check(pr_rows: list[dict], cat_rows: list[dict], log: Log) -> None:
    """Compare material numbers per code_key between product sheets and catalogues (as sets: a code can
    legitimately have more than one number, e.g. an own-brand and a private-label article)."""
    cat_by_key: dict[str, list[dict]] = defaultdict(list)
    for c in cat_rows:
        if c.get("art_no"):
            cat_by_key[c["code_key"]].append(c)
    pr_by_key: dict[str, list[dict]] = defaultdict(list)
    for r in pr_rows:
        if r.get("material_no"):
            pr_by_key[r["code_key"]].append(r)
    all_pr: dict[str, set[str]] = defaultdict(set)
    for r in pr_rows:
        if r.get("material_no"):
            all_pr[r["material_no"]].add(r["code_key"])
    for k, prs in pr_by_key.items():
        cats = cat_by_key.get(k)
        if not cats:
            continue
        pr_nums = {r["material_no"] for r in prs}
        for cat_name in sorted({c["catalogue"] for c in cats}):
            cs = [c for c in cats if c["catalogue"] == cat_name]
            cat_nums = {c["art_no"] for c in cs}
            if pr_nums & cat_nums:
                continue
            cat_all: dict[str, set[str]] = defaultdict(set)
            for c in cat_rows:
                if c["catalogue"] == cat_name and c.get("art_no"):
                    cat_all[c["art_no"]].add(c["code_key"])
            # parse-error signatures: a truncated number, or a number that belongs to another code (row shift).
            # The side whose number belongs to another code is the suspect one.
            pr_trunc = all(
                looks_truncated(n, list(cat_nums)) and any(c.startswith(n) for c in cat_nums) for n in pr_nums
            )
            pr_shift = any(cat_all.get(n, {k}) - {k} for n in pr_nums)
            cat_shift = any(all_pr.get(n, {k}) - {k} for n in cat_nums)
            cat_trunc = all(looks_truncated(n, list(pr_nums)) for n in cat_nums)
            if pr_trunc or pr_shift:
                pr_rule, pr_sev = ("xcheck_truncated" if pr_trunc else "xcheck_shifted"), "error"
                cat_rule, cat_sev = pr_rule, "warn"
            elif cat_shift or cat_trunc:
                pr_rule, pr_sev = ("xcheck_cat_shifted" if cat_shift else "xcheck_cat_short"), "warn"
                cat_rule, cat_sev = pr_rule, ("error" if cat_shift else "warn")
            else:  # consistent, different numbering in the two documents (e.g. renumbered articles)
                pr_rule = cat_rule = "xcheck_differs"
                pr_sev = cat_sev = "warn"
            for c in cs:
                log.add(
                    "cat_article",
                    c["doc_id"],
                    c["page"],
                    cat_sev,
                    cat_rule,
                    f"{c['product_code']}: catalogue art. {c['art_no']} not in product sheet {sorted(pr_nums)}",
                )
            for r in prs:
                msg = f"{r['product_code']}: {r['material_no']} vs catalogue {cat_name} {sorted(cat_nums)}"
                log.add("product_range", r["doc_id"], r["page"], pr_sev, pr_rule, msg)
                if pr_sev == "error":
                    _flag(r, f"material no. vs catalogue ({cat_name}) {sorted(cat_nums)}: {pr_rule}")
                else:
                    _warn(r, f"catalogue ({cat_name}) lists {sorted(cat_nums)}")


def summary(data: dict[str, list[dict]], log: Log) -> str:
    lines = ["rows per table:"]
    for t, rows in data.items():
        extra = ""
        if t == "product_range":
            extra = f"  (valid=0: {sum(1 for r in rows if r.get('valid') == 0)})"
        lines.append(f"  {t:22s} {len(rows):6d}{extra}")
    lines.append("validation findings (table / rule / severity: count):")
    for (t, rule, sev), n in sorted(log.counts.items()):
        lines.append(f"  {t:16s} {rule:18s} {sev:5s} {n}")
    return "\n".join(lines)
