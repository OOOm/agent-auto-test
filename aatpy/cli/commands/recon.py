"""recon —— 用系统浏览器打开页面，产出锚点事实卡（.aat/facts/<page>.json）。

两个驱动都支持 `--auth-state` / `browser.authState`（显式 flag 优先；相对路径按项目根）：
- CLI 驱动（`browser.driver=cli`）：会话已开 → `goto` 复用当前页（保留 sessionStorage）；
  未开 → `open`；注入走 `apply_storage_state`（addCookies + addInitScript + goto）；
  成功与失败都**不关闭**会话（收尾用 `aatpy do close`）；`--session` 生效。
- Python 驱动（`browser.driver=pytest`）：自开自闭，不复用 CLI 会话（`--session` 被接受但不参与）；
  有 auth-state 时 `new_context(storage_state=原生 cookies+localStorage)` +
  `context.add_init_script`（按 origin 恢复 sessionStorage）→ `goto`；无 auth-state 时保持
  `new_page` 既有路径。
- 共享校验：缺失保持 `env.auth-state-missing`；存在但坏/不可读/非法 schema/无可注入 →
  `env.auth-state-bad`（exit 3）；flag/config 语法错误在 browser.session 之前拦下。
"""
import json
import time
from pathlib import Path

from aatpy.core.anchors import (COLLECT_JS, dedupe, disambiguate_exact, page_name_from_url,
                                page_slug, to_anchor)
from aatpy.core.audit import BrowserAudit
from aatpy.core.browser_session import resolve_session
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, AatError, content, env, usage
from aatpy.core.redact import auth_state_secrets, redact_url, scrub_exception, scrub_text, url_secrets

meta = {"name": "recon", "summary": "探查页面，产出锚点事实卡",
        "usage": "aatpy recon --url <url> [--name <page>] [--session <名>] [--driver <cli|pytest>] "
                 "[--auth-state <文件>] [--headed] [--json]"}

_AUTH_MISSING_FIX = ("先 aatpy login --save <文件>（或 login --save-only 从已开会话保存），"
                     "再用 --auth-state 指定路径")
_AUTH_BAD_FIX = ("重新执行 aatpy login --save <文件>（或 login --save-only）生成登录态；"
                 "或提供合法 Playwright storageState（cookies[] + origins[]，可带 "
                 "origins[].sessionStorage[]）后重试")
_PYTEST_IMPORT_FIX = ("先 pip install -r requirements-pytest.txt（离线包默认 Node 栈；"
                      "离线包随带 13 个 win_amd64 wheels，需离线 Python 栈时运行包根 install-python.cmd）；"
                      "若公司机被应用控制拦 greenlet，"
                      "把 .aat/config.json 的 browser.driver 设成 cli（用 npx -y @playwright/cli，"
                      "不依赖原生扩展）")
_PYTEST_LAUNCH_FIX = "确认本机装了 Chrome（或把 browser.channel 改成 msedge）"
_AUTH_STORAGE_FAIL = "auth-state 注入失败（storage_state 步骤）：Playwright 无法加载登录态（原文已隐去）"
_AUTH_SESSION_FAIL = "auth-state 注入失败（sessionStorage 步骤）：初始化脚本执行失败（原文已隐去）"


