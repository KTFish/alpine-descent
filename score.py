"""Score Alpine Descent JSONL results against the reviewed, private case bank."""

import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import mean, median

from src.benchmark import GRADES, OUTCOMES, validate_partition
from src.evidence import Store
from src.rubric_v2 import canonical, grade_revised, valid_location

FROZEN_DB = "a06ba5c97b16df5588a04f9bec7760f930a9a11e6246600677a74a242643c28c"
WORKING = "development"
SPLITS = (WORKING, "blind")
TECHNICAL = {"answer", "sourced_correction"}
LENGTH = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(mm|cm|m)\b(?![/²³])")
SCALE = {"mm": 1, "cm": 10, "m": 1000}


def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def source_key(source):
    return (source["id"], source["path"], source.get("revision"), source.get("page"),
            source.get("sheet"), source.get("cells"))


class IndexedEvidence:
    def __init__(self, store):
        self.store = store
        self.sources = {}
        self.paths = defaultdict(set)
        self.by_file = defaultdict(list)
        for evidence_id, path in store.db.execute(
            "SELECT e.id, d.path FROM evidence e JOIN document d ON d.id = e.document_id "
            "JOIN passage p ON p.rowid = e.id"
        ):
            filename = Path(path).name
            self.by_file[filename].append(evidence_id)
            self.paths[filename].add(path)

    def source(self, evidence_id):
        if type(evidence_id) is not int:
            return None
        if evidence_id not in self.sources:
            try:
                self.sources[evidence_id] = self.store.source(evidence_id)
            except TypeError:
                self.sources[evidence_id] = None
        return self.sources[evidence_id]

    @lru_cache(maxsize=4096)
    def excerpt(self, evidence_id):
        return self.store.excerpt(evidence_id)

    def matches(self, source, location):
        return (("path" not in location or source["path"] == location["path"])
                and valid_location(self, source, location))

    def verify_locator_paths(self, cases):
        # The project rubric keys on basenames. Confirm those names uniquely
        # identify the reviewed full paths in the pinned SQLite snapshot.
        for case in cases:
            for group in case["evidence"]:
                for locator in group["any"]:
                    paths = self.paths[locator["file"]]
                    if len(paths) > 1 or ("path" in locator and paths and locator["path"] not in paths):
                        raise ValueError(f"Ambiguous or incorrect source path: {case['id']}/{group['id']}")

    def audit(self, cases):
        return [
            {"id": case["id"], "group": group["id"], "level": group["level"],
             "passage_ids": sorted({
                 evidence_id
                 for location in group["any"]
                 for evidence_id in self.by_file[location["file"]]
                 if self.matches(self.source(evidence_id), location)
             })}
            for case in cases for group in case["evidence"]
        ]


def normalize_lengths(text):
    # Compare physical answers in mm. Product codes and bare numbers keep their meaning.
    def millimetres(hit):
        value = Decimal(hit[1]) * SCALE[hit[2]]
        return format(value.normalize(), "f") + " mm"

    return LENGTH.sub(millimetres, text)


def remap_checks(case, text):
    """Adapt explicit length checks to the project assertion format."""
    lengths = {Decimal(hit[1]) for hit in LENGTH.finditer(text) if hit[2] == "mm"}

    def remap(check):
        if "mm" not in check:
            return check
        match = (Decimal(str(check["mm"])) in lengths
                 or any(re.search(pattern, text) for pattern in check.get("alternatives", ())))
        return {"id": check["id"], "pattern": r"\A" if match else r"(?!)"}

    return case | {level: [remap(check) for check in case[level]]
                   for level in ("core", "supporting", "forbidden")}


def by_id(rows):
    keyed = {}
    for row in rows:
        case_id = row.get("case_id", row.get("id"))
        if not isinstance(case_id, str) or case_id in keyed:
            raise ValueError(f"Missing or duplicate case ID: {case_id}")
        keyed[case_id] = row
    return keyed


def select_cases(path, split):
    cases = read_jsonl(path)
    validate_partition(cases)
    for case in cases:
        if (case["split"] not in SPLITS or case["outcome"] not in OUTCOMES
                or not case["core"] or not case["audit"]):
            raise ValueError(f"Incomplete label for {case['id']}")
        for group in case["evidence"]:
            if not group["any"] or not all(
                loc.get("file") and ("page" in loc or {"sheet", "cell"} <= loc.keys())
                for loc in group["any"]
            ):
                raise ValueError(f"Incomplete locator for {case['id']}/{group['id']}")
        if case["outcome"] in TECHNICAL and not any(g["level"] == "core" for g in case["evidence"]):
            raise ValueError(f"Missing core source for {case['id']}")
    selected = [case for case in cases if split == "all" or case["split"] == split]
    if not selected:
        raise ValueError(f"No cases in {split}")
    return selected


