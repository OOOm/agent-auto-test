"""由 plan + facts 生成 pytest 用例（Python 版）。

与 Node 版行为对齐：
- 只读已 lock 的 plan（hash 不一致就拒绝）
- 生成：tests/<slug>.py、support/evidence.py（模板）、support/pages/<slug>.py
- 幂等；上次生成过且没被改过 → 直接刷新；被手改过 → 跳过（除非 --force）
- manifest 记 sha256，verify 靠它发现手改
"""
import hashlib
import json
import re
from pathlib import Path

from aatpy.core.errors import UnsupportedAssert
from aatpy.core.plan import (ANCHOR_REQUIRED, NTH_ACTIONS, NTH_ASSERTS,
                             case_asserts, custom_language, plan_hash)
from aatpy.core.queries import (INPUT_VALUE_JS, INPUT_VALUE_TIMEOUT_MS, MIN_ROWS_SELECTOR,
                                check_from_assert, glob_to_regex, render_check_python)
from aatpy.core.targets import (render_python, target_from_anchor, target_from_locator,
                                with_nth)
from aatpy.core.vocab import SHOT_STEP_AFTER, SHOT_STEP_BEFORE, SHOT_STEP_FAILURE
from aatpy.core.wait import case_timeout_ms, step_options

FORBIDDEN_HINT = "不要手改"
SLUG_STRIP = re.compile(r"[^\w\u4e00-\u9fff]+")

# 断言后截图 label（两渲染器同一文案；报告 caption 用「断言后」+ 这个 label）
SHOT_AFTER_LABEL = "断言后：全部断言通过"

def step_nth(step: dict, case_id: str, index: int | None = None) -> int | None:
    """校验并取 steps[].nth（1-based）；没有该键返回 None。"""
    if "nth" not in step:
        return None
    nth = step.get("nth")
    where = f"用例 {case_id}" + (f" 第 {index + 1} 步" if index is not None else "")
    if isinstance(nth, bool) or not isinstance(nth, int) or nth < 1:
        raise UnsupportedAssert(
            f"{where} 的 nth 必须是 ≥1 的整数（1-based）：{nth!r}",
            fix='写整数，如 "nth": 2；1 表示第一个匹配')
    if step.get("action") not in NTH_ACTIONS or not step.get("anchorId"):
        raise UnsupportedAssert(
            f"{where} 的 action={step.get('action')} 不支持 nth"
            f"（只有 fill/click/select/check/upload/hover 且带 anchorId 的步骤可用）",
            fix="给这一步加 anchorId，或删掉 nth")
    return nth


def assert_nth(assertion: dict, case_id: str) -> int | None:
    """校验并取 asserts[].nth（1-based）；没有该键返回 None。"""
    if "nth" not in assertion:
        return None
    nth = assertion.get("nth")
    kind = assertion.get("type")
    if isinstance(nth, bool) or not isinstance(nth, int) or nth < 1:
        raise UnsupportedAssert(
            f"用例 {case_id} 的 {kind} 断言 nth 必须是 ≥1 的整数（1-based）：{nth!r}",
            fix='写整数，如 "nth": 2；1 表示第一个匹配')
    if kind not in NTH_ASSERTS:
        raise UnsupportedAssert(
            f"用例 {case_id} 的 {kind} 断言不支持 nth（只有 visible/hidden/text/value 支持）",
            fix="count/rowCount 是整组计数，不接受 nth；删掉 nth，或用 text/value 断言第 N 个")
    return nth


def slug(text: str) -> str:
    s = SLUG_STRIP.sub("-", str(text or "feature")).strip("-")
    return s or "feature"


def pascal(name: str) -> str:
    return "".join(part.capitalize() for part in re.split(r"[-_\s]+", slug(name)))


def py_str(value) -> str:
    """Python 字面量（只用 repr 的字符串形式，防止注入）。"""
    return json.dumps(str(value), ensure_ascii=False)


def js_locator_to_py(locator: str) -> str:
    """把事实卡里的 JS locator 文本转成 Playwright Python 表达式。

    只覆盖 facts 实际会产生的几种写法；转不了的抛 ValueError，让 gen 报清楚是哪条锚点。
    兼容 wrapper：实际解析/渲染在 aatpy.core.targets（唯一入口）。
    """
    return render_python(target_from_locator(locator))


def anchor_expr(anchor: dict) -> str:
    """优先用结构化的 role+name（最稳），否则回退到 locator 文本转换。

    `exact: True`：短 name 是别的锚点 name 子串时，recon 会标 exact（否则 strict mode 命中多个）。
    解析/渲染走 aatpy.core.targets 的同一 Target。
    """
    return render_python(target_from_anchor(anchor))


