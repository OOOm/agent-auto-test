"""两套渲染器（Python / TS）的一致性。

词表一改就必须两边同步；这里用同一批 plan 跑两个渲染器，
断言"接受的接受、拒绝的拒绝"，防止悄悄分叉。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aatpy.core import gen, gen_node  # noqa: E402
from aatpy.core.vocab import ACTIONS, ASSERTS  # noqa: E402

FACTS = [{"anchors": [
    {"id": "a1", "locator": "getByRole('button', { name: '查询' })", "role": "button", "name": "查询"},
    {"id": "a2", "locator": "getByLabel('订单号')", "role": "textbox", "name": "订单号"},
]}]


def plan_with(case):
    return {"schemaVersion": 1, "feature": "p", "notCovered": [], "cases": [case]}


def case_with(steps, assertion):
    return {"id": "CASE-01", "title": "t", "priority": "P0", "category": "render",
            "steps": steps, "assert": assertion}


class VocabSingleSourceTest(unittest.TestCase):
    def test_lint_vocab_is_the_shared_one(self):
        from aatpy.core import plan as plan_mod
        self.assertEqual(set(plan_mod.ASSERT_TYPES), set(ASSERTS))
        self.assertEqual(set(plan_mod.ACTIONS), set(ACTIONS))
        self.assertEqual(plan_mod.ANCHOR_REQUIRED,
                         {k for k, v in ASSERTS.items() if v["anchor"]})
        self.assertEqual(plan_mod.NEEDS_EXPECTED,
                         {k for k, v in ASSERTS.items() if v["expected"]})


class RenderParityTest(unittest.TestCase):
    def both(self, case):
        """返回两个渲染器的结果：(ok_py, ok_ts)。"""
        def attempt(fn):
            try:
                fn(plan_with(case), FACTS) if fn is gen.plan_files else fn(plan_with(case), FACTS, "")
                return True
            except Exception:
                return False
        return attempt(gen.plan_files), attempt(gen_node.plan_files)

    def test_every_assert_type_agrees(self):
        for kind, spec in ASSERTS.items():
            if kind == "custom":
                continue        # custom 按 language 单独断言（见 test_custom_language_agrees）
            with self.subTest(kind=kind):
                assertion = {"type": kind, "anchorId": "a1" if spec["anchor"] else ""}
                if spec["expected"]:
                    assertion["expected"] = 1 if kind in ("count", "rowCount", "minRows") else "x"
                if spec["pattern"]:
                    assertion["pattern"] = "**/list.html"
                py_ok, ts_ok = self.both(case_with([{"action": "goto", "value": "/"}], assertion))
                self.assertEqual(py_ok, ts_ok, f"{kind}：Python={py_ok} TS={ts_ok}")

    def test_every_action_agrees(self):
        for action, spec in ACTIONS.items():
            with self.subTest(action=action):
                step = {"action": action}
                if spec["anchor"]:
                    step["anchorId"] = "a1"
                if spec["value"]:
                    step["value"] = "/x" if action in ("goto", "waitForResponse") else "v"
                py_ok, ts_ok = self.both(case_with([step], {"type": "visible", "anchorId": "a1"}))
                self.assertEqual(py_ok, ts_ok, f"{action}：Python={py_ok} TS={ts_ok}")

    def test_missing_anchor_rejected_by_both(self):
        py_ok, ts_ok = self.both(case_with(
            [{"action": "click", "anchorId": "nope"}], {"type": "visible", "anchorId": "nope"}))
        self.assertFalse(py_ok)
        self.assertFalse(ts_ok)

    def test_custom_language_agrees(self):
        """custom 按 language 分流：python 只在 Python 渲染、js 只在 Node 渲染；缺省按 python。"""
        cases = [
            ({"type": "custom", "snippet": "assert True"}, True, False),
            ({"type": "custom", "language": "python", "snippet": "assert True"}, True, False),
            ({"type": "custom", "language": "js", "snippet": "await expect(page).toHaveURL(/x/);"},
             False, True),
        ]
        for assertion, py_want, ts_want in cases:
            with self.subTest(assertion=assertion):
                py_ok, ts_ok = self.both(case_with([{"action": "goto", "value": "/"}], assertion))
                self.assertEqual((py_ok, ts_ok), (py_want, ts_want))
        self.assertEqual(ASSERTS["custom"].get("languages"), ["python", "js"])
        self.assertTrue(ASSERTS["custom"].get("node", False))
        self.assertFalse(ASSERTS["custom"]["anchor"], "custom 不再强制锚点")

    def test_assert_arrays_agree(self):
        case = case_with([{"action": "goto", "value": "/"}], [
            {"type": "url", "pattern": "**/list.html"},
            {"type": "contains", "expected": "订单列表"},
            {"type": "notContains", "expected": "无权限"},
            {"type": "visible", "anchorId": "a1"},
        ])
        py_ok, ts_ok = self.both(case)
        self.assertEqual((py_ok, ts_ok), (True, True))

    def test_unknown_action_rejected_by_both(self):
        py_ok, ts_ok = self.both(case_with(
            [{"action": "teleport"}], {"type": "visible", "anchorId": "a1"}))
        self.assertFalse(py_ok)
        self.assertFalse(ts_ok)


if __name__ == "__main__":
    unittest.main()
