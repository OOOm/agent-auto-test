"""gen / verify（标准库 unittest）。"""
import json
import tempfile
import unittest
from pathlib import Path

from aatpy.core.gen import (js_locator_to_py, plan_files, write_files, sha256, plan_hash)
from aatpy.core.gen import glob_to_regex

FACTS = [{
    "page": "index", "url": "http://x/index.html",
    "anchors": [
        {"id": "anchor-1", "locator": "getByRole('button', { name: '登录' })", "role": "button", "name": "登录", "stability": "high"},
        {"id": "anchor-2", "locator": "getByLabel('用户名')", "stability": "high"},
        {"id": "anchor-3", "locator": "locator('#submit')", "stability": "high"},
    ],
}]

PLAN = {
    "schemaVersion": 1, "feature": "登录与任务列表",
    "notCovered": [{"what": "x", "reason": "y"}],
    "cases": [{
        "id": "CASE-01", "title": "登录页可用", "priority": "P0", "page": "index",
        "steps": [{"action": "click", "anchorId": "anchor-1"}],
        "assert": {"type": "text", "anchorId": "anchor-2", "expected": "用户名"},
    }],
}


class LocatorTest(unittest.TestCase):
    def test_role_with_name(self):
        self.assertEqual(js_locator_to_py("getByRole('button', { name: '登录' })"),
                         'page.get_by_role("button", name="登录")')

    def test_label_and_css(self):
        self.assertEqual(js_locator_to_py("getByLabel('用户名')"), 'page.get_by_label("用户名")')
        self.assertEqual(js_locator_to_py("locator('#submit')"), 'page.locator("#submit")')

    def test_unknown_raises(self):
        with self.assertRaises(ValueError):
            js_locator_to_py("frameLocator('iframe')")

    def test_glob_relative_keeps_origin_open(self):
        rx = glob_to_regex("**/index.html")
        import re
        self.assertTrue(re.match(rx, "http://host/a/index.html"))
        self.assertFalse(re.match(glob_to_regex("/admin/"), "http://host/"))


class FilesTest(unittest.TestCase):
    def test_plan_files_shape(self):
        files = {f["path"]: f for f in plan_files(PLAN, FACTS)}
        spec = files["tests/test_登录与任务列表.py"]["content"]
        self.assertIn('page.get_by_role("button", name="登录").click()', spec)
        self.assertIn('expect(page.get_by_label("用户名")).to_have_text("用户名")', spec)
        self.assertIn('shot(page, "CASE-01", 1', spec)
        self.assertIn("support/evidence.py", files)

    def test_smoke_tag_gets_one_marker(self):
        import copy
        plan = copy.deepcopy(PLAN)
        plan["cases"][0]["tags"] = ["@smoke", "@smoke"]  # 重复 tag 也只打一次
        plan["cases"].append({
            "id": "CASE-02", "title": "非冒烟", "priority": "P1", "tags": ["@regression"],
            "steps": [{"action": "click", "anchorId": "anchor-1"}],
            "assert": {"type": "visible", "anchorId": "anchor-2"},
        })
        spec = {f["path"]: f["content"] for f in plan_files(plan, FACTS)}["tests/test_登录与任务列表.py"]
        self.assertEqual(spec.count("@pytest.mark.smoke"), 1, spec)
        lines = spec.splitlines()
        idx = next(i for i, line in enumerate(lines) if line == "@pytest.mark.smoke")
        self.assertTrue(lines[idx + 1].startswith("def test_case_01"), lines[idx:idx + 2])
        case2 = next(i for i, line in enumerate(lines) if line.startswith("def test_case_02"))
        self.assertEqual(lines[case2 - 1], "", "非 @smoke 用例不应带 smoke 标记")

    def test_write_files_refreshes_own_output_but_not_hand_edits(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            files = [{"path": "tests/a.py", "content": "NEW\n"}]
            (root / "tests").mkdir()
            (root / "tests/a.py").write_text("OLD\n", encoding="utf-8")

            r1 = write_files(root, files, previous={"tests/a.py": sha256("OLD\n")})
            self.assertEqual([w["path"] for w in r1["written"]], ["tests/a.py"])
            self.assertEqual((root / "tests/a.py").read_text(encoding="utf-8"), "NEW\n")

            (root / "tests/a.py").write_text("HAND\n", encoding="utf-8")
            r2 = write_files(root, files, previous={"tests/a.py": sha256("OLD\n")})
            self.assertEqual(r2["written"], [])
            self.assertIn("手改", r2["skipped"][0]["reason"])

    def test_generated_files_always_refresh(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "support").mkdir()
            (root / "support/evidence.py").write_text("old\n", encoding="utf-8")
            files = [{"path": "support/evidence.py", "content": "new\n", "generated": True}]
            self.assertEqual(len(write_files(root, files)["written"]), 1)


if __name__ == "__main__":
    unittest.main()
