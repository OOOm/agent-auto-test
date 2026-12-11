"""triage / decide（标准库 unittest）。"""
import json
import tempfile
import unittest
from pathlib import Path

from aatpy.core.decide import DecideError, load_decisions, write_decision
from aatpy.core.triage import apply_decisions, classify, triage_run

RUN = {
    "runId": "R1",
    "cases": [
        {"id": "CASE-01", "title": "接口挂了", "status": "failed",
         "error": {"message": "expect(locator).to_have_text() failed", "stackFirstLine": "assertion failed"}},
        {"id": "CASE-02", "title": "找不到元素", "status": "failed",
         "error": {"message": "locator not found", "stackFirstLine": "strict mode violation"}},
        {"id": "CASE-03", "title": "通过", "status": "passed"},
    ],
}


class ClassifyTest(unittest.TestCase):
    def test_api_business_error_is_A(self):
        events = [{"kind": "response", "status": 500, "url": "/api/x"}]
        top = classify(RUN["cases"][0], events)[0]
        self.assertEqual(top["class"], "A")
        self.assertIn("api-5xx", top["ruleHits"])

    def test_locator_not_found_is_B(self):
        top = classify(RUN["cases"][1], [])[0]
        self.assertEqual(top["class"], "B")
        self.assertIn("locator-not-found", top["ruleHits"])

    def test_pageerror_is_A(self):
        top = classify(RUN["cases"][0], [{"kind": "pageerror", "text": "boom"}])[0]
        self.assertEqual(top["class"], "A")

    def test_always_has_a_candidate(self):
        self.assertTrue(classify({"error": {"message": "weird"}}, []))


class TriageRunTest(unittest.TestCase):
    def test_only_failed_cases(self):
        doc = triage_run(RUN)
        self.assertEqual([i["caseId"] for i in doc["items"]], ["CASE-01", "CASE-02"])
        self.assertEqual(doc["stillUndetermined"], ["CASE-01", "CASE-02"])

    def test_apply_only_accepts_same_run(self):
        doc = triage_run(RUN)
        decisions = [
            {"kind": "triage", "decisionId": "d1", "rationale": "r", "payload": {"caseId": "CASE-01", "class": "A", "runId": "R1"}},
            {"kind": "triage", "decisionId": "d2", "rationale": "r", "payload": {"caseId": "CASE-02", "class": "B", "runId": "OTHER"}},
            {"kind": "triage", "decisionId": "d3", "rationale": "r", "payload": {"caseId": "CASE-02", "class": "B"}},
        ]
        merged = apply_decisions(doc, decisions)
        by = {i["caseId"]: i for i in merged["items"]}
        self.assertEqual(by["CASE-01"]["class"], "A")
        self.assertEqual(by["CASE-02"]["class"], "未定性")
        self.assertEqual(merged["ignoredDecisions"], 2)
        self.assertEqual(merged["stillUndetermined"], ["CASE-02"])


class DecideTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".aat").mkdir()
        (self.root / "results.json").write_text("{}", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_writes_decision_with_run(self):
        doc = write_decision(self.root, "triage",
                             {"caseId": "CASE-01", "class": "A", "action": "修产品"},
                             "接口返回 500，手工复现同样失败，属于产品缺陷。",
                             ["results.json"], run_id="R1")
        self.assertTrue(doc["decisionId"].startswith("triage-CASE-01"))
        self.assertEqual(doc["payload"]["runId"], "R1")
        self.assertEqual(len(load_decisions(self.root)), 1)

    def test_short_rationale_rejected(self):
        with self.assertRaises(DecideError):
            write_decision(self.root, "triage", {"caseId": "x"}, "太短", ["results.json"], "R1")

    def test_triage_requires_evidence(self):
        with self.assertRaises(DecideError):
            write_decision(self.root, "triage", {"caseId": "x"}, "接口返回 500，手工复现同样失败，属于产品缺陷。", [], "R1")

    def test_evidence_must_exist(self):
        with self.assertRaises(DecideError):
            write_decision(self.root, "triage", {"caseId": "x"}, "接口返回 500，手工复现同样失败，属于产品缺陷。",
                           ["nope.json"], "R1")

    def test_nested_payload_gets_run_id(self):
        doc = write_decision(self.root, "triage",
                             {"payload": {"caseId": "CASE-02", "class": "B"}},
                             "接口返回 500，手工复现同样失败，属于产品缺陷。",
                             ["results.json"], run_id="R7")
        self.assertEqual(doc["payload"]["payload"]["runId"], "R7")


if __name__ == "__main__":
    unittest.main()
