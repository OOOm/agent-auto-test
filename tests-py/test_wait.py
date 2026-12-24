"""S3 / D1：WaitPolicy 单模块（6 入口 → 3 层 + env 硬限）的模型与旧行为测试。"""
import inspect
import unittest

from aatpy.core import config, gen, gen_node, wait
from aatpy.core.errors import AatError, UnsupportedAssert


class ResolveTestTimeoutPriorityTest(unittest.TestCase):
    """唯一优先级：case > run --timeout > runner.options.timeout > 30s 默认。"""

    def test_default_is_30s(self):
        self.assertEqual(wait.resolve_test_timeout_ms(), 30000)
        self.assertEqual(wait.DEFAULT_TEST_TIMEOUT_MS, 30000)

    def test_case_beats_everything(self):
        self.assertEqual(wait.resolve_test_timeout_ms(
            case_ms=240000, run_ms=120000, options_ms=60000, default=1000), 240000)

    def test_run_beats_options(self):
        self.assertEqual(wait.resolve_test_timeout_ms(
            run_ms=120000, options_ms=60000, default=1000), 120000)

    def test_options_beats_default(self):
        self.assertEqual(wait.resolve_test_timeout_ms(options_ms=60000, default=1000), 60000)

    def test_none_layers_are_skipped(self):
        self.assertEqual(wait.resolve_test_timeout_ms(case_ms=None, run_ms=None,
                                                      options_ms=None, default=7), 7)
        self.assertEqual(wait.resolve_test_timeout_ms(case_ms=None, run_ms=5,
                                                      options_ms=6), 5)

    def test_signature_is_pure_milliseconds(self):
        sig = inspect.signature(wait.resolve_test_timeout_ms)
        self.assertEqual(list(sig.parameters),
                         ["case_ms", "run_ms", "options_ms", "default"])
        self.assertEqual(sig.parameters["default"].default, 30000)


class WaitDocContractTest(unittest.TestCase):
    """6 入口 → step / case / global 三层 + env.node-timeout 外部硬限。"""

    def test_layers_and_hard_limit_are_declared(self):
        self.assertEqual(wait.WAIT_LAYERS, ("step", "case", "global"))
        self.assertEqual(wait.EXTERNAL_HARD_LIMIT, "env.node-timeout")

    def test_docstring_names_all_six_entries_and_hard_limit(self):
        doc = wait.__doc__ or ""
        for token in ("steps[].timeout", "cases[].timeoutMs", "runner.options.timeout",
                      "run --timeout", "Playwright 默认 30s", "env.node-timeout",
                      "1800s", "不是测试超时"):
            with self.subTest(token=token):
                self.assertIn(token, doc)

    def test_two_stack_entry_points_still_exist(self):
        self.assertEqual(gen.step_options({}, "C"), {})
        self.assertEqual(gen_node.step_options({}, "C"), {})
        self.assertIs(gen.case_timeout_ms, wait.case_timeout_ms)
        self.assertIs(gen.step_options, wait.step_options)
        self.assertIs(config.runner_timeout_ms, wait.runner_timeout_ms)
        self.assertIs(gen_node.case_timeout_ms, wait.case_timeout_ms)


class CaseTimeoutValidationTest(unittest.TestCase):
    BAD = (True, False, 0, -1, 1.5, "240000", 3600001)

    def test_missing_and_valid_boundaries(self):
        self.assertIsNone(wait.case_timeout_ms({}, "CASE-01"))
        self.assertEqual(wait.case_timeout_ms({"timeoutMs": 1}, "CASE-01"), 1)
        self.assertEqual(wait.case_timeout_ms({"timeoutMs": 3600000}, "CASE-01"), 3600000)

    def test_invalid_values_keep_old_message(self):
        for bad in self.BAD:
            with self.subTest(bad=bad):
                with self.assertRaises(UnsupportedAssert) as caught:
                    wait.case_timeout_ms({"timeoutMs": bad}, "CASE-01")
                self.assertIn("用例 CASE-01 的 timeoutMs 必须是 1–3600000 的整数毫秒", str(caught.exception))
                self.assertIn('"timeoutMs": 240000', caught.exception.fix)


class StepTimeoutValidationTest(unittest.TestCase):
    BAD = (True, False, 0, -1, 1.5, "15000", 600001)

    def test_missing_valid_and_step_timeout(self):
        self.assertIsNone(wait.step_timeout({}, "CASE-01"))
        self.assertEqual(wait.step_timeout({"action": "goto", "timeout": 1}, "CASE-01"), 1)
        self.assertEqual(wait.step_timeout(
            {"action": "click", "timeout": 600000}, "CASE-01", 2), 600000)
        self.assertEqual(wait.step_timeout({"action": "goto", "timeout": 15}, "CASE-01"), 15)

    def test_invalid_values_keep_old_message_and_where(self):
        for bad in self.BAD:
            with self.subTest(bad=bad):
                with self.assertRaises(UnsupportedAssert) as caught:
                    wait.step_options({"action": "goto", "value": "/", "timeout": bad},
                                      "CASE-01", 2)
                self.assertIn("用例 CASE-01 第 3 步 的 timeout 必须是 1–600000 的整数毫秒",
                              str(caught.exception))
                self.assertIn('"timeout": 15000', caught.exception.fix)

    def test_action_whitelist_and_wait_until_kept(self):
        with self.assertRaises(UnsupportedAssert) as caught:
            wait.step_options({"action": "press", "timeout": 10}, "CASE-01")
        self.assertIn("不支持 timeout", str(caught.exception))
        self.assertIn("goto", str(caught.exception))
        for bad in ("bogus", 1, True):
            with self.subTest(bad=bad):
                with self.assertRaises(UnsupportedAssert):
                    wait.step_options({"action": "goto", "waitUntil": bad}, "CASE-01")
        with self.assertRaises(UnsupportedAssert):
            wait.step_options({"action": "click", "waitUntil": "load"}, "CASE-01")
        self.assertEqual(wait.step_options(
            {"action": "goto", "value": "/", "waitUntil": "networkidle"}, "CASE-01"),
            {"waitUntil": "networkidle"})


