"""S3 / D2：Query / Check 模型、12 种 legacy 断言映射与两栈共享渲染。"""
import dataclasses
import unittest
from unittest import mock

from aatpy.core import gen, gen_node, queries
from aatpy.core.errors import UnsupportedAssert
from aatpy.core.targets import (render_node, render_python, target_from_anchor,
                                with_nth)
from aatpy.core.vocab import ASSERTS

ANCHORS = {
    "a1": {"id": "a1", "locator": "getByRole('button', { name: '查询' })",
           "role": "button", "name": "查询"},
}

# legacy type → (Query.field, Query.op, Query.expected)
MAPPING = {
    "visible": ("state", "is_visible", None),
    "hidden": ("state", "is_hidden", None),
    "text": ("text", "equals", "查询"),
    "count": ("count", "equals", 1),
    "rowCount": ("rowCount", "equals", 1),
    "minRows": ("rowCount", "at_least", 1),
    "value": ("value", "equals", "v"),
    "url": ("url", "matches", "**/list.html"),
    "contains": ("bodyText", "contains", "订单列表"),
    "notContains": ("bodyText", "not_contains", "无权限"),
    "inputValueContains": ("inputValue", "contains", "京AA5599"),
    "custom": None,
}


def sample_assert(kind):
    """每种 legacy 断言的最小合法样例（映射只读 type/expected/pattern）。"""
    assertion = {"type": kind}
    if kind == "url":
        assertion["pattern"] = "**/list.html"
    elif kind in ("text", "contains", "notContains", "inputValueContains"):
        assertion["expected"] = {"text": "查询", "contains": "订单列表",
                                 "notContains": "无权限",
                                 "inputValueContains": "京AA5599"}[kind]
    elif kind in ("count", "rowCount", "minRows"):
        assertion["expected"] = 1
    elif kind == "value":
        assertion["expected"] = "v"
    if kind in ("visible", "hidden", "text", "value", "count", "rowCount"):
        assertion["anchorId"] = "a1"
    return assertion


# 带锚点的 6 种断言：旧生成器产物的逐字节 golden（无 nth / nth=2）。
# 这 6 种现在全部经 check_from_assert → queries.render_check_* 渲染；
# golden 来自 S3-E 之前的 gen.assert_code / gen_node.assert_code，别跟着实现改。
ANCHOR_KINDS = ("visible", "hidden", "text", "value", "count", "rowCount")
NTH_KINDS = ("visible", "hidden", "text", "value")

PY_ANCHOR_GOLDEN = {
    "visible": '    expect(page.get_by_role("button", name="查询")).to_be_visible()',
    "hidden": '    expect(page.get_by_role("button", name="查询")).to_be_hidden()',
    "text": '    expect(page.get_by_role("button", name="查询")).to_have_text("查询")',
    "value": '    expect(page.get_by_role("button", name="查询")).to_have_value("v")',
    "count": '    expect(page.get_by_role("button", name="查询")).to_have_count(1)',
    "rowCount": '    expect(page.get_by_role("button", name="查询")).to_have_count(1)',
}

NODE_ANCHOR_GOLDEN = {
    "visible": "  await expect(page.getByRole('button', { name: '查询' })).toBeVisible();",
    "hidden": "  await expect(page.getByRole('button', { name: '查询' })).toBeHidden();",
    "text": "  await expect(page.getByRole('button', { name: '查询' })).toHaveText(\"查询\");",
    "value": "  await expect(page.getByRole('button', { name: '查询' })).toHaveValue(\"v\");",
    "count": "  await expect(page.getByRole('button', { name: '查询' })).toHaveCount(1);",
    "rowCount": "  await expect(page.getByRole('row')).toHaveCount(1);",
}

PY_ANCHOR_NTH_GOLDEN = {
    "visible": '    expect(page.get_by_role("button", name="查询").nth(1)).to_be_visible()',
    "hidden": '    expect(page.get_by_role("button", name="查询").nth(1)).to_be_hidden()',
    "text": '    expect(page.get_by_role("button", name="查询").nth(1)).to_have_text("查询")',
    "value": '    expect(page.get_by_role("button", name="查询").nth(1)).to_have_value("v")',
}

