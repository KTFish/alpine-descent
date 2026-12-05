"""Loop regression snapshot: run every loop-round prompt, record route/kind/answer, diff against a baseline.

usage: python regress.py run <tag>          -> ../data/derived/loop_regress/<tag>.jsonl
       python regress.py diff <base> <new>  -> prints the prompts whose kind/route/answer changed
Data stays outside the repo (answers quote SFS documents).
"""
import concurrent.futures as cf
import glob
import json
import os
import re
import sys
import time

OUT = "D:/Projects/SFS-Track-Apertus-Hackathon-Basel/data/derived/loop_regress"
LOOP = "D:/Projects/SFS-Track-Apertus-Hackathon-Basel/data/derived/review/loop_rounds"  # round*.txt, outside the repo


def questions() -> list[str]:
    seen: dict[str, None] = {}
    for f in sorted(glob.glob(os.path.join(LOOP, "round*.txt")), key=lambda p: int(re.findall(r"\d+", os.path.basename(p))[0])):
        for line in open(f, encoding="utf-8"):
            q = line.strip()
            if q:
                seen.setdefault(q, None)
    return list(seen)


def kind(route: str, ans: str) -> str:
    if route == "refuse" or "keine gesicherte Angabe" in ans or "no reliable information" in ans:
        return "refuse"
    if route == "clarify":
        return "clarify"
    if re.match(r"^(Nicht dokumentiert|Not documented|Non documenté|Non documentato)", ans):
        return "not_documented"
    return "answer"


def run(tag: str) -> None:
    sys.path.insert(0, os.getcwd())
    from src.sfs_assistant.pipeline import answer

    qs = questions()
    os.makedirs(OUT, exist_ok=True)

    def one(q: str) -> dict:
        t0 = time.perf_counter()
        try:
            r = answer(q)
            route, ans = r.route, r.answer
        except Exception as e:  # noqa: BLE001
            route, ans = "error", repr(e)
        return {"q": q, "route": route, "kind": kind(route, ans), "answer": ans, "s": round(time.perf_counter() - t0, 2)}

    with cf.ThreadPoolExecutor(4) as ex:
        rows = list(ex.map(one, qs))
    with open(f"{OUT}/{tag}.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter

    print(tag, len(rows), Counter(r["kind"] for r in rows), "errors:", sum(r["route"] == "error" for r in rows))


def diff(base: str, new: str) -> None:
    load = lambda t: {json.loads(l)["q"]: json.loads(l) for l in open(f"{OUT}/{t}.jsonl", encoding="utf-8")}
    a, b = load(base), load(new)
    det = lambda r: r["route"] in ("template", "clarify") or r["kind"] == "refuse"
    for q in b:
        if q not in a:
            continue
        x, y = a[q], b[q]
        if x["kind"] != y["kind"] or (det(x) and det(y) and x["answer"] != y["answer"]):
            print(f"### {q}\n  {x['route']}/{x['kind']}: {x['answer'][:220]!r}\n  {y['route']}/{y['kind']}: {y['answer'][:220]!r}")


if __name__ == "__main__":
    {"run": lambda: run(sys.argv[2]), "diff": lambda: diff(sys.argv[2], sys.argv[3])}[sys.argv[1]]()
