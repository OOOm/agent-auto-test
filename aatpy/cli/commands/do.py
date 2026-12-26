"""do —— 探索原语：不写 plan，直接对当前会话做一次动作，证据照记。

为什么有它：真实工作里 90% 是"点一下、看看、截个图"。以前只能写一次性 JS 脚本，
既不可复用也进不了报告。do 把这些动作变成命令，证据落在 `.aat/explore/<ts>/`。

浏览器会话跨命令续用：同一个 `--session`（默认 `browser.cliSession` 或 `default`）后续命令
接同一个浏览器；`do` 成功与失败都不隐式关闭会话，收尾用 `do close`。
每个语义动作同时写一条 `.aat/logs/<runId>.jsonl` 的 `browser.action`（`--no-log` 时无）。

只做"探索"该有的事：不冻结清单、不出报告——要固化就去写 plan。
"""
import json
import re
import sys
import time
from pathlib import Path

from aatpy.core.anchors import page_name_from_url
from aatpy.core.audit import BrowserAudit
from aatpy.core.browser_session import resolve_session
from aatpy.core.clidriver import CliDriver
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, AatError, env, usage
from aatpy.core.redact import redact_record, redact_url, scrub_exception, scrub_text, url_secrets
from aatpy.core.targets import Target, render_do, with_nth

ACTIONS = ("goto", "attach", "click", "fill", "press", "shot", "snapshot", "dialog", "close")
ACTION_FIX = ("aatpy do goto <url> | attach [--url <url>] | click <文字> | fill <标签> <值> | "
              "press [键] | shot [名] | snapshot | dialog dismiss|accept | close")

# snapshot 的采集 JS。注意括号要配平：v0.9.2 多了一个 `)` → CLI 报
# `SyntaxError: Unexpected token ')'`，do snapshot 一直不可用。
_SNAPSHOT_JS = (
    "async page => JSON.stringify(await page.evaluate(() => "
    "[...document.querySelectorAll('a,button,input,select,[role],table,h1,h2,h3')]"
    ".filter(e => e.offsetWidth || e.offsetHeight)"
    ".map(e => { const t = e.tagName.toLowerCase(); return {tag: t, "
    "text: (e.innerText || e.getAttribute('placeholder') || '').trim().slice(0, 40), "
    "value: (t === 'input' || t === 'textarea' || t === 'select') ? String(e.value || '').slice(0, 80) : '', "
    "placeholder: (e.getAttribute('placeholder') || '').slice(0, 80), "
    "id: (e.id || '').slice(0, 80), "
    "name: (e.getAttribute('name') || '').slice(0, 80), "
    "href: (e.getAttribute('href') || '').slice(0, 200), "
    "role: (e.getAttribute('role') || '').slice(0, 40), "
    "disabled: !!(e.disabled || e.getAttribute('aria-disabled') === 'true')}; })))"
)

def _aria_ok_js() -> str:
    """do click/fill 里共用的「是否可见」判断（offsetWidth/Height/getClientRects）。"""
    return "const ok = (e) => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);"


_JS_REGEX_SPECIAL = frozenset("\\.^$*+?()[]{}|")


def _whitespace_regex_source(text: str) -> str | None:
    """#193：do click 的空白宽松兜底 —— 忽略字符间空白的 anchored JS regex 源。

    把 `关 闭` / `关闭` 都归一成「关」「闭」两字，中间允许任意 `\\s*`，两端也允许
    `\\s*`（Playwright 的文本正则定位不做空白归一，带缩进的 DOM 文本会漏），
    并用 `^…$` 锚定（不变成子串/模糊匹配）。去空白后为空 → None（不生成兜底，避免匹配一切）。
    """
    compact = re.sub(r"\s+", "", str(text or ""))
    if not compact:
        return None
    return "^\\s*" + "\\s*".join(
        ("\\" + ch) if ch in _JS_REGEX_SPECIAL else ch for ch in compact) + "\\s*$"


_DIAG_GRACE_MS = 1500


