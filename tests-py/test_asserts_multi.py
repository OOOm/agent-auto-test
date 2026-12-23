"""断言数组、contains/notContains、custom language 与双渲染器（W3）。"""
import copy
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from aatpy.cli.commands import gen as gen_cmd
from aatpy.cli.commands import verify as verify_cmd
from aatpy.core import gen, gen_node
from aatpy.core.errors import AatError
from aatpy.core.plan import (case_asserts, custom_language, lint, plan_hash, schema_violations)
from aatpy.core.report import check as report_check
from aatpy.core.vocab import ASSERTS, CUSTOM_LANGUAGES, DEFAULT_CUSTOM_LANGUAGE

FACTS = [{"page": "list", "anchors": [
    {"id": "anchor-1", "locator": "getByRole('button', { name: '查询' })", "role": "button", "name": "查询"},
    {"id": "anchor-2", "locator": "getByLabel('订单号')", "role": "textbox", "name": "订单号"},
]}]
OTHER = "search paging boundary validation permission flow"
OLD_HASH = "sha256:742bbc8f9c5a0a0eab940ddb0611dede2dff86ae0a74d5cdabe89c252075aa85"


def base_plan(assertion, **case_over):
    case = {"id": "CASE-01", "title": "列表", "priority": "P0", "category": "render",
            "steps": [{"action": "goto", "value": "/list"}], "assert": assertion}
    case.update(case_over)
    return {"schemaVersion": 1, "feature": "演示",
            "notCovered": [{"what": OTHER, "reason": "本轮不测"}], "cases": [case]}


def old_plan():
    return base_plan(
        {"type": "custom", "anchorId": "anchor-1",
         "snippet": "expect(page.locator('#a')).to_be_visible()"},
        title="旧计划", needsHumanReview=True)


def rules_of(plan):
    return lint(plan, FACTS)


class VocabContractTest(unittest.TestCase):
    def test_assert_vocab(self):
        self.assertEqual(set(ASSERTS), {"visible", "hidden", "text", "count", "rowCount",
                                        "value", "url", "contains", "notContains", "custom",
                                        "minRows", "inputValueContains"})
        self.assertEqual(ASSERTS["inputValueContains"],
                         {"anchor": False, "expected": True, "pattern": False})
        self.assertEqual(ASSERTS["minRows"], {"anchor": False, "expected": True, "pattern": False})
        self.assertEqual(ASSERTS["contains"], {"anchor": False, "expected": True, "pattern": False})
        self.assertEqual(ASSERTS["notContains"], {"anchor": False, "expected": True, "pattern": False})
        self.assertFalse(ASSERTS["custom"]["anchor"], "custom 不再强制 anchorId")
        self.assertEqual(ASSERTS["custom"]["languages"], ["python", "js"])
        self.assertEqual(CUSTOM_LANGUAGES, ("python", "js"))
        self.assertEqual(DEFAULT_CUSTOM_LANGUAGE, "python")

    def test_case_asserts_normalizer(self):
        self.assertEqual(case_asserts({"assert": {"type": "url"}}), [{"type": "url"}])
        self.assertEqual(case_asserts({"assert": [{"type": "url"}, "bad", {"type": "contains"}]}),
                         [{"type": "url"}, {"type": "contains"}])
        for missing in (None, "x", [], {"assert": "x"}, {"assert": []}):
            self.assertEqual(case_asserts(missing if isinstance(missing, dict) else {}), [])

    def test_custom_language_helper(self):
        self.assertEqual(custom_language({"type": "custom"}), "python")
        self.assertEqual(custom_language({"type": "custom", "language": ""}), "python")
        self.assertEqual(custom_language({"type": "custom", "language": None}), "python")
        self.assertEqual(custom_language({"type": "custom", "language": "python"}), "python")
        self.assertEqual(custom_language({"type": "custom", "language": "js"}), "js")
        self.assertEqual(custom_language({"type": "custom", "language": "ruby"}), "ruby")


class CompatibilityTest(unittest.TestCase):
    def test_old_plan_hash_is_frozen(self):
        self.assertEqual(plan_hash(old_plan()), OLD_HASH, "旧 plan 的 plan_hash 必须逐字节不变")
        self.assertEqual(plan_hash(old_plan()), plan_hash(copy.deepcopy(old_plan())))

    def test_old_plan_lints_and_renders_python_but_node_rejects_with_fix(self):
        plan = old_plan()
        self.assertEqual(lint(plan, FACTS), [])
        files = {f["path"]: f["content"] for f in gen.plan_files(plan, FACTS)}
        spec = files["tests/test_演示.py"]
        self.assertIn("expect(page.locator('#a')).to_be_visible()", spec)
        self.assertIn("shot(page, \"CASE-01\", 99, \"断言前：custom\")", spec)
        with self.assertRaises(gen_node.GenError) as caught:
            gen_node.plan_files(plan, FACTS, "// ev")
        self.assertIn("Python 代码，Node 执行器不支持", str(caught.exception))
        self.assertIn('language: "js"', caught.exception.fix)
        self.assertIn("requirements-pytest.txt", caught.exception.fix)

    def test_single_object_render_is_unchanged(self):
        plan = base_plan({"type": "text", "anchorId": "anchor-1", "expected": "欢迎"})
        spec = {f["path"]: f["content"] for f in gen.plan_files(plan, FACTS)}["tests/test_演示.py"]
        self.assertIn('shot(page, "CASE-01", 99, "断言前：text")', spec)
        self.assertIn('expect(page.get_by_role("button", name="查询")).to_have_text("欢迎")', spec)


