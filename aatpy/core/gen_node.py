"""Node 执行器：由 plan + facts 生成 Playwright TS 用例。

为什么有它：Python 的 Playwright 依赖 greenlet（C 扩展），公司机的应用控制会拦。
TS 版走 @playwright/test（Node），没有原生扩展依赖，是受限环境下的可行路径。
渲染规则与 Python 版一一对应，改断言词表时两边要一起改。
"""
import json
from pathlib import Path

from aatpy.core.errors import UnsupportedAssert
from aatpy.core.gen import SHOT_AFTER_LABEL, assert_nth, is_smoke, slug, step_nth
from aatpy.core.plan import (STORAGE_KINDS, case_asserts, custom_language, normalize_origin,
                             storage_violations)
from aatpy.core.queries import (INPUT_VALUE_TIMEOUT_MS, MIN_ROWS_SELECTOR, Check, Query,
                                check_from_assert, render_check_node)
from aatpy.core.plan_vars import JsExpr, has_variables, node_expr, variable_errors
from aatpy.core.targets import render_node, target_from_anchor, with_nth
from aatpy.core.vocab import ACTIONS, SHOT_STEP_AFTER, SHOT_STEP_BEFORE, SHOT_STEP_FAILURE
from aatpy.core.wait import case_timeout_ms, step_force, step_options

GenError = UnsupportedAssert


def js_str(value) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def value_js(value, case_id: str, where: str) -> str:
    """step.value → JS：无变量时与旧 js_str 逐字节一致；有变量则生成取值表达式。"""
    s = str(value)
    if not has_variables(s):
        return js_str(value)
    errs = variable_errors(s)
    if errs:
        raise GenError(f"用例 {case_id} {where}的 value 变量非法：" + "；".join(errs),
                       fix="只支持 ${env:NAME}（NAME 符合 ^[A-Z_][A-Z0-9_]*$）与 ${workspace}")
    return node_expr(s)


def anchor_expr(anchor: dict) -> str:
    """锚点 → `page.getByRole(...)` 形式。"""
    try:
        return render_node(target_from_anchor(anchor))
    except ValueError as e:
        if not anchor.get("role") and not str(anchor.get("locator") or "").strip():
            raise GenError(f"锚点 {anchor.get('id')} 没有 locator") from e
        raise


def assert_code(assertion: dict, anchors: dict, case_id: str) -> str:
    from aatpy.core.vocab import assert_needs
    kind = assertion.get("type")
    needs = assert_needs(kind)
    anchor = anchors.get(assertion.get("anchorId") or "")
    if needs.get("anchor") and not anchor:
        raise GenError(f"用例 {case_id} 的断言锚点不存在：{assertion.get('anchorId')}")
    nth = assert_nth(assertion, case_id)
    for vfield in ("expected", "pattern"):
        vv = assertion.get(vfield)
        if isinstance(vv, str) and has_variables(vv):
            errs = variable_errors(vv)
            if errs:
                raise GenError(f"用例 {case_id} 的 {kind} 断言 {vfield} 变量非法：" + "；".join(errs),
                               fix="只支持 ${env:NAME} 与 ${workspace}")
            if not (vfield == "expected" and kind in ("text", "value", "contains", "notContains")):
                raise GenError(f"用例 {case_id} 的 {kind} 断言 {vfield} 不支持 plan 变量",
                               fix="目前只支持 steps[].value 与 text/value/contains/notContains 的 expected")
    try:
        check = check_from_assert(assertion)
    except ValueError:
        raise GenError(f"用例 {case_id} 的断言类型 {kind} 在 Node 执行器里还不支持") from None
    if (check.query is not None and check.kind in ("text", "value", "contains", "notContains")
            and isinstance(check.query.expected, str) and has_variables(check.query.expected)):
        exp = check.query.expected
        errs = variable_errors(exp)
        if errs:
            raise GenError(f"用例 {case_id} 的 {kind} 断言 expected 变量非法：" + "；".join(errs),
                           fix="只支持 ${env:NAME} 与 ${workspace}")
        check = Check(check.kind, Query(check.query.field, check.query.op, JsExpr(node_expr(exp))))
    loc = None
    if anchor:
        target = target_from_anchor(anchor)
        if nth is not None:
            target = with_nth(target, nth)
        loc = render_node(target)
    rendered = render_check_node(check, case_id, loc=loc)
    if rendered is not None:
        return rendered
    if kind == "custom":
        lang = custom_language(assertion)
        if lang != "js":
            raise GenError(
                f"用例 {case_id} 的 custom 断言是 Python 代码，Node 执行器不支持",
                fix='给 custom 断言加 language: "js" 并改写为 JS 片段（pytest 执行器栈已移除）')
        snippet = str(assertion.get("snippet") or "").strip("\n")
        if not snippet.strip():
            raise GenError(f"用例 {case_id} 的 custom 断言没有 snippet",
                           fix='把人工写好的 JS 片段放进 plan 的 assert.snippet（language: "js"）')
        body = "\n".join("  " + line if line.strip() else "" for line in snippet.splitlines())
        return ("  // custom 断言（needsHumanReview）：原样来自 plan.assert.snippet\n" + body)
    raise GenError(f"用例 {case_id} 的断言类型 {kind} 在 Node 执行器里还不支持")


