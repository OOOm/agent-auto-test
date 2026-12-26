"""#186：plan 变量、custom step、凭据 lint warning（Node-only）。"""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aatpy.cli.commands import plan as plan_cmd
from aatpy.core import gen_node, plan_vars
from aatpy.core.errors import UnsupportedAssert
from aatpy.core.plan import credential_warnings, lint, plan_hash
from aatpy.core.vocab import ACTIONS

ROOT = Path(__file__).resolve().parents[1]
OTHER = "search paging boundary validation permission flow"

FACTS = [{"page": "index", "url": "http://x/", "anchors": [
    {"id": "anchor-1", "locator": "getByRole('button', { name: '查询' })",
     "role": "button", "name": "查询", "stability": "high"}]}]


def a_plan(steps, assertion=None, category="render"):
    return {"schemaVersion": 1, "feature": "变量测试",
            "notCovered": [{"what": OTHER, "reason": "本轮不测"}],
            "cases": [{"id": "CASE-01", "title": "可用", "priority": "P0",
                       "category": category, "steps": steps,
                       "assert": assertion or {"type": "url", "pattern": "**/"}}]}


def spec_of(plan, facts=FACTS):
    files = gen_node.plan_files(plan, facts, "// ev")
    return next(f["content"] for f in files if f["path"].startswith("tests/"))


class PlanVariableTest(unittest.TestCase):
    def test_env_is_rendered_as_expression_and_value_never_baked(self):
        plan = a_plan([{"action": "goto", "value": "${env:AAT_TEST_BASE_URL}/orders"}])
        with mock.patch.dict(os.environ, {"AAT_TEST_BASE_URL": "https://secret-host.invalid"}):
            spec = spec_of(plan)
        self.assertIn('process.env["AAT_TEST_BASE_URL"]', spec)
        self.assertIn('+ "/orders"', spec)
        self.assertNotIn("secret-host.invalid", spec)
        self.assertIn("缺少 plan 变量环境变量", spec)

    def test_workspace_uses_project_env_and_upload_path(self):
        plan = a_plan([
            {"action": "goto", "value": "/"},
            {"action": "upload", "anchorId": "anchor-1", "value": "${workspace}/fixtures/a.pdf"},
        ], {"type": "visible", "anchorId": "anchor-1"})
        spec = spec_of(plan)
        self.assertIn("process.env.AAT_WORKSPACE", spec)
        self.assertIn('"/fixtures/a.pdf"', spec)
        self.assertIn(".setInputFiles(", spec)

    def test_expected_variable_is_rendered_for_text_assertion(self):
        plan = a_plan([{"action": "goto", "value": "/"}],
                      {"type": "text", "anchorId": "anchor-1", "expected": "${env:AAT_EXPECTED}"})
        with mock.patch.dict(os.environ, {"AAT_EXPECTED": "secret-expected-value"}):
            spec = spec_of(plan)
        self.assertIn('toHaveText(', spec)
        self.assertIn('process.env["AAT_EXPECTED"]', spec)
        self.assertNotIn("secret-expected-value", spec)

    def test_variable_validation_and_lint_rule(self):
        self.assertEqual(plan_vars.variable_errors("${env:A_B1}/${workspace}/x"), [])
        for bad in ("${nope}", "${env:lower}", "${env:}", "${env:1X}", "${env:X", "x ${foo} y"):
            self.assertTrue(plan_vars.variable_errors(bad), bad)
        plan = a_plan([{"action": "goto", "value": "${env:lower}"}])
        rules = {v["rule"] for v in lint(plan, facts=FACTS)}
        self.assertIn("plan.variable", rules)

    def test_unsupported_variable_field_is_lint_error(self):
        plan = a_plan([{"action": "goto", "value": "/"}],
                      {"type": "url", "pattern": "${env:PAT}"})
        rules = {v["rule"] for v in lint(plan, facts=FACTS)}
        self.assertIn("plan.variable", rules)

    def test_old_plan_without_vars_keeps_literal_rendering(self):
        plan = a_plan([{"action": "goto", "value": "/orders"},
                       {"action": "fill", "anchorId": "anchor-1", "value": "查询"}],
                      {"type": "visible", "anchorId": "anchor-1"})
        spec = spec_of(plan)
        self.assertIn('await page.goto("/orders");', spec)
        self.assertIn('.fill("查询")', spec)
        self.assertEqual(gen_node.value_js("/orders", "CASE-01", "第 1 步"), '"/orders"')