def checked_citations(index, citations):
    valid, invalid = [], []
    for citation in citations:
        if not isinstance(citation, dict):
            invalid.append({"reason": "invalid_citation", "source_id": None})
            continue
        indexed = index.source(citation.get("id"))
        if not indexed or "path" not in citation or source_key(indexed) != source_key(citation):
            invalid.append({"reason": "invalid_citation", "source_id": citation.get("id")})
        elif indexed not in valid:
            valid.append(indexed)
        else:
            invalid.append({"reason": "duplicate_citation", "source_id": citation["id"]})
    return valid, invalid


def score_one(index, case, row):
    result = row.get("result", row)
    if result.get("question") != case["question"]:
        raise ValueError(f"Question changed for {case['id']}")
    outcome = result["outcome"]
    if outcome != "error" and outcome not in OUTCOMES:
        raise ValueError(f"Unknown outcome for {case['id']}: {outcome}")
    text = result["answer"]
    if not isinstance(text, str):
        raise ValueError(f"Expected answer text for {case['id']}")
    seconds = result.get("elapsed_seconds")
    if seconds is not None and (type(seconds) not in (float, int) or not math.isfinite(seconds) or seconds < 0):
        raise ValueError(f"Invalid elapsed_seconds for {case['id']}")

    citations, invalid = checked_citations(index, result.get("citations", []))
    relevant_citations = {
        cited["id"] for cited in citations
        if any(index.matches(cited, loc) for group in case["evidence"] for loc in group["any"])
    }
    trace = row.get("trace", {})
    if not isinstance(trace, dict):
        raise ValueError(f"Expected a retrieval trace object for {case['id']}")
    if "bm25_sources" in trace:
        candidates, invalid_candidates = checked_citations(index, trace["bm25_sources"])
        if any(item["reason"] == "invalid_citation" for item in invalid_candidates):
            raise ValueError(f"Invalid candidate source in trace for {case['id']}")
        trace = trace | {"bm25_sources": candidates}
    if "packet_sources" in trace:
        packet, invalid_packet = checked_citations(index, trace["packet_sources"].values())
        if any(item["reason"] == "invalid_citation" for item in invalid_packet):
            raise ValueError(f"Invalid packet source in trace for {case['id']}")
        trace = trace | {"packet_sources": {source["id"]: source for source in packet}}
    normalized = normalize_lengths(canonical(text))
    audited_case = remap_checks(case, normalized)
    # Only use this alias for cases whose review explicitly allows both dispositions.
    scored_outcome = case["outcome"] if outcome in case.get("accepted_outcomes", ()) else outcome
    direct_citations = {
        cited["id"] for cited in citations
        if any(index.matches(cited, loc) for group in case["evidence"]
               if group["level"] != "context" for loc in group["any"])
    }
    # The base grader checks only direct evidence for technical answers. Let reviewed
    # context accompany direct support while preserving the full citation audit below.
    context_only = relevant_citations - direct_citations if direct_citations else set()
    score = grade_revised(index, audited_case, result | {
        "outcome": scored_outcome, "answer": normalized,
        "citations": [s for s in citations if s["id"] not in context_only],
    }, trace)
    for reviewed, scored in zip(case["evidence"], score["evidence_groups"], strict=True):
        if reviewed["level"] == "context":
            scored["cited"] = any(index.matches(s, loc) for s in citations for loc in reviewed["any"])
    unsupported = [flag for flag in score["unsupported_claims"]
                   if flag["reason"] != "citation_does_not_support_claim"]
    if outcome in TECHNICAL:
        if not citations and scored_outcome not in TECHNICAL:
            unsupported.append({"reason": "uncited_technical_answer"})
        unsupported.extend(flag for flag in invalid if flag["reason"] == "invalid_citation")
        unsupported.extend({"reason": "citation_does_not_support_claim", "source_id": s["id"]}
                           for s in citations if s["id"] not in relevant_citations)
    if unsupported:
        score.update(grade=GRADES[0], strict_pass=False)

    technical_issues = [flag for flag in unsupported if flag["reason"] in {
        "forbidden_claim", "technical_value_mismatch", "uncited_technical_answer",
        "invalid_citation", "citation_does_not_support_claim",
    }]
    core_answer_correct = score["outcome_correct"] and all(score["core_assertions"].values())
    return score | {
        "id": case["id"], "split": case["split"], "outcome": outcome,
        "expected_outcome": case["outcome"], "elapsed_seconds": seconds,
        "citations_returned": len(result.get("citations", [])),
        "citations_supported": len(relevant_citations), "invalid_or_duplicate_citations": invalid,
        "unsupported_claims": unsupported, "unsupported_answer": bool(technical_issues),
        "core_answer_correct": core_answer_correct,
        "grounded_core_correct": (core_answer_correct
                                  and all(g["cited"] for g in score["evidence_groups"] if g["level"] == "core")
                                  and not unsupported),
        "needless_refusal": case["outcome"] in TECHNICAL and outcome == "insufficient_evidence"
                            and not score["outcome_correct"],
        "has_packet_trace": "packet_sources" in trace,
        "has_candidate_trace": "bm25_sources" in trace,
    }