def _preflight_js(timeout_ms: int | None) -> str:
    """#187：选中目标后的可操作预检（elementFromPoint / visible / enabled / stable）。

    预检最多等 ~1.5s（--timeout 更小时跟随）→ 仍不可操作则抛一行 JSON 诊断（不新增错误码）；
    click 把「最上层不是目标/其后代」判为被遮挡（blockedBy）；fill 不看 blocked
    （Playwright fill 不要求 pointer events，遮罩下也能填，不能误报）。
    """
    grace = _DIAG_GRACE_MS if timeout_ms is None else max(1, min(timeout_ms, _DIAG_GRACE_MS))
    return r"""
  const __aatProbe = async (loc) => {
    try {
      return await loc.evaluate(async (el) => {
        const cs = getComputedStyle(el);
        const visible = !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length)
          && cs.visibility !== 'hidden' && cs.visibility !== 'collapse';
        let enabled = !el.matches(':disabled');
        let ariaOff = false;
        for (let a = el; a; a = a.parentElement || (a.parentNode && a.parentNode.host) || null) {
          if (a.getAttribute && a.getAttribute('aria-disabled') === 'true') { ariaOff = true; break; }
        }
        enabled = enabled && !ariaOff;
        const a = el.getBoundingClientRect();
        await new Promise((res) => setTimeout(res, 30));
        const b = el.getBoundingClientRect();
        const stable = a.left === b.left && a.top === b.top && a.width === b.width && a.height === b.height;
        const cx = b.left + b.width / 2;
        const cy = b.top + b.height / 2;
        const inView = cx >= 0 && cy >= 0 && cx < window.innerWidth && cy < window.innerHeight;
        let top = null;
        if (visible && inView) {
          const root = el.getRootNode();
          top = (root && typeof root.elementFromPoint === 'function')
            ? root.elementFromPoint(cx, cy) : document.elementFromPoint(cx, cy);
          while (top && top.shadowRoot) {
            const deeper = top.shadowRoot.elementFromPoint(cx, cy);
            if (!deeper || deeper === top) break;
            top = deeper;
          }
        }
        let blocked = false;
        if (top) {
          let owner = top;
          let ours = false;
          while (owner) {
            if (owner === el) { ours = true; break; }
            owner = owner.parentNode || null;
            if (owner && owner.nodeType === 11 && owner.host) owner = owner.host;
          }
          blocked = !(ours || el.contains(top));
        }
        let blockedBy = null;
        if (blocked) blockedBy = {tag: String(top.tagName || '').toLowerCase(), id: top.id || '',
                                  className: String(top.getAttribute('class') || '').slice(0, 200)};
        return {visible, enabled, stable, inView, blocked, blockedBy};
      });
    } catch (e) { return null; }
  };
  const __aatPreflight = async (loc, count, action) => {
    const __aatT0 = Date.now();
    try { await loc.scrollIntoViewIfNeeded({ timeout: Math.min(__GRACE__, 500) }); } catch (e) {}
    let d = await __aatProbe(loc);
    if (!d) return;
    const ok = (x) => !!(x && x.visible && x.enabled && (action !== 'click' || (x.stable && !x.blocked)));
    if (ok(d)) return;
    const end = __aatT0 + __GRACE__;
    while (Date.now() < end) {
      await new Promise((res) => setTimeout(res, 100));
      const n = await __aatProbe(loc);
      if (n) d = n;
      if (ok(d)) return;
    }
    if (ok(d)) return;
    throw new Error('do ' + action + ' 目标不可操作：' + JSON.stringify({
      blockedBy: d.blockedBy, visible: d.visible, enabled: d.enabled,
      stable: d.stable, inView: d.inView, matchCount: count}));
  };
""".replace("__GRACE__", str(grace))


def _click_js(text: str, timeout_ms: int | None = None) -> str:
    """do click 的 run-code JS（v0.9.10）：精确+可见优先 → 精确 → 可见 → 任一 → 空白宽松兜底；找不到 → 带候选报错。

    旧写法只取文字的第一个匹配再 click，会点到隐藏菜单项（「诉讼查询」）并空耗 30 s。
    #193：前 4 级全不中后才用忽略字符间空白的 anchored regex（visible → 全体），
    所以旧成功路径与 --selector/--nth 都不受影响。
    """
    call = ".click(" + (f"{{ timeout: {timeout_ms} }}" if timeout_ms else "") + ");"
    exact_visible = render_do(Target(kind="text", value=text, exact=True),
                              var="want", visible=True)
    exact = render_do(Target(kind="text", value=text, exact=True), var="want")
    any_visible = render_do(Target(kind="text", value=text), var="want", visible=True)
    any_loc = render_do(Target(kind="text", value=text), var="want")
    loose = _whitespace_regex_source(text)
    loose_expr = f"new RegExp({json.dumps(loose, ensure_ascii=False)})" if loose else "null"
    loose_base = Target(kind="text", value="")
    loose_visible = render_do(loose_base, var="loose", visible=True)
    loose_any = render_do(loose_base, var="loose")
    return (
        "async page => {"
        + _preflight_js(timeout_ms) + f" const want = {json.dumps(text, ensure_ascii=False)};"
        " const short = (e) => (e.innerText || e.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 40);"
        " const seen = (e) => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);"
        " const pick = async (loc) => { const n = await loc.count(); if (!n) return null;"
        "   const info = await loc.evaluateAll(els => els.map(e => ({text: (e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 40), visible: !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length)})));"
        "   return {loc, n, info}; };"
        " let hit = await pick(" + exact_visible + ");"
        " if (!hit) hit = await pick(" + exact + ");"
        " if (!hit) hit = await pick(" + any_visible + ");"
        " if (!hit) hit = await pick(" + any_loc + ");"
        f" const loose = {loose_expr};"
        " if (!hit && loose) hit = await pick(" + loose_visible + ");"
        " if (!hit && loose) hit = await pick(" + loose_any + ");"
        " if (!hit) {"
        "   const near = await " + any_loc +
        ".evaluateAll(els => els.slice(0, 8).map(e => ({text: (e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 40), visible: !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length)})));"
        "   throw new Error('没找到可点的元素：' + JSON.stringify({text: want, candidates: near}));"
        " }"
        " await __aatPreflight(hit.loc.first(), hit.n, 'click');"
        " await hit.loc.first()" + call +
        " return {clicked: hit.n, candidates: hit.info};"
        "}"
    )