def step_lines(step: dict, anchors: dict, case_id: str, index: int, stage: str = "") -> list[str]:
    from aatpy.core.vocab import action_needs
    action = step.get("action")
    needs = action_needs(action)
    anchor = anchors.get(step.get("anchorId") or "")
    where = f"{stage}第 {index + 1} 步"
    if needs.get("anchor") and not anchor:
        raise GenError(f"用例 {case_id} {where}的锚点不存在：{step.get('anchorId')}")
    value = step.get("value", "")
    opts = step_options(step, case_id, index, stage=stage)
    nth = step_nth(step, case_id, index, stage=stage)
    force = step_force(step, case_id, index, stage=stage)
    loc = None
    if anchor:
        target = target_from_anchor(anchor)
        if nth is not None:
            target = with_nth(target, nth)
        loc = render_node(target)
    timeout_js = f"{{ timeout: {opts['timeout']} }}" if "timeout" in opts else ""
    if action == "custom":
        return custom_step_lines(step, case_id, index, stage, where)
    if action == "goto":
        parts = []
        if "waitUntil" in opts:
            parts.append(f"waitUntil: {js_str(opts['waitUntil'])}")
        if "timeout" in opts:
            parts.append(f"timeout: {opts['timeout']}")
        extra = f", {{ {', '.join(parts)} }}" if parts else ""
        return [f"  await page.goto({value_js(value, case_id, where)}{extra});"]
    if action == "fill":
        extra = f", {timeout_js}" if timeout_js else ""
        return [f"  await {loc}.fill({value_js(value, case_id, where)}{extra});"]
    if action == "click":
        if force:
            parts = []
            if "timeout" in opts:
                parts.append(f"timeout: {opts['timeout']}")
            parts.append("force: true")
            return [f"  await {loc}.click({{ {', '.join(parts)} }});"]
        return [f"  await {loc}.click({timeout_js});"]
    if action == "select":
        extra = f", {timeout_js}" if timeout_js else ""
        return [f"  await {loc}.selectOption({value_js(value, case_id, where)}{extra});"]
    if action == "check":
        return [f"  await {loc}.check({timeout_js});"]
    if action == "upload":
        extra = f", {timeout_js}" if timeout_js else ""
        return [f"  await {loc}.setInputFiles({value_js(value, case_id, where)}{extra});"]
    if action == "hover":
        return [f"  await {loc}.hover({timeout_js});"]
    if action == "press":
        return [f"  await page.keyboard.press({value_js(value, case_id, where)});"]
    if action == "waitForResponse":
        extra = f", {timeout_js}" if timeout_js else ""
        return [f"  await page.waitForResponse({value_js(value, case_id, where)}{extra});"]
    raise GenError(f"用例 {case_id} {where}的动作 {action} 在 Node 执行器里还不支持")


