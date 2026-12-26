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


    def test_rendered_node_uses_body_vs_evaluate(self):
        body = gen_node.assert_code({"type": "contains", "expected": "x"}, ANCHORS, "CASE-01")
        value = gen_node.assert_code(
            {"type": "inputValueContains", "expected": "x"}, ANCHORS, "CASE-01")
        self.assertIn("page.locator('body')", body)
        self.assertNotIn("querySelectorAll", body)
        self.assertIn("expect.poll(", value)
        self.assertIn("querySelectorAll('input, textarea, select')", value)
        self.assertIn("timeout: 5000", value)










if __name__ == "__main__":
    unittest.main()
