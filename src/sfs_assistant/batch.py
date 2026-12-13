"""Batch runner for the judged SFS run: question file in, answer file out.

    uv run python -m src.sfs_assistant.batch INPUT [--out OUT] [--workers 1] [--warmup]
        [--question-col NAME] [--id-col NAME]

Input: xlsx / xls / csv / json / jsonl / xml with unknown column names. The question column and an optional id
column are detected automatically; all original columns are kept (renamed `orig_<name>` on collision).

Timing (judge-readable, never simulated): for every question, inside the worker that runs it,
    started_at  = datetime.now(timezone.utc)   (wall clock, ISO-8601 with ms)
    t0          = time.perf_counter()
    answer(question)                            (the full pipeline call)
    finished_at = datetime.now(timezone.utc)
    duration_s  = round(time.perf_counter() - t0, 3)
The end measurement happens in a `finally`, so failed questions are measured too. These outer measurements
overwrite whatever timestamps the pipeline put into its Result.

Output (default: SETTINGS.derived_dir/runs/<timestamp>/, outside the repo because answers quote SFS content):
    <stem>_answers.json   list of records (written first)
    <stem>_answers.xlsx   same records
    trace.jsonl           one line per question with per-stage timings from Result.trace (appended as each finishes)
    run_meta.json         summary (n, p50/p95, routes, confidences, flags, input file)

`SFS_STUB_PIPELINE=1` replaces the pipeline with a trivial stub (I/O testing only); stub rows are labelled in
the `pipeline` and `error` columns so stub output can never be mistaken for real answers.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import threading
import time
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import FLAGS, REPO_ROOT, SETTINGS
from .core.types import Result, Source

AnswerFn = Callable[..., Result]

STUB_ENV = "SFS_STUB_PIPELINE"
OUTPUT_COLUMNS = [
    "id",
    "question",
    "answer",
    "sources",
    "confidence",
    "route",
    "started_at",
    "finished_at",
    "duration_s",
    "error",
]
EXTRA_COLUMNS = ["lang", "refusal_category", "clarifying_question", "pipeline"]
LANGS = ("de", "en", "fr", "it")

# --------------------------------------------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------------------------------------------

_QUESTION_NAMES = [
    "question",
    "questions",
    "frage",
    "fragen",
    "question_text",
    "questiontext",
    "query",
    "prompt",
    "domanda",
    "domande",
    "requete",
    "requête",
    "text",
    "input",
    "user_question",
    "q",
]
_QUESTION_SUBSTR = ["question", "frage", "domanda", "query", "prompt", "requete", "requête", "anfrage"]
_ID_NAMES = ["id", "qid", "question_id", "questionid", "frage_id", "nr", "no", "num", "number", "nummer", "key", "#"]
_ID_SUBSTR = ["_id", "id_", "nummer", "number"]
_LANG_NAMES = ["language", "lang", "sprache", "langue", "lingua", "locale"]
_ID_TAGS_TO_SKIP = ("answer", "antwort", "expected", "reviewed", "source", "must", "risposta", "réponse", "reponse")


def _norm_name(name: str) -> str:
    return re.sub(r"[\s\-.]+", "_", str(name).strip().lower()).strip("_")


def _is_blank(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return isinstance(v, str) and not v.strip()


def _cell_str(v: Any) -> str:
    """Render a cell as text; integral floats (ids read by pandas as 1.0) become '1'."""
    if _is_blank(v):
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _read_table(path: Path) -> list[dict[str, Any]]:
    import pandas as pd  # type: ignore[import-untyped]

    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm", ".xls"}:
        try:
            sheets = pd.read_excel(path, sheet_name=None, dtype=object)
        except ImportError as exc:  # .xls needs xlrd, which is not a dependency
            raise SystemExit(f"Cannot read {path.name}: {exc}. Save the file as .xlsx or .csv and retry.") from exc
        # first sheet with a question column found by name (a cover or instructions sheet has none),
        # else the first non-empty sheet
        first: list[dict[str, Any]] = []
        for df in sheets.values():
            recs = _df_records(df)
            if not recs:
                continue
            cols = [str(c) for c in df.columns]
            if _pick(cols, _QUESTION_NAMES, _QUESTION_SUBSTR, skip=("id", "nr", "lang", "categor", "type")):
                return recs
            first = first or recs
        return first
    if suffix in {".csv", ".tsv", ".txt"}:
        df = pd.read_csv(path, sep=None, engine="python", dtype=object, encoding="utf-8-sig")
        return _df_records(df)
    raise ValueError(f"unsupported table format: {suffix}")


def _df_records(df: Any) -> list[dict[str, Any]]:
    df = df.dropna(how="all")
    df = df.loc[:, [c for c in df.columns if not str(c).startswith("Unnamed") or df[c].notna().any()]]
    return [{str(k): v for k, v in rec.items()} for rec in df.to_dict(orient="records")]


def _read_json(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".jsonl":
        data: Any = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = [json.loads(line) for line in text.splitlines() if line.strip()]  # jsonl saved as .json
    if isinstance(data, dict):
        lists = [v for v in data.values() if isinstance(v, list) and v]
        if lists:
            data = max(lists, key=len)  # {"questions": [...]} or similar wrapper
        elif all(isinstance(v, str) for v in data.values()):
            data = [{"id": k, "question": v} for k, v in data.items()]  # {"Q1": "text", ...}
        else:
            data = [data]
    out: list[dict[str, Any]] = []
    for i, item in enumerate(data, 1):
        if isinstance(item, dict):
            out.append({str(k): v for k, v in item.items()})
        elif isinstance(item, str):
            out.append({"id": str(i), "question": item})
    return out


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _read_xml(path: Path) -> list[dict[str, Any]]:
    root = ET.parse(path).getroot()
    # Record elements = the most frequent tag among elements that carry data (children, attributes or text).
    counts: Counter[str] = Counter()
    for el in root.iter():
        if el is root:
            continue
        counts[_strip_ns(el.tag)] += 1
    if not counts:
        return [{"question": (root.text or "").strip()}] if (root.text or "").strip() else []

    def is_record(el: ET.Element) -> bool:
        return len(el) > 0 or bool(el.attrib)

    candidates = [(t, c) for t, c in counts.items() if c > 1]
    record_tag = None
    if candidates:
        # prefer repeated elements that contain children/attributes (e.g. <item><question>..</question></item>)
        structured = [(t, c) for t, c in candidates if any(is_record(e) for e in root.iter() if _strip_ns(e.tag) == t)]
        record_tag = max(structured or candidates, key=lambda tc: tc[1])[0]
    else:
        record_tag = next(iter(counts))
    out: list[dict[str, Any]] = []
    for el in root.iter():
        if _strip_ns(el.tag) != record_tag:
            continue
        rec: dict[str, Any] = {k: v for k, v in el.attrib.items()}
        for child in el:
            name = _strip_ns(child.tag)
            val = "".join(child.itertext()).strip()
            rec[name] = val if name not in rec else f"{rec[name]}; {val}"
        own = (el.text or "").strip()
        if own and len(el) == 0:
            rec.setdefault("question" if record_tag.lower() not in _QUESTION_NAMES else record_tag, own)
        if rec:
            out.append(rec)
    return out


def read_input(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix in {".json", ".jsonl"}:
        return _read_json(path)
    if suffix == ".xml":
        return _read_xml(path)
    return _read_table(path)


def _pick(columns: list[str], exact: list[str], substr: list[str], skip: tuple[str, ...] = ()) -> str | None:
    normed = {c: _norm_name(c) for c in columns}
    for name in exact:  # exact name match first, in priority order
        for c, n in normed.items():
            if n == name:
                return c
    for sub in substr:
        for c, n in normed.items():
            if sub in n and not any(s in n for s in skip):
                return c
    return None


def detect_columns(records: list[dict[str, Any]]) -> tuple[str, str | None, str | None]:
    """Return (question_col, id_col, lang_col). Name match beats longest-text."""
    columns: list[str] = []
    for r in records:
        for k in r:
            if k not in columns:
                columns.append(k)
    if not columns:
        raise ValueError("input has no columns / records")
    q = _pick(columns, _QUESTION_NAMES, _QUESTION_SUBSTR, skip=("id", "nr", "lang", "categor", "type"))
    if q is None:
        # fallback: the column with the longest average text (among mostly-text columns)
        def avg_len(c: str) -> float:
            vals = [r.get(c) for r in records]
            texts = [v for v in vals if isinstance(v, str) and v.strip()]
            if len(texts) < max(1, len(vals) // 2):
                return 0.0
            return sum(len(t) for t in texts) / len(texts)

        q = max(columns, key=avg_len)
    rest = [c for c in columns if c != q]
    id_col = _pick(rest, _ID_NAMES, _ID_SUBSTR, skip=_ID_TAGS_TO_SKIP)
    lang_col = _pick([c for c in rest if c != id_col], _LANG_NAMES, [])
    return q, id_col, lang_col


# --------------------------------------------------------------------------------------------------------------
# Answering
# --------------------------------------------------------------------------------------------------------------

_FALLBACK = {
    "de": "Technischer Fehler – keine Antwort; bitte erneut versuchen.\nKI Konfidenz: Niedrig",
    "en": "Technical error – no answer; please try again.\nAI Confidence: Low",
    "fr": "Erreur technique – pas de réponse ; veuillez réessayer.\nConfiance IA : Faible",
    "it": "Errore tecnico – nessuna risposta; si prega di riprovare.\nConfidenza IA: Bassa",
}


def _detect_lang(question: str, hint: str | None) -> str:
    if hint in LANGS:
        return hint
    try:
        from .core.lang import detect

        return detect(question)
    except Exception:
        return "de"


def stub_answer(question: str, *, lang_hint: str | None = None) -> Result:
    """Trivial stand-in for I/O tests only. Never used unless SFS_STUB_PIPELINE=1 or injected by a test."""
    lang = _detect_lang(question, lang_hint)
    text = {
        "de": "STUB – keine echte Antwort (Pipeline nicht verwendet).\nKI Konfidenz: Niedrig",
        "en": "STUB – not a real answer (pipeline not used).\nAI Confidence: Low",
        "fr": "STUB – pas une vraie réponse.\nConfiance IA : Faible",
        "it": "STUB – non è una vera risposta.\nConfidenza IA: Bassa",
    }[lang]
    return Result(question=question, lang=lang, route="refuse", answer=text, confidence="Niedrig")  # type: ignore[arg-type]


def resolve_answer_fn() -> tuple[AnswerFn, str]:
    """Return (answer function, label). Lazy import so this module loads before the pipeline exists."""
    if os.getenv(STUB_ENV, "").strip().lower() in {"1", "true", "yes", "on"}:
        return stub_answer, "stub"
    from .pipeline import answer  # noqa: PLC0415  (import failure must surface: no silent stub)

    return answer, "pipeline"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _source_dict(s: Source) -> dict[str, Any]:
    return asdict(s) if hasattr(s, "__dataclass_fields__") else {"label": str(s)}


@dataclass
class Row:
    index: int
    id: str
    question: str
    lang_hint: str | None
    original: dict[str, Any]
    out: dict[str, Any] = field(default_factory=dict)
    trace: list[dict[str, Any]] = field(default_factory=list)
    result: Result | None = None


def timed_answer(
    answer_fn: AnswerFn, question: str, lang_hint: str | None = None
) -> tuple[Result | None, str, str, float, str | None]:
    """Call answer_fn and measure it for real. Returns (result, started_at, finished_at, duration_s, error)."""
    result: Result | None = None
    error: str | None = None
    started_at = _now_iso()
    t0 = time.perf_counter()
    try:
        result = answer_fn(question, lang_hint=lang_hint)
    except Exception as exc:  # one bad question must not stop the run
        error = f"{type(exc).__name__}: {exc}"
    finally:
        t1 = time.perf_counter()
        finished_at = _now_iso()
    return result, started_at, finished_at, round(t1 - t0, 3), error


def _process(row: Row, answer_fn: AnswerFn, label: str) -> Row:
    result, started_at, finished_at, duration_s, error = timed_answer(answer_fn, row.question, row.lang_hint)
    lang = _detect_lang(row.question, row.lang_hint)
    if result is None:
        answer, sources, sources_detail = _FALLBACK.get(lang, _FALLBACK["de"]), "", []
        confidence, route, refusal, clar = "Niedrig", "error", None, None
    else:
        if result.error and not error:
            error = result.error
        result.started_at, result.finished_at, result.duration_s = started_at, finished_at, duration_s
        lang = result.lang or lang
        answer = result.answer
        sources = result.sources_str()
        sources_detail = [_source_dict(s) for s in result.sources]
        confidence, route = result.confidence, result.route
        refusal, clar = result.refusal_category, result.clarifying_question
        row.trace = [{"stage": t.stage, "ms": round(float(t.ms), 1), "info": t.info} for t in (result.trace or [])]
    if label == "stub":
        error = "STUB PIPELINE – not a real answer" + (f"; {error}" if error else "")
    row.result = result
    row.out = {
        "id": row.id,
        "question": row.question,
        "answer": answer,
        "sources": sources,
        "confidence": confidence,
        "route": route,
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_s": duration_s,
        "error": error or "",
        "lang": lang,
        "refusal_category": refusal or "",
        "clarifying_question": clar or "",
        "pipeline": label,
        "_sources_detail": sources_detail,
    }
    return row


# --------------------------------------------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------------------------------------------

_ILLEGAL_XLSX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xlsx_safe(v: Any) -> Any:
    if isinstance(v, str):
        v = _ILLEGAL_XLSX.sub("", v)
        return v[:32000]
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False, default=str)[:32000]
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


def _json_safe(v: Any) -> Any:
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (str, int, float, bool, list, dict)) or v is None:
        return v
    return str(v)


def build_records(rows: list[Row]) -> tuple[list[dict[str, Any]], list[str]]:
    """Merge output columns with original columns (collisions renamed orig_<name>). Input order is kept."""
    reserved = {c.lower() for c in OUTPUT_COLUMNS + EXTRA_COLUMNS}
    orig_cols: list[str] = []
    for r in rows:
        for k in r.original:
            if k not in orig_cols:
                orig_cols.append(k)
    rename = {}
    for c in orig_cols:
        new = f"orig_{c}" if c.lower() in reserved else c
        while new.lower() in reserved:
            new = f"orig_{new}"
        rename[c] = new
    columns = OUTPUT_COLUMNS + EXTRA_COLUMNS + [rename[c] for c in orig_cols]
    records = []
    for r in sorted(rows, key=lambda x: x.index):
        rec = {k: r.out.get(k) for k in OUTPUT_COLUMNS + EXTRA_COLUMNS}
        for c in orig_cols:
            rec[rename[c]] = r.original.get(c)
        records.append(rec)
    return records, columns


def write_outputs(rows: list[Row], out_base: Path) -> tuple[Path, Path]:
    import pandas as pd

    records, columns = build_records(rows)
    out_base.parent.mkdir(parents=True, exist_ok=True)
    json_path = out_base.with_suffix(".json")
    detail = {r.index: r.out.get("_sources_detail", []) for r in rows}
    json_records = []
    for r, rec in zip(sorted(rows, key=lambda x: x.index), records, strict=True):
        jr = {k: _json_safe(v) for k, v in rec.items()}
        jr["sources_detail"] = detail[r.index]
        json_records.append(jr)
    json_path.write_text(json.dumps(json_records, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    xlsx_path = out_base.with_suffix(".xlsx")
    df = pd.DataFrame([{k: _xlsx_safe(v) for k, v in rec.items()} for rec in records], columns=columns)
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, sheet_name="answers")
        ws = xw.sheets["answers"]
        widths = {"id": 10, "question": 50, "answer": 80, "sources": 50, "started_at": 26, "finished_at": 26}
        from openpyxl.styles import Alignment  # type: ignore[import-untyped]
        from openpyxl.utils import get_column_letter  # type: ignore[import-untyped]

        for i, col in enumerate(columns, 1):
            ws.column_dimensions[get_column_letter(i)].width = widths.get(col, 16)
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "C2"
    return json_path, xlsx_path


# --------------------------------------------------------------------------------------------------------------
# Summary
# --------------------------------------------------------------------------------------------------------------


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank-with-interpolation percentile (q in 0..100)."""
    if not values:
        return float("nan")
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    pos = (len(xs) - 1) * q / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def sla_bucket(duration_s: float) -> str:
    if duration_s < 2:
        return "<2s"
    if duration_s < 5:
        return "2-5s"
    if duration_s <= 10:
        return "5-10s"
    return ">10s"