def anchor_map(facts) -> dict:
    return {a["id"]: a for f in facts for a in (f.get("anchors") or []) if a.get("id")}


def assert_code(assertion: dict, anchors: dict, case_id: str) -> str:
    kind = assertion.get("type")
    if kind in ("api", "poll"):
        raise UnsupportedAssert(
            f"断言类型 {kind} 还没实现，gen 不再生成必红的占位代码：{case_id}",
            fix="改用 text/count/url 断言，或等 Python 版实现 api/poll")
    if kind in ANCHOR_REQUIRED and not assertion.get("anchorId"):
        raise UnsupportedAssert(
            f"{kind} 断言没有 anchorId，gen 不生成 expect(None)：{case_id}",
            fix="先跑 aatpy recon 拿到锚点，再在 plan 的 assert.anchorId 里引用它")
    nth = assert_nth(assertion, case_id)
    if kind == "custom":
        if custom_language(assertion) == "js":
            raise UnsupportedAssert(
                f"用例 {case_id} 的 custom 断言是 JS 代码，Python 执行器不支持",
                fix="把 runner.kind 改成 playwright-node，或把 custom 的 language 改为 python")
        snippet = str(assertion.get("snippet") or "").strip("\n")
        if not snippet.strip():
            raise UnsupportedAssert(
                f"custom 断言没有 snippet：{case_id}",
                fix="把人工写好的断言代码放进 plan 的 assert.snippet")
        body = "\n".join(f"    {line}" if line.strip() else "" for line in snippet.splitlines())
        return "    # custom 断言（needsHumanReview）：原样来自 plan.assert.snippet\n" + body

    loc = None
    if assertion.get("anchorId"):
        target = target_from_anchor(anchors[assertion["anchorId"]])
        if nth is not None:
            target = with_nth(target, nth)
        loc = render_python(target)
    if kind == "attribute":
        return f"    expect({loc}).to_have_attribute({py_str(assertion.get('name', 'value'))}, {py_str(assertion.get('expected'))})"
    check = check_from_assert(assertion)
    if kind == "contains":
        return render_check_python(check, case_id)
    if kind == "notContains":
        return render_check_python(check, case_id)
    if kind == "inputValueContains":
        return render_check_python(check, case_id)

    if kind == "visible":
        return f"    expect({loc}).to_be_visible()"
    if kind == "hidden":
        return f"    expect({loc}).to_be_hidden()"
    if kind == "text":
        return f"    expect({loc}).to_have_text({py_str(assertion.get('expected'))})"
    if kind in ("count", "rowCount"):
        return f"    expect({loc}).to_have_count({int(assertion.get('expected') or 0)})"
    if kind == "value":
        return f"    expect({loc}).to_have_value({py_str(assertion.get('expected'))})"
    if kind == "url":
        return render_check_python(check, case_id)
    if kind == "minRows":
        return render_check_python(check, case_id)
    raise ValueError(f"未知断言类型：{kind}")


def step_code(step: dict, anchors: dict, case_id: str) -> tuple[str, str]:
    action = step.get("action")
    target = target_from_anchor(anchors[step["anchorId"]]) if step.get("anchorId") else None
    nth = step_nth(step, case_id)
    if target is not None and nth is not None:
        target = with_nth(target, nth)
    loc = render_python(target) if target is not None else None
    label = f"{action} {step.get('anchorId') or step.get('value') or ''}".strip()
    opts = step_options(step, case_id)
    tkw = f", timeout={opts['timeout']}" if "timeout" in opts else ""
    if action == "goto":
        args = [py_str(step.get("value") or "/")]
        if "waitUntil" in opts:
            args.append(f"wait_until={py_str(opts['waitUntil'])}")
        if "timeout" in opts:
            args.append(f"timeout={opts['timeout']}")
        return f"    page.goto({', '.join(args)})", label
    if action == "fill":
        return f"    {loc}.fill({py_str(step.get('value') or '')}{tkw})", label
    if action == "click":
        return f"    {loc}.click({tkw[2:]})", label
    if action == "select":
        return f"    {loc}.select_option({py_str(step.get('value') or '')}{tkw})", label
    if action == "check":
        return f"    {loc}.check({tkw[2:]})", label
    if action == "press":
        return f"    {loc}.press({py_str(step.get('value') or 'Enter')})", label
    if action == "hover":
        return f"    {loc}.hover({tkw[2:]})", label
    if action == "upload":
        return f"    {loc}.set_input_files({py_str(step.get('value') or '')}{tkw})", label
    if action == "waitForResponse":
        return f"    page.wait_for_response({py_str(step.get('value') or '')}{tkw})", label
    raise ValueError(f"未知步骤动作：{action}")


