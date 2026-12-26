"""login —— 一次人工登录，之后全自动。

三种模式（会话沿用 `--session` / `browser.cliSession`，默认 `default`，跨命令续用）：

- 首次登录：开可见窗口 → 填账号密码（可选）→ 截验证码 → 无答案就把图抛出来问人（exit 4，
  写 `.aat/login/question.json`）→ 轮询登录成功 → 存登录态 + `.aat/login/state.json`；
- 验证码续跑（带 `--captcha <答案>`）：从 `question.json` 取默认参数，**不重新 open**（否则验证码会换），
  按需补填账号密码 → 填验证码 + 提交 → 轮询成功 → 存登录态并删除 question；
- `--save-only`：从已登录会话单独保存 `auth-state.json`，不导航、不填表、不轮询。

密码来源三选一：`--password-env <VAR>`（推荐）、`--password-stdin`（推荐）、`--password`（保留但弃用告警）。
密码值、验证码答案只存在于内存（构造填表 JS），不写入日志/问题/状态/探索证据。
"""
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from aatpy.core.audit import BrowserAudit
from aatpy.core.auth_expiry import expiry_from_file, expiry_iso
from aatpy.core.browser_session import resolve_session
from aatpy.core.clidriver import CliDriver, CliError
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, AatError, env, usage
from aatpy.core.redact import redact_url, scrub_exception, scrub_text, url_secrets

meta = {"name": "login", "summary": "登录一次：验证码问人一次，之后无头自动跑",
        "usage": "aatpy login --url <登录页> [--session <名>] [--save <文件>] [--timeout <秒>] "
                 "[--user-selector <css>] [--user <账号>] [--password-selector <css>] "
                 "(--password-env <VAR> | --password-stdin | --password <密码>) "
                 "[--captcha-selector <css>] [--captcha-input <css>] [--submit <css>] "
                 "[--captcha <答案>] [--save-only] [--json]"}

POLL_SECONDS = 2
PLAIN_PASSWORD_WARNING = (
    "warning: --password 明文会进 shell 历史与子进程参数；改用 --password-env 或 --password-stdin")
SAVE_ONLY_FORBIDDEN = ("captcha-selector", "captcha-input", "submit", "captcha",
                       "user", "user-selector", "password", "password-env", "password-stdin",
                       "password-selector")
CAPTCHA_TRIO = ("captcha-selector", "captcha-input", "submit")

# ---- 登录表单自动识别（selector 可选） -------------------------------------------
# 页面里探一遍 input / button / img 的关键属性；Python 侧按关键词 + 几何位置分类出
# 用户名 / 密码 / 验证码输入框 / 验证码图片 / 提交按钮 的 CSS 选择器。
# 显式 --*-selector 永远优先；自动识别只在没给对应 flag 时兜底。
FORM_PROBE_JS = r"""async page => JSON.stringify(await page.evaluate(() => {
  const __aatFormProbe = true;
  const esc = (s) => String(s).replace(/\\/g, '\\\\').replace(/"/g, '\\"');
  const selOf = (el) => {
    if (el.id) return '#' + el.id;
    for (const a of ['data-testid', 'name', 'placeholder', 'aria-label']) {
      const v = el.getAttribute(a);
      if (v) return el.tagName.toLowerCase() + '[' + a + '="' + esc(v) + '"]';
    }
    let node = el, parts = [], depth = 0;
    while (node && node.nodeType === 1 && depth < 4) {
      if (node.id) { parts.unshift('#' + node.id); break; }
      const tag = node.tagName.toLowerCase();
      if (tag === 'body' || tag === 'html') break;
      const sibs = node.parentElement ? [...node.parentElement.children].filter((c) => c.tagName === node.tagName) : [];
      parts.unshift(tag + (sibs.length > 1 ? ':nth-of-type(' + (sibs.indexOf(node) + 1) + ')' : ''));
      node = node.parentElement;
      depth += 1;
    }
    return parts.join(' > ');
  };
  const pick = (el) => {
    const r = el.getBoundingClientRect();
    return {
      tag: el.tagName.toLowerCase(),
      type: (el.getAttribute('type') || '').toLowerCase(),
      id: el.id || '',
      name: el.getAttribute('name') || '',
      placeholder: el.getAttribute('placeholder') || '',
      autocomplete: el.getAttribute('autocomplete') || '',
      ariaLabel: el.getAttribute('aria-label') || '',
      testid: el.getAttribute('data-testid') || '',
      alt: el.getAttribute('alt') || '',
      src: el.getAttribute('src') || '',
      cls: typeof el.className === 'string' ? el.className : '',
      text: (el.innerText || el.value || '').trim().slice(0, 80),
      visible: !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length),
      rect: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) },
      sel: selOf(el),
    };
  };
  return {
    url: location.href,
    inputs: [...document.querySelectorAll('input')].map(pick),
    buttons: [...document.querySelectorAll('button, input[type=submit], input[type=button], [role=button]')].map(pick),
    images: [...document.querySelectorAll('img')].map(pick),
  };
}))"""

