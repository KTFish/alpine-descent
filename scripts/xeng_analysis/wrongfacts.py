"""Per 108-case predictions file: citation-independent wrong-fact count (forbidden claim or technical value mismatch)."""
import glob, json, os, subprocess, sys
KIT = os.path.abspath("../jakob/kit")
for f in sorted(glob.glob("jakob108_*.predictions.jsonl")):
    if "smoke" in f or sum(1 for _ in open(f, encoding="utf-8")) != 108:
        continue
    out = subprocess.run(["uv", "run", "--no-project", "--python", "3.12", "python", "score.py", "score", "development-labels.jsonl",
                          "--predictions", os.path.abspath(f), "--details"], cwd=KIT, capture_output=True, text=True, encoding="utf-8")
    if out.returncode:
        print(f, "ERR", out.stderr[-300:]); continue
    det = json.loads(out.stdout)["details"]
    wrong = [r["id"] for r in det if {c.get("reason") for c in r["unsupported_claims"] if isinstance(c, dict)} & {"forbidden_claim", "technical_value_mismatch"}]
    answered = sum(r["outcome"] in ("answer", "sourced_correction") for r in det)
    expect_no = [r for r in det if r["expected_outcome"] in ("insufficient_evidence", "clarification")]
    answered_when_not = sum(r["outcome"] in ("answer", "sourced_correction") for r in expect_no)
    print(f"{f[9:-18]:<36} answered={answered:3}  wrong_fact_cases={len(wrong):2}  answered_when_expected_no_answer={answered_when_not}/{len(expect_no)}")