def is_smoke(case: dict) -> bool:
    """plan 的 tags 里含 @smoke 就算冒烟；tag 重复也只算一次。"""
    tags = case.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    return any(str(t).strip().lstrip("@").lower() == "smoke" for t in tags)


def _indent_block(text: str, prefix: str = "    ") -> str:
    """给多行代码块整体加缩进（custom 片段是多行的，逐行加才不破 Python 语法）。"""
    return "\n".join(prefix + line if line.strip() else "" for line in text.splitlines())


def render_case(case: dict, anchors: dict) -> str:
    cid = case["id"]
    case_timeout_ms(case, cid)         # 校验；pytest 栈不消费 cases[].timeoutMs（Node-only）
    title = case.get("title") or cid
    fn = "test_" + re.sub(r"[^A-Za-z0-9]+", "_", f"{cid}_{title}").strip("_")[:80].lower()
    body = []
    for i, step in enumerate(case.get("steps") or []):
        code, label = step_code(step, anchors, cid)
        body.append(code)
        body.append(f"    shot(page, {py_str(cid)}, {i + 1}, {py_str('完成：' + label)})")
    assertions = case_asserts(case)
    if not assertions:
        raise UnsupportedAssert(f"用例 {cid} 没有断言",
                                fix="给 case 写 assert（对象或非空数组），没有断言的用例不算用例")
    kinds = "+".join(str(one.get("type") or "assert") for one in assertions)
    body.append(f"    shot(page, {py_str(cid)}, {SHOT_STEP_BEFORE}, {py_str('断言前：' + kinds)})")
    for one in assertions:
        body.append(assert_code(one, anchors, cid))
    # v0.9.16（#176 A）：全部断言通过后再补一张「断言后」截图，成功用例最后一张截图反映最终页面。
    # 放在 try 内、断言之后；断言失败会跳到 except 拍 100，不会走到这里。
    body.append(f"    shot(page, {py_str(cid)}, {SHOT_STEP_AFTER}, {py_str(SHOT_AFTER_LABEL)})")

    # v0.9.9（T2）：整个主体包 try —— 动作/断言抛错时先补一张「失败」截图（step=100）再 raise。
    # 之前 `goto` 一抛错，后面的 shot 还没执行 → 失败用例没有截图；safe-delete 环境 trace 还被关掉。
    lines = []
    if is_smoke(case):
        lines.append("@pytest.mark.smoke")  # 每个用例只打一次，run --smoke（-m smoke）才跑得到
    lines += [f"def {fn}(page):", f'    """{title}"""', "    try:"]
    lines.append(_indent_block("\n".join(body)))
    lines += ["    except Exception:",
              f"        shot(page, {py_str(cid)}, {SHOT_STEP_FAILURE}, {py_str('失败')})",
              "        raise"]
    return "\n".join(lines)


EVIDENCE_HEADER = "# 由 aat gen 生成 —— 不要手改。改了 aat verify 会报「与 plan 不一致」。\n"


ARIA_HEADER = "# 由 aat gen 生成 —— ARIA 语义适配层（browser.aria 启用时）；不要手改。\n"


def aria_source(aria_script: str) -> str:
    """pytest 执行侧的 ARIA 注入：与 recon 同一份组合脚本 + autouse fixture。"""
    return (ARIA_HEADER
            + "import pytest\n"
            + f"ARIA_SCRIPT = {json.dumps(aria_script, ensure_ascii=False)}\n"
            + "\n"
            + "@pytest.fixture(autouse=True)\n"
            + "def aat_aria_patch(page):\n"
            + "    page.add_init_script(script=ARIA_SCRIPT)\n")


