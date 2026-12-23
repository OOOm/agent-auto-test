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
    """规则表照抄 v0.2.0（git show v0.2.0:agent-auto-test/src/core/triage.mjs）。"""

    def test_net_error_is_C(self):
        top = classify("page.goto: net::ERR_CONNECTION_REFUSED")[0]
        self.assertEqual((top["rule"], top["class"], top["confidence"]), ("net-error", "C", 0.85))

    def test_rate_limit_is_C(self):
        top = classify("HTTP 503 Service Unavailable")[0]
        self.assertEqual((top["rule"], top["class"]), ("rate-limit", "C"))

    def test_locator_missing_is_A(self):
        top = classify("strict mode violation: resolved to 0 elements")[0]
        self.assertEqual((top["rule"], top["class"]), ("locator-missing", "A"))

    def test_assertion_failed_is_B(self):
        top = classify("expect(locator).toHaveText(expected) failed")[0]
        self.assertEqual((top["rule"], top["class"]), ("assertion-failed", "B"))

    def test_timeout_is_C(self):
        top = classify("Timeout 7000ms exceeded")[0]
        self.assertEqual((top["rule"], top["class"]), ("timeout-no-network", "C"))

    def test_teardown_timeout_is_C(self):
        """v0.9.3 实测：断言已过、卡在 context teardown（safe-delete 钩子）→ 候选 C。"""
        top = classify('Tearing down "context" exceeded the test timeout of 30000ms.')[0]
        self.assertEqual((top["rule"], top["class"]), ("teardown-timeout", "C"))
        top2 = classify("Error: browserContext.close: [safe-delete] 操作失败: spawnSync genie-trash.exe ETIMEDOUT")[0]
        self.assertEqual((top2["rule"], top2["class"]), ("teardown-timeout", "C"))

    def test_no_rule_hit_means_no_candidate(self):
        # 规则判不了就空着 —— 编一个原因比说不知道更糟
        self.assertEqual(classify("something weird happened"), [])


    # ---- v0.9.18 / #184：测试级超时 / locator 超时 / why 修正 ----

    def test_test_timeout_is_A(self):
        cands = classify("Test timeout of 30000ms exceeded.")
        self.assertEqual([c["rule"] for c in cands], ["test-timeout", "test-timeout-env"])
        self.assertEqual((cands[0]["class"], cands[0]["confidence"]), ("A", 0.4))
        self.assertIn("steps[].timeout", cands[0]["why"])

    def test_test_timeout_env_candidate_is_C(self):
        cands = classify("Test timeout of 30000ms exceeded.")
        self.assertEqual((cands[1]["class"], cands[1]["confidence"]), ("C", 0.3))

    def test_locator_timeout_is_A_top(self):
        cands = classify("TimeoutError: locator.click: Timeout 8000ms exceeded.")
        self.assertEqual((cands[0]["rule"], cands[0]["class"], cands[0]["confidence"]),
                         ("locator-timeout", "A", 0.8))
        self.assertIn("timeout-no-network", [c["rule"] for c in cands])

    def test_locator_resolved_to_is_A(self):
        top = classify("locator resolved to <div class=\"x\">")[0]
        self.assertEqual((top["rule"], top["class"], top["confidence"]), ("locator-timeout", "A", 0.8))

    def test_timeout_no_network_why_removed_events_claim(self):
        top = next(c for c in classify("Timeout 7000ms exceeded")
                   if c["rule"] == "timeout-no-network")
        self.assertEqual((top["class"], top["confidence"]), ("C", 0.5))
        self.assertNotIn("没有请求记录", top["why"])
        self.assertIn("Call log", top["why"])


class TriageRunTest(unittest.TestCase):
    def test_only_failed_cases(self):
        doc = triage_run(RUN)
        self.assertEqual([i["caseId"] for i in doc["items"]], ["CASE-01", "CASE-02"])
        self.assertEqual(doc["stillUndetermined"], ["CASE-01", "CASE-02"])
        self.assertEqual(doc["items"][0]["errorSignature"], "")

    def test_shape_matches_history(self):
        it = triage_run(RUN)["items"][0]
        for key in ("caseId", "title", "errorSignature", "ruleHits", "candidates", "evidence"):
            self.assertIn(key, it)
        for key in ("class", "rule", "confidence", "why"):
            self.assertIn(key, it["candidates"][0])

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