NODE_ANCHOR_NTH_GOLDEN = {
    "visible": "  await expect(page.getByRole('button', { name: '查询' }).nth(1)).toBeVisible();",
    "hidden": "  await expect(page.getByRole('button', { name: '查询' }).nth(1)).toBeHidden();",
    "text": "  await expect(page.getByRole('button', { name: '查询' }).nth(1)).toHaveText(\"查询\");",
    "value": "  await expect(page.getByRole('button', { name: '查询' }).nth(1)).toHaveValue(\"v\");",
}


def assertion_with_nth(kind):
    """sample_assert 的副本加 nth=2（1-based）。"""
    assertion = dict(sample_assert(kind))
    assertion["nth"] = 2
    return assertion


def locator_for(nth, render):
    """Target（含 nth 的 with_nth）→ locator 表达式；与 gen/gen_node 的调用方式一致。"""
    target = target_from_anchor(ANCHORS["a1"])
    if nth is not None:
        target = with_nth(target, nth)
    return render(target)


def custom_assertion(language):
    snippet = ("expect(page.locator('#x')).toBeVisible();" if language == "js"
               else "expect(page.locator('#x')).to_be_visible()")
    return {"type": "custom", "language": language,
            "snippet": snippet}


class QueryModelTest(unittest.TestCase):
    def test_query_is_frozen_value_object(self):
        q = queries.Query("bodyText", "contains", "订单列表")
        self.assertEqual(q, queries.Query(field="bodyText", op="contains", expected="订单列表"))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            q.op = "equals"  # type: ignore[misc]

    def test_check_is_frozen(self):
        c = queries.Check("contains", queries.Query("bodyText", "contains", "x"))
        self.assertEqual(c.kind, "contains")
        self.assertEqual(c.query.field, "bodyText")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            c.kind = "text"  # type: ignore[misc]

    def test_custom_check_is_an_escape_without_query(self):
        c = queries.check_from_assert({"type": "custom", "snippet": "assert True"})
        self.assertEqual(c, queries.Check("custom", None))
        self.assertIsNone(c.query)


class CheckFromAssertMappingTest(unittest.TestCase):
    def test_mapping_covers_all_12_vocab_asserts(self):
        self.assertEqual(set(MAPPING), set(ASSERTS), "映射表与 vocab.ASSERTS 必须一一对应")
        self.assertEqual(len(MAPPING), 12)

    def test_every_legacy_assert_maps(self):
        for kind, spec in MAPPING.items():
            with self.subTest(kind=kind):
                check = queries.check_from_assert(sample_assert(kind))
                self.assertEqual(check.kind, kind)
                if spec is None:
                    self.assertIsNone(check.query)
                else:
                    field, op, expected = spec
                    self.assertEqual(check.query, queries.Query(field, op, expected))

    def test_url_matches_uses_pattern_then_expected(self):
        self.assertEqual(queries.check_from_assert(
            {"type": "url", "pattern": "/p/**"}).query.expected, "/p/**")
        self.assertEqual(queries.check_from_assert(
            {"type": "url", "expected": "/x"}), queries.Check(
                "url", queries.Query("url", "matches", "/x")))

    def test_unknown_type_raises(self):
        for assertion in ({"type": "nope"}, {}, {"type": "api"}):
            with self.subTest(assertion=assertion):
                with self.assertRaises(ValueError) as caught:
                    queries.check_from_assert(assertion)
                self.assertIn("未知断言类型", str(caught.exception))


class QuerySemanticsTest(unittest.TestCase):
    """contains/notContains 看 body 文本；inputValueContains 看整页 input.value。"""

    def test_contains_and_not_contains_are_body_text(self):
        contains = queries.check_from_assert({"type": "contains", "expected": "x"}).query
        not_contains = queries.check_from_assert({"type": "notContains", "expected": "x"}).query
        self.assertEqual((contains.field, contains.op), ("bodyText", "contains"))
        self.assertEqual((not_contains.field, not_contains.op), ("bodyText", "not_contains"))

    def test_input_value_contains_is_a_different_query(self):
        contains = queries.check_from_assert({"type": "contains", "expected": "x"}).query
        value = queries.check_from_assert(
            {"type": "inputValueContains", "expected": "x"}).query
        self.assertEqual((value.field, value.op), ("inputValue", "contains"))
        self.assertNotEqual(contains.field, value.field)
        self.assertEqual(contains.op, value.op)

    def test_rendered_python_uses_body_vs_wait_for_function(self):
        body = gen.assert_code({"type": "contains", "expected": "x"}, ANCHORS, "CASE-01")
        value = gen.assert_code(
            {"type": "inputValueContains", "expected": "x"}, ANCHORS, "CASE-01")
        self.assertIn('page.locator("body")', body)
        self.assertNotIn("querySelectorAll", body)
        self.assertIn("page.wait_for_function(", value)
        self.assertIn("querySelectorAll('input, textarea, select')", value)
        self.assertIn("inputValueContains 失败：5s", value)

    def test_rendered_node_uses_body_vs_evaluate(self):
        body = gen_node.assert_code({"type": "contains", "expected": "x"}, ANCHORS, "CASE-01")
        value = gen_node.assert_code(
            {"type": "inputValueContains", "expected": "x"}, ANCHORS, "CASE-01")
        self.assertIn("page.locator('body')", body)
        self.assertNotIn("querySelectorAll", body)
        self.assertIn("expect.poll(", value)
        self.assertIn("querySelectorAll('input, textarea, select')", value)
        self.assertIn("timeout: 5000", value)


