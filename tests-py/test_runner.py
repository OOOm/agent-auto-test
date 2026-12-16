"""runner：命令拼装与结果归一（标准库 unittest）。"""
import json
import tempfile
import unittest
from pathlib import Path

from aatpy.core import runner


class CommandTest(unittest.TestCase):
    def test_uses_system_chrome_and_base_url(self):
        cmd = runner.build_command("tests", "raw/report.json", smoke=False,
                                   channel="chrome", base_url="http://127.0.0.1:4173")
        self.assertIn("--browser-channel=chrome", cmd)
        self.assertIn("--base-url=http://127.0.0.1:4173", cmd)

    def test_smoke_marker(self):
        self.assertIn("-m", runner.build_command("tests", "r.json", smoke=True))

    def test_tracing_and_output(self):
        cmd = runner.build_command("tests", "r.json", smoke=False, tracing="on", output_dir="/tmp/x")
        self.assertIn("--tracing=on", cmd)
        self.assertIn("--output=/tmp/x", cmd)


class ParseTest(unittest.TestCase):
    def test_nodeid_maps_to_case_id(self):
        report = {"tests": [
            {"nodeid": "tests/test_login.py::test_case_01_登录页", "outcome": "passed", "duration": 0.1},
            {"nodeid": "tests/test_login.py::test_case_02_反例", "outcome": "failed", "duration": 0.2,
             "call": {"longrepr": "AssertionError: expect failed"}},
            {"nodeid": "tests/test_other.py::test_x", "outcome": "skipped"},
        ]}
        parts = runner.parse_report(report, {"cases": [{"id": "CASE-01", "title": "渲染"}, {"id": "CASE-02", "title": "反例"}]})
        by = {c["id"]: c for c in parts["cases"]}
        self.assertEqual(by["CASE-01"]["title"], "渲染")
        self.assertEqual(by["CASE-02"]["status"], "failed")
        self.assertIn("AssertionError", by["CASE-02"]["error"]["message"])
        self.assertEqual(parts["summary"]["total"], 3)
        self.assertEqual(parts["summary"]["passed"], 1)

    def test_trace_attached_by_slugified_path(self):
        with tempfile.TemporaryDirectory() as d:
            t = Path(d) / "tests-test-login-py-test-case-01-chromium" / "trace.zip"
            t.parent.mkdir(parents=True)
            t.write_bytes(b"zip")
            cases = [{"id": "CASE-01"}]
            runner.collect_traces(d, cases)
            self.assertTrue(cases[0]["artifacts"]["trace"].endswith("trace.zip"))


if __name__ == "__main__":
    unittest.main()


class HeadedCommandTest(unittest.TestCase):
    """O5：--headed 只在末尾追加；headed=False 与旧命令逐元素一致。"""

    def test_default_matches_legacy_snapshot(self):
        import sys
        self.assertEqual(
            runner.build_command("tests", "r.json", smoke=False),
            [sys.executable, "-m", "pytest", "tests", "-q", "--json-report",
             "--json-report-file=r.json", "-p", "no:cacheprovider"])

    def test_headed_false_identical_with_all_options(self):
        base = runner.build_command("tests", "r.json", smoke=True, output_dir="/tmp/o",
                                    tracing="on", channel="chrome", base_url="http://x",
                                    extra=["-k", "foo"])
        self.assertEqual(runner.build_command("tests", "r.json", smoke=True, output_dir="/tmp/o",
                                              tracing="on", channel="chrome", base_url="http://x",
                                              extra=["-k", "foo"], headed=False), base)
        self.assertNotIn("--headed", base)

    def test_headed_true_appends_only_at_end(self):
        base = runner.build_command("tests", "r.json", smoke=True, output_dir="/tmp/o",
                                    tracing="on", channel="chrome", base_url="http://x",
                                    extra=["-k", "foo"])
        cmd = runner.build_command("tests", "r.json", smoke=True, output_dir="/tmp/o",
                                   tracing="on", channel="chrome", base_url="http://x",
                                   extra=["-k", "foo"], headed=True)
        self.assertEqual(cmd, base + ["--headed"])
        self.assertEqual(cmd[-1], "--headed")
        self.assertEqual(runner.build_command("tests", "r.json", smoke=False, headed=True)[-1],
                         "--headed")
