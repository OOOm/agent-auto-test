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


if __name__ == "__main__":
    unittest.main()