def summarize(rows: list[Row]) -> dict[str, Any]:
    durs = [float(r.out["duration_s"]) for r in rows]
    return {
        "n": len(rows),
        "p50_s": round(percentile(durs, 50), 3) if durs else None,
        "p95_s": round(percentile(durs, 95), 3) if durs else None,
        "max_s": round(max(durs), 3) if durs else None,
        "total_answer_s": round(sum(durs), 3),
        "routes": dict(Counter(str(r.out["route"]) for r in rows)),
        "confidences": dict(Counter(str(r.out["confidence"]) for r in rows)),
        "sla": dict(Counter(sla_bucket(d) for d in durs)),
        "errors": sum(1 for r in rows if r.result is None or bool(r.result.error)),
    }


def print_summary(rows: list[Row], summary: dict[str, Any]) -> None:
    print(f"{'id':<12} {'route':<9} {'conf':<8} {'dur_s':>7}  question")
    for r in sorted(rows, key=lambda x: x.index):
        o = r.out
        q = r.question.replace("\n", " ")
        print(
            f"{str(o['id'])[:12]:<12} {str(o['route']):<9} {str(o['confidence']):<8} {o['duration_s']:>7.3f}  {q[:70]}"
        )
    print(
        f"\nn={summary['n']}  p50={summary['p50_s']}s  p95={summary['p95_s']}s  max={summary['max_s']}s  "
        f"errors={summary['errors']}"
    )
    print(f"routes={summary['routes']}  confidences={summary['confidences']}  sla={summary['sla']}")


