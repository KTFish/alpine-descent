import sqlite3
import unittest

from score import IndexedEvidence, metrics, score_one
from src.evidence import SCHEMA, Store


class ScoreTests(unittest.TestCase):
    def setUp(self):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.executescript(SCHEMA)
        store = Store(connection)
        approved = store.document("Sheet", "2024", "en", "manuals/revision.pdf", "1")
        current = store.document("Sheet", "2026", "en", "manuals/current.pdf", "2")
        self.answer_id = store.evidence(approved, "Data", "Length", "300 mm specification", page=3)
        self.current_id = store.evidence(current, "Data", "Length", "300 mm specification", page=3)
        self.context_id = store.evidence(approved, "Background", "", "Related 2024 scope", page=4)
        document = store.document("Workbook", "2026", "en", "files/book.xlsx", "3")
        self.range_id = store.evidence(document, "Data", "Length", "300 mm specification",
                                       sheet="Data", cells="A1:C4")
        self.index = IndexedEvidence(store)
        self.case = {
            "id": "test", "question": "What length does the 2024 edition give?", "split": "development",
            "outcome": "answer", "core": [{"id": "length", "mm": 300}],
            "supporting": [], "evidence": [{"id": "reviewed", "level": "core", "any": [
                {"file": "revision.pdf", "path": "manuals/revision.pdf", "revision": "2024", "page": "2–3"},
            ]}],
            "forbidden": [{"id": "unsupported_condition", "any": ["fits steel"]}], "value_checks": [],
        }

    def result(self, answer, *sources, outcome="answer"):
        return {"question": self.case["question"], "answer": answer, "outcome": outcome,
                "citations": list(sources), "elapsed_seconds": 1.2}

    def test_equivalent_quantity_and_page_range(self):
        cited = self.index.source(self.answer_id)
        result = score_one(self.index, self.case, self.result("30 cm.", cited))
        self.assertEqual(result["grade"], "full_correct")
        self.assertTrue(result["grounded_core_correct"])
        self.assertIsNone(metrics([result])["packet_recall"]["rate"])

    def test_wrong_revision_fails_even_if_value_matches(self):
        result = score_one(self.index, self.case, self.result("300 mm", self.index.source(self.current_id)))
        self.assertEqual(result["grade"], "incorrect_or_unsupported")
        self.assertEqual(result["citations_supported"], 0)
        self.assertTrue(result["outcome_correct"])

    def test_spoofed_source_and_unsupported_extra_claim(self):
        valid = self.index.source(self.answer_id)
        spoofed = valid | {"page": 9}
        result = score_one(self.index, self.case, self.result("300 mm, fits steel.", valid, spoofed))
        reasons = {flag["reason"] for flag in result["unsupported_claims"]}
        self.assertEqual(reasons, {"forbidden_claim", "invalid_citation"})
        self.assertFalse(result["grounded_core_correct"])
        self.assertEqual(result["citations_supported"], 1)

    def test_workbook_cells_and_packet_recall(self):
        cited = self.index.source(self.range_id)
        self.case["evidence"][0]["any"] = [
            {"file": "book.xlsx", "sheet": "Data", "cell": "B2:C2", "anchors": ["300 mm"]},
        ]
        row = {"result": self.result("0.3 m", cited),
               "trace": {"bm25_sources": [cited], "packet_sources": {"E1": cited}}}
        result = score_one(self.index, self.case, row)
        self.assertEqual(result["grade"], "full_correct")
        self.assertEqual(metrics([result])["packet_recall"]["rate"], 1)

    def test_alias_does_not_waive_citations_on_correction(self):
        self.case = self.case | {
            "outcome": "insufficient_evidence", "accepted_outcomes": ["sourced_correction"],
            "core": [{"id": "absence", "any": ["not listed"]}],
        }
        self.case["evidence"][0]["level"] = "supporting"
        row = self.result("Not listed", outcome="sourced_correction")
        result = score_one(self.index, self.case, row)
        self.assertTrue(result["outcome_correct"])
        self.assertEqual(result["grade"], "incorrect_or_unsupported")

    def test_corroboration_preserves_required_citation_and_excludes_unrelated_sources(self):
        self.case["evidence"].append({"id": "corroboration", "level": "context", "any": [
            {"file": "revision.pdf", "path": "manuals/revision.pdf", "revision": "2024", "page": 4},
        ]})
        direct = self.index.source(self.answer_id)
        context = self.index.source(self.context_id)
        unrelated = self.index.source(self.current_id)
        valid = score_one(self.index, self.case, self.result("300 mm", direct, context))
        self.assertEqual(valid["grade"], "full_correct")
        self.assertEqual(valid["citations_supported"], 2)
        self.assertTrue(valid["evidence_groups"][1]["cited"])

        unsupported = score_one(self.index, self.case, self.result("300 mm", context))
        self.assertFalse(unsupported["grounded_core_correct"])

        mixed = score_one(self.index, self.case, self.result("300 mm", direct, context, unrelated))
        self.assertEqual(mixed["grade"], "incorrect_or_unsupported")
        self.assertEqual(mixed["citations_supported"], 2)
        self.assertTrue(mixed["unsupported_answer"])

    def test_core_answer_accuracy_separates_content_from_grounding(self):
        self.case["core"].append({"id": "item", "any": ["example product"]})
        cited = self.index.source(self.answer_id)
        rows = [
            self.result("Example product, 300 mm", cited),
            self.result("Example product, 300 mm"),
            self.result("Example product, 300 mm, fits steel.", cited),
            self.result("300 mm", cited),
            self.result("Example product, 300 mm", outcome="insufficient_evidence"),
        ]
        scores = [score_one(self.index, self.case, row) for row in rows]
        self.assertEqual([s["core_answer_correct"] for s in scores], [True, True, True, False, False])
        self.assertEqual(metrics(scores)["core_answer_accuracy"], {"count": 3, "total": 5, "rate": 0.6})
        self.assertEqual(metrics(scores)["grounded_core_accuracy"]["count"], 1)

    def test_clarification_requires_missing_detail(self):
        case = self.case | {"outcome": "clarification", "evidence": [],
                            "core": [{"id": "missing_parameter", "any": ["sleeve code"]}]}
        result = score_one(self.index, case, self.result("Please provide details", outcome="clarification"))
        summary = metrics([result])
        self.assertEqual(summary["clarification_outcome_accuracy"]["rate"], 1)
        self.assertEqual(summary["clarification_accuracy"]["rate"], 0)


if __name__ == "__main__":
    unittest.main()
