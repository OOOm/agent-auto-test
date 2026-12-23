"""统一 Target 模型与三个渲染器（ADR-010 §2.1 / §4 B 切）。

facts 的 anchor 字段与 JS locator 字符串只在这里解析一次；gen.py / gen_node.py
拿到的都是同一个 Target，不再各自用正则反解 locator。旧生成物要求逐字节不变，
所以 Target 保留 facts 原始 locator 文本，render_node 优先原样使用它（Node 版
历史行为）；Python 则沿用 anchor 的 role/name/exact 优先规则。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace

# 顺序与旧 js_locator_to_py 的尝试顺序一致（getBy* 函数名互不冲突，保持稳定）。
_LOCATOR_FUNCTIONS = [
    ("getByRole", "role", "get_by_role"),
    ("getByLabel", "label", "get_by_label"),
    ("getByText", "text", "get_by_text"),
    ("getByPlaceholder", "placeholder", "get_by_placeholder"),
    ("getByTestId", "testid", "get_by_test_id"),
    ("getByTitle", "title", "get_by_title"),
    ("getByAltText", "altText", "get_by_alt_text"),
]
_PY_FN = {kind: fn for _, kind, fn in _LOCATOR_FUNCTIONS}
_JS_FN = {kind: js for js, kind, _ in _LOCATOR_FUNCTIONS}


@dataclass(frozen=True)
class Target:
    """一个定位目标（字段是内部模型，不是用户可见 surface）。

    - kind: role / label / placeholder / testid / text / title / altText / css
    - value: label/placeholder/testid/text/title/altText 的参数，或 css 选择器
    - role/name/exact: getByRole 的语义（name/exact 也保留旧解析器对其它
      getBy* 的可选参数解析，保证 js_locator_to_py 兼容输出）
    - locator: facts 的原始 locator 文本（不含 ``page.`` 前缀）；仅用于 Node
      旧生成物逐字节兼容（render_node 优先原样使用）
    - nth: 1-based；缺省 None 表示不渲染 .nth(...)
    """

    kind: str
    value: str | None = None
    role: str | None = None
    name: str | None = None
    exact: bool | None = None
    locator: str | None = None
    nth: int | None = None


def _py_str(value) -> str:
    """Python 字符串字面量：与旧 gen.py 的 py_str 完全同形。"""
    return json.dumps(str(value), ensure_ascii=False)


def _js_quote(value) -> str:
    """单引号 JS 字符串（Node 侧新渲染用；原始 locator 仍优先原样输出）。"""
    text = str(value)
    text = (text.replace("\\", "\\\\").replace("'", "\\'")
            .replace("\n", "\\n").replace("\r", "\\r")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))
    return f"'{text}'"


def _parse_options(opts: str | None) -> tuple[str | None, bool | None]:
    """解析旧 js_locator_to_py 认识的两个 option：name 与 exact。"""
    name = None
    exact = None
    if opts:
        m = re.search(r"name:\s*(['\"])(.*?)\1", opts)
        if m:
            name = m.group(2)
        m = re.search(r"exact:\s*(true|false)", opts)
        if m:
            exact = m.group(1) == "true"
    return name, exact


def target_from_locator(locator: str) -> Target:
    """把 facts 的 JS locator 形式解析成 Target；解析不了抛 ValueError。

    保留旧 js_locator_to_py 的宽严度与错误文案：只接受 facts 实际产生的
    getByRole/getByLabel/getByPlaceholder/getByTestId/getByText/getByTitle/
    getByAltText/locator 形式。
    """
    src = str(locator or "").strip()
    for js_fn, kind, _ in _LOCATOR_FUNCTIONS:
        m = re.fullmatch(
            rf"{js_fn}\(\s*(['\"])(.*?)\1\s*(?:,\s*\{{(.*)\}}\s*)?\)", src)
        if not m:
            continue
        arg, opts = m.group(2), m.group(3)
        name, exact = _parse_options(opts)
        if kind == "role":
            return Target(kind="role", role=arg, name=name, exact=exact, locator=src)
        return Target(kind=kind, value=arg, name=name, exact=exact, locator=src)

    m = re.fullmatch(r"locator\(\s*(['\"])(.*?)\1\s*\)", src)
    if m:
        return Target(kind="css", value=m.group(2), locator=src)

    raise ValueError(f"无法转换 locator：{src}")


def _valid_nth(n) -> bool:
    return isinstance(n, int) and not isinstance(n, bool) and n >= 1


def with_nth(t: Target, n: int) -> Target:
    """返回带 1-based nth 的 Target；渲染成 .nth(n-1)。"""
    if not _valid_nth(n):
        raise ValueError(f"nth 必须是 ≥1 的整数（1-based）：{n!r}")
    return replace(t, nth=n)


def target_from_anchor(anchor: dict, nth: int | None = None) -> Target:
    """anchor dict → Target，兼容 Python 既有优先级：role/name/exact 先，否则 locator。

    - 只有 role/name 没有 locator：也能用（Node 以前会报没有 locator；现在从同一
      Target 渲染 getByRole 表达式）。
    - role 存在时 Python 旧行为只看结构化字段、不看 locator（locator 仍留下供
      render_node 做旧输出逐字节兼容）。
    """
    role = anchor.get("role")
    name = anchor.get("name")
    exact = anchor.get("exact")
    src = str(anchor.get("locator") or "").strip()

    if role:
        t = Target(
            kind="role",
            role=str(role),
            name=str(name) if name else None,
            # 旧 Python 只在有 name 且 exact truthy 时生成 exact=True；
            # 其它情况（包括 exact=False）不生成 exact 参数。
            exact=True if (name and exact) else None,
            locator=src or None,
        )
    else:
        # Node 旧版允许 facts locator 带 `page.` 前缀；Python 旧解析器不接受。
        # target_from_locator 保持旧 Python 的严格入口，这里单独剥前缀兼容 Node，
        # 渲染 Python 时用的仍是去掉前缀后的 matcher。
        if src.startswith("page."):
            t = replace(target_from_locator(src[len("page."):]), locator=src)
        else:
            t = target_from_locator(src)

    if nth is not None:
        t = with_nth(t, nth)
    return t


def _render_python_base(t: Target) -> str:
    if t.kind == "role":
        extra = ""
        if t.name:
            extra += f", name={_py_str(t.name)}"
        if t.exact is not None:
            extra += f", exact={'True' if t.exact else 'False'}"
        return f"page.get_by_role({_py_str(t.role or '')}{extra})"

    if t.kind == "css":
        return f"page.locator({_py_str(t.value or '')})"

    fn = _PY_FN.get(t.kind)
    if fn is None:
        raise ValueError(f"未知 Target kind：{t.kind}")
    args = _py_str(t.value or "")
    if t.name:
        args += f", name={_py_str(t.name)}"
    if t.exact is not None:
        args += f", exact={'True' if t.exact else 'False'}"
    return f"page.{fn}({args})"


def _node_options(t: Target) -> str:
    parts = []
    if t.name:
        parts.append(f"name: {_js_quote(t.name)}")
    if t.exact is not None:
        parts.append(f"exact: {'true' if t.exact else 'false'}")
    return f", {{ {', '.join(parts)} }}" if parts else ""


def _render_node_canonical(t: Target) -> str:
    if t.kind == "role":
        return f"page.getByRole({_js_quote(t.role or '')}{_node_options(t)})"

    if t.kind == "css":
        return f"page.locator({_js_quote(t.value or '')})"

    fn = _JS_FN.get(t.kind)
    if fn is None:
        raise ValueError(f"未知 Target kind：{t.kind}")
    return f"page.{fn}({_js_quote(t.value or '')}{_node_options(t)})"


def _nth_suffix(t: Target) -> str:
    if t.nth is None:
        return ""
    if not _valid_nth(t.nth):
        raise ValueError(f"nth 必须是 ≥1 的整数（1-based）：{t.nth!r}")
    return f".nth({t.nth - 1})"


def render_python(t: Target) -> str:
    """Target → pytest Playwright 表达式。"""
    return _render_python_base(t) + _nth_suffix(t)


def render_node(t: Target) -> str:
    """Target → Playwright TS 表达式。

    facts 原始 locator 存在时原样输出（旧 gen_node 行为，逐字节兼容）；否则
    从 matcher 结构化渲染（例如只有 role/name 的 anchor）。
    """
    if t.locator:
        src = t.locator.strip()
        base = src if src.startswith("page.") else f"page.{src}"
    else:
        base = _render_node_canonical(t)
    return base + _nth_suffix(t)


def render_do_selector(t: Target) -> str:
    """do（下一轮 C 切）预留的最小定位表达式：render_node 去掉 `page.` 前缀。

    本轮不接 do、不改任何 do 行为；C 切再把 --selector/--nth 映射到 Target
    并调用本函数。返回字符串含 nth 后缀（若有）。
    """
    expr = render_node(t)
    return expr[len("page."):] if expr.startswith("page.") else expr


def render_do(t: Target, *, var: str | None = None, visible: bool = False) -> str:
    """Target → do run-code 里的 Playwright JS locator 表达式（含 ``page.`` 前缀）。

    C 切：do 的 click/fill（文字 / placeholder / --selector / --nth）都从这里生成
    定位表达式，不再由 do.py 自己拼 ``getByText(...)`` / ``getByPlaceholder(...)``
    / ``locator(...)``。

    - ``var``：用 JS 变量名（如 ``want`` / ``label`` / ``sel``）代替字面量参数。
      do 保留 ``const want = ...`` 等变量与既有 candidate/info/error 逻辑；值走
      变量名与直接内联只是同一表达式的两种写法。
    - ``visible``：追加 ``.filter({ visible: true })``（do click 的可见优先候选）。
    - ``nth``：使用 Target.nth（1-based），与 render_node 共用 ``_nth_suffix``。
      先 nth 再 visible（当前 do 没有同时使用两者的路径）。
    - ``var is None`` 且 Target 带 facts 原始 locator 时，沿用 render_node 的原样
      输出（与 B 切 Node 兼容规则一致）；do 自己构造的 Target 不带 locator。

    旧生成物不受影响：这是新增入口，不改 render_node / gen / gen_node 的输出。
    """
    if var is None and t.locator:
        expr = render_node(t)
        if visible:
            expr += ".filter({ visible: true })"
        return expr

    if t.kind == "role":
        arg = var if var is not None else _js_quote(t.role or "")
        base = f"page.getByRole({arg}{_node_options(t)})"
    elif t.kind == "css":
        arg = var if var is not None else _js_quote(t.value or "")
        base = f"page.locator({arg})"
    else:
        fn = _JS_FN.get(t.kind)
        if fn is None:
            raise ValueError(f"未知 Target kind：{t.kind}")
        arg = var if var is not None else _js_quote(t.value or "")
        base = f"page.{fn}({arg}{_node_options(t)})"
    expr = base + _nth_suffix(t)
    if visible:
        expr += ".filter({ visible: true })"
    return expr


__all__ = [
    "Target",
    "target_from_locator",
    "target_from_anchor",
    "with_nth",
    "render_node",
    "render_python",
    "render_do_selector",
    "render_do",
]
