"""Build the retrieval eval question list: the 108 benchmark dev cases (core evidence) + the hybrid 15-question dev gold.

    python scripts/xeng_retrieval/make_questions.py   -> data/derived/engines/retrieval/{questions,gold}.jsonl
Gold rows: {"set", "id", "locators": [{"file": basename, "page": int|None, "sheet": str|None}]}. Never test_5.
"""
import json
from pathlib import Path, PurePosixPath

WS = Path(__file__).resolve().parents[3]
KIT = WS / "data/derived/engines/kit/kit"
OUT = WS / "data/derived/engines/retrieval"
REPO = WS / "alpinedescent"


def jl(p):
    return [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines() if x.strip()]


qtext = {q["id"]: q["question"] for q in jl(KIT / "questions.jsonl")}
qs, gold = [], []
for case in jl(KIT / "development-labels.jsonl"):
    locs = [{"file": loc["file"].lower(), "page": loc.get("page"), "sheet": loc.get("sheet")}
            for g in case.get("evidence", []) if g.get("level") == "core" for loc in g.get("any", [])]
    if locs:
        qs.append({"set": "dev108", "id": case["id"], "question": qtext.get(case["id"], case["question"])})
        gold.append({"set": "dev108", "id": case["id"], "locators": locs})
practice = {}
for name in ("SFS_training_set_10.jsonl", "SFS_extra_training_set_10.jsonl"):
    for r in jl(REPO / "practice_set" / name):
        practice[r["ID"]] = r["Question"]
for g in jl(WS / "wt-hybrid/eval/retrieval_gold_dev.jsonl"):
    locs = [{"file": PurePosixPath(x["file"]).name.lower(), "page": p, "sheet": None} for x in g["gold"] for p in x["pages"]]
    qs.append({"set": "hybrid15", "id": g["id"], "question": practice[g["id"]]})
    gold.append({"set": "hybrid15", "id": g["id"], "locators": locs})
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "questions.jsonl").write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in qs), encoding="utf-8")
(OUT / "gold.jsonl").write_text("".join(json.dumps(g, ensure_ascii=False) + "\n" for g in gold), encoding="utf-8")
from collections import Counter
print(Counter(q["set"] for q in qs), "sheet locators:", sum(1 for g in gold for l in g["locators"] if l["sheet"]))