class SchemaTest(unittest.TestCase):
    def schema(self, assertion):
        return schema_violations(base_plan(assertion))

    def test_non_object_or_array_rejected(self):
        out = self.schema("visible")
        self.assertEqual(len([v for v in out if v["rule"] == "schema"]), 1)
        msg = [v for v in out if v["rule"] == "schema"][0]["message"]
        self.assertIn("assert 必须是对象或断言数组", msg)
        self.assertIn("或 [{...},{...}]", [v for v in out if v["rule"] == "schema"][0]["fixHint"])

    def test_empty_array_rejected(self):
        out = self.schema([])
        msg = [v for v in out if v["rule"] == "schema"][0]["message"]
        self.assertIn("assert 数组不能为空", msg)
        self.assertIn("改回单对象", [v for v in out if v["rule"] == "schema"][0]["fixHint"])

    def test_non_object_array_item_rejected_with_index(self):
        out = self.schema([{"type": "visible", "anchorId": "anchor-1"}, "oops"])
        msgs = [v["message"] for v in out if v["rule"] == "schema"]
        self.assertTrue(any("第 2 项必须是对象" in m for m in msgs), msgs)

    def test_missing_type_in_array_and_object(self):
        out = self.schema([{"anchorId": "anchor-1"}])
        self.assertTrue(any("assert 数组第 1 项缺少 type" in v["message"]
                            for v in out if v["rule"] == "schema"))
        out = self.schema({"anchorId": "anchor-1"})
        self.assertTrue(any(v["message"] == "用例 CASE-01 的 assert 缺少 type"
                            for v in out if v["rule"] == "schema"))

    def test_valid_arrays_pass_schema(self):
        self.assertEqual(self.schema([
            {"type": "url", "pattern": "/list"},
            {"type": "contains", "expected": "订单"},
            {"type": "visible", "anchorId": "anchor-1"},
        ]), [])


class LintTest(unittest.TestCase):
    def test_array_items_linted_individually(self):
        rules = rules_of(base_plan([
            {"type": "visible"},                                   # 缺锚点
            {"type": "text", "anchorId": "anchor-1"},              # 缺 expected
            {"anchorId": "anchor-1"},                              # 缺 type
            {"type": "visible", "anchorId": "nope"},               # 锚点不存在
        ]))
        by_rule = {v["rule"]: v for v in rules}
        self.assertIn("assert.anchor", by_rule)
        self.assertIn("assert.expected", by_rule)
        self.assertIn("assert.missing", by_rule)
        self.assertIn("anchor.unknown", by_rule)
        self.assertTrue(all(v["caseId"] == "CASE-01" for v in rules if v["rule"] != "coverage.category"))

    def test_contains_and_notContains_lint(self):
        for kind in ("contains", "notContains"):
            with self.subTest(kind=kind):
                ok = lint(base_plan({"type": kind, "expected": "订单列表"}), FACTS)
                self.assertEqual([v for v in ok if v["rule"].startswith("assert.")], [])
                for bad in (None, ""):
                    assertion = {"type": kind}
                    if bad is not None:
                        assertion["expected"] = bad
                    rules = {v["rule"]: v for v in lint(base_plan(assertion), FACTS)}
                    self.assertIn("assert.expected", rules, repr(bad))
                    self.assertNotIn("assert.anchor", rules)
                for bad in (123, ["x"], True):
                    rules = {v["rule"]: v for v in lint(base_plan({"type": kind, "expected": bad}), FACTS)}
                    self.assertIn("assert.expected", rules, repr(bad))
                    self.assertIn("字符串", rules["assert.expected"]["message"])
                    self.assertNotIn("assert.anchor", rules)

    def test_custom_no_longer_needs_anchor(self):
        rules = rules_of(base_plan({"type": "custom", "snippet": "assert True"},
                                   needsHumanReview=True))
        self.assertEqual([v for v in rules if v["rule"].startswith("assert.")], [])

    def test_custom_language_validation(self):
        for bad in ("ruby", "node", 123):
            rules = {v["rule"]: v for v in rules_of(base_plan(
                {"type": "custom", "snippet": "assert True", "language": bad},
                needsHumanReview=True))}
            self.assertIn("assert.language", rules, repr(bad))
            self.assertIn("python 或 js", rules["assert.language"]["fixHint"])
        for good in ("python", "js", "", None):
            assertion = {"type": "custom", "snippet": "assert True"}
            if good is not None:
                assertion["language"] = good
            rules = {v["rule"] for v in rules_of(base_plan(assertion, needsHumanReview=True))}
            self.assertNotIn("assert.language", rules, repr(good))

    def test_custom_language_mixing_is_plan_level(self):
        plan = base_plan({"type": "custom", "snippet": "assert True", "language": "python"},
                         needsHumanReview=True)
        plan["cases"].append({
            "id": "CASE-02", "title": "js", "priority": "P1", "category": "render",
            "steps": [], "needsHumanReview": True,
            "assert": {"type": "custom", "snippet": "await expect(page).toHaveURL(/x/);",
                       "language": "js"},
        })
        mixed = [v for v in lint(plan, FACTS) if v["rule"] == "assert.custom-language"]
        self.assertEqual(len(mixed), 1, "每个 plan 只报一条")
        self.assertIsNone(mixed[0]["caseId"])
        self.assertIn("python", mixed[0]["message"])
        self.assertIn("js", mixed[0]["message"])
        self.assertIn("拆成两个 plan", mixed[0]["fixHint"])

        # 同语言多条不报
        plan["cases"][1]["assert"]["language"] = "python"
        self.assertFalse([v for v in lint(plan, FACTS) if v["rule"] == "assert.custom-language"])

    def test_custom_language_mixing_inside_array(self):
        plan = base_plan([
            {"type": "url", "pattern": "/list"},
            {"type": "custom", "snippet": "assert True", "language": "python"},
            {"type": "custom", "snippet": "await expect(page).toBeTruthy();", "language": "js"},
        ], needsHumanReview=True)
        rules = [v for v in lint(plan, FACTS) if v["rule"] == "assert.custom-language"]
        self.assertEqual(len(rules), 1)
        self.assertIsNone(rules[0]["caseId"])

    def test_needs_human_review_stays_case_level_for_arrays(self):
        for assertion, reviewed, want in [
            ([{"type": "url", "pattern": "/"}, {"type": "custom", "snippet": "assert True"}], False, True),
            ([{"type": "url", "pattern": "/"}, {"type": "custom", "snippet": "assert True"}], True, False),
            ({"type": "custom", "snippet": "assert True"}, False, True),
            ({"type": "custom", "snippet": "assert True", "language": "js"}, False, True),
        ]:
            plan = base_plan(assertion, **({"needsHumanReview": True} if reviewed else {}))
            rules = [v["rule"] for v in lint(plan, FACTS)]
            self.assertEqual("assert.custom" in rules, want, f"{assertion} reviewed={reviewed}")