class CustomStepTest(unittest.TestCase):
    def test_action_vocab_has_custom(self):
        self.assertIn("custom", ACTIONS)
        self.assertEqual(len(ACTIONS), 10)

    def test_custom_step_renders_snippet_and_step_failure_summary(self):
        plan = a_plan([
            {"action": "goto", "value": "/"},
            {"action": "custom", "language": "js", "needsHumanReview": True,
             "snippet": "const title = await page.title();\nif (!title) throw new Error('no title');"},
        ])
        spec = spec_of(plan)
        self.assertIn("const title = await page.title();", spec)
        self.assertIn("custom 步骤（needsHumanReview）", spec)
        self.assertIn("第 2 步（custom）失败", spec)
        self.assertIn('await shot(page, "CASE-01", 2, "完成：custom', spec)

    def test_custom_step_lint_requires_all_fields(self):
        base = {"action": "custom", "language": "js", "needsHumanReview": True,
                "snippet": "await page.click('body');"}
        plan = a_plan([base])
        rules = {v["rule"] for v in lint(plan, facts=FACTS)}
        self.assertNotIn("step.custom.language", rules)
        for field, value in (("language", "python"), ("language", None),
                             ("snippet", ""), ("needsHumanReview", False)):
            bad = dict(base)
            if value is None:
                bad.pop(field, None)
            else:
                bad[field] = value
            rs = {v["rule"] for v in lint(a_plan([bad]), facts=FACTS)}
            self.assertTrue(any(r.startswith("step.custom.") for r in rs), (field, value, rs))

    def test_custom_step_gen_rejects_invalid_direct_call(self):
        for over in ({"language": "python"}, {"snippet": ""}, {"needsHumanReview": False}):
            step = {"action": "custom", "language": "js", "needsHumanReview": True,
                    "snippet": "await page.click('body');"}
            step.update(over)
            with self.subTest(over=over):
                with self.assertRaises(UnsupportedAssert):
                    gen_node.plan_files(a_plan([step]), FACTS, "// ev")


class CredentialWarningTest(unittest.TestCase):
    def test_warns_without_echoing_secret_or_blocking(self):
        plan = a_plan([
            {"action": "goto", "value": "https://x.invalid/?token=SECRETTOKEN123&phone=13800138000"},
            {"action": "upload", "anchorId": "anchor-1", "value": "password=MyPassw0rd"},
            {"action": "custom", "language": "js", "needsHumanReview": True,
             "snippet": 'await page.setExtraHTTPHeaders({ Authorization: "Bearer SECRET4" });'},
        ])
        before = copy.deepcopy(plan)
        out = credential_warnings(plan)
        self.assertEqual(plan, before, "warning 函数必须是纯的（不改 plan / 不改 hash）")
        self.assertGreaterEqual(len(out), 3)
        self.assertTrue(all(w["rule"] == "plan.credential" for w in out))
        text = json.dumps(out, ensure_ascii=False)
        for secret in ("SECRETTOKEN123", "MyPassw0rd", "SECRET4"):
            self.assertNotIn(secret, text)
        self.assertIn("token", text)
        self.assertIn("password", text)
        self.assertIn("authorization", text)

    def test_negatives_and_placeholders_do_not_warn(self):
        for value in ("tokenCount=3", "passwordPolicy: strict", "account=alice",
                      "https://x.invalid/?token=${env:TOKEN}&phone=1",
                      "password=${env:PASSWORD}"):
            plan = a_plan([{"action": "goto", "value": value}])
            self.assertEqual(credential_warnings(plan), [], value)

    def test_plan_lint_returns_warnings_but_exit_zero_and_hash_unchanged(self):
        plan = a_plan([{"action": "goto", "value": "https://x.invalid/?token=SECRETTOKEN123"}])
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            out = plan_cmd.run({"root": root, "flags": {}, "sub": "lint"})
        self.assertEqual(out["exitCode"], 0, out)
        self.assertEqual(out["data"]["violations"], [])
        self.assertEqual(out["data"]["warnings"][0]["rule"], "plan.credential")
        self.assertEqual(plan_hash(plan), plan_hash(copy.deepcopy(plan)))


if __name__ == "__main__":
    unittest.main()