class NodeErrorShapeTest(unittest.TestCase):
    """Node 执行器旧结果把 cases[].error 写成裸字符串 → triage 曾 AttributeError。"""

    def test_string_error_is_tolerated_and_classified(self):
        doc = triage_run({"runId": "R2", "cases": [
            {"id": "CASE-01", "title": "URL 断言失败", "status": "failed",
             "error": "Error: \x1b[2mexpect(\x1b[22mpage\x1b[2m).\x1b[22mtoHaveURL\x1b[2m(\x1b[22mexpected\x1b[2m)\x1b[22m failed\n  Expected pattern: /x/"},
        ]})
        it = doc["items"][0]
        self.assertEqual(it["caseId"], "CASE-01")
        self.assertEqual(it["errorSignature"], "Error: expect(page).toHaveURL(expected) failed")
        self.assertIn("assertion-failed", it["ruleHits"])

    def test_ansi_dict_error_is_stripped_for_rules(self):
        doc = triage_run({"runId": "R3", "cases": [
            {"id": "CASE-02", "title": "等待超时", "status": "failed",
             "error": {"message": "Timeout \x1b[2m5000ms\x1b[22m exceeded", "stackFirstLine": "", "signature": "s"}},
        ]})
        self.assertIn("timeout-no-network", doc["items"][0]["ruleHits"])
        self.assertEqual(doc["items"][0]["errorSignature"], "s")

    def test_none_or_weird_error_does_not_crash(self):
        doc = triage_run({"runId": "R4", "cases": [
            {"id": "CASE-03", "title": "无 error", "status": "failed"},
            {"id": "CASE-04", "title": "数字 error", "status": "failed", "error": 7},
        ]})
        self.assertEqual([i["caseId"] for i in doc["items"]], ["CASE-03", "CASE-04"])
        self.assertEqual(doc["items"][0]["errorSignature"], "")


class ApplyNestedDecisionTest(unittest.TestCase):
    """旧输入把业务字段包在 payload.payload 里落盘的决策也要能合并（兼容已写好的记录）。"""

    def test_nested_payload_is_merged(self):
        doc = triage_run({"runId": "R9", "cases": [
            {"id": "CASE-01", "title": "x", "status": "failed", "error": {"message": "boom"}}]})
        decisions = [{"kind": "triage", "decisionId": "triage-CASE-01-abcd", "rationale": "r",
                      "payload": {"payload": {"caseId": "CASE-01", "class": "C", "action": "重跑",
                                              "runId": "R9"}, "runId": "R9"}}]
        merged = apply_decisions(doc, decisions)
        self.assertEqual(merged["items"][0]["class"], "C")
        self.assertEqual(merged["items"][0]["action"], "重跑")
        self.assertEqual(merged["stillUndetermined"], [])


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


REAL_TEST_TIMEOUT = "Test timeout of 30000ms exceeded."
REAL_LOCATOR_TIMEOUT = "TimeoutError: locator.click: Timeout 8000ms exceeded."


