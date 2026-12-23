"""ADR-010 §4 B 切：统一 Target 解析器与 Node/Python 渲染的兼容测试。"""
import unittest

from aatpy.core import gen, gen_node
from aatpy.core.targets import (Target, render_do_selector, render_node, render_python,
                                target_from_anchor, target_from_locator, with_nth)

LOCATOR_FORMS = [
    ("getByRole('button', { name: '查询', exact: true })",
     'page.get_by_role("button", name="查询", exact=True)'),
    ("getByLabel('用户名')", 'page.get_by_label("用户名")'),
    ("getByPlaceholder('请输入')", 'page.get_by_placeholder("请输入")'),
    ("getByTestId('row')", 'page.get_by_test_id("row")'),
    ("getByText('订单列表')", 'page.get_by_text("订单列表")'),
    ("getByTitle('提示')", 'page.get_by_title("提示")'),
    ("getByAltText('头像')", 'page.get_by_alt_text("头像")'),
    ("locator('#submit')", 'page.locator("#submit")'),
    ("locator('table')", 'page.locator("table")'),
]

# 旧 gen.py / gen_node.py 的 anchor_expr 输出（改动前实跑记录）。B 切必须逐字节相同。
LEGACY_ANCHORS = [
    {"id": "role-exact", "locator": "getByRole('button', { name: '查询', exact: true })",
     "role": "button", "name": "查询", "exact": True},
    {"id": "role-noexact", "locator": "getByRole('button', { name: '登录' })",
     "role": "button", "name": "登录"},
    # role 在 → Python 只信结构化字段（忽略 locator 里的 name）；Node 旧版原样用 locator。
    {"id": "role-onlyfield", "locator": "getByRole('button', { name: '保存' })", "role": "button"},
    {"id": "role-loc-only", "locator": "getByRole('button', { name: '删除' })"},
    {"id": "role-bare", "locator": "getByRole('button')"},
    {"id": "label", "locator": "getByLabel('用户名')"},
    {"id": "placeholder", "locator": "getByPlaceholder('请输入')"},
    {"id": "testid", "locator": "getByTestId('row')"},
    {"id": "text", "locator": "getByText('订单列表')"},
    {"id": "title", "locator": "getByTitle('提示')"},
    {"id": "alt", "locator": "getByAltText('头像')"},
    {"id": "css-id", "locator": "locator('#submit')"},
    {"id": "css-tag", "locator": "locator('table')"},
    {"id": "double-quote", "locator": 'getByRole("button", { name: "查询" })'},
    {"id": "quote-in-name", "locator": "getByRole('button', { name: '说\"你好\"' })"},
    {"id": "exact-false-field", "locator": "getByRole('button', { name: '登录' })",
     "role": "button", "name": "登录", "exact": False},
]

LEGACY_PY = {
    "role-exact": 'page.get_by_role("button", name="查询", exact=True)',
    "role-noexact": 'page.get_by_role("button", name="登录")',
    "role-onlyfield": 'page.get_by_role("button")',
    "role-loc-only": 'page.get_by_role("button", name="删除")',
    "role-bare": 'page.get_by_role("button")',
    "label": 'page.get_by_label("用户名")',
    "placeholder": 'page.get_by_placeholder("请输入")',
    "testid": 'page.get_by_test_id("row")',
    "text": 'page.get_by_text("订单列表")',
    "title": 'page.get_by_title("提示")',
    "alt": 'page.get_by_alt_text("头像")',
    "css-id": 'page.locator("#submit")',
    "css-tag": 'page.locator("table")',
    "double-quote": 'page.get_by_role("button", name="查询")',
    "quote-in-name": 'page.get_by_role("button", name="说\\"你好\\"")',
    "exact-false-field": 'page.get_by_role("button", name="登录")',
}

