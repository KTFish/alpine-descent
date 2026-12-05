import json, glob, os, re
os.chdir(os.path.dirname(os.path.abspath(__file__)))
K = ("outcome_accuracy","core_answer_accuracy","grounded_core_accuracy","strict_pass","unsupported_answer_rate","needless_refusal_rate","citation_accuracy","clarification_outcome_accuracy")
for f in sorted(glob.glob("jakob108_*.summary.json")):
    m = json.load(open(f, encoding="utf-8")); m = m.get("development", m)
    lat = m.get("latency_seconds", {})
    print(f"{f[9:-13]:<40}", " ".join(f"{k.split('_')[0][:5]}={m[k]['count']}/{m[k]['total']}" for k in K if k in m), f"p50={lat.get('p50')} p95={lat.get('p95')}")