_CAPTCHA_HINT = re.compile(r"验证码|图形码|校验码|动态码|图片码|captcha|vcode|verify|checkcode|authcode", re.I)
_USER_HINT = re.compile(r"用户名|帐号|账号|工号|用户|手机号|手机|邮箱|username|user|account|login|mobile|phone|email", re.I)
_IMAGE_HINT = re.compile(r"captcha|验证码|vcode|verify|checkcode|kaptcha|authcode", re.I)
_SUBMIT_HINT = re.compile(r"登\s*录|立即登录|login|sign\s*in|提交|确定|下一步", re.I)
_FORM_KEYS = ("placeholder", "name", "id", "ariaLabel", "autocomplete", "text", "alt", "src", "cls")
# #215 P1：没有关键词提示时，验证码图靠几何置信门槛兜底选。
# 华泰登录页曾把 16×16 的 logo / 顶部导航图当 captcha.png；没有把握宁可不选，
# 让 login 报 usage.missing-arg 并提示用 --captcha-selector 显式指定。
_CAPTCHA_MAX_DISTANCE = 300.0
_CAPTCHA_MIN_W = 40.0
_CAPTCHA_MIN_H = 20.0
_CAPTCHA_MIN_AREA = 800.0
_CAPTCHA_TOP_MARGIN = 80.0
_CAPTCHA_MAX_ASPECT = 6.0


def _visible(el: dict) -> bool:
    return el.get("visible", True) is not False


def _el_hint(el: dict) -> str:
    return " ".join(str(el.get(key) or "") for key in _FORM_KEYS)


def _center(el: dict):
    rect = el.get("rect") or {}
    try:
        return (float(rect.get("x", 0)) + float(rect.get("w", 0)) / 2.0,
                float(rect.get("y", 0)) + float(rect.get("h", 0)) / 2.0)
    except (TypeError, ValueError):
        return None


def _dist(a: dict, b: dict):
    pa, pb = _center(a), _center(b)
    if pa is None or pb is None:
        return None
    return abs(pa[0] - pb[0]) + abs(pa[1] - pb[1])


def _nearest(target: dict, candidates: list[dict], limit: float = 600.0):
    best, best_d = None, None
    for el in candidates:
        d = _dist(target, el)
        if d is None:
            continue
        if best_d is None or d < best_d:
            best, best_d = el, d
    if best is not None and best_d is not None and best_d <= limit:
        return best
    return None


def _valid_rect(el: dict):
    """返回 (x,y,w,h)；缺 rect 或值坏了返回 None（旧数据兼容：不做几何门槛）。"""
    rect = el.get("rect")
    if not isinstance(rect, dict) or any(k not in rect for k in ("x", "y", "w", "h")):
        return None
    try:
        x, y, w, h = (float(rect.get(k)) for k in ("x", "y", "w", "h"))
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return x, y, w, h


def _captcha_image_geometry(el: dict):
    """几何置信判断：True=合格，False=明显不像验证码，None=没有 rect（旧行为兜底）。"""
    rect = _valid_rect(el)
    if rect is None:
        return None
    _x, y, w, h = rect
    if w < _CAPTCHA_MIN_W or h < _CAPTCHA_MIN_H or w * h < _CAPTCHA_MIN_AREA:
        return False
    if y < _CAPTCHA_TOP_MARGIN:
        return False
    if max(w / h, h / w) > _CAPTCHA_MAX_ASPECT:
        return False
    return True


def _captcha_image_candidate(captcha_el: dict | None, images: list[dict]):
    """选验证码图：关键词命中优先；否则只接受几何置信合格的最近图。

    - 有 `_IMAGE_HINT` 命中的图仍照旧直接采用（多个 hint 时取离输入框最近的）；
    - 无 hint 时必须同时满足：离验证码输入框 Manhattan ≤300、rect ≥40×20 且面积
      ≥800、不在顶部 y<80、长宽比 ≤6。多个合格候选按 (距离, 面积) 取最优；
    - 旧数据缺 rect 时保留旧的最近邻 600 兜底，不因新门槛把旧夹具一刀切死；
    - 没有把握返回 None（调用方会提示 --captcha-selector），不拿 logo 凑数。
    """
    hinted = [e for e in images if _IMAGE_HINT.search(_el_hint(e))]
    if hinted:
        if captcha_el is not None:
            near = _nearest(captcha_el, hinted)
            if near is not None:
                return near
        return hinted[0]
    if captcha_el is None:
        return None
    confident, legacy = [], []
    for el in images:
        verdict = _captcha_image_geometry(el)
        if verdict is True:
            confident.append(el)
        elif verdict is None:
            legacy.append(el)
    if confident:
        best, best_key = None, None
        for el in confident:
            d = _dist(captcha_el, el)
            if d is None or d > _CAPTCHA_MAX_DISTANCE:
                continue
            _x, _y, w, h = _valid_rect(el)
            key = (d, -(w * h))
            if best_key is None or key < best_key:
                best, best_key = el, key
        return best
    return _nearest(captcha_el, legacy, limit=600.0)


