"""verify：手改检测与禁用写法（标准库 unittest）。"""
import json
import tempfile
import unittest
from pathlib import Path

from aatpy.cli.commands.verify import run
from aatpy.core.gen import sha256

GOOD = "from playwright.sync_api import expect\n\ndef test_x(page):\n    expect(page.locator('#a')).to_be_visible()\n"


def ctx(root):
    return {"root": Path(root), "flags": {}, "sub": None}


class VerifyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tests").mkdir()
        (self.root / ".aat").mkdir()
        (self.root / "tests/a.py").write_text(GOOD, encoding="utf-8")
        (self.root / ".aat/gen.json").write_text(json.dumps(
            {"schemaVersion": 1, "files": [{"path": "tests/a.py", "sha256": sha256(GOOD)}]}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_passes(self):
        self.assertEqual(run(ctx(self.root))["exitCode"], 0)

    def test_hand_edit_detected(self):
        (self.root / "tests/a.py").write_text(GOOD + "\n# 手改\n", encoding="utf-8")
        r = run(ctx(self.root))
        self.assertEqual(r["exitCode"], 1)
        self.assertIn("gen.hand-edited", {v["rule"] for v in r["data"]["violations"]})

    def test_forbidden_patterns(self):
        (self.root / "tests/a.py").write_text(GOOD + "\n    page.wait_for_timeout(500)\n", encoding="utf-8")
        r = run(ctx(self.root))
        rules = {v["rule"] for v in r["data"]["violations"]}
        self.assertIn("spec.forbidden", rules)

    def test_missing_assert(self):
        body = "def test_x(page):\n    page.goto('/')\n"
        (self.root / "tests/a.py").write_text(body, encoding="utf-8")
        (self.root / ".aat/gen.json").write_text(json.dumps(
            {"schemaVersion": 1, "files": [{"path": "tests/a.py", "sha256": sha256(body)}]}), encoding="utf-8")
        r = run(ctx(self.root))
        self.assertIn("spec.no-assert", {v["rule"] for v in r["data"]["violations"]})

    def plan(self, assertion, **case):
        doc = {"schemaVersion": 1, "feature": "演示", "cases": [
            {"id": "CASE-01", "title": "t", "priority": "P0", "steps": [], "assert": assertion, **case}]}
        (self.root / "plan.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def test_custom_without_snippet_is_flagged(self):
        for snippet in (None, "", "  \n"):
            assertion = {"type": "custom", "anchorId": "anchor-1"}
            if snippet is not None:
                assertion["snippet"] = snippet
            self.plan(assertion, needsHumanReview=True)
            r = run(ctx(self.root))
            self.assertEqual(r["exitCode"], 1, repr(snippet))
            self.assertIn("spec.custom-snippet", {v["rule"] for v in r["data"]["violations"]})

    def test_custom_with_snippet_passes(self):
        self.plan({"type": "custom", "anchorId": "anchor-1", "snippet": "expect(page.locator('#a'))"},
                  needsHumanReview=True)
        self.assertEqual(run(ctx(self.root))["exitCode"], 0)

    def test_array_custom_without_snippet_is_flagged(self):
        self.plan([{"type": "url", "pattern": "/list"},
                   {"type": "custom", "snippet": "  ", "language": "python"}], needsHumanReview=True)
        r = run(ctx(self.root))
        self.assertEqual(r["exitCode"], 1)
        hits = [v for v in r["data"]["violations"] if v["rule"] == "spec.custom-snippet"]
        self.assertEqual(len(hits), 1)
        self.assertIn("CASE-01", hits[0]["message"])

        self.plan([{"type": "url", "pattern": "/list"},
                   {"type": "custom", "snippet": "expect(page.locator('#a')).to_be_visible()"}],
                  needsHumanReview=True)
        r = run(ctx(self.root))
        self.assertNotIn("spec.custom-snippet", {v["rule"] for v in r["data"]["violations"]})


if __name__ == "__main__":
    unittest.main()