LEGACY_TS = {
    "role-exact": "page.getByRole('button', { name: '查询', exact: true })",
    "role-noexact": "page.getByRole('button', { name: '登录' })",
    "role-onlyfield": "page.getByRole('button', { name: '保存' })",
    "role-loc-only": "page.getByRole('button', { name: '删除' })",
    "role-bare": "page.getByRole('button')",
    "label": "page.getByLabel('用户名')",
    "placeholder": "page.getByPlaceholder('请输入')",
    "testid": "page.getByTestId('row')",
    "text": "page.getByText('订单列表')",
    "title": "page.getByTitle('提示')",
    "alt": "page.getByAltText('头像')",
    "css-id": "page.locator('#submit')",
    "css-tag": "page.locator('table')",
    "double-quote": 'page.getByRole("button", { name: "查询" })',
    "quote-in-name": "page.getByRole('button', { name: '说\"你好\"' })",
    "exact-false-field": "page.getByRole('button', { name: '登录' })",
}


class LocatorFormsTest(unittest.TestCase):
    def test_all_locator_forms_render_node_and_python(self):
        for locator, want_py in LOCATOR_FORMS:
            with self.subTest(locator=locator):
                t = target_from_locator(locator)
                self.assertEqual(render_python(t), want_py)
                # Node 旧输出：facts locator 原样（补 page. 前缀）
                self.assertEqual(render_node(t), "page." + locator)

    def test_wrapper_delegates_to_target_render(self):
        for locator, want_py in LOCATOR_FORMS:
            with self.subTest(locator=locator):
                self.assertEqual(gen.js_locator_to_py(locator), want_py)
                self.assertEqual(gen.js_locator_to_py(locator),
                                 render_python(target_from_locator(locator)))

    def test_option_parsing_matches_old_js_locator_to_py(self):
        locator = "getByLabel('x', { name: 'y', exact: false })"
        self.assertEqual(render_python(target_from_locator(locator)),
                         'page.get_by_label("x", name="y", exact=False)')
        self.assertEqual(render_node(target_from_locator(locator)), "page." + locator)

    def test_unknown_locator_raises_value_error(self):
        for bad in ("frameLocator('iframe')", "loc('x')", "", "   "):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    target_from_locator(bad)

    def test_quote_and_cjk_escaping_matches_old_output(self):
        locator = "getByRole('button', { name: '说\"你好\"' })"
        self.assertEqual(render_python(target_from_locator(locator)),
                         'page.get_by_role("button", name="说\\"你好\\"")')
        self.assertEqual(render_node(target_from_locator(locator)), "page." + locator)


class AnchorTargetTest(unittest.TestCase):
    def test_role_name_exact_and_no_exact(self):
        a = {"id": "a1", "locator": "getByRole('button', { name: '查询', exact: true })",
             "role": "button", "name": "查询", "exact": True}
        t = target_from_anchor(a)
        self.assertEqual(render_node(t),
                         "page.getByRole('button', { name: '查询', exact: true })")
        self.assertEqual(render_python(t),
                         'page.get_by_role("button", name="查询", exact=True)')

        b = {"id": "a2", "locator": "getByRole('button', { name: '登录' })",
             "role": "button", "name": "登录"}
        t = target_from_anchor(b)
        self.assertEqual(render_node(t), "page.getByRole('button', { name: '登录' })")
        self.assertEqual(render_python(t), 'page.get_by_role("button", name="登录")')

    def test_role_only_without_locator_renders_both_stacks(self):
        t = target_from_anchor({"id": "a1", "role": "button"})
        self.assertEqual(render_node(t), "page.getByRole('button')")
        self.assertEqual(render_python(t), 'page.get_by_role("button")')

    def test_role_name_without_locator_renders_both_stacks(self):
        t = target_from_anchor({"id": "a1", "role": "button", "name": "查询", "exact": True})
        self.assertEqual(render_node(t),
                         "page.getByRole('button', { name: '查询', exact: true })")
        self.assertEqual(render_python(t),
                         'page.get_by_role("button", name="查询", exact=True)')

    def test_locator_only_anchor_renders(self):
        a = {"id": "a1", "locator": "getByLabel('用户名')"}
        t = target_from_anchor(a)
        self.assertEqual(render_node(t), "page.getByLabel('用户名')")
        self.assertEqual(render_python(t), 'page.get_by_label("用户名")')

    def test_legacy_role_field_precedence_is_kept(self):
        # 旧行为：Python 有 role 就只用 role 字段（即使 locator 里有 name）；
        # Node 旧版原样用 locator。B 切不改写这两个历史输出。
        a = {"id": "a1", "locator": "getByRole('button', { name: '保存' })", "role": "button"}
        t = target_from_anchor(a)
        self.assertEqual(render_python(t), 'page.get_by_role("button")')
        self.assertEqual(render_node(t), "page.getByRole('button', { name: '保存' })")

    def test_css_target(self):
        t = target_from_locator("locator('#submit')")
        self.assertEqual(render_python(t), 'page.locator("#submit")')
        self.assertEqual(render_node(t), "page.locator('#submit')")
        self.assertEqual(render_node(Target(kind="css", value="#submit")),
                         "page.locator('#submit')")

    def test_legacy_anchor_expr_goldens(self):
        for anchor in LEGACY_ANCHORS:
            with self.subTest(anchor=anchor["id"]):
                self.assertEqual(gen.anchor_expr(anchor), LEGACY_PY[anchor["id"]])
                self.assertEqual(gen_node.anchor_expr(anchor), LEGACY_TS[anchor["id"]])
                t = target_from_anchor(anchor)
                self.assertEqual(render_python(t), LEGACY_PY[anchor["id"]])
                self.assertEqual(render_node(t), LEGACY_TS[anchor["id"]])


