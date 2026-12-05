import glob, json, os, subprocess
KIT = os.path.abspath("../jakob/kit")
def grp(i):
    return "practice/product (FS,PQ)" if i.split("-")[0] in ("FS", "PQ") else "Jakob-only (D,B,V1,DEV)"
files = {e: sorted(glob.glob(f"jakob108_{e}_2*.predictions.jsonl"))[-1] for e in ("jakob", "ghassen8b")}
for e, p in files.items():
    out = subprocess.run(["uv", "run", "--no-project", "--python", "3.12", "python", "score.py", "score", "development-labels.jsonl",
                          "--predictions", os.path.abspath(p), "--details"], cwd=KIT, capture_output=True, text=True, encoding="utf-8")
    det = json.loads(out.stdout)["details"]; agg = {}
    for r in det:
        g = agg.setdefault(grp(r["id"]), [0, 0, 0, 0])
        g[0] += 1; g[1] += r["outcome_correct"]; g[2] += r["core_answer_correct"]
        g[3] += bool({c.get("reason") for c in r["unsupported_claims"] if isinstance(c, dict)} & {"forbidden_claim", "technical_value_mismatch"})
    print(f"{e:<14}", "  ".join(f"{k}: n={v[0]} outcome={v[1]} core={v[2]} wrong={v[3]}" for k, v in sorted(agg.items())))
