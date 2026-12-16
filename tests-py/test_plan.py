"""Python 版 plan 校验（标准库 unittest，不依赖 pytest）。"""
import json
import subprocess
import sys
import tempfile
import unittest

from aatpy.core.plan import lint
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OTHER = "search paging boundary validation permission flow"

GOOD = {
    "schemaVersion": 1, "feature": "演示",
    "notCovered": [{"what": OTHER, "reason": "本轮不测"}],
    "cases": [{"id": "CASE-01", "title": "可用", "priority": "P0", "category": "render",
               "steps": [{"action": "goto", "value": "/"}],
               "assert": {"type": "visible", "anchorId": "anchor-1"}}],
}


def run_cli(args, cwd):
    return subprocess.run([sys.executable, "-m", "aatpy", *args], cwd=cwd, capture_output=True,
                          text=True, env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin:/usr/local/bin"})


class PlanCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / ".aat/facts").mkdir(parents=True)
        (self.dir / ".aat/facts/index.json").write_text(json.dumps({
            "page": "index", "url": "http://x/",
            "anchors": [{"id": "anchor-1", "locator": "getByRole('button')", "stability": "high"}],
        }), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, plan):
        (self.dir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    def record_scope(self):
        d = self.dir / ".aat" / "decisions"
        d.mkdir(parents=True, exist_ok=True)
        (d / "scope-x.json").write_text(json.dumps({
            "kind": "scope", "decisionId": "scope-x",
            "payload": {"url": "http://x/", "env": "测试"},
            "rationale": "这一轮只验证登录页与列表首屏，写入类操作留到下一轮。",
        }, ensure_ascii=False), encoding="utf-8")

    def test_clean_plan_passes(self):
        self.write(GOOD)
        r = run_cli(["plan", "lint"], self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_rules_cover_the_same_set_as_node(self):
        self.write({"schemaVersion": 1, "feature": "坏", "cases": [
            {"id": "X", "title": "t", "priority": "P9", "steps": [{"action": "sleep"}]}]})
        r = run_cli(["plan", "lint", "--json"], self.dir)
        self.assertEqual(r.returncode, 1)
        rules = {v["rule"] for v in json.loads(r.stdout)["violations"]}
        for rule in ("case.id", "case.priority", "assert.missing", "step.action", "coverage.category", "schema"):
            self.assertIn(rule, rules)

    def test_lock_writes_hash_and_refuses_dirty(self):
        self.write(GOOD)
        self.record_scope()
        r = run_cli(["plan", "lock", "--json"], self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["hash"].startswith("sha256:"))
        doc = json.loads((self.dir / ".aat/plan.lock.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["hash"], data["hash"])
        self.assertIn("lockedAt", doc)

        self.write(dict(GOOD, cases=[]))
        self.assertEqual(run_cli(["plan", "lock"], self.dir).returncode, 1)

    def test_hash_matches_node_algorithm(self):
        """JS 的 JSON.stringify 保留键序、浮点 1.0 输出成 1；Python 必须一致。"""
        self.write(GOOD)
        self.record_scope()
        data = json.loads(run_cli(["plan", "lock", "--json"], self.dir).stdout)
        import hashlib
        canon = json.dumps(GOOD, ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(data["hash"], "sha256:" + hashlib.sha256(canon.encode()).hexdigest())

    def test_js_number_format_matches_json_stringify(self):
        """JS 的 Number.toString 与 Python repr 在指数阈值上不同，必须逐值对齐。"""
        from aatpy.core.plan import js_json
        case = {"ratio": 1.0, "tiny": 1e-5, "six": 1e-6, "seven": 1e-7,
                "big": 1e21, "big16": 1e16, "neg0": -0.0, "f": 2.5, "cn": "中文"}
        expected = ('{"ratio":1,"tiny":0.00001,"six":0.000001,"seven":1e-7,'
                    '"big":1e+21,"big16":10000000000000000,"neg0":0,"f":2.5,"cn":"中文"}')
        self.assertEqual(js_json(case), expected)

    def test_bad_json_is_a_content_error(self):
        (self.dir / "plan.json").write_text("{not json", encoding="utf-8")
        r = run_cli(["plan", "lint", "--json"], self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["error"]["code"], "content.plan-bad-json")

    def test_unknown_subcommand_is_usage(self):
        self.write(GOOD)
        r = run_cli(["plan", "nope"], self.dir)
        self.assertEqual(r.returncode, 2)


    def test_lock_requires_scope_decision(self):
        self.write(GOOD)
        r = run_cli(["plan", "lock", "--json"], self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["error"]["code"], "content.scope-missing")

    def test_unsupported_assert_exits_1(self):
        plan = json.loads(json.dumps(GOOD))
        plan["cases"][0]["assert"] = {"type": "api", "anchorId": "anchor-1", "expected": "200"}
        self.write(plan)
        r = run_cli(["plan", "lint", "--json"], self.dir)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("assert.unsupported", {v["rule"] for v in json.loads(r.stdout)["violations"]})


class MaxP0HintTest(unittest.TestCase):
    """2.4（0.9.6 反馈）：13 条全 P0 批量冒烟 → fix 要给出 guards.maxP0 的改法（原来说「降 P1」）。"""

    def _plan(self, n=9):
        return {"schemaVersion": 1, "feature": "批量", "notCovered": [{"what": OTHER, "reason": "本轮不测"}],
                "cases": [{"id": f"CASE-{i:02d}", "title": "t", "priority": "P0", "category": "render",
                           "steps": [{"action": "goto", "value": "/"}],
                           "assert": {"type": "visible", "anchorId": "a1"}} for i in range(1, n + 1)]}

    def test_smoke_too_many_hint_mentions_config(self):
        rules = {v["rule"]: v for v in lint(self._plan(), [])}
        self.assertIn("smoke.too-many", rules)
        self.assertIn("guards.maxP0", rules["smoke.too-many"]["fixHint"])
        self.assertIn("≥9", rules["smoke.too-many"]["fixHint"], "fix 里带当前 P0 条数（本例 9）")

    def test_raised_maxp0_passes(self):
        rules = {v["rule"] for v in lint(self._plan(), [], {"guards": {"maxP0": 13}})}
        self.assertNotIn("smoke.too-many", rules)


class LintAssertTest(unittest.TestCase):
    """P1-2：lint 放行、gen 必红的断言必须在 lint 就拒绝。"""

    def plan(self, assertion, **case):
        plan = {"schemaVersion": 1, "feature": "演示",
                "notCovered": [{"what": OTHER, "reason": "本轮不测"}],
                "cases": [{"id": "CASE-01", "title": "t", "priority": "P0", "category": "render",
                           "steps": [{"action": "goto", "value": "/"}], "assert": assertion}]}
        plan["cases"][0].update(case)
        return plan

    def rules(self, assertion, **case):
        return {v["rule"]: v for v in lint(self.plan(assertion, **case), [])}

    def test_api_and_poll_are_unsupported(self):
        for kind in ("api", "poll"):
            rules = self.rules({"type": kind, "anchorId": "anchor-1", "expected": "200"})
            self.assertIn("assert.unsupported", rules, kind)
            self.assertNotIn("assert.type", rules, "去掉词表后不要报成「词表外」")
            self.assertIn("text/count/url", rules["assert.unsupported"]["fixHint"])

    def test_anchorless_asserts_are_rejected(self):
        for kind, extra in (("visible", {}), ("text", {"expected": "x"}), ("count", {"expected": 1}),
                            ("rowCount", {"expected": 1}), ("value", {"expected": "x"})):
            rules = self.rules({"type": kind, **extra})
            self.assertIn("assert.anchor", rules, kind)
            self.assertIn("recon", rules["assert.anchor"]["fixHint"])

    def test_custom_needs_non_empty_snippet(self):
        for snippet in (None, "", "   \n"):
            assertion = {"type": "custom", "anchorId": "anchor-1"}
            if snippet is not None:
                assertion["snippet"] = snippet
            rules = self.rules(assertion, needsHumanReview=True)
            self.assertIn("assert.snippet", rules, repr(snippet))
        rules = self.rules({"type": "custom", "anchorId": "anchor-1",
                            "snippet": "expect(page.locator('#a')).to_be_visible()"}, needsHumanReview=True)
        self.assertNotIn("assert.snippet", rules)
        self.assertNotIn("assert.anchor", rules)

    def test_custom_still_needs_human_review(self):
        rules = self.rules({"type": "custom", "anchorId": "anchor-1", "snippet": "expect(page)"})
        self.assertIn("assert.custom", rules)

    def test_assert_array_schema_and_lint(self):
        from aatpy.core.plan import schema_violations
        for bad in ([], ["oops"], [{"anchorId": "anchor-1"}], "oops"):
            plan = self.plan(bad)
            self.assertTrue(schema_violations(plan), repr(bad))
            self.assertIn("assert.missing", {v["rule"] for v in lint(plan, [])}, repr(bad))
        plan = self.plan([{"type": "visible"}, {"type": "text", "anchorId": "anchor-1"},
                          {"anchorId": "anchor-1"}])
        rules = {v["rule"]: v for v in lint(plan, [])}
        self.assertIn("assert.anchor", rules)
        self.assertIn("assert.expected", rules)
        self.assertIn("assert.missing", rules)
        self.assertTrue(all(v["caseId"] == "CASE-01" for v in rules.values() if v["rule"] != "coverage.category"))
        self.assertEqual(schema_violations(self.plan({"type": "visible", "anchorId": "anchor-1"})), [])

    def test_contains_and_not_contains_need_string_expected_but_no_anchor(self):
        for kind in ("contains", "notContains"):
            ok = self.rules({"type": kind, "expected": "订单列表"})
            self.assertEqual([r for r in ok if r.startswith("assert.")], [], kind)
            self.assertIn("assert.expected", self.rules({"type": kind}))
            self.assertIn("assert.expected", self.rules({"type": kind, "expected": 123}))
            self.assertNotIn("assert.anchor", self.rules({"type": kind, "expected": "x"}))

    def test_custom_no_anchor_and_language_rules(self):
        base = {"type": "custom", "snippet": "assert True"}
        self.assertEqual([r for r in self.rules(base, needsHumanReview=True) if r.startswith("assert.")], [])
        for good in ("python", "js", None):
            assertion = dict(base)
            if good:
                assertion["language"] = good
            self.assertNotIn("assert.language", self.rules(assertion, needsHumanReview=True))
        self.assertIn("assert.language", self.rules(dict(base, language="ruby"), needsHumanReview=True))
        plan = self.plan(dict(base, language="python"), needsHumanReview=True)
        plan["cases"].append({"id": "CASE-02", "title": "js", "priority": "P1", "category": "render",
                              "steps": [], "needsHumanReview": True,
                              "assert": {"type": "custom", "snippet": "await expect(page).toHaveURL(/x/);",
                                         "language": "js"}})
        mixed = [v for v in lint(plan, []) if v["rule"] == "assert.custom-language"]
        self.assertEqual(len(mixed), 1)
        self.assertIsNone(mixed[0]["caseId"])


class DraftTest(unittest.TestCase):
    """Excel → 清单草稿（只做机械映射，不猜锚点）。"""

    def setUp(self):
        from aatpy.core.draft import build_draft, infer_category
        self.build = build_draft
        self.infer = infer_category

    def test_maps_fields_and_marks_draft(self):
        doc = self.build({"cases": [
            {"key": "订单列表#4", "title": "首屏加载", "module": "订单列表", "priority": "P0", "steps": ["进入列表"], "expected": "10 行"},
            {"key": "订单列表#5", "title": "按订单号查询", "module": "订单列表", "steps": ["输入单号", "点击查询"], "expected": "1 行"},
        ]})
        self.assertEqual(len(doc["cases"]), 2)
        first = doc["cases"][0]
        self.assertEqual(first["id"], "CASE-01")
        self.assertEqual(first["title"], "首屏加载")
        self.assertEqual(first["priority"], "P0")
        self.assertTrue(first["draft"])
        self.assertEqual(first["sourceKey"], "订单列表#4")
        self.assertEqual(first["steps"], [])            # 不猜步骤
        self.assertEqual(first["assert"], {"type": "visible"})  # 不猜期望
        self.assertEqual(doc["cases"][1]["priority"], "P1")     # 缺优先级退 P1

    def test_draft_derives_assertions_from_expected(self):
        """v0.9.11 R2：从「通过标准」+「预期URL(hash)」列生成断言草案（不发明）。"""
        case = {
            "key": "用例#2", "title": "公估行管理查询", "module": "辅助人管理", "priority": "P0",
            "steps": [],
            "expected": ("点击菜单进入页面（URL hash 到达预期值），按页面查询条件执行一次查询（必填项取默认值/可用值），"
                         "查询结果表格至少返回 1 条数据行（不出现「暂无数据」空态），页面正文出现目标功能名，"
                         "且不含系统异常/操作失败/服务异常/页面不存在等错误提示；不校验各字段值正确性与分页边界。"),
            "unmappedValues": {"二级菜单": "公估行管理", "预期URL(hash)": "#/auxiliary"},
        }
        doc = self.build({"cases": [case]})
        a = doc["cases"][0]["assert"]
        self.assertIsInstance(a, list)
        self.assertEqual(a[0], {"type": "url", "pattern": "**/#/auxiliary"})
        self.assertEqual(a[1], {"type": "minRows", "expected": 1},
                         "minRows 要排在 notContains 前（等数据）")
        self.assertIn({"type": "contains", "expected": "公估行管理"}, a)
        for w in ("暂无数据", "系统异常", "操作失败", "服务异常", "页面不存在"):
            self.assertIn({"type": "notContains", "expected": w}, a)
        self.assertLess(a.index({"type": "minRows", "expected": 1}),
                        a.index({"type": "notContains", "expected": "暂无数据"}))

    def test_draft_skips_placeholder_hash_and_falls_back_title(self):
        case = {"key": "用例#3", "title": "律师事务所管理查询", "priority": "P1",
                "expected": "页面正文出现目标功能名，且不含系统异常",
                "unmappedValues": {"二级菜单": "律师事务所管理", "预期URL(hash)": "待确认"}}
        a = self.build({"cases": [case]})["cases"][0]["assert"]
        self.assertNotIn("url", [x["type"] for x in a], "「待确认」不是 URL")
        self.assertIn({"type": "contains", "expected": "律师事务所管理"}, a)
        self.assertIn({"type": "notContains", "expected": "系统异常"}, a)

    def test_draft_without_patterns_keeps_visible_placeholder(self):
        doc = self.build({"cases": [{"key": "s#1", "title": "t", "expected": "10 行"}]})
        self.assertEqual(doc["cases"][0]["assert"], {"type": "visible"})

    def test_category_inference(self):
        self.assertEqual(self.infer({"title": "按订单号查询"}), "search")
        self.assertEqual(self.infer({"title": "翻页后数据变化"}), "paging")
        self.assertEqual(self.infer({"title": "必填项为空时的校验"}), "validation")
        self.assertEqual(self.infer({"title": "无权限用户看不到按钮"}), "permission")
        self.assertEqual(self.infer({"title": "保存成功后回到列表"}), "flow")

    def test_draft_fails_lint(self):
        doc = self.build({"cases": [{"key": "s#1", "title": "t", "priority": "P0"}]})
        rules = {v["rule"] for v in lint(doc, [])}
        self.assertIn("case.draft", rules)


class ErrorContractTest(unittest.TestCase):
    def test_unknown_command_is_usage(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_cli(["nope"], d).returncode, 2)

    def test_internal_code_exits_1(self):
        from aatpy.core.errors import AatError
        self.assertEqual(AatError("internal.boom", "x").exit_code, 1)
        self.assertEqual(AatError("env.boom", "x").exit_code, 3)
        self.assertEqual(AatError("unknown", "x").exit_code, 1)


if __name__ == "__main__":
    unittest.main()
