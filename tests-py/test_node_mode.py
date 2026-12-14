"""Node 执行器：TS 渲染 + Playwright JSON 报告归一（不依赖 Node 也能测）。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aatpy.core import gen_node  # noqa: E402
from aatpy.core.node_runner import _cases_from_report, _shot_index  # noqa: E402

ANCHORS = {"a1": {"id": "a1", "locator": "getByRole('button', { name: '登录' })"},
           "a2": {"id": "a2", "locator": "getByLabel('用户名')"}}


class GenNodeTest(unittest.TestCase):
    def _plan(self, case):
        return {"feature": "登录页", "cases": [case]}

    def test_renders_goto_and_visible(self):
        files = gen_node.plan_files(self._plan({
            "id": "CASE-01", "title": "可见", "steps": [{"action": "goto", "value": "/index.html"}],
            "assert": {"type": "visible", "anchorId": "a1"}}), [{"anchors": list(ANCHORS.values())}], "// ev")
        spec = files[0]["content"]
        self.assertIn("test(\"CASE-01 可见\"", spec)
        self.assertIn('await page.goto("/index.html")', spec)
        self.assertIn("await expect(page.getByRole('button', { name: '登录' })).toBeVisible()", spec)
        self.assertIn("await shot(page, \"CASE-01\", 1", spec)

    def test_fill_and_text(self):
        files = gen_node.plan_files(self._plan({
            "id": "CASE-02", "title": "填", "steps": [{"action": "fill", "anchorId": "a2", "value": "tester"}],
            "assert": {"type": "text", "anchorId": "a1", "expected": "欢迎"}}), [{"anchors": list(ANCHORS.values())}], "")
        spec = files[0]["content"]
        self.assertIn('.fill("tester")', spec)
        self.assertIn(".toHaveText(\"欢迎\")", spec)

    def test_smoke_tag(self):
        files = gen_node.plan_files(self._plan({
            "id": "CASE-03", "title": "冒烟", "tags": ["@smoke"], "steps": [{"action": "goto", "value": "/"}],
            "assert": {"type": "visible", "anchorId": "a1"}}), [{"anchors": list(ANCHORS.values())}], "")
        self.assertIn("@smoke", files[0]["content"])

    def test_unknown_assert_raises(self):
        with self.assertRaises(Exception):
            gen_node.plan_files(self._plan({
                "id": "CASE-04", "title": "x", "steps": [], "assert": {"type": "api"}}),
                [{"anchors": list(ANCHORS.values())}], "")

    def test_missing_anchor_raises(self):
        with self.assertRaises(Exception):
            gen_node.plan_files(self._plan({
                "id": "CASE-05", "title": "x", "steps": [],
                "assert": {"type": "visible", "anchorId": "nope"}}), [{"anchors": []}], "")

    def test_contains_and_array_render(self):
        files = gen_node.plan_files(self._plan({
            "id": "CASE-06", "title": "数组", "steps": [{"action": "goto", "value": "/list"}],
            "assert": [
                {"type": "contains", "expected": "订单列表"},
                {"type": "notContains", "expected": "无权限"},
                {"type": "visible", "anchorId": "a1"},
            ]}), [{"anchors": list(ANCHORS.values())}], "")
        spec = files[0]["content"]
        self.assertIn("await expect(page.locator('body')).toContainText(\"订单列表\");", spec)
        self.assertIn("await expect(page.locator('body')).not.toContainText(\"无权限\");", spec)
        self.assertIn("断言前：contains+notContains+visible", spec)
        self.assertEqual(spec.count('await shot(page, "CASE-06", 99'), 1)

    def test_js_custom_rendered_with_two_space_indent(self):
        files = gen_node.plan_files(self._plan({
            "id": "CASE-07", "title": "js custom", "steps": [],
            "assert": {"type": "custom", "language": "js",
                       "snippet": "const t = await page.title();\nawait expect(page.locator('#ok')).toHaveText('ok');"},
            "needsHumanReview": True}), [{"anchors": []}], "")
        spec = files[0]["content"]
        self.assertIn("  // custom 断言（needsHumanReview）：原样来自 plan.assert.snippet", spec)
        self.assertIn("  const t = await page.title();", spec)
        self.assertIn("  await expect(page.locator('#ok')).toHaveText('ok');", spec)

    def test_python_custom_refused_by_node(self):
        for assertion in ({"type": "custom", "snippet": "assert True"},
                          {"type": "custom", "language": "python", "snippet": "assert True"}):
            with self.assertRaises(gen_node.GenError) as caught:
                gen_node.plan_files(self._plan({
                    "id": "CASE-08", "title": "py custom", "steps": [],
                    "assert": assertion, "needsHumanReview": True}), [{"anchors": []}], "")
            self.assertIn("Python 代码，Node 执行器不支持", str(caught.exception))
            self.assertIn('language: "js"', caught.exception.fix)


class ReportMapTest(unittest.TestCase):
    REPORT = {"suites": [{"specs": [
        {"title": "CASE-01 登录页", "tests": [{"results": [{"status": "passed", "duration": 120}]}]},
        {"title": "CASE-02 错误密码", "tests": [{"results": [
            {"status": "failed", "duration": 80, "error": {"message": "boom\nstack"}}]}]},
        {"title": "未命名的用例", "tests": [{"results": [{"status": "skipped"}]}]},
    ]}]}

    def test_maps_status_and_ids(self):
        cases = _cases_from_report(self.REPORT)
        self.assertEqual([c["id"] for c in cases], ["CASE-01", "CASE-02", "未命名的用例"])
        self.assertEqual(cases[0]["status"], "passed")
        self.assertEqual(cases[1]["status"], "failed")
        self.assertEqual(cases[1]["error"], "boom")
        self.assertEqual(cases[2]["status"], "skipped")

    def test_empty_report(self):
        self.assertEqual(_cases_from_report({}), [])

    def test_shot_index_groups_by_case(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "index.jsonl"
            p.write_text("\n".join([
                json.dumps({"caseId": "CASE-01", "step": 1, "label": "a", "file": "CASE-01-01-001.png"}),
                json.dumps({"caseId": "CASE-01", "step": 99, "label": "b", "file": "CASE-01-99-002.png"}),
            ]) + "\n", encoding="utf-8")
            idx = _shot_index(Path(d))
            self.assertEqual(len(idx["CASE-01"]), 2)
            self.assertEqual(idx["CASE-01"][1]["step"], 99)


if __name__ == "__main__":
    unittest.main()


class AuthFixtureTest(unittest.TestCase):
    """Node 执行器要能把 sessionStorage 注入，否则登录态恢复不了（8 条全红的根因）。"""

    def test_auth_fixture_generated_and_imported(self):
        from aatpy.core import gen_node
        files = gen_node.plan_files(
            {"feature": "p", "cases": [{"id": "CASE-01", "title": "t",
                                        "steps": [{"action": "goto", "value": "/"}],
                                        "assert": {"type": "url", "pattern": "/"}}]},
            [], "// ev", auth_state=True)
        paths = [f["path"] for f in files]
        self.assertIn("support/auth.ts", paths)
        spec = next(f["content"] for f in files if f["path"].endswith(".spec.ts"))
        self.assertIn("from '../support/auth'", spec)
        auth = next(f["content"] for f in files if f["path"] == "support/auth.ts")
        self.assertIn("addInitScript", auth)
        self.assertIn("sessionStorage.setItem", auth)

    def test_no_auth_state_keeps_plain_import(self):
        from aatpy.core import gen_node
        files = gen_node.plan_files(
            {"feature": "p", "cases": [{"id": "CASE-01", "title": "t",
                                        "steps": [{"action": "goto", "value": "/"}],
                                        "assert": {"type": "url", "pattern": "/"}}]},
            [], "// ev", auth_state=False)
        spec = next(f["content"] for f in files if f["path"].endswith(".spec.ts"))
        self.assertIn("from '../support/evidence'", spec)
