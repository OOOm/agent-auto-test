"""Python 版 plan 校验的离线测试（只用标准库 unittest，不依赖 pytest）。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

GOOD = {
    "schemaVersion": 1, "feature": "演示",
    "notCovered": [{"what": "审批流", "reason": "本轮不测"}],
    "cases": [{"id": "CASE-01", "title": "可用", "priority": "P0",
               "steps": [{"action": "goto", "value": "/"}],
               "assert": {"type": "visible", "anchorId": "a1"}}],
}


def run_cli(args, cwd):
    return subprocess.run([sys.executable, "-m", "aatpy", *args], cwd=cwd,
                          capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})


class PlanLintTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, plan):
        (self.dir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    def test_clean_plan_passes(self):
        self.write(GOOD)
        r = run_cli(["plan", "lint"], self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_bad_plan_catches_rules(self):
        self.write({"schemaVersion": 1, "cases": [{"id": "X", "priority": "P9", "steps": [{"action": "sleep"}]}]})
        r = run_cli(["plan", "lint", "--json"], self.dir)
        self.assertEqual(r.returncode, 1)
        rules = {v["rule"] for v in json.loads(r.stdout)["violations"]}
        self.assertTrue({"case.id", "case.priority", "assert.missing", "step.action", "coverage.not-covered"} <= rules, rules)

    def test_lock_freezes_and_refuses_dirty(self):
        self.write(GOOD)
        self.assertEqual(run_cli(["plan", "lock"], self.dir).returncode, 0)
        self.assertTrue((self.dir / ".aat/plan.lock.json").exists())
        bad = dict(GOOD); bad["cases"] = []
        self.write(bad)
        self.assertEqual(run_cli(["plan", "lock"], self.dir).returncode, 1)


if __name__ == "__main__":
    unittest.main()