class PythonRenderTest(unittest.TestCase):
    def spec(self, plan):
        return {f["path"]: f["content"] for f in gen.plan_files(plan, FACTS)}["tests/test_演示.py"]

    def test_array_renders_in_order_with_one_pre_assert_shot(self):
        plan = base_plan([
            {"type": "url", "pattern": "**/list.html"},
            {"type": "contains", "expected": "订单列表"},
            {"type": "notContains", "expected": "无权限"},
            {"type": "visible", "anchorId": "anchor-1"},
        ])
        spec = self.spec(plan)
        self.assertEqual(spec.count('shot(page, "CASE-01", 99'), 1)
        self.assertIn('断言前：url+contains+notContains+visible', spec)
        self.assertIn('    expect(page).to_have_url(re.compile("^[a-z][a-z0-9+.-]*://[^/]+.*/list\\\\.html$"))', spec)
        self.assertIn('    expect(page.locator("body")).to_contain_text("订单列表")', spec)
        self.assertIn('    expect(page.locator("body")).not_to_contain_text("无权限")', spec)
        order = [spec.index("to_have_url"), spec.index("to_contain_text"), spec.index("not_to_contain_text"),
                 spec.index(".to_be_visible()")]
        self.assertEqual(order, sorted(order), "断言必须按数组顺序渲染")

    def test_js_custom_is_rejected_by_python_with_actionable_fix(self):
        plan = base_plan({"type": "custom", "snippet": "await expect(page).toHaveURL(/x/);",
                          "language": "js"}, needsHumanReview=True)
        with self.assertRaises(gen.UnsupportedAssert) as caught:
            plan_files_or_raise(plan)
        self.assertIn("JS 代码，Python 执行器不支持", str(caught.exception))
        self.assertIn("playwright-node", caught.exception.fix)
        self.assertIn("language 改为 python", caught.exception.fix)

    def test_array_with_js_custom_rejected(self):
        plan = base_plan([{"type": "url", "pattern": "/list"},
                          {"type": "custom", "snippet": "await expect(page).toBeTruthy();",
                           "language": "js"}], needsHumanReview=True)
        with self.assertRaises(gen.UnsupportedAssert):
            plan_files_or_raise(plan)


def plan_files_or_raise(plan):
    return gen.plan_files(plan, FACTS)


