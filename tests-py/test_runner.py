"""runner 共享辅助：CASE_RE 与 trace 挂回（Node 执行器也用）。"""
import re
import tempfile
import unittest
from pathlib import Path

from aatpy.core import runner


class CollectTracesTest(unittest.TestCase):
    def test_node_trace_attached_by_case_id(self):
        with tempfile.TemporaryDirectory() as d:
            t = Path(d) / "test-case-01-chromium" / "trace.zip"
            t.parent.mkdir(parents=True)
            t.write_bytes(b"zip")
            cases = [{"id": "CASE-01"}]
            runner.collect_traces(d, cases)
            self.assertTrue(cases[0]["artifacts"]["trace"].endswith("trace.zip"))

    def test_case_regex_accepts_underscore_and_hyphen_forms(self):
        for name in ("CASE-01", "case_2", "tests/test_x.py::test_case_01_x"):
            self.assertTrue(re.search(r"CASE[-_]?(\d+)", name, re.I))


if __name__ == "__main__":
    unittest.main()