class _BadAuthState(Exception):
    """内部校验失败：只携带固定安全 reason，绝不携带字段值/文件片段/JSON 原文。"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class _AuthInjectError(Exception):
    """pytest 注入步骤失败：只记录步骤名，异常原文由调用方隐藏。"""

    def __init__(self, step: str):
        super().__init__(step)
        self.step = step


def _nonempty_str(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _bad_auth(target: str, reason: str) -> AatError:
    return env(f"auth-state 文件无效：{target}（{reason}）", code="env.auth-state-bad",
               fix=_AUTH_BAD_FIX)


def _resolve_auth_state(flags: dict, browser_cfg: dict) -> str | None:
    """解析 --auth-state / browser.authState：显式 flag 优先，失败不回退 config。"""
    if "auth-state" in flags:
        value = flags["auth-state"]
        if not isinstance(value, str) or not value.strip():
            raise usage("--auth-state 需要一个非空文件路径", code="usage.bad-value",
                        fix="aatpy recon --url <url> --auth-state auth-state.json")
        return value
    if "authState" not in browser_cfg:
        return None
    value = browser_cfg.get("authState")
    if value is None:
        return None
    if not isinstance(value, str):
        raise content("browser.authState 必须是字符串路径（.aat/config.json）",
                      code="content.config-bad",
                      fix="把 browser.authState 改成文件路径字符串，或删掉该键")
    if not value.strip():
        return None
    return value


def _normalize_auth_state(doc: dict) -> tuple[dict, list[dict]]:
    """校验 storageState（+ sessionStorage 扩展）；未知键忽略，归一化只保留已知字段。"""
    cookies_in = doc.get("cookies", [])
    if not isinstance(cookies_in, list):
        raise _BadAuthState("cookies 必须是数组")
    cookies: list[dict] = []
    for item in cookies_in:
        if not isinstance(item, dict):
            raise _BadAuthState("cookies 条目必须是对象")
        if not all(_nonempty_str(item.get(k)) for k in ("name", "domain", "path")) \
                or not isinstance(item.get("value"), str):
            raise _BadAuthState("cookies 条目缺少必填字段或类型错误")
        if "expires" in item:
            expires = item["expires"]
            if expires is not None and (isinstance(expires, bool)
                                        or not isinstance(expires, (int, float))):
                raise _BadAuthState("cookies 条目可选字段类型错误")
        for key in ("httpOnly", "secure"):
            if key in item and not isinstance(item[key], bool):
                raise _BadAuthState("cookies 条目可选字段类型错误")
        if "sameSite" in item and item["sameSite"] not in ("Strict", "Lax", "None"):
            raise _BadAuthState("cookies 条目可选字段类型错误")
        cookie = {k: item[k] for k in ("name", "value", "domain", "path")}
        # expires=null 按会话 cookie 处理（不把 None 传给 Playwright）；其余可选字段原样保留。
        for key in ("expires", "httpOnly", "secure", "sameSite"):
            if key in item and item[key] is not None:
                cookie[key] = item[key]
        cookies.append(cookie)

    origins_in = doc.get("origins", [])
    if not isinstance(origins_in, list):
        raise _BadAuthState("origins 必须是数组")
    native_origins: list[dict] = []
    session_stores: list[dict] = []
    for item in origins_in:
        if not isinstance(item, dict):
            raise _BadAuthState("origins 条目必须是对象")
        origin = item.get("origin")
        if not _nonempty_str(origin):
            raise _BadAuthState("origins 条目缺少 origin")
        stores: dict[str, list[dict]] = {}
        for key in ("localStorage", "sessionStorage"):
            entries_in = item.get(key, [])
            if not isinstance(entries_in, list):
                raise _BadAuthState("origins 条目的存储必须是数组")
            entries: list[dict] = []
            for entry in entries_in:
                if not isinstance(entry, dict):
                    raise _BadAuthState("origins 存储条目必须是对象")
                name, value = entry.get("name"), entry.get("value")
                if not isinstance(name, str) or not isinstance(value, str):
                    raise _BadAuthState("origins 存储条目缺少 name/value 或类型错误")
                entries.append({"name": name, "value": value})
            stores[key] = entries
        if stores["localStorage"]:
            native_origins.append({"origin": origin, "localStorage": stores["localStorage"]})
        if stores["sessionStorage"]:
            session_stores.append({"origin": origin, "sessionStorage": stores["sessionStorage"]})

    if not cookies and not native_origins and not session_stores:
        raise _BadAuthState("没有可注入的 cookies/origins 条目")
    return {"cookies": cookies, "origins": native_origins}, session_stores


def _load_auth_state(root: Path, target: str) -> dict:
    """共享校验（CLI / pytest）：返回归一化状态与已知敏感值；错误只含 target + 固定 reason。"""
    path = Path(target)
    if not path.is_absolute():
        path = root / path
    if not path.exists():
        raise env(f"找不到登录态文件：{target}", code="env.auth-state-missing",
                  fix=_AUTH_MISSING_FIX)
    if not path.is_file():
        raise _bad_auth(target, "不是普通文件")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise _bad_auth(target, "不是合法 JSON") from None
    except OSError:
        raise _bad_auth(target, "文件不可读") from None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        raise _bad_auth(target, "不是合法 JSON") from None
    if not isinstance(parsed, dict):
        raise _bad_auth(target, "顶层必须是 JSON 对象")
    try:
        native_state, session_stores = _normalize_auth_state(parsed)
    except _BadAuthState as e:
        raise _bad_auth(target, e.reason) from None
    return {"target": target, "path": path, "secrets": auth_state_secrets(parsed),
            "native_state": native_state, "session_stores": session_stores}


def _session_storage_script(session_stores: list[dict]) -> str:
    """生成按 origin 恢复 sessionStorage 的 init script（只含 origin 与 name/value）。"""
    stores = json.dumps(session_stores, ensure_ascii=False)
    return ("(() => {\n"
            f"  const stores = {stores};\n"
            "  const origin = location.origin;\n"
            "  if (!origin || origin === \"null\") return;\n"
            "  for (const s of stores) {\n"
            "    if (!origin.startsWith(s.origin)) continue;\n"
            "    for (const i of s.sessionStorage) {\n"
            "      try { sessionStorage.setItem(i.name, i.value); } catch (e) {}\n"
            "    }\n"
            "  }\n"
            "})();")


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    url = flags.get("url")
    if not url or url is True:
        raise usage("缺 --url", code="usage.missing-arg", fix="aatpy recon --url http://your-site/page")

    config = load_config(root)
    browser_cfg = config.get("browser") or {}
    channel = browser_cfg.get("channel", "chrome")
    driver = flags.get("driver") or browser_cfg.get("driver") or "cli"
    # R6：默认 page 名只从 URL 的 hash 路由 / path 末段取（userinfo/query/fragment query 不参与）；
    # 显式 --name 若本身是 URL，也按同一规则取路由名，避免凭据进文件名/audit。
    raw_name = flags.get("name")
    if isinstance(raw_name, str) and raw_name.strip():
        source = page_name_from_url(raw_name) if "://" in raw_name else raw_name
        page_name = page_slug(source or raw_name)
    else:
        page_name = page_slug(page_name_from_url(url) or "page")
    session_name, session_id, source = resolve_session(flags, config)
    # 语法/优先级（usage.bad-value / content.config-bad）在 browser.session 与任何浏览器动作之前；
    # 文件存在性/内容校验在 browser.session 之后，失败写 state-apply ok=false（见 _load_auth_state）。
    auth_target = _resolve_auth_state(flags, browser_cfg)
    log = ctx.get("log")

    if driver == "cli":
        audit = BrowserAudit(log, browser_session=session_name,
                             browser_session_id=session_id, driver="cli")
        audit.session(source)
    else:
        audit = BrowserAudit(log, browser_session=None, browser_session_id=None, driver="pytest")
        audit.session("driver")

    auth = None
    if auth_target is not None:
        try:
            auth = _load_auth_state(root, auth_target)
        except AatError as e:
            audit.action("state-apply", ok=False, target=auth_target, error=e.message)
            raise

    if driver == "cli":
        return _recon_cli(root, url, page_name, browser_cfg, headed=bool(flags.get("headed")),
                          auth=auth, session_name=session_name, session_id=session_id, audit=audit)
    return _recon_pytest(root, url, page_name, browser_cfg, channel=channel,
                         headed=bool(flags.get("headed")), audit=audit, auth=auth)


def _write_facts(root: Path, facts: dict) -> dict:
    out = root / ".aat" / "facts" / f"{facts['page']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"data": {**facts, "path": out.relative_to(root).as_posix()}, "exitCode": EXIT["OK"]}


def _recon_cli(root: Path, url: str, page_name: str, browser_cfg: dict, *, headed: bool = False,
               auth: dict | None = None, session_name: str = "default",
               session_id: str | None = None, audit: BrowserAudit) -> dict:
    """用 @playwright/cli 探页面：navigate 复用/打开 → run-code 跑 COLLECT_JS → 截图。

    成功与失败都不调用 `close()`：会话留给后续 `do` / `recon` / `run` 续用。
    """
    from aatpy.core.clidriver import CliDriver, CliError

    cli = CliDriver(browser_cfg.get("cli") or None, timeout=int(browser_cfg.get("timeout") or 120),
                    session=session_name)
    shot_rel = f".aat/facts/{page_name}.png"
    shot_abs = root / shot_rel
    shot_abs.parent.mkdir(parents=True, exist_ok=True)
    shown_url = redact_url(url)
    state_target = auth["target"] if auth else None
    state_file = auth["path"] if auth else None

    # R7：URL 的 userinfo / 凭据 query / fragment query 值（含无 scheme 的 `secret@host` 片段）
    # 也要并进清洗集合——外部 CLI 可能只回显这些片段。auth-state 值由共享校验提供（R4）。
    secret_values = list(auth["secrets"]) if auth else []
    for item in url_secrets(url):
        if item not in secret_values:
            secret_values.append(item)

    def cli_error(action_name: str, exc: Exception, **fields):
        """记 audit 并返回要抛出的异常：文本统一清洗（auth-state 值 + URL 凭据片段）。

        - CliError → 包成 env.cli-failed（保留原错误码语义）；
        - AatError（CLI 超时/缺失等）→ 清洗后的同类型异常原样上抛（保留 env.cli-timeout 等）。
        """
        safe = scrub_exception(exc, secret_values)
        text = scrub_text(str(safe), secret_values)
        audit.action(action_name, ok=False, error=text, **fields)
        if isinstance(safe, CliError):
            return env(f"playwright-cli 执行失败：{text}", code="env.cli-failed",
                       fix="先确认 browser.cli 配置可用（aatpy doctor）；若页面有弹窗先 "
                           f"aatpy do dialog dismiss --session {session_name}")
        return safe

    if auth:
        try:
            cli.apply_storage_state(state_file, url)
        except (CliError, AatError) as e:
            raise cli_error("state-apply", e, target=state_target) from None
        audit.action("state-apply", target=state_target)
    else:
        try:
            opened = cli.navigate(url, headed=headed)
        except (CliError, AatError) as e:
            raise cli_error("open", e, target=shown_url) from None
        audit.action("open" if opened else "goto", target=shown_url, opened=opened)

    try:
        collect_js = f"async page => {{ return JSON.stringify(await page.evaluate({COLLECT_JS})); }}"
        nodes = cli.run_code(collect_js) or []
        # 慢首屏：SPA 路由刚跳转时 DOM 还没渲染完，立即 collect 会拿到 0 节点，静默写出
        # 一张 0 锚点的事实卡（案例：pendingCase 的截图已渲染、facts 却是 0 锚点）。
        # 短轮询重试几次再认账；真的要不到就是 0 锚点（不编锚点）。
        for _ in range(3):
            if nodes:
                break
            time.sleep(1.0)
            nodes = cli.run_code(collect_js) or []
        title = cli.run_code("async page => await page.title()") or ""
    except (CliError, AatError) as e:
        raise cli_error("collect", e, target=shown_url) from None
    audit.action("collect", target=shown_url, count=len(nodes))

    try:
        cli.screenshot(shot_abs)
    except (CliError, AatError) as e:
        raise cli_error("shot", e, target=shot_rel) from None
    audit.action("shot", target=shot_rel, evidence=shot_rel)

    anchors = disambiguate_exact(dedupe([to_anchor(n, i + 1, page_name) for i, n in enumerate(nodes)]))
    facts = {
        "schemaVersion": 1,
        "page": page_name,
        "url": shown_url,
        "title": title if isinstance(title, str) else "",
        "screenshot": shot_rel,
        "driver": "cli",
        "runId": audit.run_id,
        "browserSessionId": session_id,
        "browserSession": session_name,
        "anchors": anchors,
        "stats": {"nodes": len(nodes), "anchors": len(anchors)},
    }
    return _write_facts(root, facts)


def _pytest_facts(root: Path, url: str, page_name: str, title, nodes,
                  audit: BrowserAudit, shot_rel: str) -> dict:
    """pytest 驱动成功事实卡：字段与旧行为一致（driver=pytest、session 字段 null）。"""
    anchors = disambiguate_exact(dedupe([to_anchor(n, i + 1, page_name) for i, n in enumerate(nodes)]))
    facts = {
        "schemaVersion": 1,
        "page": page_name,
        "url": redact_url(url),
        "title": title if isinstance(title, str) else "",
        "screenshot": shot_rel,
        "driver": "pytest",
        "runId": audit.run_id,
        "browserSessionId": None,
        "browserSession": None,
        "anchors": anchors,
        "stats": {"nodes": len(nodes), "anchors": len(anchors)},
    }
    return _write_facts(root, facts)


def _recon_pytest(root: Path, url: str, page_name: str, browser_cfg: dict, *, channel: str,
                  headed: bool, audit: BrowserAudit, auth: dict | None = None) -> dict:
    """Python 驱动（pytest）路径：自己的浏览器自己关；不关 CLI 会话。"""
    if auth is not None:
        return _recon_pytest_auth(root, url, page_name, channel=channel, headed=headed,
                                  audit=audit, auth=auth)
    # 无 auth-state：完全保持既有行为（new_page 路径、动作 open→collect→shot→close）。
    shot_rel = f".aat/facts/{page_name}.png"
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        audit.action("open", ok=False, target=url, error=f"{type(e).__name__}: {e}")
        raise env(f"导入 playwright 失败：{type(e).__name__}", code="env.playwright-missing",
                  fix=_PYTEST_IMPORT_FIX)

    step = "open"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=channel, headless=not headed)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded")
            audit.action("open", target=url, opened=True)
            step = "collect"
            nodes = page.evaluate(COLLECT_JS)
            title = page.title()
            audit.action("collect", target=url, count=len(nodes))
            step = "shot"
            shot_dir = root / ".aat" / "facts"
            shot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(shot_dir / f"{page_name}.png"), full_page=True)
            audit.action("shot", target=shot_rel, evidence=shot_rel)
            step = "close"
            browser.close()
            audit.action("close")
    except Exception as e:
        url_secret_values = url_secrets(url)
        text = scrub_text(str(e), url_secret_values)
        audit.action(step, ok=False, target=redact_url(url), error=text)
        raise env(f"打不开浏览器（channel={channel}）：{scrub_text(str(e).splitlines()[0], url_secret_values)}",
                  code="env.browser-launch",
                  fix=_PYTEST_LAUNCH_FIX)

    return _pytest_facts(root, url, page_name, title, nodes, audit, shot_rel)


def _recon_pytest_auth(root: Path, url: str, page_name: str, *, channel: str, headed: bool,
                       audit: BrowserAudit, auth: dict) -> dict:
    """pytest + auth-state：new_context(storage_state) + add_init_script(sessionStorage)。

    成功：state-apply(ok) → collect → shot → close；失败：state-apply(ok=false)（导入/launch/
    context/init/page）或已完成 state-apply 后的 collect/shot/close(ok=false)；任何失败都不写 facts。
    所有异常文本只用 auth-state + URL 已知敏感值清洗；注入步骤失败只给固定安全摘要（原文已隐去）。
    """
    shot_rel = f".aat/facts/{page_name}.png"
    auth_target = auth["target"]
    secret_values = list(auth["secrets"])
    for item in url_secrets(url):
        if item not in secret_values:
            secret_values.append(item)
    shown_url = redact_url(url)

    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        msg = f"导入 playwright 失败：{type(e).__name__}"
        audit.action("state-apply", ok=False, target=auth_target, error=msg)
        raise env(msg, code="env.playwright-missing", fix=_PYTEST_IMPORT_FIX) from None

    stage = "launch"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=channel, headless=not headed)
            stage = "context"
            try:
                context = browser.new_context(storage_state=auth["native_state"])
            except Exception:
                raise _AuthInjectError("storage_state") from None
            stage = "sessionStorage"
            if auth["session_stores"]:
                try:
                    context.add_init_script(script=_session_storage_script(auth["session_stores"]))
                except Exception:
                    raise _AuthInjectError("sessionStorage") from None
            stage = "page"
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded")
            audit.action("state-apply", target=auth_target)
            stage = "collect"
            nodes = page.evaluate(COLLECT_JS)
            title = page.title()
            audit.action("collect", target=shown_url, count=len(nodes))
            stage = "shot"
            shot_dir = root / ".aat" / "facts"
            shot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(shot_dir / f"{page_name}.png"), full_page=True)
            audit.action("shot", target=shot_rel, evidence=shot_rel)
            stage = "close"
            browser.close()
            audit.action("close")
    except _AuthInjectError as e:
        if e.step == "storage_state":
            msg, code, fix = _AUTH_STORAGE_FAIL, "env.auth-state-bad", _AUTH_BAD_FIX
        else:
            msg, code, fix = _AUTH_SESSION_FAIL, "env.browser-launch", _PYTEST_LAUNCH_FIX
        audit.action("state-apply", ok=False, target=auth_target, error=msg)
        raise env(msg, code=code, fix=fix) from None
    except Exception as e:
        cleaned_full = scrub_text(str(e), secret_values)
        cleaned_first = scrub_text(str(e).splitlines()[0], secret_values)
        if stage in ("launch", "page"):
            audit.action("state-apply", ok=False, target=auth_target, error=cleaned_full)
        else:
            audit.action(stage, ok=False, target=shown_url, error=cleaned_full)
        raise env(f"打不开浏览器（channel={channel}）：{cleaned_first}",
                  code="env.browser-launch", fix=_PYTEST_LAUNCH_FIX) from None

    return _pytest_facts(root, url, page_name, title, nodes, audit, shot_rel)


def render(d):
    lines = [f"探查完成：{d['page']}（{d['title']}）",
             f"  锚点 {d['stats']['anchors']} 个（候选节点 {d['stats']['nodes']}）",
             f"  写入 {d['path']}", ""]
    for a in d["anchors"][:10]:
        lines.append(f"  {a['id']:<20} {a['stability']:<7} {a.get('role', '-')} / {a.get('name', '')}")
    if len(d["anchors"]) > 10:
        lines.append(f"  …… 还有 {len(d['anchors']) - 10} 个")
    return "\n".join(lines)
