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
        self.assertEqual(shot_wait_ms({"evidence": {"shotReadyTimeoutMs": 1500}}), 1500,
                         "兼容 0.8.1 的 shotReadyTimeoutMs 别名")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            (root / ".aat" / "config.json").write_text(
                json.dumps({"evidence": {"shotWaitMs": 2500}}), encoding="utf-8")
            self.assertEqual(shot_wait_ms(load_config(root)), 2500)

    def test_shot_stabilize_fullpage_and_env(self):
        from aatpy.core.config import DEFAULTS, shot_env, shot_stabilize, shot_full_page
        self.assertEqual(DEFAULTS["evidence"]["shotStabilize"], "load+frames")
        self.assertIs(DEFAULTS["evidence"]["shotFullPage"], True)
        self.assertEqual(shot_stabilize({}), "load+frames")
        self.assertEqual(shot_stabilize({"evidence": {"shotStabilize": "off"}}), "off")
        self.assertEqual(shot_stabilize({"evidence": {"shotStabilize": "load"}}), "load")
        self.assertEqual(shot_stabilize({"evidence": {"shotStabilize": "bogus"}}), "load+frames")
        self.assertTrue(shot_full_page({}))
        self.assertFalse(shot_full_page({"evidence": {"shotFullPage": False}}))
        self.assertFalse(shot_full_page({"evidence": {"shotFullPage": "false"}}))
        env = shot_env({"evidence": {"shotWaitMs": 1200, "shotStabilize": "off", "shotFullPage": False}})
        self.assertEqual(env, {"AAT_SHOT_WAIT_MS": "1200", "AAT_SHOT_STABILIZE": "off",
                               "AAT_SHOT_FULL_PAGE": "false"})

    def test_templates_wait_before_screenshot(self):
        base = Path(__file__).resolve().parents[1] / "aatpy" / "templates"
        py = (base / "evidence.py").read_text(encoding="utf-8")
        ts = (base / "evidence.ts").read_text(encoding="utf-8")
        for token in ("AAT_SHOT_WAIT_MS", "AAT_SHOT_STABILIZE", "AAT_SHOT_FULL_PAGE",
                      "wait_for_load_state", "innerText", "_wait_page_ready"):
            self.assertIn(token, py)
        for token in ("AAT_SHOT_WAIT_MS", "AAT_SHOT_STABILIZE", "AAT_SHOT_FULL_PAGE",
                      "waitForLoadState", "innerText", "waitPageReady"):
            self.assertIn(token, ts)
        self.assertIn('full_page=os.environ.get("AAT_SHOT_FULL_PAGE", "true") != "false"', py)
        self.assertIn("fullPage: process.env.AAT_SHOT_FULL_PAGE !== 'false'", ts)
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


class _ShotPage:
    def __init__(self, meta):
        self.meta = meta
        self.frames = []
        self.main_frame = None

    def evaluate(self, js):
        if isinstance(self.meta, Exception):
            raise self.meta
        return self.meta

    def screenshot(self, path, full_page=True):
        Path(path).write_bytes(b"png")

    def wait_for_load_state(self, *a, **k):
        pass


class ShotMetaTest(unittest.TestCase):
    """v0.9.18 / #184 R2-2：两模板 EVIDENCE_VERSION=2 + 截图 meta + 空白判定。"""

    def test_templates_have_version_two_and_new_fields(self):
        base = Path(__file__).resolve().parents[1] / "aatpy" / "templates"
        py = (base / "evidence.py").read_text(encoding="utf-8")
        ts = (base / "evidence.ts").read_text(encoding="utf-8")
        for text in (py, ts):
            self.assertIn("EVIDENCE_VERSION = 2", text)
            for token in ("url", "title", "textLength", "visibleElements", "blank",
                          "shot-blank", "warnings"):
                self.assertIn(token, text)
        self.assertIn("function redactUrl", ts)
        self.assertIn("SENSITIVE_PARAMS", ts)
        self.assertIn("textLength === 0 && visibleElements === 0", ts)
        self.assertIn("text_length == 0 and visible_elements == 0", py)
        self.assertEqual(evidence.EVIDENCE_VERSION, 2)

    def test_shot_writes_meta_and_blank_warning(self):
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            env = {"AAT_SHOTS_DIR": d, "AAT_SHOT_WAIT_MS": "0"}
            with patch.dict(os.environ, env):
                evidence.shot(_ShotPage({"url": "https://u:p@host/x?token=T&phone=1",
                                         "title": "t", "textLength": 0,
                                         "visibleElements": 0}), "CASE-01", 1, "lbl")
            row = json.loads((Path(d) / "index.jsonl").read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(row["schemaVersion"], 2)
            self.assertEqual(row["url"], "https://host/x?token=***&phone=1")
            self.assertEqual(row["title"], "t")
            self.assertEqual(row["textLength"], 0)
            self.assertEqual(row["visibleElements"], 0)
            self.assertIs(row["blank"], True)
            self.assertEqual(row["warnings"], ["shot-blank"])

    def test_shot_nonblank_has_no_warnings(self):
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            env = {"AAT_SHOTS_DIR": d, "AAT_SHOT_WAIT_MS": "0"}
            with patch.dict(os.environ, env):
                evidence.shot(_ShotPage({"url": "https://host/x", "title": "t",
                                         "textLength": 12, "visibleElements": 3}),
                              "CASE-02", 1, "lbl")
                evidence.shot(_ShotPage({"url": "https://host/x", "title": "t",
                                         "textLength": 0, "visibleElements": 3}),
                              "CASE-02", 2, "lbl")
            rows = [json.loads(l) for l in
                    (Path(d) / "index.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertIs(rows[0]["blank"], False)
            self.assertNotIn("warnings", rows[0])
            self.assertIs(rows[1]["blank"], False, "有可见元素不算空白（保守阈值）")

    def test_shot_evaluate_failure_is_not_blank(self):
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            env = {"AAT_SHOTS_DIR": d, "AAT_SHOT_WAIT_MS": "0"}
            with patch.dict(os.environ, env):
                evidence.shot(_ShotPage(RuntimeError("eval failed")), "CASE-03", 1, "lbl")
            row = json.loads((Path(d) / "index.jsonl").read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual((row["url"], row["title"]), ("", ""))
            self.assertIsNone(row["textLength"])
            self.assertIsNone(row["visibleElements"])
            self.assertIs(row["blank"], False)
            self.assertNotIn("warnings", row)
