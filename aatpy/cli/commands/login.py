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
import sys
import time
from datetime import datetime
from pathlib import Path

from aatpy.core.audit import BrowserAudit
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


def _write_state(root: Path, *, run_id, session_id, session_name, save_rel, mode, url) -> None:
    """`.aat/login/state.json`：登录/保存成功后的元数据（不含任何凭据）。"""
    doc = {
        "schemaVersion": 1,
        "savedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "runId": run_id,
        "browserSessionId": session_id,
        "browserSession": session_name,
        "save": save_rel,
        "mode": mode,
        "url": redact_url(url or "") if url else "",
    }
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


def _finish_success(cli, root: Path, save: Path, audit: BrowserAudit, *, url: str, mode: str,
                    run_id, session_id, session_name, values=()) -> dict:
    """登录/保存成功：存登录态 → 写 state.json → 删 question.json → 返回 data。"""
    _save_state(cli, save, audit, root, values)
    _write_state(root, run_id=run_id, session_id=session_id, session_name=session_name,
                 save_rel=_rel_or_abs(root, save), mode=mode, url=url)
    _remove_question(root)
    shown_url = redact_url(url or "")
    return {"data": {"saved": str(save), "url": shown_url, "session": session_name,
                     "browserSessionId": session_id, "runId": run_id,
                     "captchaImage": None, "saveOnly": mode == "save-only"},
            "exitCode": EXIT["OK"]}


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

    # ---- 选择器与成对规则
    user_val = _flag_text(flags, "user", fix="--user 后跟账号，如 --user 010400")
    user_sel_flag = _flag_text(flags, "user-selector", fix="--user-selector 后跟 CSS 选择器，如 '#user'")
    pw_sel_flag = _flag_text(flags, "password-selector",
                             fix="--password-selector 后跟 CSS 选择器，如 '#pwd'")
    q_user_sel = q.get("userSelector") if isinstance(q.get("userSelector"), str) and q["userSelector"].strip() else None
    q_pw_sel = q.get("passwordSelector") if isinstance(q.get("passwordSelector"), str) and q["passwordSelector"].strip() else None
    user_sel = user_sel_flag or q_user_sel
    pw_sel = pw_sel_flag or q_pw_sel

    if user_val is not None:
        if not user_sel:
            raise usage("给了 --user 还缺 --user-selector", code="usage.missing-arg",
                        fix="--user 与 --user-selector 成对给：补 --user-selector '#user'")
    elif user_sel_flag is not None:
        raise usage("给了 --user-selector 还缺 --user", code="usage.missing-arg",
                    fix="--user 与 --user-selector 成对给：补 --user <账号>")
    if password is not None:
        if not pw_sel:
            raise usage("给了密码来源还缺 --password-selector", code="usage.missing-arg",
                        fix="密码来源与 --password-selector 成对给：补 --password-selector '#pwd'")
    elif pw_sel_flag is not None:
        raise usage("给了 --password-selector 还缺密码来源", code="usage.missing-arg",
                    fix="补 --password-env <VAR> 或 --password-stdin（推荐），或 --password <密码>")
    user_fill = user_val if (user_val is not None and user_sel) else None
    password_fill = password if (password is not None and pw_sel) else None

    # ---- 验证码三件套
    captcha_flow = resume or any(k in flags and flags.get(k) is not None
                                 for k in ("captcha-selector", "captcha-input", "submit", "captcha"))
    answer = _flag_text(flags, "captcha", fix="--captcha 后跟验证码答案，如 --captcha 1870")
    captcha_sel_flag = _flag_text(flags, "captcha-selector",
                                  fix="--captcha-selector 后跟验证码图片的 CSS 选择器，如 '#captchaImg'")
    captcha_input_flag = _flag_text(flags, "captcha-input",
                                    fix="--captcha-input 后跟验证码输入框的 CSS 选择器，如 '#captcha'")
    submit_flag = _flag_text(flags, "submit", fix="--submit 后跟提交按钮的 CSS 选择器，如 '#loginBtn'")
    q_captcha_sel = q.get("captchaSelector") if isinstance(q.get("captchaSelector"), str) and q["captchaSelector"].strip() else None
    q_captcha_input = q.get("captchaInput") if isinstance(q.get("captchaInput"), str) and q["captchaInput"].strip() else None
    q_submit = q.get("submit") if isinstance(q.get("submit"), str) and q["submit"].strip() else None
    captcha_sel = captcha_sel_flag or q_captcha_sel
    captcha_input = captcha_input_flag or q_captcha_input
    submit = submit_flag or q_submit
    if captcha_flow:
        missing = [name for name, value in (("captcha-selector", captcha_sel),
                                            ("captcha-input", captcha_input),
                                            ("submit", submit)) if not value]
        if missing:
            want = " ".join(f"--{name} <css>" for name in missing)
            raise usage(f"验证码流程需要 --captcha-selector / --captcha-input / --submit 齐全，缺：{want}",
                        code="usage.missing-arg",
                        fix=f"补上 {want}；先跑一次带全参数的 login 让 question.json 记住它们，"
                            "续跑时只需 --captcha <答案>")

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

    cli = CliDriver(browser.get("cli") or None, timeout=120, session=session_name)
    try:
        if save_only:
            before = _probe_session(cli, audit, session_name, secret_values)
            result = _finish_success(cli, root, save, audit, url=before.get("url", ""),
                                     mode="save-only", run_id=run_id,
                                     session_id=session_id, session_name=session_name,
                                     values=secret_values)
            return result

        if resume:
            # 续跑：从 question 取默认参数；**不重新 open**（否则验证码会换）
            before = _probe_session(cli, audit, session_name, secret_values)
            audit.human("captcha", "resolved",
                        image=captcha_rel if captcha_png.is_file() else None)
            if user_fill is not None:
                _fill(cli, user_sel, user_fill, audit, "user", secret_values)
            if password_fill is not None:
                _fill(cli, pw_sel, password_fill, audit, "password", secret_values)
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
        if user_fill is not None:
            _fill(cli, user_sel, user_fill, audit, "user", secret_values)
        if password_fill is not None:
            _fill(cli, pw_sel, password_fill, audit, "password", secret_values)

        if captcha_sel:
            captcha_shot()
            ask = "读出图片里的验证码，用 --captcha <答案> 续跑（同一个 --session）"
            if password_source in ("env", "stdin"):
                ask += "；如页面清空了账号/密码，续跑时再加 --user/--password-env 或 --password-stdin"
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
    lines += ["  之后 recon / run / smoke 都会用它，无头跑", "  （文件含凭据，别提交到版本库）"]
    return "\n".join(lines)