class SharedRenderTest(unittest.TestCase):
    """无锚点 5 种：gen/gen_node 的 assert_code 与 queries.render_check_* 逐字同一份。"""

    def test_python_generators_use_shared_renderer(self):
        for kind in ("contains", "notContains", "inputValueContains", "url", "minRows"):
            with self.subTest(kind=kind):
                assertion = sample_assert(kind)
                check = queries.check_from_assert(assertion)
                rendered = queries.render_check_python(check, "CASE-01")
                self.assertIsNotNone(rendered)
                self.assertEqual(gen.assert_code(assertion, ANCHORS, "CASE-01"), rendered)

    def test_node_generators_use_shared_renderer(self):
        for kind in ("contains", "notContains", "inputValueContains", "url", "minRows"):
            with self.subTest(kind=kind):
                assertion = sample_assert(kind)
                check = queries.check_from_assert(assertion)
                rendered = queries.render_check_node(check, "CASE-01")
                self.assertIsNotNone(rendered)
                self.assertEqual(gen_node.assert_code(assertion, ANCHORS, "CASE-01"), rendered)

    def test_exact_legacy_strings_unchanged(self):
        self.assertEqual(
            gen.assert_code({"type": "contains", "expected": "订单列表"}, ANCHORS, "C"),
            '    expect(page.locator("body")).to_contain_text("订单列表")')
        self.assertEqual(
            gen.assert_code({"type": "notContains", "expected": "无权限"}, ANCHORS, "C"),
            '    expect(page.locator("body")).not_to_contain_text("无权限")')
        self.assertEqual(
            gen_node.assert_code({"type": "contains", "expected": "订单列表"}, ANCHORS, "C"),
            '  await expect(page.locator(\'body\')).toContainText("订单列表");')
        self.assertEqual(
            gen_node.assert_code({"type": "notContains", "expected": "无权限"}, ANCHORS, "C"),
            '  await expect(page.locator(\'body\')).not.toContainText("无权限");')
        self.assertEqual(
            gen.assert_code({"type": "minRows", "expected": 2}, ANCHORS, "C"),
            f'    expect(page.locator({gen.py_str(queries.MIN_ROWS_SELECTOR)}).nth(1)).to_be_visible()')
        self.assertEqual(
            gen_node.assert_code({"type": "minRows", "expected": 2}, ANCHORS, "C"),
            f"  await expect(page.locator('{queries.MIN_ROWS_SELECTOR}').nth(1)).toBeVisible();")

    def test_errors_keep_old_messages(self):
        with self.assertRaises(UnsupportedAssert) as caught:
            gen.assert_code({"type": "minRows", "expected": 0}, ANCHORS, "CASE-01")
        self.assertEqual(str(caught.exception), "minRows 断言的 expected 必须是 ≥1 的整数：CASE-01")
        with self.assertRaises(UnsupportedAssert) as caught:
            gen_node.assert_code({"type": "minRows", "expected": 0}, ANCHORS, "CASE-01")
        self.assertEqual(str(caught.exception),
                         "用例 CASE-01 的 minRows 断言的 expected 必须是 ≥1 的整数")
        with self.assertRaises(UnsupportedAssert) as caught:
            gen.assert_code({"type": "inputValueContains", "expected": ""}, ANCHORS, "CASE-01")
        self.assertEqual(str(caught.exception),
                         "CASE-01 的 inputValueContains 断言 expected 必须是非空字符串")
        with self.assertRaises(UnsupportedAssert) as caught:
            gen_node.assert_code({"type": "url"}, ANCHORS, "CASE-01")
        self.assertEqual(str(caught.exception), "用例 CASE-01 的 url 断言缺 pattern")

    def test_verify_markers_are_single_sourced(self):
        from aatpy.cli.commands import verify
        for kind in ("contains", "notContains", "inputValueContains", "url", "minRows"):
            assertion = sample_assert(kind)
            for text in (gen.assert_code(assertion, ANCHORS, "CASE-01"),
                         gen_node.assert_code(assertion, ANCHORS, "CASE-01")):
                with self.subTest(kind=kind, text=text.splitlines()[0]):
                    self.assertRegex(text, verify.EXPECT_RE)
        self.assertEqual(queries.EXPECT_MARKERS,
                         ("expect(", "expect.poll(", "wait_for_function("))
        self.assertEqual(verify.EXPECT_RE.pattern,
                         r"\bexpect\(|\bexpect\.poll\(|\bwait_for_function\(")


