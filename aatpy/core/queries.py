"""统一 Query / Check 模型（ADR-010 §2.2 / §4 D 切）。

旧 plan 的 `assert.type` 仍是唯一用户 surface；内部把它映射成不可变的
`Check(kind, Query(field, op, expected))`，两套生成器共享同一份 Query 语义：

| legacy type | Query.field | Query.op | 说明 |
|---|---|---|---|
| visible | state | is_visible | 需要 Target；nth 可修饰 |
| hidden | state | is_hidden | 需要 Target；nth 可修饰 |
| text | text | equals | 元素文字 |
| value | value | equals | input.value |
| count | count | equals | 整组计数，不带 nth |
| rowCount | rowCount | equals | 整组计数，不带 nth |
| minRows | rowCount | at_least | 既有 `MIN_ROWS_SELECTOR` 语义 |
| url | url | matches | page.url 匹配 |
| contains | bodyText | contains | `locator('body')` 文本（**不看 input.value**） |
| notContains | bodyText | not_contains | 同上，取反 |
| inputValueContains | inputValue | contains | 整页 input/textarea/select 的 DOM `.value`（固定 5s） |
| custom | — | — | 逃生口，原样保留（由生成器各自处理语言/snippet） |

除 custom 逃生口外，11 种断言的 Python/Node 代码片段都由本模块的
`render_check_python` / `render_check_node` 统一渲染。带锚点的 6 种
（visible/hidden/text/value/count/rowCount）由调用方把 Target + nth 渲染成
`loc` 后传入（`loc` 是 locator 表达式，本模块不重复应用 nth）；无锚点的 5 种
（contains / notContains / inputValueContains / url / minRows）不需要 `loc`。
旧生成物要求逐字节不变，因此这里保留历史字符串/缩进/错误文案——
例如 Node 的 rowCount 历史上固定用 `page.getByRole('row')`，Python 的
rowCount 历史上用 locator，两者都原样保留。

`verify.EXPECT_RE` 的「是否含断言」标记也来自本模块的 `EXPECT_MARKERS`：断言
渲染产物只应包含这里登记的几个标记，不再散落多份硬编码正则。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from aatpy.core.errors import UnsupportedAssert
from aatpy.core.plan_vars import JsExpr

# 无锚点断言的共享常量（gen.py / gen_node.py 仍 re-export，旧 import 不变）
MIN_ROWS_SELECTOR = (
    "table tbody tr"
    ":not(.ant-table-placeholder)"
    ":not(.ant-table-measure-row)"
    ":not(.el-table__empty-row)"
    ":not(.v-data-table__empty-wrapper)"
    ":not(:has(td[colspan]:only-child))"
)

INPUT_VALUE_TIMEOUT_MS = 5000
INPUT_VALUE_JS = ("(exp) => Array.from(document.querySelectorAll('input, textarea, select'))"
                  ".some((el) => ((el.value || '').includes(exp)))")

# verify 用来判断「用例里有没有断言」的生成物标记（两栈生成器的产出一致）
EXPECT_MARKERS = ("expect(", "expect.poll(", "wait_for_function(")


@dataclass(frozen=True)
class Query:
    """一次求值：对 field 做 op，拿 expected 比较。"""

    field: str
    op: str
    expected: object = None


@dataclass(frozen=True)
class Check:
    """legacy assert.type → Query 的兼容映射；custom 没有 Query（逃生口）。"""

    kind: str
    query: Query | None = None


# legacy type → (field, op) 的单一映射表；expected 从旧断言的 pattern / expected 取。
_QUERY_SPECS = {
    "visible": ("state", "is_visible"),
    "hidden": ("state", "is_hidden"),
    "text": ("text", "equals"),
    "value": ("value", "equals"),
    "count": ("count", "equals"),
    "rowCount": ("rowCount", "equals"),
    "minRows": ("rowCount", "at_least"),
    "url": ("url", "matches"),
    "contains": ("bodyText", "contains"),
    "notContains": ("bodyText", "not_contains"),
    "inputValueContains": ("inputValue", "contains"),
}


def check_from_assert(assertion: dict) -> Check:
    """legacy 断言 dict → 不可变 Check（纯映射；覆盖 vocab.ASSERTS 的 12 种）。

    custom 保留为逃生口（`Check("custom")`）；未知 type 抛 ValueError（与旧
    `gen.assert_code` 的未知断言错误同一文案）。
    """
    kind = assertion.get("type")
    if kind == "custom":
        return Check("custom")
    spec = _QUERY_SPECS.get(kind)
    if spec is None:
        raise ValueError(f"未知断言类型：{kind}")
    field, op = spec
    if kind == "url":
        expected = assertion.get("pattern") or assertion.get("expected")
    else:
        expected = assertion.get("expected")
    return Check(kind, Query(field, op, expected))


def _py_str(value) -> str:
    """与 gen.py 的 py_str 逐字同形。"""
    return json.dumps(str(value), ensure_ascii=False)


def _js_str(value) -> str:
    """与 gen_node.py 的 js_str 逐字同形；JsExpr 是已渲染的变量表达式，原样输出。"""
    if isinstance(value, JsExpr):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def glob_to_regex(pattern: str) -> str:
    """Python 栈 url.matches：与旧 gen.glob_to_regex 同语义（相对于 origin 放宽）。"""
    p = str(pattern or "")
    if p.startswith("re:"):
        return p[3:]
    esc = re.sub(r"([.+?^${}()|\[\]\\])", r"\\\1", p).replace("**", "\u0000").replace("*", "[^/]*").replace("\u0000", ".*")
    if p.startswith("http://") or p.startswith("https://"):
        return f"^{esc}$"
    return f"^[a-z][a-z0-9+.-]*://[^/]+{esc}$"


def glob_to_regex_node(pattern: str) -> str:
    """Node 栈 url.matches：与旧 gen_node._glob_to_regex 同语义。"""
    if pattern.startswith("re:"):
        return pattern[3:]
    if re.search(r"[*?]", pattern) and not pattern.startswith("^"):
        escaped = re.escape(pattern).replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", ".")
        return f"^{escaped}$"
    return re.escape(pattern)


def _render_min_rows_python(check: Check, case_id: str) -> str:
    n = check.query.expected
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise UnsupportedAssert(f"minRows 断言的 expected 必须是 ≥1 的整数：{case_id}",
                                fix='写数字，如 {"type":"minRows","expected":1}')
    return f'    expect(page.locator({_py_str(MIN_ROWS_SELECTOR)}).nth({n - 1})).to_be_visible()'


def _render_min_rows_node(check: Check, case_id: str) -> str:
    n = check.query.expected
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise UnsupportedAssert(f"用例 {case_id} 的 minRows 断言的 expected 必须是 ≥1 的整数",
                                fix='写数字，如 {"type":"minRows","expected":1}')
    return f"  await expect(page.locator('{MIN_ROWS_SELECTOR}').nth({n - 1})).toBeVisible();"


def _render_input_value_python(check: Check, case_id: str) -> str:
    exp = check.query.expected
    if not isinstance(exp, str) or exp == "":
        raise UnsupportedAssert(
            f"{case_id} 的 inputValueContains 断言 expected 必须是非空字符串",
            fix='写一个非空字符串，如 "京AA5599"')
    message = (f"inputValueContains 失败：5s 内页面没有任何 input/textarea/select "
               f"的 value 包含 \"{exp}\"")
    return ("    try:\n"
            f"        page.wait_for_function({_py_str(INPUT_VALUE_JS)},\n"
            f"                              arg={_py_str(exp)}, timeout={INPUT_VALUE_TIMEOUT_MS})\n"
            "    except Exception:\n"
            f"        raise AssertionError({_py_str(message)})")


def _render_input_value_node(check: Check, case_id: str) -> str:
    exp = check.query.expected
    if not isinstance(exp, str) or exp == "":
        raise UnsupportedAssert(
            f"用例 {case_id} 的 inputValueContains 断言 expected 必须是非空字符串",
            fix='写一个非空字符串，如 "京AA5599"')
    message = (f"inputValueContains 失败：5s 内页面没有任何 input/textarea/select "
               f"的 value 包含 \"{exp}\"")
    return ("  try {\n"
            "    await expect.poll(async () => page.evaluate((exp: string) => "
            "Array.from(document.querySelectorAll('input, textarea, select'))"
            ".some((el) => ((el as HTMLInputElement).value || '').includes(exp)), "
            f"{_js_str(exp)}), {{ timeout: {INPUT_VALUE_TIMEOUT_MS} }}).toBe(true);\n"
            "  } catch (e) {\n"
            f"    throw new Error({_js_str(message)});\n"
            "  }")


# 带锚点的 6 种断言：渲染需要调用方把 Target（含 nth）渲染成 locator 表达式。
_LOCATOR_KINDS = ("visible", "hidden", "text", "value", "count", "rowCount")


def _locator_for(check: Check, loc: str | None, case_id: str) -> str:
    """取调用方传入的 locator 表达式；缺了直接报错（不能静默生成 expect(None)）。"""
    if loc is None:
        raise UnsupportedAssert(f"{case_id} 的 {check.kind} 断言缺少 locator 表达式")
    return loc


def _render_locator_python(check: Check, case_id: str, loc: str | None) -> str:
    """visible/hidden/text/value/count/rowCount 的旧 Python 字符串（逐字节保留）。"""
    q = check.query
    loc = _locator_for(check, loc, case_id)
    if check.kind == "visible":
        return f"    expect({loc}).to_be_visible()"
    if check.kind == "hidden":
        return f"    expect({loc}).to_be_hidden()"
    if check.kind == "text":
        return f"    expect({loc}).to_have_text({_py_str(q.expected)})"
    if check.kind == "value":
        return f"    expect({loc}).to_have_value({_py_str(q.expected)})"
    # count / rowCount：整体计数（Python 历史上两者都用锚点 locator）。
    return f"    expect({loc}).to_have_count({int(q.expected or 0)})"


def _render_locator_node(check: Check, case_id: str, loc: str | None) -> str:
    """visible/hidden/text/value/count/rowCount 的旧 Node 字符串（逐字节保留）。"""
    q = check.query
    if check.kind == "rowCount":
        # 旧 Node 生成器的 rowCount 固定数角色 row，忽略锚点（历史语义，别改）。
        return f"  await expect(page.getByRole('row')).toHaveCount({int(q.expected or 0)});"
    loc = _locator_for(check, loc, case_id)
    if check.kind == "visible":
        return f"  await expect({loc}).toBeVisible();"
    if check.kind == "hidden":
        return f"  await expect({loc}).toBeHidden();"
    if check.kind == "text":
        return f"  await expect({loc}).toHaveText({_js_str(q.expected)});"
    if check.kind == "value":
        return f"  await expect({loc}).toHaveValue({_js_str(q.expected)});"
    return f"  await expect({loc}).toHaveCount({int(q.expected or 0)});"


def render_check_python(check: Check, case_id: str = "", loc: str | None = None) -> str | None:
    """渲染断言的 Python 片段；custom 逃生口返回 None。

    覆盖除了 custom 外的 11 种：带锚点 6 种用调用方传入的 loc（Target 已含 nth）；
    无锚点 5 种（contains/notContains/inputValueContains/url/minRows）忽略 loc。
    """
    q = check.query
    if q is None:
        return None
    if check.kind in _LOCATOR_KINDS:
        return _render_locator_python(check, case_id, loc)
    if check.kind in ("contains", "notContains"):
        neg = "" if q.op == "contains" else "not_"
        return f'    expect(page.locator("body")).{neg}to_contain_text({_py_str(q.expected)})'
    if check.kind == "inputValueContains":
        return _render_input_value_python(check, case_id)
    if check.kind == "url":
        return f"    expect(page).to_have_url(re.compile({_py_str(glob_to_regex(q.expected))}))"
    if check.kind == "minRows":
        return _render_min_rows_python(check, case_id)
    return None


def render_check_node(check: Check, case_id: str = "", loc: str | None = None) -> str | None:
    """渲染断言的 Node 片段；custom 逃生口返回 None。

    覆盖除了 custom 外的 11 种：带锚点 6 种用调用方传入的 loc（Target 已含 nth）；
    无锚点 5 种忽略 loc。rowCount 的 Node 旧语义固定用 page.getByRole('row')。
    """
    q = check.query
    if q is None:
        return None
    if check.kind in _LOCATOR_KINDS:
        return _render_locator_node(check, case_id, loc)
    if check.kind in ("contains", "notContains"):
        neg = "" if q.op == "contains" else "not."
        return f"  await expect(page.locator('body')).{neg}toContainText({_js_str(q.expected)});"
    if check.kind == "inputValueContains":
        return _render_input_value_node(check, case_id)
    if check.kind == "url":
        pattern = q.expected
        if not pattern:
            raise UnsupportedAssert(f"用例 {case_id} 的 url 断言缺 pattern")
        return f"  await expect(page).toHaveURL(new RegExp({_js_str(glob_to_regex_node(str(pattern)))}));"
    if check.kind == "minRows":
        return _render_min_rows_node(check, case_id)
    return None