def custom_step_lines(step: dict, case_id: str, index: int, stage: str, where: str) -> list[str]:
    """#186：step 级 custom → 原样 JS 片段 + 第 N 步失败摘要（外层仍补 100 失败截图）。"""
    if step.get("language") != "js":
        raise GenError(f"用例 {case_id} {where}的 custom 步骤只支持 language: js（pytest 栈已移除）",
                       fix='写 "language": "js"，snippet 为 JS 片段')
    snippet = step.get("snippet")
    if not isinstance(snippet, str) or not snippet.strip():
        raise GenError(f"用例 {case_id} {where}的 custom 步骤没有 snippet",
                       fix='把人工写好的 JS 片段放进这一步的 snippet（language: "js"）')
    if step.get("needsHumanReview") is not True:
        raise GenError(f"用例 {case_id} {where}的 custom 步骤必须标 needsHumanReview: true",
                       fix="标上，并在评审时由人看 snippet")
    body = _indent_block(snippet.rstrip("\n"), "    ")
    return [
        "  // custom 步骤（needsHumanReview）：原样来自 plan.steps[].snippet",
        "  try {",
        body,
        "  } catch (e) {",
        f"    throw new Error(`用例 {case_id} {where}（custom）失败：${{e instanceof Error ? e.message : String(e)}}`);",
        "  }",
    ]


def _origin_from_base_url(base_url: str | None) -> str | None:
    """从 baseUrl 取归一 origin（去凭据/默认端口、保 IPv6 方括号），与 storage.origin 共用校验。"""
    return normalize_origin(base_url, allow_path=True, strip_userinfo=True)


def _env_js(env_name: str) -> str:
    """Node 侧读取环境变量；缺失即显式失败，不吞、不回显任何值。"""
    return (f"(() => {{ const v = process.env[{js_str(env_name)}]; "
            f"if (v === undefined) throw new Error('缺少环境变量 ' + {js_str(env_name)} + '（plan.storage 需要）'); "
            "return v; })()")


def storage_lines(case: dict, case_id: str, base_url: str | None) -> list[str]:
    """#191：cases[].storage → 在页面脚本前写 localStorage/sessionStorage。

    值只从环境变量读取（plan 存 {"env":"VAR"}），生成物不含 secret；
    origin 不匹配时跳过（与 support/auth.ts 的 addInitScript 同口径，避免 about:blank 报错）。
    """
    st = case.get("storage")
    if st is None:
        return []
    errors = storage_violations(case)
    if errors:
        raise GenError(f"用例 {case_id} 的 storage 非法：" + "；".join(errors),
                       fix='用 {"localStorage":{"<键>":{"env":"AAT_VAR"}}}，值只从环境变量读')
    origin = (normalize_origin(st["origin"], allow_path=False) if "origin" in st
              else _origin_from_base_url(base_url))
    if not origin:
        raise GenError(f"用例 {case_id} 的 storage 无法确定合法 origin",
                       fix="在 plan 的 storage.origin 写不含凭据/默认端口的 http(s)://host[:port]，"
                           "或在 .aat/config.json 配 baseUrl")
    parts = []
    for kind in STORAGE_KINDS:
        items = ", ".join(f"[{js_str(name)}, {_env_js(ref['env'])}]"
                          for name, ref in (st.get(kind) or {}).items())
        parts.append(f"{kind}: [{items}]")
    return [
        "  // 深链上下文：storage 值只从环境变量读取，生成物不含 secret",
        f"  const __aatStorage = {{ origin: {js_str(origin)}, {', '.join(parts)} }};",
        "  await page.addInitScript((spec) => {",
        "    if (location.origin !== spec.origin) return;",
        "    for (const [name, value] of spec.localStorage) localStorage.setItem(name, value);",
        "    for (const [name, value] of spec.sessionStorage) sessionStorage.setItem(name, value);",
        "  }, __aatStorage);",
    ]


def pre_step_lines(case: dict, anchors: dict, case_id: str) -> list[str]:
    """#191：cases[].preSteps → 复用 steps 的形状与 step_lines，渲染在正常 steps 之前。"""
    raw = case.get("preSteps")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise GenError(f"用例 {case_id} 的 preSteps 必须是数组（复用 steps 的 step 形状）",
                       fix='如 "preSteps": [{"action":"goto","value":"/boot"}]')
    out: list[str] = []
    for i, step in enumerate(raw):
        if not isinstance(step, dict):
            raise GenError(f"用例 {case_id} preSteps 第 {i + 1} 步必须是对象")
        if step.get("action") not in ACTIONS:
            raise GenError(f"用例 {case_id} preSteps 第 {i + 1} 步的 action={step.get('action')} 不在词表",
                           fix=f"用 {'|'.join(ACTIONS)}")
        out += step_lines(step, anchors, case_id, i, stage="preSteps ")
    return out


