"""End-to-end eval: run answer() over practice/synthetic sets, score, report, log the experiment.

    uv run python -m src.sfs_assistant.eval.run --sets train,extra [--include-test] [--judge] [--tag NAME]

Outputs (outside the repo):
    SETTINGS.derived_dir/runs/<tag>_<ts>.jsonl     one line per item: result + score detail
    SETTINGS.derived_dir/runs/experiments.jsonl    one line per run: tag, commit, flags, metrics
`--include-test` adds the held-out test_5 set (milestone runs only; never tune on it).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from ..batch import AnswerFn, percentile, resolve_answer_fn, sla_bucket, timed_answer
from ..config import FLAGS, REPO_ROOT, SETTINGS
from ..core.types import Result
from .datasets import EvalItem, load_sets
from .scorer import ItemScore, apply_judge, score_item

JudgeFn = Callable[[EvalItem, str], dict[str, Any]]


def git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=5
        )
        return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else "unknown"
    except Exception:
        return "unknown"


def run_items(
    items: list[EvalItem],
    answer_fn: AnswerFn,
    *,
    judge_fn: JudgeFn | None = None,
    quiet: bool = False,
    lang_hint: bool = True,
) -> list[tuple[EvalItem, Result | None, ItemScore, dict[str, Any]]]:
    out = []
    for it in items:
        hint = it.lang if lang_hint and it.lang in {"de", "en", "fr", "it"} else None
        res, started, finished, dur, err = timed_answer(answer_fn, it.question, hint)
        if res is None:
            answer, route, sources, refusal, clar = "", "error", [], None, None
        else:
            res.started_at, res.finished_at, res.duration_s = started, finished, dur
            answer, route, sources = res.answer, res.route, res.sources
            refusal, clar = res.refusal_category, res.clarifying_question
            err = err or res.error
        s = score_item(
            it,
            answer,
            route=route,
            sources=sources,
            refusal_category=refusal,
            clarifying_question=clar,
            duration_s=dur,
        )
        if judge_fn is not None and s.uncertain and answer:
            s = apply_judge(s, judge_fn(it, answer))
        meta = {"started_at": started, "finished_at": finished, "error": err, "answer": answer}
        out.append((it, res, s, meta))
        if not quiet:
            print(f"  {it.id:<8} {s.outcome:<26} {s.score:+.1f}  {dur:6.2f}s", flush=True)
    return out


def _ratio(a: float, b: float) -> float | None:
    return round(a / b, 3) if b else None


def aggregate(scores: list[ItemScore]) -> dict[str, Any]:
    n = len(scores)
    durs = [s.duration_s for s in scores if s.duration_s is not None]
    exp_no = [s for s in scores if s.expected == "No answer"]
    pred_ref = [s for s in scores if s.kind == "refusal"]
    tp_ref = [s for s in pred_ref if s.expected == "No answer"]
    pred_clar = [s for s in scores if s.kind == "clarify"]
    tp_clar = [s for s in pred_clar if s.expected == "Clarifying question"]
    cit = [s for s in scores if s.citation.get("expected") and s.kind == "answer"]
    faith = [s.faithfulness for s in scores if s.faithfulness is not None]
    by_lang: dict[str, list[ItemScore]] = defaultdict(list)
    for s in scores:
        by_lang[s.lang].append(s)
    met = sum(s.met for s in scores)
    counted = sum(s.counted for s in scores)
    return {
        "n": n,
        "weighted_score": round(sum(s.score for s in scores), 2),
        "weighted_score_per_item": _ratio(sum(s.score for s in scores), n),
        "false_positives": sum(s.false_positive for s in scores),
        "uncertain_unresolved": sum(s.uncertain for s in scores),
        "outcomes": dict(Counter(s.outcome for s in scores)),
        "kinds": dict(Counter(s.kind for s in scores)),
        "refusal_precision": _ratio(len(tp_ref), len(pred_ref)),
        "refusal_recall": _ratio(len(tp_ref), len(exp_no)),
        "abstention_rate": _ratio(len(pred_ref) + len(pred_clar), n),
        "clarify_precision": _ratio(len(tp_clar), len(pred_clar)),
        "must_have_met": f"{met}/{counted}",
        "must_have_rate": _ratio(met, counted),
        "citation_doc_acc": _ratio(sum(bool(s.citation.get("doc_hit")) for s in cit), len(cit)),
        "citation_page_acc": _ratio(sum(bool(s.citation.get("page_hit")) for s in cit), len(cit)),
        "citation_n": len(cit),
        "citation_faithfulness": round(sum(faith) / len(faith), 3) if faith else None,
        "latency_p50_s": round(percentile(durs, 50), 3) if durs else None,
        "latency_p95_s": round(percentile(durs, 95), 3) if durs else None,
        "latency_max_s": round(max(durs), 3) if durs else None,
        "sla": dict(Counter(sla_bucket(d) for d in durs)),
        "per_lang": {
            lang: {
                "n": len(v),
                "score": round(sum(s.score for s in v), 2),
                "fp": sum(s.false_positive for s in v),
                "p50_s": round(percentile([s.duration_s or 0.0 for s in v], 50), 3),
            }
            for lang, v in sorted(by_lang.items())
        },
    }


def print_report(rows: list[tuple[EvalItem, Result | None, ItemScore, dict[str, Any]]], agg: dict[str, Any]) -> None:
    print(
        f"\n{'id':<8} {'set':<6} {'lang':<4} {'expected':<10} {'outcome':<26} {'score':>5} {'must':>5} "
        f"{'FP':<3} {'cite':<6} {'dur_s':>6}  flags"
    )
    for it, _res, s, _meta in rows:
        cite = (
            "-"
            if not s.citation.get("expected")
            else ("doc+p" if s.citation.get("page_hit") else ("doc" if s.citation.get("doc_hit") else "miss"))
        )
        flags = ",".join(s.hard_flags + [f"~{f}" for f in s.soft_flags])[:60]
        unc = "?" if s.uncertain else ""
        print(
            f"{it.id:<8} {it.dataset[:6]:<6} {it.lang:<4} {it.expected_result[:10]:<10} {s.outcome + unc:<26} "
            f"{s.score:>+5.1f} {f'{s.met}/{s.counted}':>5} {'FP' if s.false_positive else '':<3} {cite:<6} "
            f"{(s.duration_s or 0):>6.2f}  {flags}"
        )
    a = agg
    print(
        f"\nscore {a['weighted_score']} ({a['weighted_score_per_item']}/item)  FP={a['false_positives']}  "
        f"uncertain={a['uncertain_unresolved']}  must-have {a['must_have_met']}"
    )
    print(
        f"refusal P/R={a['refusal_precision']}/{a['refusal_recall']}  abstain={a['abstention_rate']}  "
        f"clarify P={a['clarify_precision']}  cite doc/page={a['citation_doc_acc']}/{a['citation_page_acc']} "
        f"(n={a['citation_n']})  faithfulness={a['citation_faithfulness']}"
    )
    print(f"latency p50={a['latency_p50_s']}s p95={a['latency_p95_s']}s max={a['latency_max_s']}s  sla={a['sla']}")
    print(f"per language: {a['per_lang']}")
    print(f"outcomes: {a['outcomes']}")


def main(argv: list[str] | None = None, *, answer_fn: AnswerFn | None = None, runs_dir: Path | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Score the pipeline on the practice sets.")
    ap.add_argument("--sets", default="train,extra", help="comma list of train,extra,synth")
    ap.add_argument("--include-test", action="store_true", help="also run the held-out test_5 set (milestones)")
    ap.add_argument("--judge", action="store_true", help="LLM judge (Apertus-70B) for uncertain items")
    ap.add_argument("--tag", default="run")
    ap.add_argument("--ids", default="", help="comma list of item ids to run (debugging)")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--no-lang-hint", action="store_true", help="do not pass the gold language as lang_hint")
    ap.add_argument("--engine", default="alpine", help="alpine | jan | ghassen | jan2 | jakob (teammate services)")
    args = ap.parse_args(argv)

    names = [s for s in args.sets.split(",") if s.strip()]
    items = load_sets(names, include_test=args.include_test)
    if args.ids:
        wanted = {x.strip() for x in args.ids.split(",")}
        items = [i for i in items if i.id in wanted]
    label = "injected"
    if answer_fn is None and args.engine != "alpine":
        from ..engines import remote

        if args.engine == "jan":
            from ..engines.jan import engine as jan_engine

            answer_fn, label = jan_engine.answer, "jan"
        else:
            answer_fn, label = remote.engine(args.engine), args.engine
    if answer_fn is None:
        answer_fn, label = resolve_answer_fn()
    judge_fn: JudgeFn | None = None
    if args.judge:
        from .judge import judge

        judge_fn = judge
    print(
        f"eval tag={args.tag} sets={names} include_test={args.include_test} judge={args.judge} "
        f"n={len(items)} pipeline={label}"
    )
    rows = run_items(items, answer_fn, judge_fn=judge_fn, quiet=args.quiet, lang_hint=not args.no_lang_hint)
    agg = aggregate([s for _, _, s, _ in rows])
    print_report(rows, agg)

    runs = runs_dir or (SETTINGS.derived_dir / "runs")
    runs.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    detail_path = runs / f"{args.tag}_{ts}.jsonl"
    with detail_path.open("w", encoding="utf-8") as f:
        for it, res, s, meta in rows:
            line = {
                "item": asdict(it),
                "answer": meta["answer"],
                "started_at": meta["started_at"],
                "finished_at": meta["finished_at"],
                "error": meta["error"],
                "result": res.to_dict() if res is not None else None,
                "score": s.to_dict(),
            }
            f.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
    exp = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "tag": args.tag,
        "commit": git_commit(),
        "pipeline": label,
        "sets": names,
        "include_test": args.include_test,
        "judge": args.judge,
        "lang_hint": not args.no_lang_hint,
        "flags": asdict(FLAGS),
        "metrics": agg,
        "detail": str(detail_path),
    }
    with (runs / "experiments.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(exp, ensure_ascii=False, default=str) + "\n")
    print(f"\nwrote {detail_path}\nappended {runs / 'experiments.jsonl'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