def classify_login_form(probe: dict) -> dict:
    """把登录页探测结果分类成 login 的 5 个 CSS 选择器（能认出几个算几个）。

    返回 {"user","password","captcha","captchaInput","submit"}，值为 CSS 选择器或 None。
    只看可见元素；关键词来自 placeholder/name/id/aria-label/autocomplete/text/alt/src/class。
    """
    out = {"user": None, "password": None, "captcha": None,
           "captchaInput": None, "submit": None}
    if not isinstance(probe, dict):
        return out
    inputs = [e for e in (probe.get("inputs") or []) if isinstance(e, dict) and _visible(e)]
    buttons = [e for e in (probe.get("buttons") or []) if isinstance(e, dict) and _visible(e)]
    images = [e for e in (probe.get("images") or []) if isinstance(e, dict) and _visible(e)]

    password_el = next((e for e in inputs if e.get("type") == "password"), None)
    if password_el is not None:
        out["password"] = password_el.get("sel") or None

    captcha_el = None
    for e in inputs:
        if e is password_el:
            continue
        if _CAPTCHA_HINT.search(_el_hint(e)):
            captcha_el = e
            out["captchaInput"] = e.get("sel") or None
            break

    rest = [e for e in inputs if e is not password_el and e is not captcha_el]
    for e in rest:
        if _USER_HINT.search(_el_hint(e)):
            out["user"] = e.get("sel") or None
            break
    if not out["user"]:
        for e in rest:
            if str(e.get("type") or "") in ("", "text", "email", "tel", "search", "number"):
                out["user"] = e.get("sel") or None
                break

    # 验证码图片：先按 src/alt/id/class 的验证码关键词找；否则只选几何置信合格的最近图
    cap_img = _captcha_image_candidate(captcha_el, images)
    if cap_img is not None:
        out["captcha"] = cap_img.get("sel") or None
        if captcha_el is None:
            # 有验证码图、没按关键词认出输入框：取离图最近的非密码文本框
            near = _nearest(cap_img, [e for e in inputs if e is not password_el],
                            limit=500.0)
            if near is not None:
                out["captchaInput"] = near.get("sel") or None

    for e in buttons:
        text = "%s %s" % (e.get("text") or "", e.get("value") or "")
        if _SUBMIT_HINT.search(text):
            out["submit"] = e.get("sel") or None
            break
    if not out["submit"]:
        submit_el = next((e for e in buttons if e.get("type") == "submit"), None)
        if submit_el is None and buttons:
            submit_el = buttons[-1]
        if submit_el is not None:
            out["submit"] = submit_el.get("sel") or None
    return out


def _detect_login_form(cli) -> dict:
    """自动识别登录表单；探测失败/页面不是登录页就返回空（不抬高错误级别）。"""
    try:
        probe = cli.run_code(FORM_PROBE_JS)
    except Exception:
        return {}
    return classify_login_form(probe if isinstance(probe, dict) else {})


def _snapshot(cli) -> dict:
    info = cli.run_code(
        "async page => JSON.stringify({"
        "url: page.url(),"
        "keys: await page.evaluate(() => Object.keys(localStorage).length),"
        "pwd: await page.locator('input[type=password]').count()"
        "})") or {}
    return info if isinstance(info, dict) else {}


def _logged_in(before: dict, now: dict) -> bool:
    return bool(now) and (
        now.get("url") != before.get("url")
        or int(now.get("keys") or 0) > int(before.get("keys") or 0)
        or (int(before.get("pwd") or 0) > 0 and int(now.get("pwd") or 0) == 0)
    )


def _rel_or_abs(root: Path, path: Path) -> str:
    """项目根内 → 相对正斜杠路径；根外 → 原样绝对路径。"""
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(path)


def _load_question(root: Path) -> dict | None:
    p = root / ".aat" / "login" / "question.json"
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def _write_question(root: Path, doc: dict) -> None:
    p = root / ".aat" / "login" / "question.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _remove_question(root: Path) -> None:
    p = root / ".aat" / "login" / "question.json"
    try:
        p.unlink()
    except FileNotFoundError:
        pass


