"""Score ranked_*.jsonl against gold.jsonl: recall@1/5/8/20, MRR@20, p50/p95 latency, per gold set.

    python scripts/xeng_retrieval/score.py   (stdlib)
A hit = a retrieved (file basename, physical page) equal to any core locator of the case (case-insensitive name).
Sheet locators (xlsx) match on the file name alone. Ranks count retrieved items (chunks or pages), as each pipeline
hands them to its writer, so a pipeline returning two chunks of one page spends two slots on it.
"""
import json
import statistics
from pathlib import Path

OUT = Path(__file__).resolve().parents[3] / "data/derived/teammates/retrieval"
gold = {(g["set"], g["id"]): g["locators"] for g in map(json.loads, (OUT / "gold.jsonl").read_text(encoding="utf-8").splitlines())}


def hit(item, locs):
    name, page = (item[0] or "").lower(), item[1]
    return any(name == l["file"] and (l["sheet"] is not None or l["page"] == page) for l in locs)


def p95(xs):
    xs = sorted(xs)
    return xs[max(0, int(round(0.95 * len(xs))) - 1)]


lines = ["| retriever | set | n | R@1 | R@5 | R@8 | R@20 | MRR@20 | p50 ms | p95 ms |", "|---|---|---|---|---|---|---|---|---|---|"]
for f in sorted(OUT.glob("ranked_*.jsonl")):
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    for s in ("jakob108", "ghassen15"):
        rs = [r for r in rows if r["set"] == s]
        first = []
        for r in rs:
            locs = gold[(s, r["id"])]
            rank = next((i + 1 for i, it in enumerate(r["ranked"][:20]) if hit(it, locs)), None)
            first.append(rank)
        n = len(rs)
        rec = {k: sum(1 for x in first if x and x <= k) for k in (1, 5, 8, 20)}
        mrr = sum(1 / x for x in first if x) / n
        ms = [r["ms"] for r in rs]
        lines.append(f"| {f.stem[7:]} | {s} | {n} | " + " | ".join(f"{rec[k]}" for k in (1, 5, 8, 20))
                     + f" | {mrr:.3f} | {statistics.median(ms):.0f} | {p95(ms):.0f} |")
text = "\n".join(lines)
(OUT / "retrieval_scores.md").write_text(text + "\n", encoding="utf-8")
print(text)
