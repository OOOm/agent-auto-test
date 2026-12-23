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

    def test_after_shot_label_and_order_agree(self):
        """v0.9.16（#176 A）：两渲染器 101 文案、位置、次数一致。"""
        from aatpy.core.gen import SHOT_AFTER_LABEL
        from aatpy.core.vocab import SHOT_STEP_AFTER, SHOT_STEP_BEFORE, SHOT_STEP_FAILURE
        case = case_with([{"action": "goto", "value": "/"}], [
            {"type": "minRows", "expected": 2},
            {"type": "contains", "expected": "订单列表"},
        ])
        py = next(f["content"] for f in gen.plan_files(plan_with(case), FACTS)
                  if f["path"].startswith("tests/"))
        ts = next(f["content"] for f in gen_node.plan_files(plan_with(case), FACTS, "")
                  if f["path"].startswith("tests/"))
        self.assertEqual((SHOT_STEP_BEFORE, SHOT_STEP_FAILURE, SHOT_STEP_AFTER), (99, 100, 101))
        self.assertEqual(SHOT_AFTER_LABEL, "断言后：全部断言通过")
        py_after = f'shot(page, "CASE-01", {SHOT_STEP_AFTER}, "{SHOT_AFTER_LABEL}")'
        ts_after = f'await shot(page, "CASE-01", {SHOT_STEP_AFTER}, "{SHOT_AFTER_LABEL}");'
        self.assertEqual(py.count(py_after), 1)
        self.assertEqual(ts.count(ts_after), 1)
        # 顺序：99 → 全部断言 → 101 → except/catch → 100
        self.assertLess(py.index('shot(page, "CASE-01", 99'), py.rindex("expect("))
        self.assertLess(py.rindex("expect("), py.index(py_after))
        self.assertLess(py.index(py_after), py.index("except Exception:"))
        self.assertLess(py.index("except Exception:"), py.index('shot(page, "CASE-01", 100'))
        self.assertLess(ts.index('await shot(page, "CASE-01", 99'), ts.rindex("await expect("))
        self.assertLess(ts.rindex("await expect("), ts.index(ts_after))
        self.assertLess(ts.index(ts_after), ts.index("} catch (e) {"))
        self.assertLess(ts.index("} catch (e) {"), ts.index('await shot(page, "CASE-01", 100'))

    def test_min_rows_selector_same_on_both(self):
        """v0.9.16（#176 B）：两渲染器嵌入同一 MIN_ROWS_SELECTOR（仅引号/语法不同）。"""
        case = case_with([{"action": "goto", "value": "/"}], {"type": "minRows", "expected": 1})
        py = next(f["content"] for f in gen.plan_files(plan_with(case), FACTS)
                  if f["path"].startswith("tests/"))
        ts = next(f["content"] for f in gen_node.plan_files(plan_with(case), FACTS, "")
                  if f["path"].startswith("tests/"))
        sel = gen.MIN_ROWS_SELECTOR
        self.assertIn(f'page.locator("{sel}").nth(0)', py)
        self.assertIn(f"page.locator('{sel}').nth(0)", ts)
        self.assertEqual(gen_node.MIN_ROWS_SELECTOR, sel)

    def test_aria_script_same_on_both(self):
        """v0.9.17（#180 R1）：两栈生成物内嵌同一个 ARIA_SCRIPT 原文（可逆）。"""
        import json
        import re
        script = 'var a = "b";\n// 中文\n'
        case = case_with([{"action": "goto", "value": "/"}], {"type": "visible", "anchorId": "a1"})
        py_files = gen.plan_files(plan_with(case), FACTS, aria_script=script)
        ts_files = gen_node.plan_files(plan_with(case), FACTS, "", aria_script=script)
        py_aria = next(f["content"] for f in py_files if f["path"] == "support/aria.py")
        ts_aria = next(f["content"] for f in ts_files if f["path"] == "support/aria.ts")
        py_lit = json.loads(re.search(r"ARIA_SCRIPT = (.*)\n", py_aria).group(1))
        ts_lit = json.loads(re.search(r"const ARIA_SCRIPT = (.*);\n", ts_aria).group(1))
        self.assertEqual(py_lit, script)
        self.assertEqual(ts_lit, script)
        self.assertEqual(py_lit, ts_lit)


if __name__ == "__main__":
    unittest.main()


class StepOptionParityTest(unittest.TestCase):
    """v0.9.18 / #184：step.waitUntil / step.timeout 两渲染器同接受/同拒绝。"""

    def _attempt(self, step):
        case = case_with([step], {"type": "url", "pattern": "/"})
        out = []
        for fn in (gen.plan_files, gen_node.plan_files):
            try:
                if fn is gen.plan_files:
                    fn(plan_with(case), FACTS)
                else:
                    fn(plan_with(case), FACTS, "")
                out.append(True)
            except Exception:
                out.append(False)
        return out

    def test_valid_and_invalid_steps_agree(self):
        self.assertEqual(self._attempt({"action": "goto", "value": "/",
                                        "waitUntil": "networkidle", "timeout": 5000}), [True, True])
        self.assertEqual(self._attempt({"action": "click", "anchorId": "a1", "timeout": 5000}),
                         [True, True])
        for step in ({"action": "goto", "value": "/", "waitUntil": "bogus"},
                     {"action": "press", "anchorId": "a1", "value": "Enter", "timeout": 10},
                     {"action": "click", "anchorId": "a1", "timeout": True}):
            with self.subTest(step=step):
                self.assertEqual(self._attempt(step), [False, False])