def _write_state(root: Path, *, run_id, session_id, session_name, save_rel, mode, url,
                 expires_at=None) -> None:
    """`.aat/login/state.json`：登录/保存成功后的元数据（不含任何凭据）。"""
    doc = {
        "schemaVersion": 1,
        "savedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    if expires_at:
        doc["expiresAt"] = expires_at
    doc.update({
        "runId": run_id,
        "browserSessionId": session_id,
        "browserSession": session_name,
        "save": save_rel,
        "mode": mode,
        "url": redact_url(url or "") if url else "",
    })
    p = root / ".aat" / "login" / "state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _flag_text(flags: dict, key: str, *, fix: str) -> str | None:
    """取一个字符串型 flag；缺省 → None；`--x` 无值（True）或空串 → usage.bad-value。"""
    if key not in flags or flags.get(key) is None:
        return None
    value = flags[key]
    if isinstance(value, bool) or not isinstance(value, str) or not value.strip():
        raise usage(f"--{key} 需要一个非空值", code="usage.bad-value", fix=fix)
    return value


def _resolve_password(flags: dict) -> tuple[str | None, str | None]:
    """校验并读取密码来源（在启动浏览器之前完成）；返回 (密码值, 来源)。不打印值。"""
    present = [k for k in ("password-env", "password-stdin", "password")
               if k in flags and flags.get(k) is not None]
    if len(present) > 1:
        raise usage("密码来源只能给一种：--password-env / --password-stdin / --password",
                    code="usage.bad-value", fix="只保留一种密码来源")
    if not present:
        return None, None
    if present[0] == "password-env":
        var = flags.get("password-env")
        if isinstance(var, bool) or not isinstance(var, str) or not var.strip():
            raise usage("--password-env 需要一个环境变量名", code="usage.bad-value",
                        fix="如 --password-env AAT_LOGIN_PASSWORD（不要把密码写进参数或文件）")
        value = os.environ.get(var)
        if not value:
            raise usage(f"环境变量 {var} 没有设置或为空", code="usage.password-env-missing",
                        fix=f"先设置环境变量再重试：export {var}=...（Windows：set {var}=...）；"
                            "不要把密码写进参数或文件")
        return value, "env"
    if present[0] == "password-stdin":
        try:
            line = sys.stdin.readline() if sys.stdin is not None else ""
        except Exception:
            line = ""
        value = line.rstrip("\n")
        if value.endswith("\r"):
            value = value[:-1]
        if not value:
            raise usage("--password-stdin 没有读到密码（空或 EOF）", code="usage.password-stdin-empty",
                        fix="用管道传入一行密码：echo <密码> | aatpy login ... --password-stdin"
                            "（PowerShell：'<密码>' | aatpy login ... --password-stdin）")
        return value, "stdin"
    # --password：保留功能但弃用；stderr 告警，不影响退出码
    value = flags.get("password")
    if isinstance(value, bool) or not isinstance(value, str) or value == "":
        raise usage("--password 需要一个密码值", code="usage.bad-value",
                    fix="改用 --password-env <VAR> 或 --password-stdin")
    print(PLAIN_PASSWORD_WARNING, file=sys.stderr)
    return value, "argv"


def _sanitized(exc, values):
    """清洗外部 CLI 错误里可能回显的已知敏感值（密码/验证码答案/账号）。"""
    safe = scrub_exception(exc, values)
    return safe, scrub_text(str(safe), values)


def _fill(cli, selector: str, value: str, audit: BrowserAudit, field: str, values=()) -> None:
    """填一个字段：值只进 JS 字符串，不进审计（CLI 错误文本回显 JS 时先清洗）。"""
    js = ("async page => { await page.locator(%s).first().fill(%s); return 1; }"
          % (json.dumps(selector), json.dumps(value)))
    try:
        cli.run_code(js)
    except (CliError, AatError) as e:
        safe, text = _sanitized(e, values)
        audit.action("login-fill", ok=False, target=selector, field=field, error=text)
        raise safe from None
    audit.action("login-fill", target=selector, field=field)


def _submit(cli, selector: str, audit: BrowserAudit, values=()) -> None:
    js = "async page => { await page.locator(%s).first().click(); return 1; }" % json.dumps(selector)
    try:
        cli.run_code(js)
    except (CliError, AatError) as e:
        safe, text = _sanitized(e, values)
        audit.action("login-submit", ok=False, target=selector, error=text)
        raise safe from None
    audit.action("login-submit", target=selector)


def _save_state(cli, save: Path, audit: BrowserAudit, root: Path, values=()) -> None:
    target = _rel_or_abs(root, save)
    try:
        cli.save_state(save)
    except (CliError, AatError) as e:
        safe, text = _sanitized(e, values)
        audit.action("state-save", ok=False, target=target, error=text)
        raise safe from None
    audit.action("state-save", target=target)


def _probe_session(cli, audit: BrowserAudit, session_name: str, values=()) -> dict:
    """续跑/--save-only 先确认会话里有页面；未开与其它失败映射成不同错误码。"""
    try:
        return _snapshot(cli)
    except CliError as e:
        # R5：分类必须用**清洗前**的原始 CLI 文本——密码/账号/答案若恰是 "is not open"
        # 的子串（如 open / not / is），清洗后的 text 会把关键字打码，导致误分类；
        # 清洗后的 text 只用于展示/落盘。
        raw = str(e).lower()
        safe, text = _sanitized(e, values)
        audit.action("attach", ok=False, error=text)
        if "is not open" in raw:
            raise env(f"会话 {session_name} 没有打开的页面，无法续跑或保存登录态",
                      code="env.browser-not-open",
                      fix=f"先 aatpy login --url <登录页> --session {session_name} 重新开始，"
                          f"或 aatpy do attach --url <url> --session {session_name}")
        raise env(f"会话探测失败：{text}", code="env.session-unavailable",
                  fix=f"若有弹窗先 aatpy do dialog dismiss --session {session_name}；再确认 CLI/浏览器可用")
    except AatError as e:
        safe, text = _sanitized(e, values)
        audit.action("attach", ok=False, error=text)
        raise safe from None
    except Exception as e:
        text = scrub_text(str(e), values)
        audit.action("attach", ok=False, error=text)
        raise env(f"会话探测失败：{text}", code="env.session-unavailable",
                  fix=f"若有弹窗先 aatpy do dialog dismiss --session {session_name}；再确认 CLI/浏览器可用")


def _poll_login(cli, before: dict, timeout: int):
    """轮询登录是否完成；返回 (是否成功, 最后一次快照)。"""
    deadline = time.time() + timeout
    now = before
    while time.time() < deadline:
        time.sleep(POLL_SECONDS)
        now = _snapshot(cli)
        if _logged_in(before, now):
            return True, now
    return False, now


def _remember_config(root: Path, save: Path, url: str) -> dict:
    """把这次登录的产物记进 .aat/config.json：browser.authState＋baseUrl（空/演示默认时）。

    gen 只有看到 config.browser.authState 才会生成 support/auth.ts 注入登录态、run 也会用它；
    以前这一步要手改 config（v0.9.3 实测「从 skill 掉出去」的一步）。只改这两个键、其余原样；
    config 不存在/坏 JSON 就不动（不新增出错路径）。返回实际写入的 {键: 值}。
    """
    p = root / ".aat" / "config.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(doc, dict):
        return {}
    changed = {}
    browser = doc.get("browser")
    if not isinstance(browser, dict):
        browser = {}
        doc["browser"] = browser
    save_rel = _rel_or_abs(root, save)
    if browser.get("authState") != save_rel:
        browser["authState"] = save_rel
        changed["browser.authState"] = save_rel
    current = doc.get("baseUrl")
    demo_default = isinstance(current, str) and current.rstrip("/") == "http://127.0.0.1:4173"
    if (not isinstance(current, str) or not current.strip() or demo_default) and isinstance(url, str):
        from urllib.parse import urlsplit
        try:
            parts = urlsplit(url)
            netloc = parts.netloc.rpartition("@")[2]
            if parts.scheme in ("http", "https") and netloc:
                doc["baseUrl"] = f"{parts.scheme}://{netloc}"
                changed["baseUrl"] = doc["baseUrl"]
        except ValueError:
            pass
    if changed:
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return changed


def _finish_success(cli, root: Path, save: Path, audit: BrowserAudit, *, url: str, mode: str,
                    run_id, session_id, session_name, values=()) -> dict:
    """登录/保存成功：存登录态 → 写 state.json → 删 question.json → 记 config → 返回 data。"""
    _save_state(cli, save, audit, root, values)
    exp = expiry_from_file(save)
    _write_state(root, run_id=run_id, session_id=session_id, session_name=session_name,
                 save_rel=_rel_or_abs(root, save), mode=mode, url=url,
                 expires_at=expiry_iso(exp) if exp is not None else None)
    _remove_question(root)
    changed = _remember_config(root, save, url)
    shown_url = redact_url(url or "")
    data = {"saved": str(save), "url": shown_url, "session": session_name,
            "browserSessionId": session_id, "runId": run_id,
            "captchaImage": None, "saveOnly": mode == "save-only"}
    if changed:
        data["config"] = changed
    return {"data": data, "exitCode": EXIT["OK"]}


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    cfg = load_config(root) or {}
    browser = cfg.get("browser") or {}
    save_only = bool(flags.get("save-only"))
    resume = flags.get("captcha") is not None

    if save_only:
        mixed = [k for k in SAVE_ONLY_FORBIDDEN if k in flags and flags.get(k) is not None]
        if mixed:
            names = "、".join(f"--{k}" for k in mixed)
            raise usage(f"--save-only 不能和登录/验证码参数混用：{names}", code="usage.bad-value",
                        fix="--save-only 只保存已登录会话；要登录就去掉 --save-only 与这些参数")

    # question.json 只在续跑时作为默认值；显式 --session 指到别的会话时忽略它
    question = _load_question(root) if resume else None
    fallback = question.get("session") if isinstance(question, dict) else None
    if not isinstance(fallback, str) or not fallback.strip():
        fallback = None
    session_name, session_id, source = resolve_session(flags, cfg, fallback=fallback)
    if question is not None and question.get("session") != session_name:
        question = None
    q = question if isinstance(question, dict) else {}

    # ---- url / save / timeout
    url = None
    if not save_only:
        url = _flag_text(flags, "url", fix="aatpy login --url http://your-site/#/login")
        if url is None and isinstance(q.get("url"), str) and q["url"].strip():
            url = q["url"]
        if not url:
            raise usage("需要登录页地址", code="usage.missing-arg",
                        fix="aatpy login --url http://your-site/#/login")
    save_raw = _flag_text(flags, "save", fix="--save 后跟保存路径，如 --save auth-state.json")
    if save_raw is None and isinstance(q.get("save"), str) and q["save"].strip():
        save_raw = q["save"]
    if save_raw is None:
        save_raw = browser.get("authState") or "auth-state.json"
    if not isinstance(save_raw, str) or not save_raw.strip():
        raise usage("--save 需要一个文件路径", code="usage.bad-value",
                    fix="如 --save auth-state.json")
    save = Path(save_raw)
    if not save.is_absolute():
        save = root / save
    timeout = int(flags.get("timeout") or 300)

    # ---- 密码来源（校验在启动浏览器前完成；stdin/env 在这里读）
    password, password_source = _resolve_password(flags)

    # ---- 选择器：显式 flag 优先，其次 question.json，再其次**自动识别登录表单**
    user_val = _flag_text(flags, "user", fix="--user 后跟账号，如 --user 010400")
    user_sel_flag = _flag_text(flags, "user-selector", fix="--user-selector 后跟 CSS 选择器，如 '#user'")
    pw_sel_flag = _flag_text(flags, "password-selector",
                             fix="--password-selector 后跟 CSS 选择器，如 '#pwd'")
    captcha_sel_flag = _flag_text(flags, "captcha-selector",
                                  fix="--captcha-selector 后跟验证码图片的 CSS 选择器，如 '#captchaImg'")
    captcha_input_flag = _flag_text(flags, "captcha-input",
                                    fix="--captcha-input 后跟验证码输入框的 CSS 选择器，如 '#captcha'")
    submit_flag = _flag_text(flags, "submit", fix="--submit 后跟提交按钮的 CSS 选择器，如 '#loginBtn'")
    answer = _flag_text(flags, "captcha", fix="--captcha 后跟验证码答案，如 --captcha 1870")

    def _q_str(key):
        value = q.get(key)
        return value if isinstance(value, str) and value.strip() else None

    q_user_sel, q_pw_sel = _q_str("userSelector"), _q_str("passwordSelector")
    q_captcha_sel, q_captcha_input, q_submit = (
        _q_str("captchaSelector"), _q_str("captchaInput"), _q_str("submit"))

    # 明确矛盾（给了 selector 却没给对应值）仍在启动浏览器前拦；
    # 缺 selector 的（--user / 密码来源 / 验证码三件套）先放行，等开了页面自动识别再判。
    if user_sel_flag is not None and user_val is None:
        raise usage("给了 --user-selector 还缺 --user", code="usage.missing-arg",
                    fix="--user 与 --user-selector 成对给：补 --user <账号>")
    if pw_sel_flag is not None and password is None:
        raise usage("给了 --password-selector 还缺密码来源", code="usage.missing-arg",
                    fix="补 --password-env <VAR> 或 --password-stdin（推荐），或 --password <密码>")

    captcha_flow = resume or any(k in flags and flags.get(k) is not None
                                 for k in ("captcha-selector", "captcha-input", "submit", "captcha"))

    # R1/R7：本次运行可能进入 CLI 错误文本（回显 run-code JS 或 `secret@host` 片段）的已知敏感值。
    # 密码/验证码答案必须零出现；账号按 docs/04 不进 browser.action.error / --json / stderr；
    # 登录页 URL 的 userinfo/query/fragment 凭据值也并入清洗集合。
    secret_values = [v for v in (password, answer, user_val) if isinstance(v, str) and v]
    for item in url_secrets(url if isinstance(url, str) else ""):
        if item not in secret_values:
            secret_values.append(item)

    # ---- 审计与浏览器（以上全部校验在启动浏览器之前完成）
    log = ctx.get("log")
    audit = BrowserAudit(log, browser_session=session_name,
                         browser_session_id=session_id, driver="cli")
    run_id = audit.run_id
    audit.session(source)

    state_dir = root / ".aat" / "login"
    state_dir.mkdir(parents=True, exist_ok=True)
    captcha_png = state_dir / "captcha.png"
    captcha_rel = ".aat/login/captcha.png"
    save_target = _rel_or_abs(root, save)

    def resolve_selectors(detected: dict) -> tuple[dict, bool]:
        """合并 显式 flag > question.json > 自动识别；缺什么报什么（usage.missing-arg）。"""
        sel = {
            "user": user_sel_flag or q_user_sel or detected.get("user"),
            "password": pw_sel_flag or q_pw_sel or detected.get("password"),
            "captcha": captcha_sel_flag or q_captcha_sel or detected.get("captcha"),
            "captchaInput": captcha_input_flag or q_captcha_input or detected.get("captchaInput"),
            "submit": submit_flag or q_submit or detected.get("submit"),
        }
        if user_val is not None and not sel["user"]:
            raise usage("给了 --user，但页面上没自动识别出用户名输入框，也没给 --user-selector",
                        code="usage.missing-arg",
                        fix="补 --user-selector '#user'（CSS 选择器）；先 aatpy do snapshot 看页面元素")
        if password is not None and not sel["password"]:
            raise usage("给了密码来源，但页面上没自动识别出密码输入框，也没给 --password-selector",
                        code="usage.missing-arg",
                        fix="补 --password-selector '#pwd'（CSS 选择器）")
        want_captcha = captcha_flow or bool(detected.get("captcha") or detected.get("captchaInput"))
        if want_captcha:
            names = {"captcha": "captcha-selector", "captchaInput": "captcha-input",
                     "submit": "submit"}
            missing = [names[key] for key in ("captcha", "captchaInput", "submit") if not sel[key]]
            if missing:
                want = " ".join(f"--{name} <css>" for name in missing)
                raise usage("验证码流程需要 --captcha-selector / --captcha-input / --submit 齐全，"
                            f"自动识别后仍缺：{want}（自动识别对验证码图没把握时不会采用，"
                            "避免把 logo 当验证码）", code="usage.missing-arg",
                            fix=f"补上 {want}；若验证码不是 <img> 或自动识别判定不确定"
                                "（可能是 logo/顶部导航/过小/过宽），用 --captcha-selector 指定真实验证码图。"
                                f"可先 aatpy do shot loginpage --session {session_name} 读整页图；"
                                "先跑一次带全参数的 login 让 question.json 记住它们，"
                                "续跑时只需 --captcha <答案>")
        return sel, want_captcha

    def captcha_shot() -> None:
        if not cli.element_screenshot(captcha_sel, captcha_png):
            audit.action("captcha-shot", ok=False, target=captcha_sel, error="找不到验证码元素")
            raise env(f"找不到验证码元素：{captcha_sel}", code="content.captcha-not-found",
                      fix="用 --captcha-selector '#captcha' 之类的 CSS 选择器；先 aatpy do snapshot 看看页面")
        audit.action("captcha-shot", target=captcha_sel, evidence=captcha_rel)

    def timeout_error(kind: str) -> AatError:
        audit.human(kind, "timeout", image=captcha_rel if captcha_png.is_file() else None)
        return env(f"等了 {timeout} 秒没检测到登录完成", code="human.login-timeout",
                   fix="在打开的窗口里完成登录后重跑；或调大 --timeout")

    cli = CliDriver(browser.get("cli") or None, timeout=120, session=session_name,
                    cwd=root)
    try:
        if save_only:
            before = _probe_session(cli, audit, session_name, secret_values)
            result = _finish_success(cli, root, save, audit, url=before.get("url", ""),
                                     mode="save-only", run_id=run_id,
                                     session_id=session_id, session_name=session_name,
                                     values=secret_values)
            return result

        if resume:
            # 续跑：从 question 取默认参数；**不重新 open**（否则验证码会变）
            before = _probe_session(cli, audit, session_name, secret_values)
            missing_sel = (not (captcha_sel_flag or q_captcha_sel)
                           or not (captcha_input_flag or q_captcha_input)
                           or not (submit_flag or q_submit))
            detected = _detect_login_form(cli) if missing_sel else {}
            sel, _need_captcha = resolve_selectors(detected)
            captcha_sel, captcha_input, submit = sel["captcha"], sel["captchaInput"], sel["submit"]
            user_sel, pw_sel = sel["user"], sel["password"]
            audit.human("captcha", "resolved",
                        image=captcha_rel if captcha_png.is_file() else None)
            if user_val is not None:
                _fill(cli, user_sel, user_val, audit, "user", secret_values)
            if password is not None:
                _fill(cli, pw_sel, password, audit, "password", secret_values)
            captcha_shot()
            _fill(cli, captcha_input, answer, audit, "captcha", secret_values)
            _submit(cli, submit, audit, secret_values)
            logged_in, now = _poll_login(cli, before, timeout)
            if not logged_in:
                raise timeout_error("captcha")
            result = _finish_success(cli, root, save, audit, url=now.get("url", ""),
                                     mode="login", run_id=run_id,
                                     session_id=session_id, session_name=session_name,
                                     values=secret_values)
            result["data"]["captchaImage"] = captcha_rel
            return result

        # 首次登录
        try:
            cli.open(url, headed=True)
        except (CliError, AatError) as e:
            safe, text = _sanitized(e, secret_values)
            audit.action("open", ok=False, target=url, error=text)
            raise safe from None
        audit.action("open", target=url, opened=True)
        before = _snapshot(cli)
        detected = _detect_login_form(cli)
        sel, need_captcha = resolve_selectors(detected)
        captcha_sel, captcha_input, submit = sel["captcha"], sel["captchaInput"], sel["submit"]
        user_sel, pw_sel = sel["user"], sel["password"]
        if user_val is not None:
            _fill(cli, user_sel, user_val, audit, "user", secret_values)
        if password is not None:
            _fill(cli, pw_sel, password, audit, "password", secret_values)

        if need_captcha:
            captcha_shot()
            ask = "读出图片里的验证码，用 --captcha <答案> 续跑（同一个 --session）"
            if password_source in ("env", "stdin"):
                ask += "；如页面清空了账号/密码，续跑时再加 --user/--password-env 或 --password-stdin"
            if not captcha_sel_flag:
                ask += ("；若 captcha.png 不是验证码（例如是 logo），先 aatpy do shot loginpage "
                        f"--session {session_name} 读整页图，再用 --captcha-selector <css> "
                        "指定真实验证码图后重跑")
            question_doc = {
                "kind": "captcha",
                "image": captcha_rel,
                "url": redact_url(url),
                "session": session_name,
                "browserSessionId": session_id,
                "runId": run_id,
                "captchaSelector": captcha_sel,
                "captchaInput": captcha_input,
                "submit": submit,
                "userSelector": user_sel,
                "passwordSelector": pw_sel,
                "save": save_target,
                "ask": ask,
                "then": f"aatpy login --session {session_name} --captcha <答案> --save {save_target}",
            }
            _write_question(root, question_doc)
            audit.human("captcha", "requested", image=captcha_rel)
            raise env(ask, code="human.captcha-required",
                      fix=f"读图后重跑：{question_doc['then']}")

        logged_in, now = _poll_login(cli, before, timeout)
        if not logged_in:
            raise timeout_error("manual-login")
        audit.human("manual-login", "completed")
        return _finish_success(cli, root, save, audit, url=now.get("url", ""),
                               mode="login", run_id=run_id,
                               session_id=session_id, session_name=session_name,
                               values=secret_values)
    except CliError as e:
        safe, text = _sanitized(e, secret_values)
        raise env(f"登录流程失败：{text}", code="env.login-failed",
                  fix=f"先确认 browser.cli 配置可用（aatpy doctor）；若页面有弹窗先 "
                      f"aatpy do dialog dismiss --session {session_name}")
    except AatError as e:
        safe = scrub_exception(e, secret_values)
        if str(safe) != str(e) or getattr(safe, "detail", None) != getattr(e, "detail", None):
            raise safe from None
        raise


def render(d):
    lines = [f"登录态已保存：{d['saved']}",
             f"  当前页面：{d.get('url', '')}",
             f"  会话：{d.get('session', '-')}（{d.get('browserSessionId', '-')}）"]
    if d.get("captchaImage"):
        lines.append(f"  验证码截图：{d['captchaImage']}")
    if d.get("saveOnly"):
        lines.append("  模式：--save-only（只保存已登录会话，未导航/未填表）")
    if d.get("config"):
        bits = "，".join(f"{k}={v}" for k, v in d["config"].items())
        lines.append(f"  已写入 .aat/config.json：{bits}")
    lines += ["  之后 recon / run / smoke 都会用它，无头跑", "  （文件含凭据，别提交到版本库）"]
    return "\n".join(lines)