def _fill_js(label: str, value: str, timeout_ms: int | None = None) -> str:
    """do fill 的 run-code JS（v0.9.10）：placeholder 多命中给候选、readonly 给明确提示。"""
    call = (".fill(val" + (f", {{ timeout: {timeout_ms} }}" if timeout_ms else "") + ")")
    loc_expr = render_do(Target(kind="placeholder", value=label), var="label")
    return (
        "async page => {"
        # 值放最前面：CLI 回显的 JS 会被截断到 500 字，值在开头才能被 scrub 成 ***（R2 回归）
        f" const val = {json.dumps(value, ensure_ascii=False)};"
        f" const label = {json.dumps(label, ensure_ascii=False)};"
        " const loc = " + loc_expr + ";"
        " const n = await loc.count();"
        + _preflight_js(timeout_ms) +
        " if (!n) throw new Error('找不到 placeholder 为 ' + JSON.stringify(label) + ' 的输入框（do fill 只按 placeholder 找）');"
        " const info = await loc.evaluateAll(els => els.map((e, i) => ({i, visible: !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length), readOnly: !!(e.readOnly || e.getAttribute('readonly')), tag: e.tagName.toLowerCase(), type: e.type || ''})));"
        " const vis = info.filter(x => x.visible);"
        " if (!vis.length) throw new Error('placeholder 为 ' + JSON.stringify(label) + ' 的输入框都不可见：' + JSON.stringify(info));"
        " if (vis.length > 1) throw new Error('placeholder 为 ' + JSON.stringify(label) + ' 的可见输入框有 ' + vis.length + ' 个（strict mode 会报错）：' + JSON.stringify(vis) + ' → 换更具体的 placeholder，或先 do click 打开对应区域');"
        " const pick = vis[0];"
        " if (pick.readOnly) throw new Error('placeholder 为 ' + JSON.stringify(label) + ' 的输入框是 readonly → 用 do click 点它再选选项，或换一个可输入的控件');"
        " const pickLoc = loc.nth(pick.i);"
        " await __aatPreflight(pickLoc, n, 'fill');"
        " await pickLoc" + call + ";"
        " return {filled: pick.i, actual: await pickLoc.inputValue()};"
        "}"
    )


def _click_selector_js(selector: str, nth: int | None, timeout_ms: int | None = None) -> str:
    """do click --selector <css>：不再做 getByText 启发式/可见优先（需要可加 :visible）。"""
    call = ".click(" + (f"{{ timeout: {timeout_ms} }}" if timeout_ms else "") + ");"
    base = Target(kind="css", value=selector)
    loc_expr = render_do(base, var="sel")
    action = render_do(with_nth(base, nth), var="sel") if nth else loc_expr + ".first()"
    return (
        "async page => {"
        + _preflight_js(timeout_ms) +
        f" const sel = {json.dumps(selector, ensure_ascii=False)};"
        f" const nth = {nth or 0};"
        " const loc = " + loc_expr + ";"
        " const total = await loc.count();"
        " if (!total) throw new Error('没找到匹配选择器的元素：' + JSON.stringify({selector: sel, nth: nth || null, total: 0}));"
        " if (nth && nth > total) throw new Error('匹配选择器的元素只有 ' + total + ' 个，--nth ' + nth + ' 超出范围：' + JSON.stringify({selector: sel, nth: nth, total: total}) + '；换更具体的 --selector 或先 do snapshot');"
        " const pickLoc = " + action + ";"
        " await __aatPreflight(pickLoc, total, 'click');"
        " await pickLoc" + call +
        " return {clicked: total};"
        "}"
    )


def _click_nth_js(text: str, nth: int, timeout_ms: int | None = None) -> str:
    """do click <文字> --nth <n>：只走文字精确匹配族，不回退 substring。"""
    call = ".click(" + (f"{{ timeout: {timeout_ms} }}" if timeout_ms else "") + ");"
    base = Target(kind="text", value=text, exact=True)
    loc_expr = render_do(base, var="want")
    action = render_do(with_nth(base, nth), var="want")
    return (
        "async page => {"
        + _preflight_js(timeout_ms) +
        f" const want = {json.dumps(text, ensure_ascii=False)};"
        f" const nth = {nth};"
        " const loc = " + loc_expr + ";"
        " const total = await loc.count();"
        " if (!total) throw new Error('没找到匹配选择器的元素：' + JSON.stringify({text: want, nth: nth, total: 0}) + '；换 --selector <css> 或先 do snapshot 看页面');"
        " if (nth > total) throw new Error('匹配选择器的元素只有 ' + total + ' 个，--nth ' + nth + ' 超出范围：' + JSON.stringify({text: want, nth: nth, total: total}) + '；换 --selector <css> 或先 do snapshot 看页面');"
        " const pickLoc = " + action + ";"
        " await __aatPreflight(pickLoc, total, 'click');"
        " await pickLoc" + call +
        " return {clicked: total};"
        "}"
    )