def plan_files(plan: dict, facts: list[dict], aria_script: str | None = None) -> list[dict]:
    anchors = anchor_map(facts)
    name = slug(plan.get("feature"))
    header_lines = [
        "# 由 aat gen 生成 —— 不要手改。改了 aat verify 会报「与 plan 不一致」。",
        "import re",
        "import pytest",
        "from playwright.sync_api import expect",
        "from support.evidence import shot",
    ]
    if aria_script is not None:
        header_lines.append("from support.aria import aat_aria_patch  # noqa: F401")
    header_lines += [
        "",
        f"FEATURE = {py_str(plan.get('feature') or 'feature')}",
        "",
        "",
    ]
    header = "\n".join(header_lines)
    cases = "\n\n\n".join(render_case(c, anchors) for c in plan.get("cases") or [])
    files = [
        {"path": f"tests/test_{name}.py", "content": header + cases + "\n"},
        {"path": "support/evidence.py", "content": EVIDENCE_HEADER + _evidence_source(), "generated": True},
    ]
    if aria_script is not None:
        files.append({"path": "support/aria.py", "content": aria_source(aria_script), "generated": True})

    used_pages = {c.get("page") for c in plan.get("cases") or [] if c.get("page")}
    used_anchors = {s.get("anchorId") for c in plan.get("cases") or [] for s in (c.get("steps") or []) if s.get("anchorId")}
    for c in plan.get("cases") or []:
        for one in case_asserts(c):
            if one.get("anchorId"):
                used_anchors.add(one["anchorId"])

    lines = ["# 由 aat gen 生成 —— 不要手改。", "from playwright.sync_api import Page", "",
             f"class {pascal(name)}Page:", "    def __init__(self, page: Page):", "        self.page = page", ""]
    picked = 0
    for f in facts:
        if used_pages and f.get("page") not in used_pages:
            continue
        for a in f.get("anchors") or []:
            if used_anchors and a.get("id") not in used_anchors:
                continue
            if a.get("stability") != "high":
                continue
            try:
                expr = anchor_expr(a)
            except ValueError:
                continue
            prop = re.sub(r"[-_]+([a-z0-9])", lambda m: m.group(1).upper(), a["id"])
            lines += ["    @property", f"    def {prop}(self):", f"        return {expr.replace('page.', 'self.page.', 1)}", ""]
            picked += 1
            if picked >= 8:
                break
        if picked >= 8:
            break
    if picked:
        files.append({"path": f"support/pages/{name}.py", "content": "\n".join(lines) + "\n"})
    return files


def _evidence_source() -> str:
    tpl = Path(__file__).resolve().parent.parent / "templates" / "evidence.py"
    return tpl.read_text(encoding="utf-8")


def sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def assert_lock_matches(root: Path, plan: dict) -> dict:
    """plan 与 .aat/plan.lock.json 的 hash 一致则返回解析后的 lock dict（供 anchor-stale 复用）。"""
    lock_path = Path(root) / ".aat" / "plan.lock.json"
    if not lock_path.exists():
        raise ValueError("plan 还没有冻结：先跑 aat plan lock")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    locked = lock.get("hash")
    current = plan_hash(plan)
    if locked != current:
        raise ValueError(f"plan 在 lock 之后被改过（locked {locked} / current {current}）：重新 aat plan lock")
    return lock


def _skip_reason(f: dict, abs_path: Path, previous: dict, force: bool) -> str | None:
    """这一条该写还是跳过；返回跳过原因，None 表示要写（写盘与 dry-run 共用）。"""
    if abs_path.exists() and not force:
        prev = abs_path.read_text(encoding="utf-8")
        if prev == f["content"]:
            return "已存在且内容一致"
        recorded = previous.get(f["path"])
        ours = recorded is not None and recorded == sha256(prev)
        if not f.get("generated") and not ours:
            return "已存在且内容不同（可能是手改；确认可覆盖就加 --force）"
    return None


def _file_record(f: dict) -> dict:
    return {"path": f["path"], "sha256": sha256(f["content"]), "bytes": len(f["content"].encode("utf-8"))}


def preview_files(root: Path, files: list[dict], previous: dict | None = None, force: bool = False) -> dict:
    """dry-run：只算清单与 hash，不碰盘。"""
    previous = previous or {}
    written, skipped = [], []
    for f in files:
        reason = _skip_reason(f, Path(root) / f["path"], previous, force)
        if reason:
            skipped.append({"path": f["path"], "reason": reason})
        else:
            written.append(_file_record(f))
    return {"written": written, "skipped": skipped}


def write_files(root: Path, files: list[dict], previous: dict | None = None, force: bool = False) -> dict:
    previous = previous or {}
    written, skipped = [], []
    for f in files:
        abs_path = Path(root) / f["path"]
        reason = _skip_reason(f, abs_path, previous, force)
        if reason:
            skipped.append({"path": f["path"], "reason": reason})
            continue
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(f["content"], encoding="utf-8")
        written.append(_file_record(f))
    return {"written": written, "skipped": skipped}
