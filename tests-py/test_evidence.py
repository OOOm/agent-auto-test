"""evidence 模板：pytest node 名 → CASE 号归一（标准库 unittest）。"""
import unittest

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


if __name__ == "__main__":
    unittest.main()