class NthTargetTest(unittest.TestCase):
    def test_with_nth_renders_one_based_suffix(self):
        base = target_from_anchor({"role": "button", "name": "查询",
                                   "locator": "getByRole('button', { name: '查询' })"})
        t = with_nth(base, 2)
        self.assertEqual(render_node(base), "page.getByRole('button', { name: '查询' })")
        self.assertIsNone(base.nth)
        self.assertEqual(t.nth, 2)
        self.assertEqual(render_node(t), "page.getByRole('button', { name: '查询' }).nth(1)")
        self.assertEqual(render_python(t),
                         'page.get_by_role("button", name="查询").nth(1)')

    def test_target_from_anchor_accepts_nth(self):
        t = target_from_anchor({"locator": "locator('#submit')"}, nth=2)
        self.assertEqual(render_python(t), 'page.locator("#submit").nth(1)')
        self.assertEqual(render_node(t), "page.locator('#submit').nth(1)")

    def test_invalid_nth_raises(self):
        t = target_from_anchor({"role": "button"})
        for bad in (0, -1, True, "2", 1.5, None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    with_nth(t, bad)

    def test_do_selector_is_node_expression_without_page_prefix(self):
        for locator in ("locator('#submit')", "getByLabel('用户名')"):
            with self.subTest(locator=locator):
                t = with_nth(target_from_locator(locator), 2)
                self.assertEqual(render_do_selector(t),
                                 render_node(t)[len("page."):])


MIXED_FACTS = [{
    "page": "index", "url": "http://x/index.html",
    "anchors": [
        {"id": "anchor-1", "locator": "getByRole('button', { name: '查询', exact: true })",
         "role": "button", "name": "查询", "exact": True, "stability": "high"},
        {"id": "anchor-2", "locator": "getByLabel('用户名')", "stability": "high"},
        {"id": "anchor-3", "locator": "locator('#submit')", "stability": "high"},
        {"id": "anchor-4", "locator": "getByText('订单列表')", "stability": "high"},
        {"id": "anchor-5", "locator": "getByRole('button', { name: '保存' })",
         "role": "button", "stability": "high"},
    ],
}]

MIXED_PLAN = {
    "schemaVersion": 1, "feature": "targets 兼容",
    "cases": [
        {"id": "CASE-01", "title": "role 与 label", "priority": "P0", "page": "index",
         "steps": [{"action": "click", "anchorId": "anchor-1", "nth": 2}],
         "assert": [{"type": "visible", "anchorId": "anchor-2"},
                    {"type": "visible", "anchorId": "anchor-4"}]},
        {"id": "CASE-02", "title": "css 与结构化优先", "priority": "P0", "page": "index",
         "steps": [{"action": "fill", "anchorId": "anchor-3", "value": "v"}],
         "assert": {"type": "text", "anchorId": "anchor-5", "expected": "保存"}},
    ],
}

MIXED_PY_GOLDEN = "# 由 aat gen 生成 —— 不要手改。改了 aat verify 会报「与 plan 不一致」。\nimport re\nimport pytest\nfrom playwright.sync_api import expect\nfrom support.evidence import shot\n\nFEATURE = \"targets 兼容\"\n\ndef test_case_01_role_label(page):\n    \"\"\"role 与 label\"\"\"\n    try:\n        page.get_by_role(\"button\", name=\"查询\", exact=True).nth(1).click()\n        shot(page, \"CASE-01\", 1, \"完成：click anchor-1\")\n        shot(page, \"CASE-01\", 99, \"断言前：visible+visible\")\n        expect(page.get_by_label(\"用户名\")).to_be_visible()\n        expect(page.get_by_text(\"订单列表\")).to_be_visible()\n        shot(page, \"CASE-01\", 101, \"断言后：全部断言通过\")\n    except Exception:\n        shot(page, \"CASE-01\", 100, \"失败\")\n        raise\n\n\ndef test_case_02_css(page):\n    \"\"\"css 与结构化优先\"\"\"\n    try:\n        page.locator(\"#submit\").fill(\"v\")\n        shot(page, \"CASE-02\", 1, \"完成：fill anchor-3\")\n        shot(page, \"CASE-02\", 99, \"断言前：text\")\n        expect(page.get_by_role(\"button\")).to_have_text(\"保存\")\n        shot(page, \"CASE-02\", 101, \"断言后：全部断言通过\")\n    except Exception:\n        shot(page, \"CASE-02\", 100, \"失败\")\n        raise\n"

MIXED_TS_GOLDEN = "// 由 aatpy gen 生成（Node 执行器）—— 不要手改。改了 verify 会报“与 plan 不一致”。\nimport { test, expect, shot } from '../support/evidence';\n\ntest(\"CASE-01 role 与 label\", async ({ page }) => {\n  try {\n    await page.getByRole('button', { name: '查询', exact: true }).nth(1).click();\n    await shot(page, \"CASE-01\", 1, \"完成：click anchor-1\");\n    await shot(page, \"CASE-01\", 99, \"断言前：visible+visible\");\n    await expect(page.getByLabel('用户名')).toBeVisible();\n    await expect(page.getByText('订单列表')).toBeVisible();\n    await shot(page, \"CASE-01\", 101, \"断言后：全部断言通过\");\n  } catch (e) {\n    await shot(page, \"CASE-01\", 100, \"失败\");\n    throw e;\n  }\n});\n\ntest(\"CASE-02 css 与结构化优先\", async ({ page }) => {\n  try {\n    await page.locator('#submit').fill(\"v\");\n    await shot(page, \"CASE-02\", 1, \"完成：fill anchor-3\");\n    await shot(page, \"CASE-02\", 99, \"断言前：text\");\n    await expect(page.getByRole('button', { name: '保存' })).toHaveText(\"保存\");\n    await shot(page, \"CASE-02\", 101, \"断言后：全部断言通过\");\n  } catch (e) {\n    await shot(page, \"CASE-02\", 100, \"失败\");\n    throw e;\n  }\n});\n"


class LegacyPlanGoldenTest(unittest.TestCase):
    def _pick(self, files):
        return next(f["content"] for f in files if f["path"].startswith("tests/"))

    def test_python_plan_files_byte_identical(self):
        self.assertEqual(self._pick(gen.plan_files(MIXED_PLAN, MIXED_FACTS)), MIXED_PY_GOLDEN)

    def test_node_plan_files_byte_identical(self):
        self.assertEqual(
            self._pick(gen_node.plan_files(MIXED_PLAN, MIXED_FACTS, "// ev")), MIXED_TS_GOLDEN)


if __name__ == "__main__":
    unittest.main()
