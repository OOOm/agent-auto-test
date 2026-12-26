"""Python 版 plan 校验（标准库 unittest，不依赖 pytest）。"""
import json
import subprocess
import sys
import tempfile
import unittest

from aatpy.core.plan import lint, plan_hash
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
                          text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PATH": "/usr/bin:/bin:/usr/local/bin"})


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

    # ---- v0.9.16（#176 C）：minRows 抽到时自动补 notContains「暂无数据」 ----
    def test_min_rows_auto_adds_empty_state_guard(self):
        doc = self.build({"cases": [{"key": "s#1", "title": "列表查询", "module": "m",
                                     "expected": "查询结果表格至少返回 1 条数据行，页面正常"}]})
        self.assertEqual(doc["cases"][0]["assert"],
                         [{"type": "minRows", "expected": 1},
                          {"type": "notContains", "expected": "暂无数据"}])

    def test_min_rows_guard_right_after_min_rows(self):
        a = self.build({"cases": [{"key": "s#1", "title": "查询", "module": "m",
                                   "expected": "至少返回 2 条数据行，页面正文出现「公估行管理」"}]})["cases"][0]["assert"]
        self.assertEqual(a[:3], [{"type": "minRows", "expected": 2},
                                 {"type": "notContains", "expected": "暂无数据"},
                                 {"type": "contains", "expected": "公估行管理"}])
        self.assertLess(a.index({"type": "minRows", "expected": 2}),
                        a.index({"type": "notContains", "expected": "暂无数据"}))
        self.assertLess(a.index({"type": "notContains", "expected": "暂无数据"}),
                        a.index({"type": "contains", "expected": "公估行管理"}))

    def test_min_rows_guard_not_duplicated_when_text_mentions_empty_state(self):
        a = self.build({"cases": [{"key": "s#1", "title": "查询", "module": "m",
                                   "expected": "至少返回 1 条数据行（不出现「暂无数据」空态）"}]})["cases"][0]["assert"]
        guards = [x for x in a if x == {"type": "notContains", "expected": "暂无数据"}]
        self.assertEqual(len(guards), 1, "原文已提「暂无数据」→ 不重复自动补")
        self.assertEqual([x["type"] for x in a], ["minRows", "notContains"])
        self.assertLess(a.index({"type": "minRows", "expected": 1}),
                        a.index({"type": "notContains", "expected": "暂无数据"}))

    def test_min_rows_guard_skipped_when_text_mentions_empty_state(self):
        a = self.build({"cases": [{"key": "s#1", "title": "查询", "module": "m",
                                   "expected": "至少返回 1 条数据行；页面出现「暂无数据」时提示"}]})["cases"][0]["assert"]
        self.assertIn({"type": "contains", "expected": "暂无数据"}, a)
        self.assertNotIn({"type": "notContains", "expected": "暂无数据"}, a,
                         "原文提到「暂无数据」→ 不自动补，避免自相矛盾")
        self.assertEqual(a[0], {"type": "minRows", "expected": 1})

    def test_no_guard_without_min_rows(self):
        a = self.build({"cases": [{"key": "s#1", "title": "查询", "module": "m",
                                   "expected": "页面出现「公估行管理」"}]})["cases"][0]["assert"]
        self.assertNotIn("暂无数据", [x.get("expected") for x in a])
        self.assertEqual(a, [{"type": "contains", "expected": "公估行管理"}])
        self.assertEqual(self.build({"cases": [
            {"key": "s#2", "title": "t", "expected": "页面正常"}]})["cases"][0]["assert"],
            {"type": "visible"})

    def test_min_rows_zero_adds_nothing(self):
        a = self.build({"cases": [{"key": "s#1", "title": "查询", "module": "m",
                                   "expected": "至少返回 0 条数据行"}]})["cases"][0]["assert"]
        self.assertEqual(a, {"type": "visible"}, "「至少 0 条」不抽 minRows、不补 guard；仍 visible 占位")

    def test_draft_still_blocked_by_lint(self):
        doc = self.build({"cases": [{"key": "s#1", "title": "列表查询", "priority": "P0",
                                     "expected": "至少返回 1 条数据行"}]})
        self.assertTrue(doc["cases"][0]["draft"])
        self.assertIn({"type": "notContains", "expected": "暂无数据"}, doc["cases"][0]["assert"])
        rules = {v["rule"] for v in lint(doc, [])}
        self.assertIn("case.draft", rules)

    def test_draft_guard_does_not_change_other_asserts(self):
        case = {
            "key": "s#1", "title": "公估行管理查询", "module": "辅助人管理", "priority": "P0",
            "expected": "至少返回 2 条数据行，页面正文出现「公估行管理」，且不含系统异常、操作失败",
            "unmappedValues": {"二级菜单": "公估行管理", "预期URL(hash)": "#/auxiliary"},
        }
        a = self.build({"cases": [case]})["cases"][0]["assert"]
        self.assertEqual(a[0], {"type": "url", "pattern": "**/#/auxiliary"})
        self.assertEqual(a[1], {"type": "minRows", "expected": 2})
        self.assertEqual(a[2], {"type": "notContains", "expected": "暂无数据"})
        self.assertIn({"type": "contains", "expected": "公估行管理"}, a)
        self.assertIn({"type": "notContains", "expected": "系统异常"}, a)
        self.assertIn({"type": "notContains", "expected": "操作失败"}, a)
        self.assertFalse(any(x.get("type") == "visible" for x in a))
        self.assertEqual(plan_hash(self.build({"cases": [case]})),
                         plan_hash(self.build({"cases": [case]})), "plan_hash 对同一输出稳定")


