"""gen / verify（标准库 unittest）。"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from aatpy.cli.commands import gen as gen_cmd
from aatpy.core.errors import AatError
from aatpy.core.gen import (UnsupportedAssert, js_locator_to_py, plan_files, write_files, sha256, plan_hash)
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


def make_project(root: Path, plan: dict, facts=FACTS) -> None:
    """造一个已 lock 的最小工程（gen 只认 plan + facts + plan.lock.json）。"""
    (root / ".aat" / "facts").mkdir(parents=True, exist_ok=True)
    (root / ".aat" / "facts" / "index.json").write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    (root / ".aat" / "plan.lock.json").write_text(
        json.dumps({"schemaVersion": 1, "hash": plan_hash(plan)}, ensure_ascii=False), encoding="utf-8")


def gen_ctx(root):
    return {"root": Path(root), "flags": {}, "sub": None, "positional": ["gen"], "command": "gen"}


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


class AssertRenderTest(unittest.TestCase):
    """P1-2：lint 拒绝的断言，gen 不允许再生成必红占位代码 / expect(None)。"""

    def plan_with(self, assertion, **case):
        plan = copy.deepcopy(PLAN)
        plan["cases"][0]["assert"] = assertion
        plan["cases"][0].update(case)
        return plan

    def spec(self, plan):
        return {f["path"]: f["content"] for f in plan_files(plan, FACTS)}["tests/test_登录与任务列表.py"]

    def test_api_poll_refuse_to_generate(self):
        for kind in ("api", "poll"):
            with self.assertRaises(UnsupportedAssert, msg=kind):
                plan_files(self.plan_with({"type": kind, "anchorId": "anchor-1", "expected": "200"}), FACTS)

    def test_anchorless_assert_never_renders_expect_none(self):
        for kind, extra in (("visible", {}), ("text", {"expected": "x"})):
            with self.assertRaises(UnsupportedAssert, msg=kind) as caught:
                plan_files(self.plan_with({"type": kind, **extra}), FACTS)
            self.assertIn("anchorId", str(caught.exception))

    def test_never_generates_unimplemented_assertion_stub(self):
        # api/poll 根本不给生成；custom 生成的是人写的 snippet，不是「尚未实现」
        with self.assertRaises(UnsupportedAssert):
            plan_files(self.plan_with({"type": "api", "anchorId": "anchor-1", "expected": "200"}), FACTS)
        plan = self.plan_with({"type": "custom", "anchorId": "anchor-1",
                               "snippet": "expect(page.locator('#ok')).to_have_text('ok')"},
                              needsHumanReview=True)
        spec = self.spec(plan)
        self.assertNotIn("raise AssertionError", spec)
        self.assertNotIn("尚未实现", spec)
        self.assertNotIn("expect(None)", spec)
        self.assertIn("expect(page.locator('#ok')).to_have_text('ok')", spec)


class GenCommandTest(unittest.TestCase):
    """P1-2：gen 命令层把不支持的断言映射成可执行的内容错误，而不是 internal。"""

    def test_unsupported_assert_is_content_error(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            plan = copy.deepcopy(PLAN)
            plan["cases"][0]["assert"] = {"type": "api", "anchorId": "anchor-1", "expected": "200"}
            make_project(root, plan)
            with self.assertRaises(AatError) as caught:
                gen_cmd.run(gen_ctx(root))
            self.assertEqual(caught.exception.code, "content.assert-unsupported")
            self.assertEqual(caught.exception.exit_code, 1)
            self.assertIn("text/count/url", caught.exception.fix)
            self.assertFalse((root / "tests").exists(), "拒绝时不能留下半成品")


if __name__ == "__main__":
    unittest.main()
