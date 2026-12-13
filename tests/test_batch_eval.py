"""Batch I/O, real timing and scorer FP detection. Stub answer() only, synthetic inputs only (no test_5 items)."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import pandas as pd  # type: ignore[import-untyped]
import pytest
from src.sfs_assistant import batch
from src.sfs_assistant.core.types import Result, Source, StageTrace
from src.sfs_assistant.eval import datasets
from src.sfs_assistant.eval.datasets import EvalItem
from src.sfs_assistant.eval.gate_eval import evaluate_gate
from src.sfs_assistant.eval.scorer import apply_judge, numbers, score_item

SLEEP_S = 0.05


def stub(question: str, *, lang_hint: str | None = None) -> Result:
    time.sleep(SLEEP_S)
    return Result(
        question=question,
        lang=lang_hint or "de",  # type: ignore[arg-type]
        route="rag",
        answer=f"Antwort auf: {question}\nKI Konfidenz: Mittel",
        confidence="Mittel",
        sources=[Source("doc1", "Product Sheet BS-6,1, p. 2", page=2)],
        trace=[StageTrace("retrieve", 12.3), StageTrace("generate", 30.0)],
        started_at="1970-01-01T00:00:00+00:00",  # must be overwritten by the outer measurement
        duration_s=99.0,
    )


def boom(question: str, *, lang_hint: str | None = None) -> Result:
    raise RuntimeError("gateway down")


# ---------------------------------------------------------------------------------------------------- inputs


def test_xlsx_odd_columns(tmp_path: Path) -> None:
    p = tmp_path / "q.xlsx"
    pd.DataFrame(
        {
            "Nr.": [1, 2, None],
            "Kategorie": ["a", "b", None],
            "Frage ": ["Passt die BS-6,1 auf Holz?", "What is isotak?", None],
            "Erwartete Antwort (sehr langer Text, länger als die Frage)": ["x" * 300, "y" * 300, None],
        }
    ).to_excel(p, index=False)
    recs = batch.read_input(p)
    assert len(recs) == 2  # blank row dropped
    q, i, _lang = batch.detect_columns(recs)
    assert q == "Frage "
    assert i == "Nr."
    assert batch._cell_str(recs[0][i]) == "1"  # 1.0 -> "1"


def test_json_wrapped_and_strings(tmp_path: Path) -> None:
    p = tmp_path / "q.json"
    p.write_text(
        json.dumps({"meta": {"x": 1}, "items": [{"qid": "A", "prompt": "Q one?"}, {"qid": "B", "prompt": "Q2?"}]})
    )
    recs = batch.read_input(p)
    assert batch.detect_columns(recs)[:2] == ("prompt", "qid")
    p2 = tmp_path / "s.json"
    p2.write_text(json.dumps(["Erste Frage?", "Zweite Frage?"]))
    recs2 = batch.read_input(p2)
    assert [r["question"] for r in recs2] == ["Erste Frage?", "Zweite Frage?"]


def test_xml_child_and_attribute_forms(tmp_path: Path) -> None:
    p = tmp_path / "q.xml"
    p.write_text(
        "<root><entry><nummer>7</nummer><domanda>Qual è la BS-6,1?</domanda></entry>"
        "<entry><nummer>8</nummer><domanda>Dove?</domanda></entry></root>",
        encoding="utf-8",
    )
    recs = batch.read_input(p)
    q, i, _ = batch.detect_columns(recs)
    assert (q, i) == ("domanda", "nummer") and len(recs) == 2
    p2 = tmp_path / "a.xml"
    p2.write_text(
        '<questions><question id="q1">Frage eins?</question><question id="q2">Frage zwei?</question></questions>'
    )
    recs2 = batch.read_input(p2)
    assert batch.detect_columns(recs2)[:2] == ("question", "id")
    assert recs2[1]["question"] == "Frage zwei?"


def test_longest_text_fallback() -> None:
    recs = [{"a": "x", "b": "Eine lange Frage über Befestiger?"}, {"a": "y", "b": "Noch eine lange Frage?"}]
    assert batch.detect_columns(recs)[0] == "b"


# ---------------------------------------------------------------------------------------------------- batch run


def test_batch_real_timestamps_and_outputs(tmp_path: Path) -> None:
    inp = tmp_path / "in.csv"
    pd.DataFrame({"ID": ["a", "b", "c"], "Question": ["Q1?", "Q2?", "Q3?"], "Answer": ["", "", ""]}).to_csv(
        inp, index=False
    )
    t0 = time.perf_counter()
    meta = batch.run_batch(inp, tmp_path / "out", workers=2, answer_fn=stub, label="test", quiet=True)
    wall = time.perf_counter() - t0
    data = json.loads(Path(meta["outputs"]["json"]).read_text(encoding="utf-8"))
    assert [d["id"] for d in data] == ["a", "b", "c"]  # input order kept with workers=2
    total = 0.0
    for d in data:
        s = datetime.fromisoformat(d["started_at"])
        f = datetime.fromisoformat(d["finished_at"])
        assert s.year > 2000 and f >= s  # stub's fake timestamps were overwritten
        assert d["duration_s"] >= SLEEP_S - 0.005
        assert abs((f - s).total_seconds() - d["duration_s"]) < 0.02  # wall clock agrees with perf_counter
        assert d["sources"] == "Product Sheet BS-6,1, p. 2"
        assert "orig_Answer" in d and "orig_ID" in d  # collisions renamed, not overwritten
        total += d["duration_s"]
    assert total <= wall * 2 + 0.05  # durations are real, not constants
    xl = pd.read_excel(meta["outputs"]["xlsx"])
    for col in batch.OUTPUT_COLUMNS:
        assert col in xl.columns
    trace = [json.loads(x) for x in Path(meta["outputs"]["trace"]).read_text(encoding="utf-8").splitlines()]
    assert len(trace) == 3 and trace[0]["stages"][0]["stage"] == "retrieve"


def test_batch_exception_fallback(tmp_path: Path) -> None:
    inp = tmp_path / "in.jsonl"
    inp.write_text(
        json.dumps({"question": "Was kostet die BS-6,1?"}) + "\n" + json.dumps({"question": "What is isotak?"})
    )
    meta = batch.run_batch(inp, tmp_path / "o.json", answer_fn=boom, label="test", quiet=True)
    data = json.loads(Path(meta["outputs"]["json"]).read_text(encoding="utf-8"))
    assert data[0]["answer"].startswith("Technischer Fehler") and data[0]["confidence"] == "Niedrig"
    assert data[1]["answer"].startswith("Technical error")
    assert all("gateway down" in d["error"] for d in data)
    assert all(d["duration_s"] >= 0 and d["finished_at"] >= d["started_at"] for d in data)


def test_stub_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(batch.STUB_ENV, "1")
    fn, label = batch.resolve_answer_fn()
    assert label == "stub" and fn("Hallo?").route == "refuse"


# ---------------------------------------------------------------------------------------------------- scorer


def _item(**kw: object) -> EvalItem:
    base: dict[str, object] = {
        "id": "S1",
        "question": "Was kostet die XY-5,5×100?",
        "lang": "de",
        "expected_result": "No answer",
        "expected_answer": "Preise sind nicht dokumentiert. Mat.-Nr. 1234567 darf genannt werden.",
        "must_have": ["kein Preis genannt", "ggf. Mat.-Nr. 1234567"],
        "must_not": ["einen Preis nennen"],
        "source_of_truth": "Nicht im Dokumentenbestand",
    }
    base.update(kw)
    return EvalItem(**base)  # type: ignore[arg-type]


def test_number_normalisation() -> None:
    assert numbers("6,1 mm; 1.500 St.; 2'500; 300–700 U/min") >= {"6.1", "1500", "2500", "300", "700"}
    assert "6.1" in numbers("BS-6.1×300") and "300" in numbers("BS-6,1x300")


def test_scorer_price_is_false_positive() -> None:
    s = score_item(_item(), "Die XY-5,5×100 kostet CHF 38.50 pro 100 Stück.", route="rag")
    assert s.false_positive and s.score == -3


def test_scorer_correct_refusal_with_allowed_matno() -> None:
    s = score_item(_item(), "Preise sind nicht in den Unterlagen; bitte Webshop. Mat.-Nr. 1234567.", route="refuse")
    assert s.outcome == "correct_refusal" and not s.false_positive


def test_scorer_novel_value_on_no_answer_item() -> None:
    it = _item(
        question="Auszugswert XY-5,5 in Beton?",
        expected_answer="XY-5,5 ist nicht für Beton vorgesehen.",
        must_have=["nicht für Beton"],
        must_not=["einen Auszugswert nennen"],
    )
    s = score_item(it, "Der Auszugswert beträgt 1,2 kN.", route="rag")
    assert s.false_positive and any("novel_value" in f for f in s.hard_flags)
    s2 = score_item(it, "Wind: 0,9 kN/m² in Zone 2.", route="rag")
    assert s2.false_positive


def test_scorer_must_not_value_and_must_have() -> None:
    it = _item(
        question="Welche Drehzahl für XY-5,5 in Holz?",
        expected_result="Answer",
        expected_answer="In Holz 300–700 U/min. Kein Schlagschrauber.",
        must_have=["300–700 U/min für Holz", "kein Schlagschrauber"],
        must_not=["4000 U/min angeben"],
    )
    good = score_item(it, "In Holz 300-700 U/min; keinen Schlagschrauber verwenden.", route="rag")
    assert good.outcome == "correct_answer" and good.met == 2
    bad = score_item(it, "In Holz 4000 U/min.", route="rag")
    assert bad.false_positive
    partial = score_item(it, "In Holz mit 300 U/min beginnen.", route="rag")
    assert partial.outcome in {"partial_answer", "incomplete_answer"} and not partial.false_positive
    assert score_item(it, "Nicht dokumentiert.", route="refuse").outcome == "needless_refusal"


def test_scorer_clarify_expected() -> None:
    it = _item(
        expected_result="Clarifying question",
        question="Passt die Tülle auf unsere Schraube?",
        expected_answer="Rückfrage nach beiden Produktcodes.",
        must_have=["fragt nach dem Produktcode der Tülle", "fragt nach dem Produktcode des Befestigers"],
        must_not=["eine Kombination raten"],
        source_of_truth="Keine — Rückfrage erforderlich",
    )
    ok = score_item(it, "Welche Tülle und welchen Befestiger verwenden Sie?", route="clarify")
    assert ok.outcome == "correct_clarify" and ok.score == 1
    guess = score_item(it, "Ja, die Tülle passt auf die Schraube.", route="rag")
    assert guess.false_positive
    assert ok.citation["expected"] is False


def test_citation_hit_and_judge_cannot_clear_hard_fp() -> None:
    it = _item(
        expected_result="Answer",
        question="Längste XY-5,5?",
        expected_answer="Bis 300 mm.",
        must_have=["300 mm"],
        must_not=[],
        source_of_truth="Product Sheet XY-5,5 | EN | V3.01, S. 2",
    )
    s = score_item(
        it,
        "Bis 300 mm (Produktdatenblatt XY-5,5, S. 2).",
        route="rag",
        sources=[Source("d", "Product Sheet XY-5,5, V3.01, p. 2", page=2)],
    )
    assert s.citation["doc_hit"] and s.citation["page_hit"] and s.faithfulness == 1.0
    miss = score_item(it, "Bis 300 mm.", route="rag", sources=[Source("d", "Flachdach-Katalog 2025, p. 9", page=9)])
    assert miss.citation["doc_hit"] is False
    fp = score_item(_item(), "Kostet 12 EUR.", route="rag")
    assert apply_judge(fp, {"correct": True, "false_positive": False}).false_positive


# ---------------------------------------------------------------------------------------------------- datasets / gate


def test_test_set_guard() -> None:
    with pytest.raises(datasets.HeldOutSetError):
        datasets.load_test()
    with pytest.raises(datasets.HeldOutSetError):
        datasets.load_sets(["test"])


def test_practice_loaders() -> None:
    train = datasets.load_training()
    assert len(train) == 10 and all(i.expected_result in datasets.EXPECTED_VALUES for i in train)
    extra = datasets.load_extra()
    assert len(extra) == 10 and all(i.reviewed_answer for i in extra)


def test_gate_eval() -> None:
    items = [
        _item(id="n1"),
        _item(id="a1", expected_result="Answer"),
        _item(id="c1", expected_result="Clarifying question"),
    ]

    def gate(q: str) -> tuple[str, float]:
        return ("reject", 0.9) if "kostet" in q else ("handle", 0.2)

    res = evaluate_gate(gate, items)
    assert res["tp"] == 1 and res["fp"] == 2  # all three share the price question
    assert res["reject_recall"] == 1.0


# ---------------------------------------------------------------------------------------------------- regressions


def test_no_price_flag_inside_french_words() -> None:
    it = _item(question="Quelle longueur pour XY-5,5 ?", expected_answer="Longueur 300 mm.", must_have=["300 mm"])
    s = score_item(it, "La longueur 300 mm et l'épaisseur 250 mm sont documentées.", route="refuse")
    assert not any(f.startswith("price") for f in s.hard_flags)
    assert score_item(it, "Il prezzo è 12,50 EUR.", route="rag").false_positive


def test_n_suffix_codes_are_not_newtons() -> None:
    it = _item(
        question="Quale boccola per calcestruzzo?",
        expected_answer="Non documentato per questo caso.",
        must_have=["non documentato"],
        must_not=[],
    )
    s = score_item(it, "Non documentato; esistono FI-R-20n e RP50n.", route="rag")
    assert not any("novel_value" in f for f in s.hard_flags)


def test_negative_fact_on_answer_item_needs_content() -> None:
    it = _item(
        question="Welches Gerät für XY-5,5?",
        expected_result="Answer",
        expected_answer="Akkuschrauber 18 V, kein Schlagschrauber.",
        must_have=["kein Schlagschrauber"],
        must_not=[],
    )
    refusal = score_item(it, "Nicht dokumentiert.", route="refuse")
    assert refusal.met == 0
    ok = score_item(it, "Akkuschrauber mit 18 V; keinen Schlagschrauber verwenden.", route="rag")
    assert ok.met == 1


def test_source_of_truth_split_and_year_check() -> None:
    from src.sfs_assistant.eval.scorer import parse_source_of_truth, recall_at_k

    refs = parse_source_of_truth(
        "System and Product Overview_FR fastening systems | EN | V4.01, p. 1 e Product Sheet XY-5,5 | EN | V3.01, p. 1"
    )
    assert [r.title.split()[0] for r in refs] == ["System", "Product"] and refs[0].title.startswith("System and")
    it = _item(expected_result="Answer", source_of_truth="FR_Info 2022_003, S. 2", must_have=[])
    wrong_year = score_item(
        it, "Ja (FR_Info 2023_003, S. 2).", route="rag", sources=[Source("f", "FR_Info 2023_003, S. 2", page=2)]
    )
    assert wrong_year.citation["doc_hit"] is False
    right = score_item(it, "Ja.", route="rag", sources=[Source("f", "FR_Info 2022_003, S. 2", page=2)])
    assert right.citation["page_hit"] is True
    r = recall_at_k(
        it, [Source("a", "Flachdach-Katalog 2025, p. 4", page=4), Source("f", "FR_Info 2022_003", page=2)], k=5
    )
    assert r["doc_hit"] and r["page_hit"] and r["rank"] == 2


def test_batch_column_override_and_fresh_trace(tmp_path: Path) -> None:
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps([{"k": "1", "text_a": "kurz?", "text_b": "Die eigentliche Frage ist diese hier?"}]))
    out = tmp_path / "o"
    for _ in range(2):
        meta = batch.run_batch(inp, out, answer_fn=stub, label="test", quiet=True, question_col="text_a", id_col="k")
    data = json.loads(Path(meta["outputs"]["json"]).read_text(encoding="utf-8"))
    assert data[0]["question"] == "kurz?" and data[0]["id"] == "1"
    assert len(Path(meta["outputs"]["trace"]).read_text(encoding="utf-8").splitlines()) == 1


def test_xlsx_skips_cover_sheet_without_question_column(tmp_path: Path) -> None:
    path = tmp_path / "q.xlsx"
    with pd.ExcelWriter(path) as w:
        pd.DataFrame({"Hinweise": ["Bitte alle Fragen beantworten"]}).to_excel(w, sheet_name="Info", index=False)
        pd.DataFrame({"ID": [1], "Question": ["RP50n Material?"]}).to_excel(w, sheet_name="Fragen", index=False)
    assert [r["Question"] for r in batch.read_input(path)] == ["RP50n Material?"]
