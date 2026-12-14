"""recon —— 用系统浏览器打开页面，产出锚点事实卡（.aat/facts/<page>.json）。

CLI 驱动（`browser.driver=cli`）：
- 会话已开 → `goto` 复用当前页（保留 sessionStorage）；未开 → `open`；
- 成功与失败都**不关闭**会话（`recon` 不再隐式 `close`），收尾用 `aatpy do close`；
- `--session` 生效（修复此前被忽略的 bug）；`--auth-state` 已开则注入当前会话。

Python 驱动（`browser.driver=pytest`）：行为保持（启动 → goto → evaluate → title →
screenshot → close）；`--auth-state` 仍不生效（既有缺口，见 docs/02）。
"""
import json
from pathlib import Path

from aatpy.core.anchors import COLLECT_JS, dedupe, page_name_from_url, page_slug, to_anchor
from aatpy.core.audit import BrowserAudit
from aatpy.core.browser_session import resolve_session
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, AatError, env, usage
from aatpy.core.redact import auth_state_secrets, redact_url, scrub_exception, scrub_text, url_secrets

meta = {"name": "recon", "summary": "探查页面，产出锚点事实卡",
        "usage": "aatpy recon --url <url> [--name <page>] [--session <名>] [--driver <cli|pytest>] "
                 "[--auth-state <文件>] [--headed] [--json]"}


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
    auth_state = flags.get("auth-state") or browser_cfg.get("authState")
    session_name, session_id, source = resolve_session(flags, config)
    log = ctx.get("log")

    if driver == "cli":
        audit = BrowserAudit(log, browser_session=session_name,
                             browser_session_id=session_id, driver="cli")
        audit.session(source)
        return _recon_cli(root, url, page_name, browser_cfg, headed=bool(flags.get("headed")),
                          auth_state=auth_state, session_name=session_name,
                          session_id=session_id, audit=audit)

    audit = BrowserAudit(log, browser_session=None, browser_session_id=None, driver="pytest")
    audit.session("driver")
    return _recon_pytest(root, url, page_name, browser_cfg, channel=channel,
                         headed=bool(flags.get("headed")), audit=audit)


def _write_facts(root: Path, facts: dict) -> dict:
    out = root / ".aat" / "facts" / f"{facts['page']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"data": {**facts, "path": out.relative_to(root).as_posix()}, "exitCode": EXIT["OK"]}


def _recon_cli(root: Path, url: str, page_name: str, browser_cfg: dict, *, headed: bool = False,
               auth_state: str | None = None, session_name: str = "default",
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

    # R4：--auth-state 的 cookie / localStorage / sessionStorage 值不能经 CLI 错误回显落盘/输出。
    # 读入后先收集已知敏感值，供本次 recon 的所有错误文本清洗。
    auth_secrets: list[str] = []
    state_file = None
    state_target = None
    if auth_state:
        state_file = Path(auth_state)
        if not state_file.is_absolute():
            state_file = root / state_file
        state_target = str(auth_state)
        if state_file.is_file():
            try:
                auth_secrets = auth_state_secrets(json.loads(state_file.read_text(encoding="utf-8")))
            except Exception:
                auth_secrets = []

    # R7：URL 的 userinfo / 凭据 query / fragment query 值（含无 scheme 的 `secret@host` 片段）
    # 也要并进清洗集合——外部 CLI 可能只回显这些片段。auth-state 值一并复用。
    secret_values = list(auth_secrets)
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

    if auth_state:
        if not state_file.is_file():
            audit.action("state-apply", ok=False, target=state_target,
                         error=f"找不到登录态文件：{auth_state}")
            raise env(f"找不到登录态文件：{auth_state}", code="env.auth-state-missing",
                      fix="先 aatpy login --save <文件>（或 login --save-only 从已开会话保存），"
                          "再用 --auth-state 指定路径")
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
        nodes = cli.run_code(
            f"async page => {{ return JSON.stringify(await page.evaluate({COLLECT_JS})); }}") or []
        title = cli.run_code("async page => await page.title()") or ""
    except (CliError, AatError) as e:
        raise cli_error("collect", e, target=shown_url) from None
    audit.action("collect", target=shown_url, count=len(nodes))

    try:
        cli.screenshot(shot_abs)
    except (CliError, AatError) as e:
        raise cli_error("shot", e, target=shot_rel) from None
    audit.action("shot", target=shot_rel, evidence=shot_rel)

    anchors = dedupe([to_anchor(n, i + 1, page_name) for i, n in enumerate(nodes)])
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


def _recon_pytest(root: Path, url: str, page_name: str, browser_cfg: dict, *, channel: str,
                  headed: bool, audit: BrowserAudit) -> dict:
    """Python 驱动（pytest）路径：保持原行为，自己的浏览器自己关；不关 CLI 会话。"""
    shot_rel = f".aat/facts/{page_name}.png"
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        audit.action("open", ok=False, target=url, error=f"{type(e).__name__}: {e}")
        raise env(f"导入 playwright 失败：{type(e).__name__}", code="env.playwright-missing",
                  fix=("先 pip install -r requirements-pytest.txt（需联网或自备 wheels；"
                       "离线包默认 Node 栈，不装 Python 栈）；若公司机被应用控制拦 greenlet，"
                       "把 .aat/config.json 的 browser.driver 设成 cli（用 npx -y @playwright/cli，不依赖原生扩展）"))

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
                  fix="确认本机装了 Chrome（或把 browser.channel 改成 msedge）")

    anchors = dedupe([to_anchor(n, i + 1, page_name) for i, n in enumerate(nodes)])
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


def render(d):
    lines = [f"探查完成：{d['page']}（{d['title']}）",
             f"  锚点 {d['stats']['anchors']} 个（候选节点 {d['stats']['nodes']}）",
             f"  写入 {d['path']}", ""]
    for a in d["anchors"][:10]:
        lines.append(f"  {a['id']:<20} {a['stability']:<7} {a.get('role', '-')} / {a.get('name', '')}")
    if len(d["anchors"]) > 10:
        lines.append(f"  …… 还有 {len(d['anchors']) - 10} 个")
    return "\n".join(lines)