class RealErrorsTest(unittest.TestCase):
    """7 条真实 error（.analysis 的 results.json 原文）分类回归。"""

    def test_seven_real_failures_classified(self):
        for _ in range(5):
            self.assertEqual([c["rule"] for c in classify(REAL_TEST_TIMEOUT)],
                             ["test-timeout", "test-timeout-env"])
        for _ in range(2):
            top = classify(REAL_LOCATOR_TIMEOUT)[0]
            self.assertEqual((top["rule"], top["class"], top["confidence"]),
                             ("locator-timeout", "A", 0.8))

    def test_detail_is_used_for_classification(self):
        detail = (REAL_LOCATOR_TIMEOUT + "\n\nCall log:\n"
                  "  - waiting for locator('.top-bar-icon.upload:visible').first()\n"
                  "    - locator resolved to <div class=\"sweet-overlay\"></div>")
        doc = triage_run({"runId": "R", "cases": [{"id": "CASE-01", "title": "t",
                                                   "status": "failed",
                                                   "error": {"message": REAL_LOCATOR_TIMEOUT,
                                                             "signature": "sig",
                                                             "stackFirstLine": REAL_LOCATOR_TIMEOUT,
                                                             "detail": detail}}]})
        hits = doc["items"][0]["ruleHits"]
        self.assertEqual(hits[:1], ["locator-timeout"])
        self.assertIn("locator-missing", hits)
        self.assertEqual(doc["items"][0]["errorSignature"], "sig")

    def test_old_error_without_detail_still_works(self):
        old = {"message": REAL_LOCATOR_TIMEOUT, "stackFirstLine": REAL_LOCATOR_TIMEOUT,
               "signature": "TimeoutError: locator.click: Timeout Nms exceeded."}
        doc = triage_run({"runId": "R", "cases": [{"id": "CASE-01", "status": "failed",
                                                   "error": old}]})
        hits = doc["items"][0]["ruleHits"]
        self.assertEqual(hits, ["locator-timeout", "timeout-no-network"])


class TraceHintTest(unittest.TestCase):
    """R2-4：tracing=off 且超时类规则命中 → additive 顶层 traceHint；其它情况没有该键。"""

    def _doc(self, message, tracing="off"):
        return triage_run({"runId": "R", "cases": [{"id": "CASE-01", "title": "t",
                                                    "status": "failed",
                                                    "error": {"message": message,
                                                              "stackFirstLine": message}}]},
                          tracing=tracing)

    def test_trace_hint_when_off_and_timeout(self):
        doc = self._doc(REAL_TEST_TIMEOUT)
        hint = doc.get("traceHint")
        self.assertEqual(hint["code"], "trace-off")
        self.assertEqual(hint["cases"], ["CASE-01"])
        self.assertIn("run --trace retain-on-failure", hint["message"])
        self.assertIn('runner.options.tracing="off"', hint["message"])

    def test_no_trace_hint_when_not_off(self):
        self.assertNotIn("traceHint", self._doc(REAL_TEST_TIMEOUT, tracing=None))
        self.assertNotIn("traceHint", self._doc(REAL_TEST_TIMEOUT, tracing="on"))

    def test_no_trace_hint_for_non_timeout(self):
        self.assertNotIn("traceHint", self._doc("locator not found", tracing="off"))


class TeardownWhyTest(unittest.TestCase):
    """v0.9.19 / #189 P0-1：teardown-timeout 的 why 补可执行 config → gen → rerun 修法。"""

    def test_why_has_actionable_config_gen_rerun_fix(self):
        for text in ('Tearing down "context" exceeded the test timeout of 30000ms.',
                     "Error: browserContext.close: [safe-delete] 操作失败: genie-trash ETIMEDOUT"):
            top = classify(text)[0]
            self.assertEqual((top["rule"], top["class"], top["confidence"]),
                             ("teardown-timeout", "C", 0.8))
            why = top["why"]
            self.assertIn('runner.options.tracing="off"', why)
            self.assertIn("workers=1", why)
            self.assertIn("aatpy gen", why)
            self.assertIn("aatpy run", why)
            self.assertIn("--trace off", why)


class InputValueTriageTest(unittest.TestCase):
    """v0.9.19 / #189 P0-3：inputValueContains 失败归到 B / assertion-failed（不新增 rule）。"""

    def test_input_value_contains_failure_is_assertion_failed(self):
        msg = ('inputValueContains 失败：5s 内页面没有任何 input/textarea/select 的 value 包含 '
               '"京AA5599"')
        hits = classify(msg)
        self.assertIn("assertion-failed", [h["rule"] for h in hits])
        self.assertEqual(next(h for h in hits if h["rule"] == "assertion-failed")["class"], "B")