class RunnerTimeoutValidationTest(unittest.TestCase):
    BAD = (True, "10", 0, -1, 86401, float("nan"), float("inf"))

    def test_seconds_to_ms_and_default_empty(self):
        self.assertEqual(wait.runner_timeout_ms(None), {})
        self.assertEqual(wait.runner_timeout_ms({"runner": {"options": {}}}), {})
        self.assertEqual(wait.runner_timeout_ms({"runner": {"options": {"timeout": 120}}}),
                         {"timeout": 120000})
        self.assertEqual(wait.runner_timeout_ms({"runner": {"options": {
            "timeout": 120, "actionTimeout": 15, "navigationTimeout": 60}}}),
            {"timeout": 120000, "actionTimeout": 15000, "navigationTimeout": 60000})
        self.assertEqual(wait.runner_timeout_ms({"runner": {"options": {"timeout": 0.001}}}),
                         {"timeout": 1})
        self.assertEqual(wait.runner_timeout_ms({"runner": {"options": {"timeout": 86400}}}),
                         {"timeout": 86400000})

    def test_invalid_values_are_content_config_bad(self):
        for bad in self.BAD:
            with self.subTest(bad=bad):
                with self.assertRaises(AatError) as caught:
                    wait.runner_timeout_ms({"runner": {"options": {"timeout": bad}}})
                self.assertEqual(caught.exception.code, "content.config-bad")
                self.assertEqual(caught.exception.exit_code, 1)
                self.assertIn("runner.options.timeout", caught.exception.message)
                self.assertIn("0 < 秒数 ≤ 86400", caught.exception.message)

    def test_each_key_is_named(self):
        for key in wait.RUNNER_TIMEOUT_KEYS:
            with self.subTest(key=key):
                with self.assertRaises(AatError) as caught:
                    wait.runner_timeout_ms({"runner": {"options": {key: 0}}})
                self.assertIn(f"runner.options.{key}", caught.exception.message)


class RunTimeoutFlagTest(unittest.TestCase):
    def test_valid_seconds_and_missing(self):
        self.assertIsNone(wait.parse_run_timeout_flag(None))
        self.assertEqual(wait.parse_run_timeout_flag("120"), 120000)
        self.assertEqual(wait.parse_run_timeout_flag("12.5"), 12500)
        self.assertEqual(wait.parse_run_timeout_flag(" 0.001 "), 1)
        self.assertEqual(wait.parse_run_timeout_flag("86400"), 86400000)

    def test_non_string_keeps_old_usage_message(self):
        for bad in (True, 120, ["120"]):
            with self.subTest(bad=bad):
                with self.assertRaises(wait.RunTimeoutUsageError) as caught:
                    wait.parse_run_timeout_flag(bad)
                self.assertEqual(str(caught.exception), "--timeout 需要一个秒数")
                self.assertEqual(caught.exception.fix, "aatpy run --timeout 120（秒）")

    def test_not_a_number_and_out_of_range(self):
        for raw in ("abc", ""):
            with self.subTest(raw=raw):
                with self.assertRaises(wait.RunTimeoutUsageError) as caught:
                    wait.parse_run_timeout_flag(raw)
                self.assertEqual(str(caught.exception), f"--timeout 不是数字：{raw}")
                self.assertEqual(caught.exception.fix, "aatpy run --timeout 120（秒）")
        for raw in ("0", "-1", "86401", "1e400", "nan", "inf"):
            with self.subTest(raw=raw):
                with self.assertRaises(wait.RunTimeoutUsageError) as caught:
                    wait.parse_run_timeout_flag(raw)
                self.assertEqual(str(caught.exception),
                                 f"--timeout 必须是 0 < 秒数 ≤ 86400：{raw}")
                self.assertEqual(caught.exception.fix, "aatpy run --timeout 120（秒）")


class PytestCaseTimeoutContractTest(unittest.TestCase):
    def test_pytest_with_case_timeout_is_rejected(self):
        plan = {"cases": [{"id": "CASE-01", "timeoutMs": 240000}]}
        with self.assertRaises(UnsupportedAssert) as caught:
            wait.validate_pytest_case_timeouts(plan)
        self.assertIn("只在 Node 执行器生效", str(caught.exception))
        self.assertIn("pytest 栈不支持", str(caught.exception))
        self.assertIn("steps[].timeout", caught.exception.fix)
        self.assertIn("playwright-node", caught.exception.fix)

    def test_pytest_without_case_timeout_and_other_runner_ok(self):
        self.assertIsNone(wait.validate_pytest_case_timeouts({"cases": [{"id": "C1"}]}))
        self.assertIsNone(wait.validate_pytest_case_timeouts({}))

    def test_invalid_value_still_gets_old_validation_error(self):
        for bad in (0, -1, True, "240000", 1.5, 3600001):
            with self.subTest(bad=bad):
                with self.assertRaises(UnsupportedAssert) as caught:
                    wait.validate_pytest_case_timeouts(
                        {"cases": [{"id": "CASE-01", "timeoutMs": bad}]})
                self.assertIn("timeoutMs 必须是 1–3600000 的整数毫秒",
                              str(caught.exception))
                self.assertNotIn("pytest 栈不支持", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
