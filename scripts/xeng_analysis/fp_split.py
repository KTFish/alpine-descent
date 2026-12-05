import json, glob, re, sys
ABST = re.compile(r"no information|not (?:specified|provided|listed|stated|contain|include|available|mention)|do(?:es)? not (?:provide|contain|include|mention|list|specify)|there is no |"
                  r"nicht (?:enthalten|angegeben|aufgef|dokument|vorhanden|spezifiziert)|keine (?:Angabe|Information)|"
                  r"aucune (?:information|donnée|mention)|ne (?:contiennent|mentionnent|précisent|fournissent) pas|n'est pas (?:indiqu|précis|mentionn)|"
                  r"non (?:è|sono) (?:presente|presenti|indicat|riportat|specificat)|nessuna informazione", re.I)
for eng in sys.argv[1:]:
    f = sorted(glob.glob(f"../../runs/xeng_{eng}_*.jsonl"))[-1]
    rows = [json.loads(l) for l in open(f, encoding="utf-8")]
    fp = [r for r in rows if r["score"].get("outcome") == "false_positive"]
    ab = [r for r in fp if ABST.search(r["answer"] or "")]
    print(f"{eng}: FP {len(fp)}; of which phrased as abstention {len(ab)}; remaining FP {len(fp) - len(ab)}  ({f.split('/')[-1]})")
