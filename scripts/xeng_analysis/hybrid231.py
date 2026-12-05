"""Offline router simulation on the 231: per item take ours or another engine's scored outcome, by our route."""
import json, glob, sys, collections, os
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../runs"))
def load(tag): return {json.loads(l)["item"]["id"]: json.loads(l) for l in open(sorted(glob.glob(f"xeng_{tag}_2*.jsonl"))[-1], encoding="utf-8")}
ours, other = load("alpine"), load(sys.argv[1])
route = {i: (r["result"] or {}).get("route", "error") for i, r in ours.items()}
print("our routes:", collections.Counter(route.values()))
def agg(pick, name):
    pts = fp = cor = 0; outs = collections.Counter()
    for i in ours:
        s = pick(i)["score"]; pts += s["score"]; fp += bool(s["false_positive"]); outs[s["outcome"]] += 1
    print(f"{name:<46} score={pts:+7.1f} FP={fp:3} correct_answer={outs['correct_answer']:3} needless_refusal={outs['needless_refusal']:3}")
agg(lambda i: ours[i], "ours_only")
agg(lambda i: other[i], f"{sys.argv[1]}_only")
agg(lambda i: ours[i] if route[i] in ("template", "refuse", "clarify") else other[i], "H1 ours on template/refuse/clarify, else other")
agg(lambda i: ours[i] if route[i] == "template" else other[i], "H2 ours on template, else other")
agg(lambda i: ours[i] if route[i] in ("template", "clarify") or (route[i] == "refuse" and (ours[i]["result"] or {}).get("refusal_category") != "not_documented") else other[i],
    "H4 ours unless our answer is rag / not_documented")