class AnchoredSharedRenderTest(unittest.TestCase):
    """带锚点 6 种：统一 renderer 与旧生成的 golden 逐字节一致（无 nth 与 nth=2）。"""

    def test_python_and_node_goldens_without_nth(self):
        for kind in ANCHOR_KINDS:
            with self.subTest(kind=kind):
                assertion = sample_assert(kind)
                check = queries.check_from_assert(assertion)
                self.assertEqual(gen.assert_code(assertion, ANCHORS, "CASE-01"),
                                 PY_ANCHOR_GOLDEN[kind])
                self.assertEqual(gen_node.assert_code(assertion, ANCHORS, "CASE-01"),
                                 NODE_ANCHOR_GOLDEN[kind])
                self.assertEqual(
                    queries.render_check_python(check, "CASE-01",
                                                locator_for(None, render_python)),
                    PY_ANCHOR_GOLDEN[kind])
                self.assertEqual(
                    queries.render_check_node(check, "CASE-01",
                                              locator_for(None, render_node)),
                    NODE_ANCHOR_GOLDEN[kind])

    def test_python_and_node_goldens_with_nth_2(self):
        for kind in NTH_KINDS:
            with self.subTest(kind=kind):
                assertion = assertion_with_nth(kind)
                check = queries.check_from_assert(assertion)
                self.assertEqual(gen.assert_code(assertion, ANCHORS, "CASE-01"),
                                 PY_ANCHOR_NTH_GOLDEN[kind])
                self.assertEqual(gen_node.assert_code(assertion, ANCHORS, "CASE-01"),
                                 NODE_ANCHOR_NTH_GOLDEN[kind])
                py = queries.render_check_python(
                    check, "CASE-01", locator_for(2, render_python))
                node = queries.render_check_node(
                    check, "CASE-01", locator_for(2, render_node))
                self.assertEqual(py, PY_ANCHOR_NTH_GOLDEN[kind])
                self.assertEqual(node, NODE_ANCHOR_NTH_GOLDEN[kind])
                # nth 1-based 只由 Target 应用一次：nth=2 → .nth(1)，不再乘/再加。
                for text in (py, node):
                    self.assertEqual(text.count(".nth(1)"), 1)
                    self.assertNotIn(".nth(0)", text)
                    self.assertNotIn(".nth(2)", text)

    def test_count_and_row_count_never_take_nth(self):
        for kind in ("count", "rowCount"):
            assertion = assertion_with_nth(kind)
            with self.subTest(kind=kind):
                with self.assertRaises(UnsupportedAssert):
                    gen.assert_code(assertion, ANCHORS, "CASE-01")
                with self.assertRaises(gen_node.GenError):
                    gen_node.assert_code(assertion, ANCHORS, "CASE-01")

    def test_anchor_locator_is_passed_through_not_rebuilt(self):
        # renderer 不解析 Target：把 locator 原样嵌入 => 同一 check 换 loc 输出跟着换。
        check = queries.check_from_assert(sample_assert("visible"))
        self.assertEqual(queries.render_check_python(check, "C", loc="LOC"),
                         "    expect(LOC).to_be_visible()")
        self.assertEqual(queries.render_check_node(check, "C", loc="LOC"),
                         "  await expect(LOC).toBeVisible();")

    def test_missing_locator_is_rejected_not_rendered_as_none(self):
        for kind in ("visible", "hidden", "text", "value", "count", "rowCount"):
            check = queries.check_from_assert(sample_assert(kind))
            with self.subTest(kind=kind):
                with self.assertRaises(UnsupportedAssert):
                    queries.render_check_python(check, "CASE-01")
        for kind in ("visible", "hidden", "text", "value", "count"):
            check = queries.check_from_assert(sample_assert(kind))
            with self.subTest(kind=kind, stack="node"):
                with self.assertRaises(UnsupportedAssert):
                    queries.render_check_node(check, "CASE-01")
        # Node rowCount 旧语义固定 page.getByRole('row')，不需要 loc。
        row_count = queries.check_from_assert(sample_assert("rowCount"))
        self.assertEqual(queries.render_check_node(row_count, "CASE-01"),
                         NODE_ANCHOR_GOLDEN["rowCount"])