def proportion(values):
    values = list(values)
    return {"count": sum(values), "total": len(values),
            "rate": round(sum(values) / len(values), 6) if values else None}


def metrics(scores):
    grades = Counter(score["grade"] for score in scores)
    latency = sorted(score["elapsed_seconds"] for score in scores if score["elapsed_seconds"] is not None)
    groups = [(score, group) for score in scores for group in score["evidence_groups"]
              if group["level"] != "context"]
    returned = sum(s["citations_returned"] for s in scores)
    supported = sum(s["citations_supported"] for s in scores)
    report = {
        "cases": len(scores), "grades": dict.fromkeys(GRADES, 0) | grades,
        "outcome_accuracy": proportion(s["outcome_correct"] for s in scores),
        "clarification_outcome_accuracy": proportion(s["outcome_correct"] for s in scores
                                                    if s["expected_outcome"] == "clarification"),
        "clarification_accuracy": proportion(s["grounded_core_correct"] for s in scores
                                            if s["expected_outcome"] == "clarification"),
        "core_assertion_accuracy": proportion(v for s in scores for v in s["core_assertions"].values()),
        "supporting_assertion_accuracy": proportion(v for s in scores for v in s["supporting_assertions"].values()),
        "core_answer_accuracy": proportion(s["core_answer_correct"] for s in scores),
        "grounded_core_accuracy": proportion(s["grounded_core_correct"] for s in scores),
        "strict_pass": proportion(s["strict_pass"] for s in scores),
        "citation_accuracy": {"count": supported, "total": returned,
                              "rate": round(supported / returned, 6) if returned else None},
        "citation_coverage": proportion(g["cited"] for _, g in groups),
        "candidate_recall": proportion(g["bm25"] for s, g in groups if s["has_candidate_trace"]),
        "packet_recall": proportion(g["packet"] for s, g in groups if s["has_packet_trace"]),
        "unsupported_answer_rate": proportion(s["unsupported_answer"] for s in scores),
        "needless_refusal_rate": proportion(s["needless_refusal"] for s in scores if s["expected_outcome"] in TECHNICAL),
        "error_rate": proportion(s["outcome"] == "error" for s in scores),
        "latency_seconds": {"count": len(latency), "mean": round(mean(latency), 4),
                            "p50": round(median(latency), 4),
                            "p95": latency[math.ceil(.95 * len(latency)) - 1]} if latency else {"count": 0},
    }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("questions", "audit", "score"))
    parser.add_argument("cases", type=Path)
    parser.add_argument("--split", choices=(*SPLITS, "all"), default=WORKING)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--predictions", type=Path)
    parser.add_argument("--details", action="store_true", help="include private case details on stdout")
    args = parser.parse_args()
    cases = select_cases(args.cases, args.split)
    if args.command == "questions":
        for case in cases:
            print(json.dumps({k: case[k] for k in ("id", "question")}, ensure_ascii=False))
        return
    if not args.db:
        parser.error("--db is required for audit and scoring")
    with args.db.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != FROZEN_DB:
            parser.error("--db must point to the frozen field index specified in README.md")
    with Store.open(args.db) as connection:
        index = IndexedEvidence(Store(connection))
        index.verify_locator_paths(cases)
        if args.command == "audit":
            audited = index.audit(cases)
            out = {"cases": len(cases), "evidence_groups": len(audited),
                   "groups_indexed": sum(bool(a["passage_ids"]) for a in audited),
                   "missing_groups": [{k: a[k] for k in ("id", "group", "level")}
                                      for a in audited if not a["passage_ids"]]}
            if args.details:
                out["details"] = audited
        else:
            if not args.predictions:
                parser.error("--predictions is required for scoring")
            predictions = by_id(read_jsonl(args.predictions))
            ids = {case["id"] for case in cases}
            if predictions.keys() != ids:
                parser.error(f"Prediction IDs differ from selected cases: {len(ids - predictions.keys())} missing, "
                             f"{len(predictions.keys() - ids)} unexpected")
            scores = [score_one(index, case, predictions[case["id"]]) for case in cases]
            out = {
                split: metrics([score for score in scores if score["split"] == split])
                for split in SPLITS if any(score["split"] == split for score in scores)
            }
            if args.details:
                out["details"] = scores
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
