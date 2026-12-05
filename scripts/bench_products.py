"""Out-of-tuning benchmark: Jan's 34 product questions (material no. / PU lookups and nonexistent lengths).

The questions were written on the retrieval branch, not for this pipeline, and no fix round used them. Scoring is
deterministic, no LLM judge:
- "Answer" items: correct if the expected material number and PU appear and the answer is not a refusal or a
  question back; false positive if the answer is confident but lacks the expected material number.
- "No answer" items: correct if the answer says the product/variant is not documented or asks back; false positive
  otherwise (it presented a nonexistent product as real).
- Citation: the product sheet named in "Source of truth" is cited.

    uv run python -m scripts.bench_products --file ../data/derived/bench/product_questions.jsonl
The JSONL stays outside the repo only because it lives on another branch; it holds no SFS text.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from src.sfs_assistant.pipeline import answer

NEG = re.compile(r"nicht (?:in den|aufgef|dokument|gefunden|gelistet|verfügbar)|not (?:listed|documented|found|available)|"
                 r"keine?\b.*(?:dokument|aufgef)|non (?:document|élencat|elencat|trouv)|n'est pas|gibt es nicht|"
                 r"does not exist|existiert nicht|nur (?:als|in|bis)|only (?:available|in|up to)", re.I)


def digits(s: str) -> str:
    return re.sub(r"[^\d]", "", s)


def score(item: dict, res) -> tuple[str, bool]:
    ans = res.answer or ""
    route = getattr(res, "route", "")
    asks = bool(getattr(res, "clarifying_question", None))
    sources = " ".join(f"{s.path} {s.label}" for s in res.sources)
    sheet = item.get("Source of truth", "").split("/")[-1].split("_")[0].replace(".", ",").lower()
    cited = bool(sheet) and sheet.replace(",", "") in re.sub(r"[ ,.]", "", sources.lower())
    nums = {digits(m) for m in re.findall(r"\b\d[\d'’.\s]{4,9}\d\b", ans)}
    if item["Expected result"] == "Answer":
        mat, pu = str(item["Material no."]), str(item["PU"])
        has_mat = mat in nums or mat in digits(ans)
        has_pu = re.search(rf"(?<![\d.]){pu[:-3] + '[.’\' ]?' + pu[-3:] if len(pu) > 3 else pu}(?!\d)", ans) is not None
        if route in ("refuse", "refusal", "clarify") or (asks and not has_mat):
            return "needless_refusal", cited
        if has_mat and has_pu:
            return "correct", cited
        if has_mat:
            return "partial", cited
        return "false_positive", cited
    if route in ("refuse", "refusal", "clarify") or asks or NEG.search(ans):
        return "correct_refusal", cited
    return "false_positive", cited


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="../data/derived/bench/product_questions.jsonl")
    ap.add_argument("--out", default="../data/derived/bench/product_questions_result.jsonl")
    ap.add_argument("--engine", default="alpine", help="alpine | ghassen | jan2 | jakob (teammate services)")
    a = ap.parse_args()
    answer_fn = answer
    if a.engine != "alpine":
        from src.sfs_assistant.engines import remote

        answer_fn = remote.engine(a.engine)
    items = [json.loads(line) for line in Path(a.file).read_text(encoding="utf-8").splitlines() if line.strip()]
    counts: dict[str, int] = {}
    cites = 0
    lat = []
    with open(a.out, "w", encoding="utf-8") as f:
        for it in items:
            t = time.perf_counter()
            res = answer_fn(it["Question"])
            dt = time.perf_counter() - t
            lat.append(dt)
            out, cited = score(it, res)
            counts[out] = counts.get(out, 0) + 1
            cites += cited
            print(f"{it['ID']} {it['Expected result']:<9} {out:<16} cited={int(cited)} {dt:5.2f}s | "
                  f"{(res.answer or '').splitlines()[0][:110]}")
            f.write(json.dumps({"id": it["ID"], "outcome": out, "cited": cited, "duration_s": round(dt, 3),
                                "answer": res.answer, "route": getattr(res, "route", "")}, ensure_ascii=False) + "\n")
    lat.sort()
    print("\n", counts, f"cited {cites}/{len(items)}",
          f"p50 {lat[len(lat) // 2]:.2f}s p95 {lat[int(len(lat) * 0.95) - 1]:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
