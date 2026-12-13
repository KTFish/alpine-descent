"""Offline router simulation on the 108-case benchmark.

Per case, take ours or another engine's prediction, by our route.
"""
import glob, json, os, subprocess, sys
KIT = os.path.abspath("../clef/kit")
def load(p): return {json.loads(l)["id"]: json.loads(l) for l in open(p, encoding="utf-8")}
ours = load(sorted(glob.glob("dev108_alpine_routes_*.predictions.jsonl"))[-1])
routes = {k: v["route"] for k, v in load(sorted(glob.glob("dev108_alpine_routes_*.routes.jsonl"))[-1]).items()}
other_name = sys.argv[1] if len(sys.argv) > 1 else "hybrid70b"
other = load(sorted(f for f in glob.glob(f"dev108_{other_name}_2*.predictions.jsonl"))[-1])
print("our routes:", {r: list(routes.values()).count(r) for r in set(routes.values())})
variants = {
    "ours_only": lambda i: ours[i],
    f"{other_name}_only": lambda i: other[i],
    "H1 ours on template/refuse/clarify, else other": lambda i: ours[i] if routes[i] in ("template", "refuse", "clarify") else other[i],
    "H2 ours on template, else other": lambda i: ours[i] if routes[i] == "template" else other[i],
    "H3 ours on template/refuse, else other": lambda i: ours[i] if routes[i] in ("template", "refuse") else other[i],
}
for name, pick in variants.items():
    path = os.path.abspath(f"hybrid_{other_name}_{name.split()[0]}.predictions.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        for i in ours: f.write(json.dumps(pick(i), ensure_ascii=False) + "\n")
    out = subprocess.run(["uv", "run", "--no-project", "--python", "3.12", "python", "score.py", "score", "development-labels.jsonl",
                          "--predictions", path, "--details"], cwd=KIT, capture_output=True, text=True, encoding="utf-8")
    d = json.loads(out.stdout); m = d["development"]; det = d["details"]
    wrong = sum(bool({c.get("reason") for c in r["unsupported_claims"] if isinstance(c, dict)} & {"forbidden_claim", "technical_value_mismatch"}) for r in det)
    trap = sum(r["outcome"] in ("answer", "sourced_correction") for r in det if r["expected_outcome"] in ("insufficient_evidence", "clarification"))
    c = lambda k: m[k]["count"]
    print(f"{name:<48} outcome={c('outcome_accuracy'):3} core={c('core_answer_accuracy'):3} grounded={c('grounded_core_accuracy'):3} strict={c('strict_pass'):3} wrong_fact={wrong:2} trap_answered={trap:2}/23 needless={c('needless_refusal_rate')}")