class NodeRenderTest(unittest.TestCase):
    def spec(self, plan):
        files = gen_node.plan_files(plan, FACTS, "// ev")
        return files[0]["content"]

    def test_array_renders_in_order_with_one_pre_assert_shot(self):
        plan = base_plan([
            {"type": "url", "pattern": "**/list.html"},
            {"type": "contains", "expected": "订单列表"},
            {"type": "notContains", "expected": "无权限"},
            {"type": "visible", "anchorId": "anchor-1"},
        ])
        spec = self.spec(plan)
        self.assertEqual(spec.count('await shot(page, "CASE-01", 99'), 1)
        self.assertIn('断言前：url+contains+notContains+visible', spec)
        self.assertIn("  await expect(page.locator('body')).toContainText(\"订单列表\");", spec)
        self.assertIn("  await expect(page.locator('body')).not.toContainText(\"无权限\");", spec)
        order = [spec.index("toHaveURL"), spec.index("toContainText"), spec.index("not.toContainText"),
                 spec.index(".toBeVisible()")]
        self.assertEqual(order, sorted(order))

    def test_js_custom_rendered_with_two_space_indent(self):
        plan = base_plan({"type": "custom", "language": "js", "snippet":
                          "const title = await page.title();\nawait expect(page.locator('#ok')).toHaveText('ok');"},
                         needsHumanReview=True)
        spec = self.spec(plan)
        self.assertIn("  // custom 断言（needsHumanReview）：原样来自 plan.assert.snippet", spec)
        self.assertIn("  const title = await page.title();", spec)
        self.assertIn("  await expect(page.locator('#ok')).toHaveText('ok');", spec)
        # v0.9.9：Node 用例主体包了 try { } → 原来 2 空格的片段整体缩进一级（4 空格）
        self.assertIn("\n    await expect(page.locator('#ok'))", spec, "try 里的 Node custom 缩进一级")
        self.assertIn("\n    const title = await page.title();", spec)
        self.assertIn("  } catch (e) {", spec)
        self.assertIn('断言前：custom', spec)

    def test_python_custom_rejected_by_node_with_actionable_fix(self):
        for assertion in ({"type": "custom", "snippet": "assert True"},
                          {"type": "custom", "language": "python", "snippet": "assert True"}):
            with self.subTest(assertion=assertion):
                with self.assertRaises(gen_node.GenError) as caught:
                    self.spec(base_plan(assertion, needsHumanReview=True))
                self.assertIn("Python 代码，Node 执行器不支持", str(caught.exception))
                self.assertIn('language: "js"', caught.exception.fix)
                self.assertIn("runner.kind 改成 pytest", caught.exception.fix)

    def test_js_custom_empty_snippet_rejected(self):
        for snippet in ("", "   \n"):
            with self.subTest(snippet=repr(snippet)):
                with self.assertRaises(gen_node.GenError) as caught:
                    self.spec(base_plan({"type": "custom", "language": "js", "snippet": snippet},
                                        needsHumanReview=True))
                self.assertIn("snippet", caught.exception.fix)


