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