def _indent_block(text: str, prefix: str = "  ") -> str:
    """给多行代码块整体加缩进（custom JS 片段是多行的，逐行加才不破语法）。"""
    return "\n".join(prefix + line if line.strip() else "" for line in text.splitlines())


def render_case(case: dict, anchors: dict, base_url: str | None = None) -> str:
    case_id = case["id"]
    timeout_ms = case_timeout_ms(case, case_id)
    body = []
    body += storage_lines(case, case_id, base_url)
    body += pre_step_lines(case, anchors, case_id)
    for i, step in enumerate(case.get("steps") or []):
        body += step_lines(step, anchors, case_id, i)
        label = f"完成：{step.get('action')} {step.get('anchorId') or step.get('value') or ''}".strip()
        body.append(f"  await shot(page, {js_str(case_id)}, {i + 1}, {js_str(label)});")
    assertions = case_asserts(case)
    if not assertions:
        raise GenError(f"用例 {case_id} 没有断言",
                       fix="给 case 写 assert（对象或非空数组），没有断言的用例不算用例")
    kinds = "+".join(str(one.get("type") or "assert") for one in assertions)
    body.append(f"  await shot(page, {js_str(case_id)}, {SHOT_STEP_BEFORE}, {js_str('断言前：' + kinds)});")
    for one in assertions:
        body.append(assert_code(one, anchors, case_id))
    # v0.9.16（#176 A）：全部断言通过后补「断言后」截图（try 内、断言之后；失败走 catch 的 100）
    body.append(f"  await shot(page, {js_str(case_id)}, {SHOT_STEP_AFTER}, {js_str(SHOT_AFTER_LABEL)});")

    # v0.9.9（T2）：整个主体包 try/catch —— 动作/断言抛错时先补一张「失败」截图（step=100）再 throw。
    # 用 try/catch 而不是 `.catch(`（verify 禁用词）。
    lines = [
        f"test({js_str(case_id + ' ' + case['title'] + (' @smoke' if is_smoke(case) else ''))}, async ({{ page }}) => {{",
    ]
    if timeout_ms is not None:
        lines.append(f"  test.setTimeout({timeout_ms});")
    lines += [
        "  try {",
        _indent_block("\n".join(body)),
        "  } catch (e) {",
        f"    await shot(page, {js_str(case_id)}, {SHOT_STEP_FAILURE}, {js_str('失败')});",
        "    throw e;",
        "  }",
        "});",
    ]
    return "\n".join(lines)


AUTH_TS = """// 由 aatpy gen 生成 —— 把登录态（含 sessionStorage）注入每个测试上下文。
// Playwright 的 storageState 只带 cookies + localStorage；这个站点的 token 在
// sessionStorage 里，所以要用 addInitScript 在页面脚本执行前写回。
import { test as base, expect, shot } from './evidence';
import { existsSync, readFileSync } from 'node:fs';

export { expect, shot };

const STATE = process.env.AAT_AUTH_STATE || 'auth-state.json';

export const test = base.extend({
  context: async ({ context }, use) => {
    if (existsSync(STATE)) {
      const st = JSON.parse(readFileSync(STATE, 'utf8'));
      const origins = (st.origins || []).map((o: any) => ({
        origin: o.origin || '',
        localStorage: o.localStorage || [],
        sessionStorage: o.sessionStorage || [],
      }));
      if (origins.length) {
        await context.addInitScript((all: any[]) => {
          for (const s of all) {
            if (!location.origin.startsWith(s.origin)) continue;
            for (const i of s.localStorage) localStorage.setItem(i.name, i.value);
            for (const i of s.sessionStorage) sessionStorage.setItem(i.name, i.value);
          }
        }, origins);
      }
    }
    await use(context);
  },
});
"""


def aria_source(aria_script: str, auth_state: bool = False) -> str:
    """Node 执行侧的 ARIA 注入：auto fixture + 与 recon 同一份组合脚本。"""
    base = "./auth" if auth_state else "./evidence"
    return (
        "// 由 aatpy gen 生成 —— ARIA 语义适配层（browser.aria 启用时）；不要手改。\n"
        + f"import {{ test as base, expect, shot }} from '{base}';\n"
        + "export { expect, shot };\n"
        + f"const ARIA_SCRIPT = {json.dumps(aria_script, ensure_ascii=False)};\n"
        + "\n"
        + "export const test = base.extend<{ ariaPatch: void }>({\n"
        + "  ariaPatch: [async ({ page }, use) => {\n"
        + "    await page.addInitScript({ content: ARIA_SCRIPT });\n"
        + "    await use();\n"
        + "  }, { auto: true }],\n"
        + "});\n"
    )