def _fill_selector_js(selector: str, value: str, nth: int | None,
                      timeout_ms: int | None = None) -> str:
    """do fill --selector <css> <值>：positional 只剩值；CSS 定位取 first() 或 1-based nth。"""
    call = ".fill(val" + (f", {{ timeout: {timeout_ms} }}" if timeout_ms else "") + ")"
    base = Target(kind="css", value=selector)
    loc_expr = render_do(base, var="sel")
    action = render_do(with_nth(base, nth), var="sel") if nth else loc_expr + ".first()"
    return (
        "async page => {"
        # 值放最前面：CLI 回显的 JS 会被截断到 500 字，值在开头才能被 scrub 成 ***
        f" const val = {json.dumps(value, ensure_ascii=False)};"
        f" const sel = {json.dumps(selector, ensure_ascii=False)};"
        f" const nth = {nth or 0};"
        " const loc = " + loc_expr + ";"
        " const total = await loc.count();"
        + _preflight_js(timeout_ms) +
        " if (!total) throw new Error('没找到匹配选择器的元素：' + JSON.stringify({selector: sel, nth: nth || null, total: 0}));"
        " if (nth && nth > total) throw new Error('匹配选择器的元素只有 ' + total + ' 个，--nth ' + nth + ' 超出范围：' + JSON.stringify({selector: sel, nth: nth, total: total}) + '；换更具体的 --selector 或先 do snapshot');"
        " const pick = " + action + ";"
        " await __aatPreflight(pick, total, 'fill');"
        " await pick" + call + ";"
        " return {filled: nth ? nth - 1 : 0, actual: await pick.inputValue()};"
        "}"
    )


def _fill_nth_js(label: str, value: str, nth: int, timeout_ms: int | None = None) -> str:
    """do fill <标签> <值> --nth <n>：placeholder 定位 + 1-based nth，仍校验可见/readonly。"""
    call = ".fill(val" + (f", {{ timeout: {timeout_ms} }}" if timeout_ms else "") + ")"
    base = Target(kind="placeholder", value=label)
    loc_expr = render_do(base, var="label")
    action = render_do(with_nth(base, nth), var="label")
    return (
        "async page => {"
        f" const val = {json.dumps(value, ensure_ascii=False)};"
        f" const label = {json.dumps(label, ensure_ascii=False)};"
        f" const nth = {nth};"
        " const loc = " + loc_expr + ";"
        " const n = await loc.count();"
        + _preflight_js(timeout_ms) +
        " if (!n) throw new Error('找不到 placeholder 为 ' + JSON.stringify(label) + ' 的输入框（do fill 只按 placeholder 找）');"
        " if (nth > n) throw new Error('匹配选择器的元素只有 ' + n + ' 个，--nth ' + nth + ' 超出范围：' + JSON.stringify({placeholder: label, nth: nth, total: n}) + '；换 --selector <css> 或先 do snapshot 看页面');"
        " const info = await loc.evaluateAll(els => els.map((e, i) => ({i, visible: !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length), readOnly: !!(e.readOnly || e.getAttribute('readonly')), tag: e.tagName.toLowerCase(), type: e.type || ''})));"
        " const pick = info[nth - 1];"
        " if (!pick.visible) throw new Error('placeholder 为 ' + JSON.stringify(label) + ' 的输入框都不可见：' + JSON.stringify(info));"
        " if (pick.readOnly) throw new Error('placeholder 为 ' + JSON.stringify(label) + ' 的输入框是 readonly → 用 do click 点它再选选项，或换一个可输入的控件');"
        " const pickLoc = " + action + ";"
        " await __aatPreflight(pickLoc, n, 'fill');"
        " await pickLoc" + call + ";"
        " return {filled: pick.i, actual: await pickLoc.inputValue()};"
        "}"
    )


def _dialog_fields(text) -> dict:
    """从被弹窗挡住的错误文本里解析 dialogType/dialogMessage（各截 ≤300）。"""
    m = re.search(r'"([^"]+)" dialog with message "(.*?)"(?:;|\s*$)', str(text or ""))
    if not m:
        return {}
    return {"dialogType": m.group(1)[:300], "dialogMessage": m.group(2)[:300]}


def _timeout_sec(flags: dict) -> float | None:
    """do --timeout <秒>：click/fill 的 Playwright 动作超时（默认 30s）；非法 → usage.bad-value。"""
    raw = flags.get("timeout")
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, str):
        raise usage("--timeout 需要一个秒数", code="usage.bad-value", fix="aatpy do click 查询 --timeout 10")
    try:
        value = float(raw)
    except ValueError:
        raise usage(f"--timeout 不是数字：{raw}", code="usage.bad-value",
                    fix="aatpy do click 查询 --timeout 10")
    if value <= 0:
        raise usage(f"--timeout 必须 > 0：{raw}", code="usage.bad-value",
                    fix="aatpy do click 查询 --timeout 10")
    return value


meta = {"name": "do", "summary": "探索动作（goto/attach/click/fill/press/shot/snapshot/dialog/close）",
        "usage": "aatpy do <goto|attach|click|fill|press|shot|snapshot|dialog|close> [参数...] "
                 "[--session <名>] [--headed] [--url <url>] [--timeout <秒>] [--json]"}