# --------------------------------------------------------------------------------------------------------------
# Main entry
# --------------------------------------------------------------------------------------------------------------


def _out_base(input_path: Path, out: Path | None) -> Path:
    stem = f"{input_path.stem}_answers"
    if out is None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        return SETTINGS.derived_dir / "runs" / f"batch_{ts}" / stem
    if out.suffix.lower() in {".xlsx", ".json"}:
        return out.with_suffix("")
    return out / stem  # treat as directory


def run_batch(
    input_path: Path,
    out: Path | None = None,
    *,
    workers: int = 1,
    answer_fn: AnswerFn | None = None,
    label: str | None = None,
    quiet: bool = False,
    warmup: bool = False,
    question_col: str | None = None,
    id_col: str | None = None,
) -> dict[str, Any]:
    """Run every question in `input_path` through answer_fn and write the outputs. Returns run metadata."""
    if answer_fn is None:
        answer_fn, resolved_label = resolve_answer_fn()
        label = label or resolved_label
    label = label or "custom"
    if FLAGS.response_cache and label == "pipeline":
        raise SystemExit("SFS_FLAG_RESPONSE_CACHE is on: cached LLM answers would fake durations. Turn it off.")
    fn: AnswerFn = answer_fn
    records = read_input(input_path)
    if not records:
        raise SystemExit(f"no records found in {input_path}")
    q_col, auto_id, lang_col = detect_columns(records)
    # manual overrides in case auto-detection picks the wrong column on an unseen file
    q_col = question_col or q_col
    id_col = id_col or auto_id
    if q_col not in records[0] and all(q_col not in r for r in records):
        raise SystemExit(f"question column {q_col!r} not found; columns: {list(records[0])}")
    rows: list[Row] = []
    for i, rec in enumerate(records):
        question = _cell_str(rec.get(q_col))
        if not question:
            continue
        rid = _cell_str(rec.get(id_col)) if id_col else ""
        hint_raw = _cell_str(rec.get(lang_col)).lower()[:2] if lang_col else ""
        rows.append(
            Row(
                index=i,
                id=rid or str(len(rows) + 1),
                question=question,
                lang_hint=hint_raw if hint_raw in LANGS else None,
                original=rec,
            )
        )
    out_base = _out_base(input_path, out)
    out_base.parent.mkdir(parents=True, exist_ok=True)
    try:
        out_base.resolve().relative_to(REPO_ROOT)
        print(f"WARNING: output {out_base} is inside the repository; answers contain SFS content, do not commit.")
    except ValueError:
        pass
    if not quiet:
        print(
            f"input={input_path}  records={len(records)}  questions={len(rows)}  question_col={q_col!r}  "
            f"id_col={id_col!r}  lang_col={lang_col!r}  pipeline={label}  workers={workers}"
        )
    trace_path = out_base.parent / "trace.jsonl"
    trace_path.write_text("", encoding="utf-8")  # fresh per run (a rerun into the same --out must not append)
    lock = threading.Lock()

    def work(row: Row) -> Row:
        done = _process(row, fn, label or "custom")
        line = {
            "id": done.id,
            "question": done.question,
            "route": done.out["route"],
            "confidence": done.out["confidence"],
            "answer": done.out["answer"],
            "sources": done.out["sources"],
            "started_at": done.out["started_at"],
            "finished_at": done.out["finished_at"],
            "duration_s": done.out["duration_s"],
            "error": done.out["error"],
            "stages": done.trace,
        }
        with lock:  # append as each question finishes, so nothing is lost if the run dies later
            with trace_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
            if not quiet:
                print(f"  [{done.out['duration_s']:7.3f}s] {done.id}: {done.out['route']} / {done.out['confidence']}")
        return done

    warmup_s: float | None = None
    if warmup:  # one untimed call so lazy model/index loading does not land on question 1; reported in run_meta
        t_w = time.perf_counter()
        try:
            fn("BS-6,1", lang_hint="de")
        except Exception as exc:
            print(f"warmup failed: {exc}")
        warmup_s = round(time.perf_counter() - t_w, 3)
        if not quiet:
            print(f"warmup call took {warmup_s}s (not part of any question's timing)")
    run_started = _now_iso()
    t_run = time.perf_counter()
    if workers <= 1:
        done_rows = [work(r) for r in rows]
    else:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            done_rows = list(ex.map(work, rows))  # map keeps input order
    wall_s = round(time.perf_counter() - t_run, 3)
    json_path, xlsx_path = write_outputs(done_rows, out_base)
    summary = summarize(done_rows)
    meta = {
        "input": str(input_path),
        "pipeline": label,
        "workers": workers,
        "question_col": q_col,
        "id_col": id_col,
        "lang_col": lang_col,
        "run_started_at": run_started,
        "run_wall_s": wall_s,
        "warmup_s": warmup_s,
        "flags": asdict(FLAGS),
        "outputs": {"json": str(json_path), "xlsx": str(xlsx_path), "trace": str(trace_path)},
        "summary": summary,
    }
    (out_base.parent / "run_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    if not quiet:
        print_summary(done_rows, summary)
        print(f"run wall time {wall_s}s\nwrote {json_path}\nwrote {xlsx_path}\nwrote {trace_path}")
    return meta


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Batch-answer a question file (xlsx/xls/csv/json/jsonl/xml).")
    ap.add_argument("input", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="output directory, or OUT.xlsx / OUT.json base path")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--warmup", action="store_true", help="one untimed warm-up call before the run (reported)")
    ap.add_argument("--question-col", default=None, help="override the auto-detected question column")
    ap.add_argument("--id-col", default=None, help="override the auto-detected id column")
    args = ap.parse_args(argv)
    run_batch(
        args.input,
        args.out,
        workers=args.workers,
        warmup=args.warmup,
        question_col=args.question_col,
        id_col=args.id_col,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