class CommandAndGateTest(unittest.TestCase):
    def _project(self, plan, with_facts=True):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        (root / ".aat").mkdir(parents=True)
        (root / ".aat" / "config.json").write_text(
            json.dumps({"runner": {"kind": "pytest"}, "browser": {"driver": "pytest"}}), encoding="utf-8")
        if with_facts:
            (root / ".aat" / "facts").mkdir()
            (root / ".aat" / "facts" / "list.json").write_text(json.dumps(FACTS[0], ensure_ascii=False),
                                                              encoding="utf-8")
        (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        (root / ".aat" / "plan.lock.json").write_text(
            json.dumps({"schemaVersion": 1, "hash": plan_hash(plan)}), encoding="utf-8")
        return tmp, root

    def test_gen_needs_anchors_checks_assert_arrays(self):
        plan = base_plan([{"type": "url", "pattern": "/list"},
                          {"type": "visible", "anchorId": "anchor-1"}])
        tmp, root = self._project(plan, with_facts=False)
        self.addCleanup(tmp.cleanup)
        with self.assertRaises(AatError) as caught:
            gen_cmd.run({"root": root, "flags": {}, "sub": None})
        self.assertEqual(caught.exception.code, "content.facts-missing")

    def test_gen_anchorless_array_plan_needs_no_facts(self):
        plan = base_plan([{"type": "url", "pattern": "/list"},
                          {"type": "contains", "expected": "订单"}])
        tmp, root = self._project(plan, with_facts=False)
        self.addCleanup(tmp.cleanup)
        result = gen_cmd.run({"root": root, "flags": {}, "sub": None})
        self.assertEqual(result["exitCode"], 0)
        spec = (root / "tests" / "test_演示.py").read_text(encoding="utf-8")
        self.assertIn('to_contain_text("订单")', spec)

    def test_verify_checks_array_custom_snippets(self):
        plan = base_plan([{"type": "url", "pattern": "/list"},
                          {"type": "custom", "snippet": "  ", "language": "python"}],
                         needsHumanReview=True)
        tmp, root = self._project(plan, with_facts=True)
        self.addCleanup(tmp.cleanup)
        (root / "tests").mkdir()
        good = "from playwright.sync_api import expect\n\ndef test_x(page):\n    expect(page).to_be_visible()\n"
        (root / "tests" / "test_x.py").write_text(good, encoding="utf-8")
        from aatpy.core.gen import sha256
        (root / ".aat" / "gen.json").write_text(json.dumps(
            {"schemaVersion": 1, "files": [{"path": "tests/test_x.py", "sha256": sha256(good)}]}),
            encoding="utf-8")
        result = verify_cmd.run({"root": root, "flags": {}, "sub": None})
        self.assertEqual(result["exitCode"], 1)
        hits = [v for v in result["data"]["violations"] if v["rule"] == "spec.custom-snippet"]
        self.assertEqual(len(hits), 1)
        self.assertIn("CASE-01", hits[0]["message"])

        plan["cases"][0]["assert"][1]["snippet"] = "expect(page.locator('#a')).to_be_visible()"
        (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        result = verify_cmd.run({"root": root, "flags": {}, "sub": None})
        self.assertNotIn("spec.custom-snippet", {v["rule"] for v in result["data"]["violations"]})

    def test_report_gate_checks_custom_in_assert_array(self):
        run = {
            "runId": "R1", "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0},
            "cases": [{"id": "CASE-01", "status": "passed", "artifacts": {"shots": []}}],
        }
        text = "R1\n## 这一轮没测什么\n"
        plan = base_plan([{"type": "url", "pattern": "/"},
                          {"type": "custom", "snippet": "assert True"}])
        problems = report_check(run, None, plan, text)
        self.assertIn("custom 断言未人审：CASE-01", problems)
        plan["cases"][0]["needsHumanReview"] = True
        self.assertNotIn("custom 断言未人审：CASE-01", report_check(run, None, plan, text))


if __name__ == "__main__":
    unittest.main()


class MinRowsAssertTest(unittest.TestCase):
    """v0.9.11 R3：内置「至少 N 行」断言（替代 custom expect.poll(table tbody tr count > 0)）。"""

    def test_min_rows_lint(self):
        ok = [v for v in lint(base_plan({"type": "minRows", "expected": 1}), FACTS)
              if v["rule"].startswith("assert.")]
        self.assertEqual(ok, [])
        rules = {v["rule"]: v for v in lint(base_plan({"type": "minRows", "expected": 1}), FACTS)}
        self.assertNotIn("assert.anchor", rules, "minRows 不需要 anchorId")

    def test_min_rows_expected_must_be_positive_int(self):
        for bad in (None, 0, -1, "1", 1.5, True):
            with self.subTest(bad=bad):
                assertion = {"type": "minRows"}
                if bad is not None:
                    assertion["expected"] = bad
                rules = {v["rule"]: v for v in lint(base_plan(assertion), FACTS)}
                self.assertIn("assert.expected", rules)
                self.assertIn("≥1", rules["assert.expected"]["message"])

    def test_min_rows_renders_both(self):
        plan = base_plan({"type": "minRows", "expected": 1})
        py = {f["path"]: f["content"] for f in gen.plan_files(plan, FACTS)}["tests/test_演示.py"]
        ts = {f["path"]: f["content"] for f in gen_node.plan_files(plan, FACTS, "")}["tests/演示.spec.ts"]
        self.assertIn(f'    expect(page.locator("{gen.MIN_ROWS_SELECTOR}").nth(0)).to_be_visible()', py)
        self.assertIn(f"await expect(page.locator('{gen.MIN_ROWS_SELECTOR}').nth(0)).toBeVisible();", ts)
        self.assertIn("断言前：minRows", py)
        self.assertIn("断言前：minRows", ts)
        self.assertIn("断言后：全部断言通过", py)
        self.assertIn("断言后：全部断言通过", ts)

    def test_min_rows_n_before_not_contains_order(self):
        """等待型断言排在 notContains 前（R4）：数组顺序就是执行顺序。"""
        plan = base_plan([{"type": "minRows", "expected": 1},
                          {"type": "notContains", "expected": "暂无数据"}])
        py = {f["path"]: f["content"] for f in gen.plan_files(plan, FACTS)}["tests/test_演示.py"]
        self.assertLess(py.index("minRows"), py.index("not_to_contain_text"))
        self.assertLess(py.index("nth(0)"), py.index("not_to_contain_text"))


class ShotStepConstantsTest(unittest.TestCase):
    """v0.9.16（#176 A）：截图保留步号与「断言后」label 单一来源。"""

    def test_shot_step_constants(self):
        from aatpy.core import vocab
        from aatpy.core.gen import SHOT_AFTER_LABEL
        self.assertEqual(vocab.SHOT_STEP_BEFORE, 99)
        self.assertEqual(vocab.SHOT_STEP_FAILURE, 100)
        self.assertEqual(vocab.SHOT_STEP_AFTER, 101)
        self.assertEqual(SHOT_AFTER_LABEL, "断言后：全部断言通过")

    def test_generators_and_reports_share_the_constants(self):
        from aatpy.core import report, report_html, vocab
        self.assertEqual(gen.SHOT_STEP_BEFORE, vocab.SHOT_STEP_BEFORE)
        self.assertEqual(gen.SHOT_STEP_FAILURE, vocab.SHOT_STEP_FAILURE)
        self.assertEqual(gen.SHOT_STEP_AFTER, vocab.SHOT_STEP_AFTER)
        self.assertEqual(gen_node.SHOT_STEP_AFTER, vocab.SHOT_STEP_AFTER)
        self.assertEqual(gen_node.SHOT_AFTER_LABEL, gen.SHOT_AFTER_LABEL)
        self.assertEqual(gen_node.MIN_ROWS_SELECTOR, gen.MIN_ROWS_SELECTOR)
        self.assertEqual(report.SHOT_STEP_AFTER, vocab.SHOT_STEP_AFTER)
        self.assertIs(report_html.shot_step_label, report.shot_step_label)


class MinRowsSelectorTest(unittest.TestCase):
    """v0.9.16（#176 B）：minRows 只数「数据行」——两渲染器共用同一选择器 + nth(n-1)。"""

    EXCLUDES = (
        ":not(.ant-table-placeholder)",
        ":not(.ant-table-measure-row)",
        ":not(.el-table__empty-row)",
        ":not(.v-data-table__empty-wrapper)",
        ":not(:has(td[colspan]:only-child))",
    )

    def _specs(self, assertion):
        plan = base_plan(assertion)
        py = {f["path"]: f["content"] for f in gen.plan_files(plan, FACTS)}["tests/test_演示.py"]
        ts = {f["path"]: f["content"] for f in gen_node.plan_files(plan, FACTS, "")}["tests/演示.spec.ts"]
        return py, ts

    def test_min_rows_selector_shared_by_both_renderers(self):
        sel = gen.MIN_ROWS_SELECTOR
        self.assertTrue(sel.startswith("table tbody tr"), sel)
        for part in self.EXCLUDES:
            self.assertIn(part, sel)
        py, ts = self._specs({"type": "minRows", "expected": 1})
        self.assertIn(f'"{sel}"', py)
        self.assertIn(f"'{sel}'", ts)
        self.assertEqual(gen_node.MIN_ROWS_SELECTOR, sel)
        # 从生成物里回读选择器：两处逐字同一字符串
        py_sel = re.search(r'expect\(page\.locator\("([^"]+)"\)\.nth\(0\)\)\.to_be_visible\(\)', py)
        ts_sel = re.search(r"expect\(page\.locator\('([^']+)'\)\.nth\(0\)\)\.toBeVisible\(\)", ts)
        self.assertIsNotNone(py_sel, py)
        self.assertIsNotNone(ts_sel, ts)
        self.assertEqual(py_sel.group(1), sel)
        self.assertEqual(ts_sel.group(1), sel)

    def test_min_rows_nth_uses_data_row_index(self):
        py, ts = self._specs({"type": "minRows", "expected": 2})
        self.assertIn(".nth(1)).to_be_visible()", py)
        self.assertIn(".nth(1)).toBeVisible();", ts)
        self.assertNotIn(".nth(0)", py)
        self.assertNotIn(".nth(0)", ts)
        self.assertIn(gen.MIN_ROWS_SELECTOR + '").nth(1)', py)
        self.assertIn(gen.MIN_ROWS_SELECTOR + "').nth(1)", ts)

    def test_row_count_renderer_unchanged(self):
        py, ts = self._specs({"type": "rowCount", "anchorId": "anchor-1", "expected": 3})
        self.assertIn('expect(page.get_by_role("button", name="查询")).to_have_count(3)', py)
        self.assertIn("await expect(page.getByRole('row')).toHaveCount(3);", ts)
        self.assertNotIn(gen.MIN_ROWS_SELECTOR, py)
        self.assertNotIn(gen.MIN_ROWS_SELECTOR, ts)
        self.assertIn("getByRole('row')", ts)

    def test_min_rows_lint_and_errors_unchanged(self):
        for bad in (0, -1, "1", 1.5, True):
            with self.subTest(bad=bad):
                rules = {v["rule"]: v for v in lint(base_plan({"type": "minRows", "expected": bad}), FACTS)}
                self.assertIn("assert.expected", rules)
                self.assertIn("≥1", rules["assert.expected"]["message"])
        with self.assertRaises(gen.UnsupportedAssert) as caught:
            gen.assert_code({"type": "minRows", "expected": 0}, {}, "CASE-01")
        self.assertIn("minRows 断言的 expected 必须是 ≥1 的整数", str(caught.exception))
        with self.assertRaises(gen_node.GenError):
            gen_node.assert_code({"type": "minRows", "expected": 0}, {}, "CASE-01")
        # 不新增断言类型
        self.assertEqual(len(ASSERTS), 12)


class MinRowsSelectorBrowserTest(unittest.TestCase):
    """v0.9.16（#176 B）：真实 Chromium 对合成 DOM 跑生成物里的实际选择器。

    没有 node / node_modules/playwright / 可启动的浏览器 → skipTest（CI 可接受，不 fail）。
    """

    NODE_SCRIPT = r"""
import { createRequire } from 'node:module';
const require = createRequire(process.cwd() + '/package.json');
const { chromium } = require('playwright');
const NEW_SEL = __NEW_SELECTOR__;
const OLD_SEL = __OLD_SELECTOR__;
const cases = {
  antd_empty_measure_placeholder: '<table><tbody><tr class="ant-table-measure-row" aria-hidden="true"><td colspan="3"><div style="height:8px">measure</div></td></tr><tr class="ant-table-placeholder"><td colspan="3">暂无数据</td></tr></tbody></table>',
  antd_placeholder_only: '<table><tbody><tr class="ant-table-placeholder"><td colspan="3">暂无数据</td></tr></tbody></table>',
  generic_single_colspan: '<table><tbody><tr><td colspan="4">暂无数据</td></tr></tbody></table>',
  vuetify_empty: '<table><tbody><tr class="v-data-table__empty-wrapper"><td colspan="3">No data</td></tr></tbody></table>',
  placeholder_two_cells: '<table><tbody><tr class="ant-table-placeholder"><td>暂无数据</td><td></td></tr></tbody></table>',
  element_default_empty: '<div class="el-table__empty-block">暂无数据</div>',
  antd_data_with_measure: '<table><tbody><tr class="ant-table-measure-row" aria-hidden="true"><td colspan="2"><div style="height:8px">measure</div></td></tr><tr class="ant-table-row"><td>数据1</td><td>一</td></tr><tr class="ant-table-row"><td>数据2</td><td>二</td></tr></tbody></table>',
  normal_multi_col: '<table><tbody><tr><td>数据1</td><td>一</td></tr><tr><td>数据2</td><td>二</td></tr></tbody></table>',
  single_column: '<table><tbody><tr><td>only1</td></tr><tr><td>only2</td></tr></tbody></table>',
  colspan_with_other_cell: '<table><tbody><tr><td colspan="2">分组</td><td>x</td></tr><tr><td>数据2</td><td>二</td><td>y</td></tr></tbody></table>',
  rowspan_rows: '<table><tbody><tr><td rowspan="2">a</td><td>1</td></tr><tr><td>2</td></tr></tbody></table>',
  single_cell_colspan_total: '<table><tbody><tr><td>数据1</td><td>1</td></tr><tr><td colspan="2">合计</td></tr></tbody></table>',
  nested_table: '<table><tbody><tr><td>outer</td><td><table><tbody><tr><td>inner</td></tr></tbody></table></td></tr></tbody></table>',
};
let browser = null;
let skip = '';
try {
  browser = await chromium.launch({ headless: true, channel: 'chrome' });
} catch (e1) {
  try {
    browser = await chromium.launch({ headless: true });
  } catch (e2) {
    skip = '浏览器无法启动（' + String((e2 && e2.message) || e2).split('\n')[0] + '）';
  }
}
if (skip) {
  console.log('SKIP: ' + skip);
} else {
  const out = {};
  try {
    const page = await browser.newPage();
    for (const [name, html] of Object.entries(cases)) {
      await page.setContent(html);
      const loc = page.locator(NEW_SEL);
      const count = await loc.count();
      const texts = [];
      const visible = [];
      for (let i = 0; i < count; i++) {
        texts.push(((await loc.nth(i).textContent()) || '').trim());
        visible.push(await loc.nth(i).isVisible());
      }
      const oldLoc = page.locator(OLD_SEL);
      const oldCount = await oldLoc.count();
      const oldVisible = [];
      for (let i = 0; i < oldCount; i++) oldVisible.push(await oldLoc.nth(i).isVisible());
      out[name] = { count, texts, visible, oldCount, oldVisible };
    }
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
}
"""

    _matrix_cache = None

    @classmethod
    def _generated_selector(cls):
        """从生成物里回读实际选择器（不是直接拿常量，确保测的是生成结果）。"""
        plan = base_plan({"type": "minRows", "expected": 1})
        py = {f["path"]: f["content"] for f in gen.plan_files(plan, FACTS)}["tests/test_演示.py"]
        m = re.search(r'expect\(page\.locator\("([^"]+)"\)\.nth\(0\)\)\.to_be_visible\(\)', py)
        if not m:
            raise AssertionError("生成物里找不到 minRows 的实际选择器")
        return m.group(1)

    @classmethod
    def matrix(cls):
        if cls._matrix_cache is not None:
            return cls._matrix_cache
        root = Path(__file__).resolve().parents[1]
        if not shutil.which("node"):
            raise unittest.SkipTest("没有 node，跳过真实浏览器选择器矩阵（CI 可接受）")
        if not (root / "node_modules" / "playwright").exists():
            raise unittest.SkipTest("没有 node_modules/playwright，跳过真实浏览器选择器矩阵（CI 可接受）")
        selector = cls._generated_selector()
        script = cls.NODE_SCRIPT.replace("__NEW_SELECTOR__", json.dumps(selector))
        script = script.replace("__OLD_SELECTOR__", json.dumps("table tbody tr"))
        try:
            proc = subprocess.run(["node", "--input-type=module", "-e", script], cwd=str(root),
                                  capture_output=True, text=True, timeout=180)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise unittest.SkipTest(f"node 浏览器矩阵跑不起来（{e}），跳过")
        if proc.returncode != 0:
            raise AssertionError("node 浏览器矩阵脚本失败：\n" + (proc.stderr or "")[-3000:])
        out = (proc.stdout or "").strip()
        if out.startswith("SKIP:"):
            raise unittest.SkipTest(out[5:].strip() or "浏览器不可启动")
        cls._matrix_cache = json.loads(out)
        return cls._matrix_cache

    def test_placeholder_rows_not_counted(self):
        m = self.matrix()
        for name in ("antd_empty_measure_placeholder", "antd_placeholder_only",
                     "generic_single_colspan", "vuetify_empty",
                     "placeholder_two_cells", "element_default_empty"):
            with self.subTest(dom=name):
                self.assertEqual(m[name]["count"], 0, f"{name}: 占位行不应被 minRows 计数")
        # 旧选择器确实会数到占位行，且第 1 行可见 → 旧 minRows:1 会假绿（证明 #176 B 的缺口不是空转）
        self.assertEqual(m["antd_placeholder_only"]["oldCount"], 1)
        self.assertTrue(m["antd_placeholder_only"]["oldVisible"][0],
                        "旧 table tbody tr 第 1 行可见 → 旧 minRows:1 假绿")
        self.assertEqual(m["antd_empty_measure_placeholder"]["oldCount"], 2)
        self.assertTrue(m["antd_empty_measure_placeholder"]["oldVisible"][0])
        self.assertEqual(m["antd_data_with_measure"]["oldCount"], 3)
        self.assertGreater(m["antd_data_with_measure"]["oldCount"], m["antd_data_with_measure"]["count"])

    def test_real_data_rows_not_excluded(self):
        m = self.matrix()
        expected = {
            "antd_data_with_measure": 2,
            "normal_multi_col": 2,
            "single_column": 2,
            "colspan_with_other_cell": 2,
            "rowspan_rows": 2,
            "nested_table": 2,
        }
        for name, want in expected.items():
            with self.subTest(dom=name):
                self.assertEqual(m[name]["count"], want, f"{name}: 数据行不应被误伤")
                self.assertTrue(all(m[name]["visible"]), f"{name}: 数据行应可见")
        # nth(N-1) 作用在过滤后的数据行上：测量行不再占第 0 行
        self.assertEqual(m["antd_data_with_measure"]["texts"], ["数据1一", "数据2二"])
        # 已知取舍：整行只有一个 td[colspan] 的「合计」行被排除（偏保守）→ 只剩普通数据行
        self.assertEqual(m["single_cell_colspan_total"]["count"], 1)
        self.assertEqual(m["single_cell_colspan_total"]["texts"], ["数据11"])
        self.assertEqual(m["single_cell_colspan_total"]["oldCount"], 2)


class InputValueContainsTest(unittest.TestCase):
    """v0.9.19 / #189 P0-3：无锚点新断言 inputValueContains（整页 .value，5s 自动等待）。"""

    def _plan(self, assertion, **case_over):
        return base_plan(assertion, **case_over)

    def test_vocab_and_lint_requires_expected(self):
        self.assertEqual(ASSERTS["inputValueContains"],
                         {"anchor": False, "expected": True, "pattern": False})
        self.assertEqual(rules_of(self._plan({"type": "inputValueContains",
                                              "expected": "京AA5599"})), [])
        for bad in ({"type": "inputValueContains"},
                    {"type": "inputValueContains", "expected": ""},
                    {"type": "inputValueContains", "expected": 5},
                    {"type": "inputValueContains", "expected": True}):
            with self.subTest(bad=bad):
                self.assertIn("assert.expected", [v["rule"] for v in rules_of(self._plan(bad))])

    def test_lint_rejects_anchor_id_scope(self):
        plan = self._plan({"type": "inputValueContains", "expected": "京AA5599",
                           "anchorId": "anchor-1"})
        rules = [v["rule"] for v in rules_of(plan)]
        self.assertIn("assert.inputValueContains", rules)
        self.assertIn("assert.nth", [v["rule"] for v in rules_of(self._plan(
            {"type": "inputValueContains", "expected": "京AA5599", "nth": 2}))])

    def test_node_renders_expect_poll(self):
        files = gen_node.plan_files(self._plan({"type": "inputValueContains",
                                                "expected": "京AA5599"}), FACTS, "// ev")
        spec = files[0]["content"]
        self.assertIn("expect.poll(", spec)
        self.assertIn("document.querySelectorAll('input, textarea, select')", spec)
        self.assertIn(".value", spec)
        self.assertIn("timeout: 5000", spec)

    def test_python_renders_wait_for_function(self):
        files = gen.plan_files(self._plan({"type": "inputValueContains",
                                           "expected": "京AA5599"}), FACTS)
        spec = files[0]["content"]
        self.assertIn("wait_for_function(", spec)
        self.assertIn('arg="京AA5599"', spec)
        self.assertIn("timeout=5000", spec)
        self.assertNotIn("expect.poll", spec)
        compile(spec, "gen_input_value.py", "exec")

    def test_failure_message_and_timeout(self):
        assertion = {"type": "inputValueContains", "expected": "京AA5599"}
        for spec in (gen.plan_files(self._plan(assertion), FACTS)[0]["content"],
                     gen_node.plan_files(self._plan(assertion), FACTS, "// ev")[0]["content"]):
            self.assertIn("inputValueContains 失败：5s 内页面没有任何 input/textarea/select "
                          "的 value 包含", spec)
            self.assertIn("京AA5599", spec)
            self.assertIn("5000", spec)
            self.assertNotIn("wait_for_timeout", spec)
            self.assertNotIn(".catch(", spec)

    def test_contains_semantics_unchanged(self):
        plan = self._plan([{"type": "contains", "expected": "订单列表"},
                           {"type": "notContains", "expected": "无权限"}])
        py = gen.plan_files(plan, FACTS)[0]["content"]
        self.assertIn('expect(page.locator("body")).to_contain_text("订单列表")', py)
        self.assertIn('expect(page.locator("body")).not_to_contain_text("无权限")', py)
        self.assertNotIn("querySelectorAll", py)
        node = gen_node.plan_files(plan, FACTS, "// ev")[0]["content"]
        self.assertIn("await expect(page.locator('body')).toContainText(\"订单列表\");", node)
        self.assertIn("await expect(page.locator('body')).not.toContainText(\"无权限\");", node)
        self.assertNotIn("querySelectorAll", node)