class AllAssertsThroughCheckTest(unittest.TestCase):
    """12 种 legacy 断言（含 custom 逃生口）都先经 check_from_assert。"""

    def test_every_legacy_assert_calls_check_from_assert_in_both_generators(self):
        for kind in MAPPING:
            py_assertion = sample_assert(kind) if kind != "custom" else custom_assertion("python")
            node_assertion = (sample_assert(kind) if kind != "custom"
                              else custom_assertion("js"))
            with self.subTest(kind=kind):
                with mock.patch.object(gen, "check_from_assert",
                                       wraps=queries.check_from_assert) as spy:
                    gen.assert_code(py_assertion, ANCHORS, "CASE-01")
                self.assertEqual(spy.call_count, 1)
                with mock.patch.object(gen_node, "check_from_assert",
                                       wraps=queries.check_from_assert) as spy:
                    gen_node.assert_code(node_assertion, ANCHORS, "CASE-01")
                self.assertEqual(spy.call_count, 1)

    def test_custom_escape_hatch_is_still_verbatim(self):
        self.assertEqual(
            gen.assert_code(custom_assertion("python"), ANCHORS, "CASE-01"),
            "    # custom 断言（needsHumanReview）：原样来自 plan.assert.snippet\n"
            "    expect(page.locator('#x')).to_be_visible()")
        self.assertEqual(
            gen_node.assert_code(custom_assertion("js"), ANCHORS, "CASE-01"),
            "  // custom 断言（needsHumanReview）：原样来自 plan.assert.snippet\n"
            "  expect(page.locator('#x')).toBeVisible();")

    def test_verify_expect_re_recognizes_both_stacks_for_all_12(self):
        from aatpy.cli.commands import verify
        for kind in MAPPING:
            py_assertion = sample_assert(kind) if kind != "custom" else custom_assertion("python")
            node_assertion = (sample_assert(kind) if kind != "custom"
                              else custom_assertion("js"))
            with self.subTest(kind=kind):
                self.assertRegex(gen.assert_code(py_assertion, ANCHORS, "CASE-01"),
                                 verify.EXPECT_RE)
                self.assertRegex(gen_node.assert_code(node_assertion, ANCHORS, "CASE-01"),
                                 verify.EXPECT_RE)


class OldGoldenOutputsTest(unittest.TestCase):
    """旧 plan 生成的整份文件仍逐字节等于旧 golden（只走共享 Query 渲染）。"""

    def test_contains_plan_golden_unchanged(self):
        plan = {"feature": "p", "cases": [{
            "id": "CASE-01", "title": "t",
            "steps": [{"action": "goto", "value": "/"}],
            "assert": [{"type": "url", "pattern": "**/list.html"},
                       {"type": "contains", "expected": "订单列表"}]}]}
        py = next(f["content"] for f in gen.plan_files(plan, []) if f["path"].startswith("tests/"))
        ts = next(f["content"] for f in gen_node.plan_files(plan, [], "")
                  if f["path"].startswith("tests/"))
        self.assertIn('to_have_url(re.compile("^[a-z][a-z0-9+.-]*://[^/]+.*/list\\\\.html$"))', py)
        self.assertIn('toHaveURL(new RegExp("^.*/list\\\\.html$"))', ts)
        self.assertIn('expect(page.locator("body")).to_contain_text("订单列表")', py)
        self.assertIn("await expect(page.locator('body')).toContainText(\"订单列表\");", ts)


if __name__ == "__main__":
    unittest.main()
