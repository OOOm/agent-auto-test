"""evidence 模板：pytest node 名 → CASE 号归一（标准库 unittest）。"""
import json
import tempfile
import unittest
from pathlib import Path

from aatpy.core import runner
from aatpy.templates import evidence


class CaseIdTest(unittest.TestCase):
    """P1-6：gen 生成的函数名是 test_case_01，事件流必须挂回 CASE-01。"""

    def test_generated_function_name_maps_to_case(self):
        self.assertEqual(evidence.case_id_of("tests/test_演示.py::test_case_01"), "CASE-01")

    def test_lowercase_and_slug_forms(self):
        pairs = {
            "test-case-01-chromium": "CASE-01",
            "tests-test_-py-test_case_01": "CASE-01",
            "CASE-01": "CASE-01",
            "CASE01": "CASE-01",
            "tests/test_x.py::test_case_2": "CASE-2",
        }
        for name, want in pairs.items():
            self.assertEqual(evidence.case_id_of(name), want, name)

    def test_fallback_keeps_stable_test_name(self):
        self.assertEqual(evidence.case_id_of("test_login"), "test_login")
        self.assertEqual(evidence.case_id_of(""), "case")

    def test_same_regex_as_runner(self):
        """模板要能独立复制进项目，但语义不能和 runner.py 各写一套。"""
        self.assertEqual(evidence.CASE_RE.pattern, runner.CASE_RE.pattern)
        self.assertEqual(evidence.CASE_RE.flags, runner.CASE_RE.flags)


class ShotWaitTest(unittest.TestCase):
    """v0.9.3 实测：断言前截图白屏 → shot() 前等页面就绪（load / iframe / networkidle，预算可配）。"""

    def test_config_default_and_override(self):
        from aatpy.core.config import DEFAULTS, load_config, shot_wait_ms
        self.assertEqual(DEFAULTS["evidence"]["shotWaitMs"], 3000)
        self.assertEqual(shot_wait_ms({}), 3000)
        self.assertEqual(shot_wait_ms({"evidence": {"shotWaitMs": 1500}}), 1500)
        self.assertEqual(shot_wait_ms({"evidence": {"shotWaitMs": 0}}), 0)
        self.assertEqual(shot_wait_ms({"evidence": {"shotWaitMs": "abc"}}), 0)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            (root / ".aat" / "config.json").write_text(
                json.dumps({"evidence": {"shotWaitMs": 2500}}), encoding="utf-8")
            self.assertEqual(shot_wait_ms(load_config(root)), 2500)

    def test_templates_wait_before_screenshot(self):
        base = Path(__file__).resolve().parents[1] / "aatpy" / "templates"
        py = (base / "evidence.py").read_text(encoding="utf-8")
        ts = (base / "evidence.ts").read_text(encoding="utf-8")
        for token in ("AAT_SHOT_WAIT_MS", "wait_for_load_state", "innerText", "_wait_page_ready"):
            self.assertIn(token, py)
        for token in ("AAT_SHOT_WAIT_MS", "waitForLoadState", "innerText", "waitPageReady"):
            self.assertIn(token, ts)
        self.assertNotIn("networkidle", py, "verify 禁用词 networkidle 不能出现在生成物里")
        self.assertNotIn("networkidle", ts)
        self.assertLess(py.index("_wait_page_ready(page, _shot_wait_ms())"),
                        py.index("page.screenshot("), "先等就绪再截图")
        self.assertLess(ts.index("await waitPageReady(page, shotWaitMs())"),
                        ts.index("await page.screenshot("), "先等就绪再截图")

    def test_scaffold_evidence_has_wait(self):
        from aatpy.cli.commands.init import scaffold_files
        self.assertIn("_wait_page_ready", scaffold_files()["support/evidence.py"])


if __name__ == "__main__":
    unittest.main()
