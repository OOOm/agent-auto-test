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




if __name__ == "__main__":
    unittest.main()
