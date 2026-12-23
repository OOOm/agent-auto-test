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


class NetworkIdleExemptionTest(unittest.TestCase):
    """v0.9.18 / #184：goto 的两种合法 waitUntil 写法豁免；其它位置仍 spec.forbidden。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tests").mkdir()
        (self.root / ".aat").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _verify(self, body):
        (self.root / "tests/a.py").write_text(body, encoding="utf-8")
        (self.root / ".aat/gen.json").write_text(json.dumps(
            {"schemaVersion": 1, "files": [{"path": "tests/a.py", "sha256": sha256(body)}]}),
            encoding="utf-8")
        return run(ctx(self.root))

    def test_goto_wait_until_networkidle_passes(self):
        for line in ('await page.goto("/x", { waitUntil: "networkidle" });',
                     "page.goto('/x', { waitUntil: 'networkidle' })",
                     'page.goto("/x", wait_until="networkidle")',
                     "page.goto('/x', wait_until='networkidle')"):
            with self.subTest(line=line):
                body = ("from playwright.sync_api import expect\n\ndef test_x(page):\n"
                        f"    {line}\n    expect(page.locator('#a')).to_be_visible()\n")
                r = self._verify(body)
                self.assertEqual(r["exitCode"], 0, r["data"])

    def test_other_networkidle_still_forbidden(self):
        for line in ('page.wait_for_load_state("networkidle")',
                     'await page.waitForLoadState("networkidle")',
                     "page.wait_for_timeout(1) if 'networkidle' else None"):
            with self.subTest(line=line):
                body = ("from playwright.sync_api import expect\n\ndef test_x(page):\n"
                        f"    {line}\n    expect(page.locator('#a')).to_be_visible()\n")
                r = self._verify(body)
                self.assertEqual(r["exitCode"], 1)
                self.assertIn("spec.forbidden", {v["rule"] for v in r["data"]["violations"]})

    def test_verify_reads_plan_with_bom(self):
        plan = {"schemaVersion": 1, "feature": "演示", "cases": [
            {"id": "CASE-01", "title": "t", "priority": "P0", "steps": [],
             "assert": {"type": "custom", "anchorId": "anchor-1", "snippet": "  "},
             "needsHumanReview": True}]}
        (self.root / "plan.json").write_text("\ufeff" + json.dumps(plan, ensure_ascii=False),
                                             encoding="utf-8")
        r = self._verify(GOOD)
        self.assertEqual(r["exitCode"], 1)
        self.assertIn("spec.custom-snippet", {v["rule"] for v in r["data"]["violations"]})


class ExpectRegexTest(unittest.TestCase):
    """v0.9.19 / #189 P0-3：EXPECT_RE 认 expect.poll( / wait_for_function(；无断言仍报。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tests").mkdir()
        (self.root / ".aat").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, body):
        (self.root / "tests/a.py").write_text(body, encoding="utf-8")
        (self.root / ".aat/gen.json").write_text(json.dumps(
            {"schemaVersion": 1, "files": [{"path": "tests/a.py", "sha256": sha256(body)}]}),
            encoding="utf-8")

    def test_wait_for_function_and_expect_poll_count_as_assertion(self):
        for body in (
                "def test_x(page):\n    page.wait_for_function('() => true')\n",
                "test('x', async () => {\n  await expect.poll(async () => 1).toBe(1);\n});\n",
                GOOD):
            with self.subTest(body=body):
                self._write(body)
                r = run(ctx(self.root))
                self.assertEqual(r["exitCode"], 0, r["data"])
                self.assertNotIn("spec.no-assert",
                                 {v["rule"] for v in r["data"]["violations"]})

    def test_file_without_any_assertion_still_flagged(self):
        body = "def test_x(page):\n    page.goto('/')\n"
        self._write(body)
        r = run(ctx(self.root))
        self.assertEqual(r["exitCode"], 1)
        self.assertIn("spec.no-assert", {v["rule"] for v in r["data"]["violations"]})