class ErrorContractTest(unittest.TestCase):
    def test_unknown_command_is_usage(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_cli(["nope"], d).returncode, 2)

    def test_internal_code_exits_1(self):
        from aatpy.core.errors import AatError
        self.assertEqual(AatError("internal.boom", "x").exit_code, 1)
        self.assertEqual(AatError("env.boom", "x").exit_code, 3)
        self.assertEqual(AatError("unknown", "x").exit_code, 1)


class LockAnchorBindingTest(unittest.TestCase):
    """#168 A：plan.lock 绑被引用锚点快照 + plan lint 的 anchor.stale。"""

    DEFAULT_ANCHORS = [
        {"id": "anchor-1", "locator": "getByRole('button', { name: '查询' })", "stability": "high"},
        {"id": "anchor-2", "locator": "getByLabel('用户名')", "stability": "high"},
        {"id": "anchor-3", "locator": "locator('#submit')", "stability": "high"},
    ]
    PLAN = {
        "schemaVersion": 1, "feature": "演示",
        "notCovered": [{"what": OTHER, "reason": "本轮不测"}],
        "cases": [{"id": "CASE-01", "title": "可用", "priority": "P0", "category": "render",
                   "steps": [{"action": "click", "anchorId": "anchor-1"}],
                   "assert": {"type": "text", "anchorId": "anchor-2", "expected": "用户名"}}],
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / ".aat/facts").mkdir(parents=True)
        (self.dir / ".aat/config.json").write_text(
            json.dumps({"runner": {"kind": "playwright-node"}}), encoding="utf-8")
        self.write_anchors(self.DEFAULT_ANCHORS)
        self.write(self.PLAN)
        self.record_scope()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, plan):
        (self.dir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    def write_anchors(self, anchors, **extra):
        doc = {"schemaVersion": 1, "page": "index", "url": "http://x/",
               "anchors": anchors, **extra}
        (self.dir / ".aat/facts/index.json").write_text(
            json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def record_scope(self):
        d = self.dir / ".aat" / "decisions"
        d.mkdir(parents=True, exist_ok=True)
        (d / "scope-x.json").write_text(json.dumps({
            "kind": "scope", "decisionId": "scope-x",
            "payload": {"url": "http://x/", "env": "测试"},
            "rationale": "这一轮只验证登录页与列表首屏，写入类操作留到下一轮。",
        }, ensure_ascii=False), encoding="utf-8")

    def lock_json(self):
        r = run_cli(["plan", "lock", "--json"], self.dir)
        return r, (json.loads(r.stdout) if r.stdout.strip() else None)

    def lint_json(self):
        r = run_cli(["plan", "lint", "--json"], self.dir)
        return r, (json.loads(r.stdout) if r.stdout.strip() else None)

    def lock_doc(self):
        return json.loads((self.dir / ".aat/plan.lock.json").read_text(encoding="utf-8"))

    def changed_anchors(self, **locators):
        out = [dict(a) for a in self.DEFAULT_ANCHORS]
        for anchor_id, locator in locators.items():
            for a in out:
                if a["id"] == anchor_id.replace("_", "-"):
                    a["locator"] = locator
        return out

    def test_lock_writes_referenced_anchor_digest_and_count(self):
        from aatpy.core.anchors import anchor_digest
        from aatpy.core.plan import plan_hash
        r, data = self.lock_json()
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = self.lock_doc()
        expected = anchor_digest([{"id": "anchor-1", "locator": self.DEFAULT_ANCHORS[0]["locator"]},
                                  {"id": "anchor-2", "locator": self.DEFAULT_ANCHORS[1]["locator"]}])
        self.assertEqual(doc["anchorDigest"], expected)
        self.assertEqual(doc["anchorCount"], 2)
        self.assertEqual(doc["hash"], plan_hash(self.PLAN), "hash 仍只算 plan")
        self.assertEqual(doc["cases"], 1)
        self.assertEqual(doc["schemaVersion"], 1)
        self.assertEqual(data["anchorDigest"], expected)
        self.assertEqual(data["anchorCount"], 2)
        text = run_cli(["plan", "lock"], self.dir).stdout
        self.assertIn("锚点摘要：" + expected, text)
        self.assertIn("2 个被引用锚点", text)

    def test_lock_anchor_count_dedupes_and_ignores_unreferenced(self):
        from aatpy.core.anchors import anchor_digest
        plan = json.loads(json.dumps(self.PLAN))
        plan["cases"][0]["steps"] = [{"action": "click", "anchorId": "anchor-1"}]
        plan["cases"][0]["assert"] = {"type": "visible", "anchorId": "anchor-1"}
        self.write(plan)
        r, data = self.lock_json()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(data["anchorCount"], 1, "同锚点多处引用只计 1 次")
        doc = self.lock_doc()
        self.assertEqual(doc["anchorCount"], 1)
        self.assertEqual(doc["anchorDigest"], anchor_digest([
            {"id": "anchor-1", "locator": self.DEFAULT_ANCHORS[0]["locator"]}]))
        # 未引用锚点 locator 改 → 不报 stale
        changed = self.changed_anchors(anchor_3="getByRole('button', { name: '提交' })")
        self.write_anchors(changed)
        r, data = self.lint_json()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(data["violations"], [])

    def test_lock_without_anchor_refs_omits_anchor_fields(self):
        plan = {"schemaVersion": 1, "feature": "无锚点",
                "notCovered": [{"what": OTHER, "reason": "本轮不测"}],
                "cases": [{"id": "CASE-01", "title": "t", "priority": "P0", "category": "render",
                           "steps": [{"action": "goto", "value": "/"}],
                           "assert": {"type": "contains", "expected": "订单列表"}}]}
        self.write(plan)
        r, data = self.lock_json()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("anchorDigest", data)
        self.assertNotIn("anchorCount", data)
        doc = self.lock_doc()
        self.assertEqual(set(doc), {"schemaVersion", "hash", "cases", "lockedAt"})
        text = run_cli(["plan", "lock"], self.dir).stdout
        self.assertIn("已冻结：", text)
        self.assertNotIn("锚点摘要", text)

    def test_lint_reports_anchor_stale_after_recon_locator_change(self):
        from aatpy.core.anchors import anchor_digest
        from aatpy.core.plan import _short_digest
        r, _ = self.lock_json()
        self.assertEqual(r.returncode, 0, r.stderr)
        locked_digest = self.lock_doc()["anchorDigest"]
        changed = self.changed_anchors(anchor_1="getByRole('button', { name: '搜索' })")
        self.write_anchors(changed)
        r, data = self.lint_json()
        self.assertEqual(r.returncode, 1, r.stderr)
        stale = [v for v in data["violations"] if v["rule"] == "anchor.stale"]
        self.assertEqual(len(stale), 1)
        st = stale[0]
        self.assertIsNone(st["caseId"], "anchor.stale 是 plan 级（caseId=null）")
        self.assertNotIn("anchor.unknown", {v["rule"] for v in data["violations"]})
        cur = anchor_digest([{"id": "anchor-1", "locator": changed[0]["locator"]},
                             {"id": "anchor-2", "locator": changed[1]["locator"]}])
        self.assertIn("锁定 " + _short_digest(locked_digest), st["message"])
        self.assertIn("当前 " + _short_digest(cur), st["message"])
        self.assertIn("2 个被引用锚点", st["message"])
        self.assertNotIn(changed[0]["locator"], st["message"], "消息里不回显 locator 值")
        self.assertIn("plan lock", st["fixHint"])
        text = run_cli(["plan", "lint"], self.dir)
        self.assertEqual(text.returncode, 1, text.stderr)
        self.assertIn("[anchor.stale]", text.stdout)

    def test_lint_stale_skips_when_anchor_unknown(self):
        r, _ = self.lock_json()
        self.assertEqual(r.returncode, 0, r.stderr)
        changed = self.changed_anchors(anchor_2="getByLabel('账号')")
        changed[0]["id"] = "anchor-gone"          # anchor-1 消失；anchor-2 locator 也变了
        self.write_anchors(changed)
        r, data = self.lint_json()
        self.assertEqual(r.returncode, 1, r.stderr)
        rules = {v["rule"] for v in data["violations"]}
        self.assertIn("anchor.unknown", rules)
        self.assertNotIn("anchor.stale", rules, "unknown 优先，不重复报 stale")
        unknown = [v for v in data["violations"] if v["rule"] == "anchor.unknown"]
        self.assertTrue(all(v["caseId"] == "CASE-01" for v in unknown))

    def test_lint_stale_skips_when_plan_changed_since_lock(self):
        from aatpy.core.anchors import anchor_digest
        r, _ = self.lock_json()
        self.assertEqual(r.returncode, 0, r.stderr)
        changed = self.changed_anchors(anchor_1="getByRole('button', { name: '搜索' })")
        self.write_anchors(changed)
        plan = json.loads(json.dumps(self.PLAN))
        plan["feature"] = "改过 plan 没重新 lock"
        self.write(plan)
        r, data = self.lint_json()
        self.assertNotIn("anchor.stale", {v["rule"] for v in data["violations"]},
                         "plan hash 不一致时不判 anchor.stale")
        # 重新 lock 后绑定的是当前摘要；之后再改 locator 才 stale
        r, data = self.lock_json()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(data["anchorDigest"], anchor_digest([
            {"id": "anchor-1", "locator": changed[0]["locator"]},
            {"id": "anchor-2", "locator": changed[1]["locator"]}]))
        changed2 = self.changed_anchors(anchor_1="getByRole('button', { name: '重置' })")
        self.write_anchors(changed2)
        r, data = self.lint_json()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("anchor.stale", {v["rule"] for v in data["violations"]})

    def test_lint_skips_old_or_malformed_anchor_fields(self):
        from aatpy.core.plan import plan_hash
        r, _ = self.lock_json()
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = self.lock_doc()
        lock_file = self.dir / ".aat" / "plan.lock.json"
        changed = self.changed_anchors(anchor_1="getByRole('button', { name: '搜索' })")
        self.write_anchors(changed)
        # (a) 旧 lock（无两字段）→ 完全旧行为
        lock_file.write_text(json.dumps({k: doc[k] for k in
                                         ("schemaVersion", "hash", "cases", "lockedAt")}),
                             encoding="utf-8")
        r, data = self.lint_json()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(data["violations"], [])
        # (b) 畸形字段 → 跳过（不崩、不算 stale）
        base = {"schemaVersion": 1, "hash": plan_hash(self.PLAN), "cases": 1,
                "lockedAt": "2026-12-17T12:00:00+08:00"}
        for extra in ({"anchorDigest": "nope", "anchorCount": 2},
                      {"anchorDigest": "sha256:" + "0" * 64, "anchorCount": "2"},
                      {"anchorDigest": "sha256:" + "0" * 64, "anchorCount": True},
                      {"anchorDigest": "sha256:" + "0" * 64},
                      {"anchorCount": 2}):
            with self.subTest(extra=extra):
                lock_file.write_text(json.dumps({**base, **extra}), encoding="utf-8")
                r, data = self.lint_json()
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertNotIn("anchor.stale", {v["rule"] for v in data["violations"]})

    def test_lint_stale_with_old_facts_without_new_fields(self):
        r, _ = self.lock_json()
        self.assertEqual(r.returncode, 0, r.stderr)
        changed = self.changed_anchors(anchor_2="getByLabel('账号')")
        self.write_anchors(changed)
        facts = json.loads((self.dir / ".aat/facts/index.json").read_text(encoding="utf-8"))
        self.assertNotIn("collectedAt", facts)
        self.assertNotIn("anchorDigest", facts)
        r, data = self.lint_json()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("anchor.stale", {v["rule"] for v in data["violations"]},
                      "旧 facts 也按 anchors 现算检出 stale")

    def test_plan_lock_relocks_after_recon_stale(self):
        from aatpy.core.anchors import anchor_digest
        from aatpy.core.plan import plan_hash
        r, first = self.lock_json()
        self.assertEqual(r.returncode, 0, r.stderr)
        changed = self.changed_anchors(anchor_1="getByRole('button', { name: '搜索' })")
        self.write_anchors(changed)
        r, data = self.lint_json()
        self.assertEqual(r.returncode, 1, r.stderr)
        r, relocked = self.lock_json()
        self.assertEqual(r.returncode, 0, "stale 不得卡死重新 lock：" + r.stderr)
        self.assertEqual(relocked["hash"], first["hash"])
        self.assertEqual(relocked["hash"], plan_hash(self.PLAN))
        doc = self.lock_doc()
        self.assertEqual(doc["anchorDigest"], anchor_digest([
            {"id": "anchor-1", "locator": changed[0]["locator"]},
            {"id": "anchor-2", "locator": changed[1]["locator"]}]))
        self.assertNotEqual(doc["anchorDigest"], first["anchorDigest"])
        self.assertIn("lockedAt", doc)
        r, data = self.lint_json()
        self.assertEqual(r.returncode, 0, r.stdout)
        g = run_cli(["gen", "--json"], self.dir)
        self.assertEqual(g.returncode, 0, g.stderr)
        self.assertTrue((self.dir / "tests").is_dir())

    def test_anchor_digest_shared_with_assets(self):
        import hashlib
        from aatpy.core import anchors as anchors_mod
        from aatpy.core import assets as assets_mod
        self.assertIs(assets_mod.anchor_digest, anchors_mod.anchor_digest,
                      "assets.anchor_digest 与 anchors.anchor_digest 是同一个函数")
        anchors = [{"id": "a", "locator": "loc('x')", "stability": "high"}]
        canon = json.dumps({"a": "loc('x')"}, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"))
        self.assertEqual(anchors_mod.anchor_digest(anchors),
                         "sha256:" + hashlib.sha256(canon.encode("utf-8")).hexdigest())
        self.assertEqual(anchors_mod.anchor_digest([]),
                         "sha256:" + hashlib.sha256(b"{}").hexdigest())


if __name__ == "__main__":
    unittest.main()


class StepOptionLintTest(unittest.TestCase):
    """v0.9.18 / #184：step.waitUntil（仅 goto、3 值）/ step.timeout（8 动作、1–600000 整数）。"""

    FACTS = [{"anchors": [{"id": "anchor-1", "locator": "getByRole('button')",
                           "stability": "high"}]}]

    def _plan(self, step):
        import copy
        plan = copy.deepcopy(GOOD)
        plan["cases"][0]["steps"] = [step]
        return plan

    def _rules(self, step):
        return [v["rule"] for v in lint(self._plan(step), self.FACTS)]

    def test_wait_until_only_goto_and_whitelist(self):
        for value in ("domcontentloaded", "load", "networkidle"):
            self.assertEqual(self._rules({"action": "goto", "value": "/", "waitUntil": value}), [])
        self.assertIn("step.waitUntil", self._rules({"action": "click", "anchorId": "anchor-1",
                                                     "waitUntil": "load"}))
        self.assertIn("step.waitUntil", self._rules({"action": "goto", "value": "/",
                                                     "waitUntil": "bogus"}))
        self.assertIn("step.waitUntil", self._rules({"action": "goto", "value": "/",
                                                     "waitUntil": 5}))
        self.assertIn("step.waitUntil", self._rules({"action": "goto", "value": "/",
                                                     "waitUntil": None}))

    def test_step_timeout_positive_int_and_actions(self):
        for action in ("goto", "fill", "click", "select", "check", "upload", "hover",
                       "waitForResponse"):
            step = {"action": action, "anchorId": "anchor-1", "value": "v", "timeout": 1}
            if action == "goto":
                step = {"action": "goto", "value": "/", "timeout": 600000}
            self.assertNotIn("step.timeout", self._rules(step), action)
        for bad in (0, -1, 600001, True, 1.5, "10", None):
            self.assertIn("step.timeout", self._rules({"action": "click", "anchorId": "anchor-1",
                                                       "timeout": bad}), bad)
        self.assertIn("step.timeout", self._rules({"action": "press", "anchorId": "anchor-1",
                                                   "value": "Enter", "timeout": 10}))

    def test_old_plan_no_new_violation(self):
        self.assertEqual(lint(GOOD, self.FACTS), [])
        self.assertEqual(lint(self._plan({"action": "goto", "value": "/"}), self.FACTS), [])


class PlanBomTest(unittest.TestCase):
    def test_load_plan_bom(self):
        from aatpy.core.plan import load_plan, load_plan_lock
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            (root / "plan.json").write_text("\ufeff" + json.dumps(GOOD), encoding="utf-8")
            self.assertEqual(load_plan(root)["feature"], "演示")
            (root / ".aat" / "plan.lock.json").write_text(
                "\ufeff" + json.dumps({"schemaVersion": 1, "hash": "sha256:" + "0" * 64}),
                encoding="utf-8")
            self.assertEqual(load_plan_lock(root)["hash"], "sha256:" + "0" * 64)


class StepNthLintTest(unittest.TestCase):
    """v0.9.19 / #189 P0-2：steps[].nth（1-based，6 个带锚点动作）。"""

    FACTS = [{"anchors": [{"id": "anchor-1", "locator": "getByRole('button', { name: '带入' })",
                           "stability": "high"}]}]

    def _plan(self, step):
        import copy
        plan = copy.deepcopy(GOOD)
        plan["cases"][0]["steps"] = [step]
        return plan

    def _rules(self, step):
        return [v["rule"] for v in lint(self._plan(step), self.FACTS)]

    def test_step_nth_valid_for_six_actions(self):
        for action in ("fill", "click", "select", "check", "upload", "hover"):
            step = {"action": action, "anchorId": "anchor-1", "value": "v", "nth": 2}
            self.assertNotIn("step.nth", self._rules(step), action)

    def test_step_nth_rejects_non_positive_non_int(self):
        for bad in (0, -1, True, "2", 2.5, None):
            with self.subTest(bad=bad):
                self.assertIn("step.nth", self._rules(
                    {"action": "click", "anchorId": "anchor-1", "nth": bad}))

    def test_step_nth_rejects_unanchored_or_unsupported_action(self):
        for step in ({"action": "goto", "value": "/", "nth": 2},
                     {"action": "press", "anchorId": "anchor-1", "value": "Enter", "nth": 2},
                     {"action": "waitForResponse", "anchorId": "anchor-1", "value": "/x", "nth": 2},
                     {"action": "click", "nth": 2}):
            with self.subTest(step=step):
                self.assertIn("step.nth", self._rules(step))

    def test_plan_without_nth_lint_unchanged(self):
        self.assertEqual(lint(GOOD, self.FACTS), [])


class AssertNthLintTest(unittest.TestCase):
    """v0.9.19 / #189 P0-2：asserts[].nth 仅 visible/hidden/text/value。"""

    FACTS = [{"anchors": [{"id": "anchor-1", "locator": "getByRole('button', { name: '带入' })",
                           "stability": "high"}]}]

    def _plan(self, assertion):
        import copy
        plan = copy.deepcopy(GOOD)
        plan["cases"][0]["assert"] = assertion
        return plan

    def _rules(self, assertion):
        return [v["rule"] for v in lint(self._plan(assertion), self.FACTS)]

    def test_assert_nth_valid_for_single_element_kinds(self):
        self.assertNotIn("assert.nth", self._rules(
            {"type": "visible", "anchorId": "anchor-1", "nth": 2}))
        self.assertNotIn("assert.nth", self._rules(
            {"type": "hidden", "anchorId": "anchor-1", "nth": 2}))
        self.assertNotIn("assert.nth", self._rules(
            {"type": "text", "anchorId": "anchor-1", "nth": 2, "expected": "带入"}))
        self.assertNotIn("assert.nth", self._rules(
            {"type": "value", "anchorId": "anchor-1", "nth": 2, "expected": "x"}))

    def test_assert_nth_rejects_count_rowcount_and_other_kinds(self):
        for assertion in (
                {"type": "count", "anchorId": "anchor-1", "expected": 1, "nth": 2},
                {"type": "rowCount", "anchorId": "anchor-1", "expected": 1, "nth": 2},
                {"type": "contains", "expected": "x", "nth": 2},
                {"type": "url", "pattern": "/", "nth": 2},
                {"type": "custom", "snippet": "pass", "nth": 2},
                {"type": "inputValueContains", "expected": "x", "nth": 2}):
            with self.subTest(assertion=assertion):
                self.assertIn("assert.nth", self._rules(assertion))

    def test_assert_nth_rejects_bad_values(self):
        for bad in (0, True, "2", -1, 2.5):
            with self.subTest(bad=bad):
                self.assertIn("assert.nth", self._rules(
                    {"type": "visible", "anchorId": "anchor-1", "nth": bad}))


class AnchorDigestNthTest(unittest.TestCase):
    """P0-2：加 nth 不改 anchor.id / anchorDigest / anchor_snapshot；plan_hash 自然变化。"""

    FACTS = [{"anchors": [{"id": "anchor-1", "locator": "getByRole('button', { name: '带入' })",
                           "stability": "high"}]}]

    def test_anchor_digest_ids_and_snapshot_unchanged(self):
        import copy
        from aatpy.core.plan import anchor_snapshot, referenced_anchor_ids
        a = copy.deepcopy(GOOD)
        a["cases"][0]["steps"] = [{"action": "click", "anchorId": "anchor-1"}]
        a["cases"][0]["assert"] = {"type": "visible", "anchorId": "anchor-1"}
        b = copy.deepcopy(a)
        b["cases"][0]["steps"][0]["nth"] = 2
        b["cases"][0]["assert"]["nth"] = 2
        self.assertEqual(anchor_snapshot(a, self.FACTS), anchor_snapshot(b, self.FACTS))
        self.assertEqual(referenced_anchor_ids(a), referenced_anchor_ids(b))
        self.assertNotEqual(plan_hash(a), plan_hash(b))
        self.assertEqual([v["rule"] for v in lint(b, self.FACTS)], [])


class CaseTimeoutLintTest(unittest.TestCase):
    """v0.9.19 / #189 P1-4：cases[].timeoutMs 是 1..3600000 的整数毫秒。"""

    FACTS = [{"anchors": [{"id": "anchor-1", "locator": "getByRole('button')",
                           "stability": "high"}]}]

    def _plan(self, value):
        import copy
        plan = copy.deepcopy(GOOD)
        plan["cases"][0]["timeoutMs"] = value
        return plan

    def test_case_timeout_valid(self):
        for value in (1, 240000, 3600000):
            with self.subTest(value=value):
                self.assertNotIn("case.timeoutMs",
                                 [v["rule"] for v in lint(self._plan(value), self.FACTS)])
        self.assertEqual(lint(GOOD, self.FACTS), [], "无字段 lint 输出不变")

    def test_case_timeout_invalid_values(self):
        for bad in (0, -1, True, "240000", 1.5, 3600001):
            with self.subTest(bad=bad):
                self.assertIn("case.timeoutMs",
                              [v["rule"] for v in lint(self._plan(bad), self.FACTS)])


class DeepLinkContextLintTest(unittest.TestCase):
    """#191：cases[].preSteps / cases[].storage 的 additive 校验（Node-only）。"""

    FACTS = [{"anchors": [{"id": "anchor-1", "locator": "getByRole('button')",
                           "stability": "high"}]}]

    def _plan(self, case_patch):
        import copy
        plan = copy.deepcopy(GOOD)
        plan["cases"][0].update(case_patch)
        return plan

    def _rules(self, case_patch):
        return [v["rule"] for v in lint(self._plan(case_patch), self.FACTS)]

    def test_old_plan_unchanged(self):
        self.assertEqual(lint(GOOD, self.FACTS), [])
        # 基线 main @ efd08c4 的固定 hash（plan_hash 算法逐字节不变）
        self.assertEqual(plan_hash(GOOD),
                         "sha256:8244d266d6bdd9f493707855d5ee0e1899e8ce30ac158b84b684b863c232c15a")

    def test_valid_presteps_and_storage(self):
        rules = self._rules({
            "preSteps": [
                {"action": "goto", "value": "/boot.html", "waitUntil": "domcontentloaded", "timeout": 15000},
                {"action": "click", "anchorId": "anchor-1", "nth": 1},
            ],
            "storage": {
                "origin": "http://127.0.0.1:4173",
                "localStorage": {"transferData": {"env": "AAT_TRANSFER_DATA"}},
                "sessionStorage": {"claimScope": {"env": "AAT_CLAIM_SCOPE"}},
            },
        })
        self.assertEqual(rules, [], rules)

    def test_presteps_shape_and_reused_step_rules(self):
        self.assertIn("case.preSteps", self._rules({"preSteps": {}}))
        self.assertIn("case.preSteps", self._rules({"preSteps": ["goto"]}))
        self.assertIn("step.action", self._rules({"preSteps": [{"action": "sleep"}]}))
        self.assertIn("step.waitUntil", self._rules({"preSteps": [{"action": "goto", "value": "/", "waitUntil": "x"}]}))
        self.assertIn("step.timeout", self._rules({"preSteps": [{"action": "goto", "value": "/", "timeout": 0}]}))
        self.assertIn("step.nth", self._rules({"preSteps": [{"action": "goto", "value": "/", "nth": 2}]}))

    def test_presteps_anchors_join_reference_snapshot(self):
        from aatpy.core.plan import anchor_snapshot, referenced_anchor_ids
        plan = self._plan({"preSteps": [{"action": "click", "anchorId": "anchor-1"}]})
        self.assertEqual(referenced_anchor_ids(plan), ["anchor-1"])
        self.assertEqual(anchor_snapshot(plan, self.FACTS)["anchorCount"], 1)
        self.assertNotEqual(plan_hash(plan), plan_hash(GOOD))

    def test_storage_invalid_values_and_no_secret_in_messages(self):
        secret = "SUPER_SECRET_TOKEN_DO_NOT_LEAK"
        cases = [
            {},
            {"localStorage": {}},
            {"localStorage": {"transferData": secret}},
            {"localStorage": {"transferData": {"env": "1-BAD"}}},
            {"localStorage": {"transferData": {"env": "AAT_X", "value": "x"}}},
            {"cookies": {"a": {"env": "AAT_X"}}},
            {"origin": "ftp://host", "localStorage": {"a": {"env": "AAT_X"}}},
        ]
        for st in cases:
            with self.subTest(st=st):
                violations = lint(self._plan({"storage": st}), self.FACTS)
                self.assertIn("case.storage", [v["rule"] for v in violations])
                self.assertNotIn(secret, __import__("json").dumps(violations, ensure_ascii=False))

    def test_storage_origin_optional(self):
        self.assertEqual(self._rules({"storage": {"localStorage": {"k": {"env": "AAT_K"}}}}), [])

    def test_storage_origin_strict_and_at_least_one_store(self):
        from aatpy.core.plan import normalize_origin
        for bad in ("https://user:secret@host:8443", "http://host:bad", "http://host:65536",
                    "https://host/path", "http://host/?q=1", "ftp://host", "http://[::1"):
            with self.subTest(bad=bad):
                self.assertIsNone(normalize_origin(bad, allow_path=False))
                self.assertIn("case.storage", self._rules({"storage": {
                    "origin": bad, "localStorage": {"k": {"env": "AAT_K"}}}}))
        self.assertIn("case.storage", self._rules({"storage": {"origin": "http://host"}}))
        self.assertEqual(normalize_origin("https://host:443", allow_path=False), "https://host")
        self.assertEqual(normalize_origin("http://[::1]:4173", allow_path=False), "http://[::1]:4173")


class StepForceLintTest(unittest.TestCase):
    """#192：steps[].force（bool，仅 click）；waitStable 明确拒绝并指路 force。"""

    FACTS = [{"anchors": [{"id": "anchor-1", "locator": "getByRole('button')",
                           "stability": "high"}]}]

    def _plan(self, step):
        import copy
        plan = copy.deepcopy(GOOD)
        plan["cases"][0]["steps"] = [step]
        return plan

    def _violations(self, step):
        return lint(self._plan(step), self.FACTS)

    def _rules(self, step):
        return [v["rule"] for v in self._violations(step)]

    def test_force_bool_click_ok(self):
        self.assertEqual(self._rules({"action": "click", "anchorId": "anchor-1",
                                      "force": True}), [])
        self.assertEqual(self._rules({"action": "click", "anchorId": "anchor-1",
                                      "force": False}), [])

    def test_force_rejects_non_bool(self):
        for bad in ("true", 1, 0, None, [], {}):
            with self.subTest(bad=bad):
                self.assertIn("step.force", self._rules(
                    {"action": "click", "anchorId": "anchor-1", "force": bad}))

    def test_force_only_click(self):
        for step in ({"action": "fill", "anchorId": "anchor-1", "value": "v", "force": True},
                     {"action": "goto", "value": "/", "force": True},
                     {"action": "press", "anchorId": "anchor-1", "value": "Enter", "force": True}):
            with self.subTest(step=step):
                self.assertIn("step.force", self._rules(step))

    def test_force_field_rejected_on_non_click_even_false(self):
        """presence 惯例同 nth：非 click 带 force 字段（false 也一样）也违规。"""
        for step in ({"action": "fill", "anchorId": "anchor-1", "value": "v", "force": False},
                     {"action": "goto", "value": "/", "force": False},
                     {"action": "press", "anchorId": "anchor-1", "value": "Enter", "force": False}):
            with self.subTest(step=step):
                self.assertIn("step.force", self._rules(step))

    def test_wait_stable_rejected_with_force_hint(self):
        vs = self._violations({"action": "click", "anchorId": "anchor-1", "waitStable": False})
        self.assertIn("step.waitStable", [v["rule"] for v in vs])
        hit = [v for v in vs if v["rule"] == "step.waitStable"][0]
        self.assertIn("force", hit["message"] + hit.get("fixHint", ""))

    def test_old_plan_without_force_unchanged(self):
        self.assertEqual(lint(GOOD, self.FACTS), [])