def plan_files(plan: dict, facts: list[dict], evidence_source: str,
               auth_state: bool = False, aria_script: str | None = None,
               base_url: str | None = None) -> list[dict]:
    anchors = {}
    for f in facts:
        for a in f.get("anchors") or []:
            anchors[a["id"]] = a
    if aria_script is not None:
        source = "../support/aria"
    else:
        source = "../support/auth" if auth_state else "../support/evidence"
    header = "\n".join([
        "// 由 aatpy gen 生成（Node 执行器）—— 不要手改。改了 verify 会报“与 plan 不一致”。",
        f"import {{ test, expect, shot }} from '{source}';",
        "",
    ])
    body = "\n\n".join(render_case(c, anchors, base_url) for c in plan.get("cases") or [])
    name = slug(plan.get("feature") or "feature")
    files = [
        {"path": f"tests/{name}.spec.ts", "content": f"{header}\n{body}\n"},
        {"path": "support/evidence.ts", "content": evidence_source, "generated": True},
    ]
    if auth_state:
        files.append({"path": "support/auth.ts", "content": AUTH_TS, "generated": True})
    if aria_script is not None:
        files.append({"path": "support/aria.ts", "content": aria_source(aria_script, auth_state),
                      "generated": True})
    return files


def evidence_ts() -> str:
    return (Path(__file__).resolve().parents[1] / "templates" / "evidence.ts").read_text(encoding="utf-8")


# Playwright 的 trace 模式（Node 执行器写进 playwright.config.ts 的 use.trace）
TRACE_MODES = ("off", "on", "retain-on-failure", "on-first-retry", "on-all-retries",
               "retain-on-first-failure")


def config_ts(base_url: str, auth_state: str | None = None,
              tracing: str | None = "retain-on-failure",
              workers: int | None = None,
              timeout: int | None = None,
              action_timeout: int | None = None,
              navigation_timeout: int | None = None) -> str:
    """生成 playwright.config.ts。

    tracing 来自 `.aat/config.json` 的 `runner.options.tracing`（缺省 retain-on-failure）。
    本机有 safe-delete 钩子时 trace 清理会把 context 关闭拖到超时（0.9.6 实测）→ 设 "off"；
    写在 config 里，gen/pipeline 不会覆盖（手改生成物才会被下次 gen 冲掉）。

    workers 来自 `runner.options.workers`（v0.9.10，0.9.6 反馈 1.1）：13 条并行时 13 个上下文
    一起关会撞 safe-delete 的批量阈值 → 设 workers=1 串行（该轮实测 85 s）。非法值忽略。
    """
    trace = tracing if tracing in TRACE_MODES else "retain-on-failure"
    w = workers if isinstance(workers, int) and not isinstance(workers, bool) and workers >= 1 else None
    workers_line = f"  workers: {w},\n" if w else ""
    def _ms(value) -> int | None:
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None
    t = _ms(timeout)
    at = _ms(action_timeout)
    nt = _ms(navigation_timeout)
    timeout_line = f"  timeout: {t},\n" if t else ""
    action_line = f"    actionTimeout: {at},\n" if at else ""
    navigation_line = f"    navigationTimeout: {nt},\n" if nt else ""
    state_line = (f"    storageState: {js_str(auth_state)},\n" if auth_state else "")
    return f"""// 由 aatpy gen 生成（Node 执行器）—— 改了会被下次 gen 覆盖
import {{ defineConfig }} from '@playwright/test';

export default defineConfig({{
  testDir: './tests',
{workers_line}{timeout_line}  use: {{
    baseURL: {js_str(base_url)},
    channel: process.env.AAT_BROWSER_CHANNEL || 'chrome',
    trace: {js_str(trace)},
{action_line}{navigation_line}{state_line}  }},
  reporter: [['json', {{ outputFile: 'test-results/report.json' }}]],
}});
"""