def _client(root, browser: dict, session: str) -> CliDriver:
    return CliDriver(browser.get("cli") or None, session=session, cwd=root)


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    parts = [p for p in (ctx.get("positional") or []) if p != "do"]
    action = parts[0] if parts else None
    if not action:
        raise usage("要做什么动作？", code="usage.missing-arg", fix=ACTION_FIX)
    if action not in ACTIONS:
        raise usage(f"不认识的动作：{action}", code="usage.bad-value", fix=ACTION_FIX)
    # v0.9.18 / #184（R3-a）：--selector / --nth 仅 click/fill；--all 仅 dialog
    selector = flags.get("selector")
    if selector is not None:
        if isinstance(selector, bool) or not isinstance(selector, str) or not selector.strip():
            raise usage("--selector 需要一个非空 CSS 选择器", code="usage.bad-value",
                        fix='aatpy do click --selector ".toolbar .search"')
        selector = selector.strip()
    nth_raw = flags.get("nth")
    nth = None
    if nth_raw is not None:
        text_nth = str(nth_raw).strip() if not isinstance(nth_raw, bool) else ""
        if not text_nth.isdigit() or int(text_nth) < 1:
            raise usage(f"--nth 需要一个正整数（1-based）：{nth_raw!r}", code="usage.bad-value",
                        fix='aatpy do click "查询" --nth 2')
        nth = int(text_nth)
    all_flag = bool(flags.get("all"))
    if selector is not None and action not in ("click", "fill"):
        raise usage(f"--selector 只适用于 click/fill（当前动作 {action}）", code="usage.bad-value",
                    fix="去掉 --selector，或改用 do click/fill")
    if nth is not None and action not in ("click", "fill"):
        raise usage(f"--nth 只适用于 click/fill（当前动作 {action}）", code="usage.bad-value",
                    fix="去掉 --nth，或改用 do click/fill")
    if all_flag and action != "dialog":
        raise usage(f"--all 只对 do dialog 有效（当前动作 {action}）", code="usage.bad-value",
                    fix="去掉 --all，或改用 do dialog dismiss --all")
    timeout_sec = _timeout_sec(flags)
    timeout_ms = int(timeout_sec * 1000) if timeout_sec is not None else None
    run_timeout = int(timeout_sec) + 15 if timeout_sec is not None else None

    config = load_config(root) or {}
    browser = config.get("browser") or {}
    # v0.9.18（P0-4）：来自 .aat/login/state.json 的 expiresAt（仅该字段，无 token）
    from aatpy.core.auth_expiry import parse_iso, warning_for
    try:
        state_doc = json.loads((root / ".aat" / "login" / "state.json").read_text(encoding="utf-8"))
    except Exception:
        state_doc = None
    if isinstance(state_doc, dict):
        expires_dt = parse_iso(state_doc.get("expiresAt"))
        if expires_dt is not None:
            warn = warning_for(int(expires_dt.timestamp()))
            if warn:
                print(f"warning: {warn['message']}", file=sys.stderr)
    session_name, session_id, source = resolve_session(flags, config)
    log = ctx.get("log")
    audit = BrowserAudit(log, browser_session=session_name,
                         browser_session_id=session_id, driver="cli")
    run_id = audit.run_id
    audit.session(source)

    def emit_action(name, ok=True, **fields):
        """统一包装 audit.action：失败的 error 文本里能解析到的弹窗文案附到该次动作。"""
        if not ok and isinstance(fields.get("error"), str):
            for key, value in _dialog_fields(fields["error"]).items():
                fields.setdefault(key, value)
        return audit.action(name, ok=ok, **fields)

    cli = _client(root, browser, session_name)
    out_dir = root / ".aat" / "explore" / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    explore_file = out_dir / "actions.jsonl"
    dir_rel = out_dir.relative_to(root).as_posix()

    def rel(path: Path) -> str:
        return path.relative_to(root).as_posix()

    def record(kind: str, **kw) -> None:
        row = {"kind": kind, **kw, "runId": run_id,
               "browserSessionId": session_id, "browserSession": session_name}
        # R9：explore 不经过 Logger/main 兜底——所有字符串字段（click.text / fill.label /
        # press.key / url / error 等）在这里统一过 redact_record（URL 凭据 + fragment）。
        row = redact_record(row)
        with explore_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def session_fields() -> dict:
        return {"session": session_name, "browserSessionId": session_id, "runId": run_id}

    # R2/R7：本次动作涉及的值（fill 值、URL 的 userinfo/query/fragment 片段等）也可能是
    # CLI 错误回显的片段（含无 scheme 的 `secret@host`）；执行前收集，统一清洗 audit/输出。
    secret_values: list[str] = []

    def add_secrets(values) -> None:
        for value in values or ():
            if isinstance(value, str) and value and value not in secret_values:
                secret_values.append(value)

    if isinstance(flags.get("url"), str):
        add_secrets(url_secrets(flags.get("url")))

    def scrub(text) -> str:
        return scrub_text(text, secret_values)

    def safe_exc(exc):
        """把异常换成文本已清洗的同类异常（G8/R7：URL 凭据片段 / fill 值 / JS 回显不进任何输出）。"""
        return scrub_exception(exc, secret_values)

    def ensure_open(fn):
        """会话没开时先 open 一次再重试——用户不必记住顺序；隐式 open 也进审计。"""
        try:
            return fn()
        except Exception as e:
            if "is not open" not in str(e).lower():
                raise
            try:
                cli.open("about:blank", headed=False)
            except Exception as oe:
                safe = safe_exc(oe)
                emit_action("open", ok=False, target="about:blank",
                             reason="ensure-open", error=scrub(str(safe)))
                raise safe from None
            emit_action("open", target="about:blank", opened=True, reason="ensure-open")
            record("open", url="about:blank", reason="ensure-open")
            return fn()

    try:
        if action == "goto":
            url = parts[1] if len(parts) > 1 else flags.get("url")
            if not url or url is True:
                raise usage("goto 需要 URL", code="usage.missing-arg", fix="aatpy do goto http://...")
            add_secrets(url_secrets(url))
            shown = redact_url(url)
            try:
                opened = cli.navigate(url, headed=bool(flags.get("headed")))
            except Exception as e:
                safe = safe_exc(e)
                emit_action("open", ok=False, target=shown, error=scrub(str(safe)))
                raise safe from None
            shot = out_dir / "goto.png"
            try:
                cli.screenshot(shot)
            except Exception as e:
                safe = safe_exc(e)
                emit_action("open" if opened else "goto", ok=False, target=shown,
                             opened=opened, error=scrub(str(safe)))
                raise safe from None
            shot_rel = rel(shot)
            emit_action("open" if opened else "goto", target=shown, opened=opened, evidence=shot_rel)
            record("goto", url=shown, shot=shot_rel, opened=opened)
            return {"data": {"action": "goto", "url": shown, "shot": shot_rel, "dir": dir_rel,
                             "opened": opened, **session_fields()}, "exitCode": EXIT["OK"]}

        if action == "attach":
            want_url = flags.get("url")
            if want_url is True:
                raise usage("--url 需要一个 URL", code="usage.bad-value",
                            fix="aatpy do attach --url http://...")
            if isinstance(want_url, str):
                add_secrets(url_secrets(want_url))
            shown_want = redact_url(want_url) if isinstance(want_url, str) else want_url
            try:
                current = cli.current_url()
            except AatError as e:
                safe = safe_exc(e)
                emit_action("attach", ok=False, target=shown_want, error=scrub(str(safe)))
                raise safe from None
            except Exception as e:
                msg = scrub(str(e))
                emit_action("attach", ok=False, target=shown_want, error=msg)
                raise env(f"会话探测失败：{msg}", code="env.session-unavailable",
                          fix=f"若有弹窗先 aatpy do dialog dismiss --session {session_name}；"
                              "再确认 browser.cli 可用")
            if current is not None:
                add_secrets(url_secrets(current))
                shown_current = redact_url(current)
                emit_action("attach", target=shown_current, opened=False)
                record("attach", url=shown_current, opened=False)
                return {"data": {"action": "attach", "url": shown_current, "opened": False,
                                 **session_fields()}, "exitCode": EXIT["OK"]}
            if not want_url:
                emit_action("attach", ok=False, error="browser is not open")
                raise env(f"会话 {session_name} 没有打开的页面", code="env.browser-not-open",
                          fix=f"aatpy do attach --url <url> --session {session_name} 打开新页，"
                              f"或 aatpy do goto <url> --session {session_name}")
            try:
                cli.open(want_url, headed=bool(flags.get("headed")))
            except Exception as e:
                safe = safe_exc(e)
                emit_action("attach", ok=False, target=shown_want, opened=True,
                             error=scrub(str(safe)))
                raise safe from None
            emit_action("attach", target=shown_want, opened=True)
            record("attach", url=shown_want, opened=True)
            return {"data": {"action": "attach", "url": shown_want, "opened": True,
                             **session_fields()}, "exitCode": EXIT["OK"]}

        if action == "click":
            if selector is not None:
                if len(parts) > 1:
                    raise usage("--selector 与文字定位互斥（click 后不能再给文字）",
                                code="usage.bad-value",
                                fix='aatpy do click --selector ".toolbar .search"')
                shown_text = None
                shown_selector = scrub(selector)
                target = shown_selector[:200]
                js = _click_selector_js(selector, nth, timeout_ms)
            else:
                text = parts[1] if len(parts) > 1 else None
                if not text:
                    raise usage("click 需要元素文字", code="usage.missing-arg",
                                fix='aatpy do click "查询"')
                add_secrets(url_secrets(text) if "://" in str(text) else [])
                shown_text = scrub(str(text))
                target = shown_text[:200]
                js = _click_nth_js(text, nth, timeout_ms) if nth else _click_js(text, timeout_ms)
            try:
                ensure_open(lambda: cli.run_code(js, timeout=run_timeout))
                shot = out_dir / f"click-{len(list(out_dir.glob('click-*.png'))) + 1}.png"
                cli.screenshot(shot)
            except Exception as e:
                safe = safe_exc(e)
                emit_action("click", ok=False, target=target, error=scrub(str(safe)))
                raise safe from None
            shot_rel = rel(shot)
            emit_action("click", target=target, evidence=shot_rel)
            if selector is not None:
                extra = {"nth": nth} if nth else {}
                record("click", selector=shown_selector, shot=shot_rel, **extra)
                data = {"action": "click", "selector": shown_selector, "shot": shot_rel,
                        "dir": dir_rel, **extra, **session_fields()}
            else:
                extra = {"nth": nth} if nth else {}
                record("click", text=shown_text, shot=shot_rel, **extra)
                data = {"action": "click", "text": shown_text, "shot": shot_rel, "dir": dir_rel,
                        **extra, **session_fields()}
            return {"data": data, "exitCode": EXIT["OK"]}

        if action == "fill":
            if selector is not None:
                if len(parts) < 2:
                    raise usage("fill --selector 需要值", code="usage.missing-arg",
                                fix='aatpy do fill --selector "#accidentNo" "905…"')
                if len(parts) > 2:
                    raise usage("--selector 与标签定位互斥（fill 的 positional 只留 <值>）",
                                code="usage.bad-value",
                                fix='aatpy do fill --selector "#accidentNo" "905…"')
                label, value = selector, parts[1]
                add_secrets([value] if isinstance(value, str) else [])
                shown_label = scrub(selector)
                target = shown_label[:200]
                js = _fill_selector_js(selector, value, nth, timeout_ms)
            else:
                if len(parts) < 3:
                    raise usage("fill 需要 标签 和 值", code="usage.missing-arg",
                                fix='aatpy do fill "请输入用户名" 010400')
                label, value = parts[1], parts[2]
                add_secrets([value] if isinstance(value, str) else [])
                if "://" in str(label):
                    add_secrets(url_secrets(label))
                shown_label = scrub(str(label))
                target = shown_label[:200]
                js = _fill_nth_js(label, value, nth, timeout_ms) if nth else _fill_js(label, value, timeout_ms)
            try:
                result = ensure_open(lambda: cli.run_code(js, timeout=run_timeout))
            except Exception as e:
                # CLI 报错可能把 run-code 的 JS 原样回显：先清洗值，再进 audit / explore / stderr / --json
                safe = scrub_exception(e, secret_values)
                emit_action("fill", ok=False, target=target, error=scrub(str(safe)))
                raise safe from None
            emit_action("fill", target=target)
            extra = {"nth": nth} if nth else {}
            if selector is not None:
                record("fill", selector=shown_label, value="***", **extra)
                data = {"action": "fill", "label": shown_label, "selector": shown_label,
                        "dir": dir_rel, **extra, **session_fields()}
            else:
                record("fill", label=shown_label, value="***", **extra)
                data = {"action": "fill", "label": shown_label, "dir": dir_rel,
                        **extra, **session_fields()}
            actual = result.get("actual") if isinstance(result, dict) else None
            if isinstance(actual, str):
                data["actual"] = actual[:200]
                matched = actual == value
                data["valueMatched"] = matched
                if not matched:
                    data["warnings"] = ["fill-mismatch"]
                    print("warning: do fill 回读值与输入不一致（valueMatched=false, fill-mismatch）；"
                          "页面可能截断/格式化/拒绝输入", file=sys.stderr)
            return {"data": data, "exitCode": EXIT["OK"]}

        if action == "press":
            key = parts[1] if len(parts) > 1 else "Enter"
            add_secrets(url_secrets(key) if "://" in str(key) else [])
            shown_key = scrub(str(key))
            try:
                ensure_open(lambda: cli.run_code(
                    f"async page => {{ await page.keyboard.press({json.dumps(key)}); return 1; }}"))
            except Exception as e:
                safe = safe_exc(e)
                emit_action("press", ok=False, target=shown_key, error=scrub(str(safe)))
                raise safe from None
            emit_action("press", target=shown_key)
            record("press", key=shown_key)
            return {"data": {"action": "press", "key": shown_key, "dir": dir_rel,
                             **session_fields()}, "exitCode": EXIT["OK"]}

        if action == "shot":
            raw_name = parts[1] if len(parts) > 1 else None
            if isinstance(raw_name, str) and "://" in raw_name:
                # R6/R7：shot 名若写成 URL，只取 hash 路由 / path 末段，别让凭据进文件名
                name = page_name_from_url(raw_name) or "shot"
            elif raw_name is not None:
                name = str(raw_name)
            else:
                name = f"shot-{len(list(out_dir.glob('shot-*.png'))) + 1}"
            shot = out_dir / f"{name}.png"
            try:
                ensure_open(lambda: cli.screenshot(shot))
            except Exception as e:
                safe = safe_exc(e)
                emit_action("shot", ok=False, error=scrub(str(safe)))
                raise safe from None
            shot_rel = rel(shot)
            emit_action("shot", target=shot_rel, evidence=shot_rel)
            record("shot", shot=shot_rel)
            return {"data": {"action": "shot", "shot": shot_rel, "dir": dir_rel,
                             **session_fields()}, "exitCode": EXIT["OK"]}

        if action == "snapshot":
            try:
                url = ensure_open(lambda: cli.run_code("async page => await page.url()")) or ""
                title = cli.run_code("async page => await page.title()") or ""
                nodes = cli.run_code(_SNAPSHOT_JS) or []
            except Exception as e:
                safe = safe_exc(e)
                emit_action("snapshot", ok=False, error=scrub(str(safe)))
                raise safe from None
            add_secrets(url_secrets(url))
            shown_snap = redact_url(url)
            snap = out_dir / "snapshot.json"
            if isinstance(nodes, list):
                for node in nodes:
                    if (isinstance(node, dict) and isinstance(node.get("href"), str)
                            and node["href"]):
                        node["href"] = redact_url(node["href"])[:200]
            snap.write_text(json.dumps(nodes, ensure_ascii=False, indent=2), encoding="utf-8")
            snap_rel = rel(snap)
            emit_action("snapshot", target=shown_snap, count=len(nodes), evidence=snap_rel)
            record("snapshot", url=shown_snap, count=len(nodes))
            return {"data": {"action": "snapshot", "url": shown_snap, "title": title,
                             "nodes": len(nodes), "path": snap_rel, "dir": dir_rel,
                             **session_fields()}, "exitCode": EXIT["OK"]}

        if action == "dialog":
            mode = parts[1] if len(parts) > 1 else None
            if not mode:
                raise usage("dialog 需要模式", code="usage.missing-arg",
                            fix="aatpy do dialog dismiss 或 aatpy do dialog accept")
            if mode not in ("dismiss", "accept"):
                raise usage(f"不认识的 dialog 模式：{mode}", code="usage.bad-value",
                            fix="只支持 dismiss / accept：aatpy do dialog dismiss")
            audit_action = "dialog-dismiss" if mode == "dismiss" else "dialog-accept"
            handled = 0
            try:
                if all_flag:
                    while handled < 20:
                        if not cli.dialog(mode):
                            break
                        handled += 1
                elif cli.dialog(mode):
                    handled = 1
            except AatError as e:
                safe = safe_exc(e)
                emit_action(audit_action, ok=False, mode=mode, handled=handled,
                            error=scrub(str(safe)))
                raise safe from None
            except Exception as e:
                msg = scrub(str(e))
                emit_action(audit_action, ok=False, mode=mode, handled=handled, error=msg)
                raise env(f"处理弹窗失败（{mode}）：{msg}", code="env.do-failed",
                          fix=f"先 aatpy do attach --session {session_name} 或 "
                              f"aatpy do snapshot --session {session_name} 确认页面；弹窗可能已经消失")
            truncated = bool(all_flag and handled >= 20)
            if truncated:
                print("warning: 已达到单次 --all 上限 20 条，可能还有弹窗；再执行一次",
                      file=sys.stderr)
            emit_action(audit_action, mode=mode, handled=handled)
            record("dialog", mode=mode, handled=handled, all=all_flag, truncated=truncated)
            return {"data": {"action": "dialog", "mode": mode, "all": all_flag,
                             "handled": handled,
                             "dismissed": bool(mode == "dismiss" and handled > 0),
                             "accepted": bool(mode == "accept" and handled > 0),
                             "truncated": truncated, **session_fields()},
                    "exitCode": EXIT["OK"]}

        if action == "close":
            # 幂等：CliDriver.close 吞异常；会话本来就没开也算收尾成功
            cli.close()
            emit_action("close")
            record("close")
            return {"data": {"action": "close", "closed": True, **session_fields()},
                    "exitCode": EXIT["OK"]}

        raise usage(f"不认识的动作：{action}", code="usage.bad-value", fix=ACTION_FIX)
    except AatError:
        raise                       # usage/content 原样冒上去，别裹成 env
    except Exception as e:
        msg = scrub(str(e))
        record("error", action=action, error=msg[:300], **_dialog_fields(msg))
        raise env(f"动作失败：{msg}", code="env.do-failed",
                  fix=f"先 aatpy do attach --session {session_name} 或 aatpy do snapshot 看页面；"
                      "弹窗先 aatpy do dialog dismiss；再看 .aat/explore/ 下的 actions.jsonl")


def render(d):
    action = d.get("action")
    sess = f"{d.get('session', '-')}（{d.get('browserSessionId', '-')}）"
    if action == "dialog":
        if not d.get("handled"):
            return f"当前没有待处理的弹窗（无操作）\n  会话：{sess}"
        line = f"已处理弹窗：{d.get('mode')}（{d.get('handled')} 条）"
        if d.get("truncated"):
            line += "\n  已达单次 --all 上限 20 条，可能还有弹窗；再执行一次"
        return f"{line}\n  会话：{sess}"
    if action == "close":
        return f"已关闭浏览器会话：{sess}"
    if action == "attach":
        verb = "已在会话中打开" if d.get("opened") else "已附着会话"
        return f"{verb}：{d.get('url')}\n  会话：{sess}"
    if d.get("url"):
        return f"已打开：{d['url']}\n  截图：{d.get('shot', '-')}\n  证据目录：{d['dir']}"
    if d.get("nodes") is not None:
        return f"快照：{d['nodes']} 个可交互元素（{d.get('title', '')}）\n  写入 {d['path']}"
    return f"完成：{d['action']}\n  截图：{d.get('shot', '-')}\n  证据目录：{d['dir']}"
