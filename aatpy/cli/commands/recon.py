"""recon —— 用系统浏览器打开页面，产出锚点事实卡（.aat/facts/<page>.json）。"""
import json
from pathlib import Path

from aatpy.core.anchors import COLLECT_JS, dedupe, page_slug, to_anchor
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, env, usage

meta = {"name": "recon", "summary": "探查页面，产出锚点事实卡", "usage": "aatpy recon --url <url> [--name <page>] [--headed] [--json]"}


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    url = flags.get("url")
    if not url:
        raise usage("缺 --url", code="usage.missing-arg", fix="aatpy recon --url http://your-site/page")

    config = load_config(root)
    browser_cfg = config.get("browser") or {}
    channel = browser_cfg.get("channel", "chrome")
    driver = flags.get("driver") or browser_cfg.get("driver") or "cli"
    page_name = page_slug(flags.get("name") or url.rstrip("/").split("/")[-1] or "page")

    auth_state = flags.get("auth-state") or browser_cfg.get("authState")
    session = flags_session(browser_cfg, flags.get("session"))
    if driver == "cli":
        return _recon_cli(root, url, page_name, browser_cfg, headed=bool(flags.get("headed")),
                          auth_state=auth_state, session=session)

    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        raise env(f"导入 playwright 失败：{type(e).__name__}", code="env.playwright-missing",
                  fix=("先 pip install -r requirements.txt（或离线包 install.cmd）；"
                       "若公司机被应用控制拦 greenlet，把 .aat/config.json 的 browser.driver 设成 cli"
                       "（用 npx -y @playwright/cli，不依赖原生扩展）"))

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=channel, headless=not flags.get("headed"))
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded")
            nodes = page.evaluate(COLLECT_JS)
            title = page.title()
            shot_dir = root / ".aat" / "facts"
            shot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(shot_dir / f"{page_name}.png"), full_page=True)
            browser.close()
    except Exception as e:
        raise env(f"打不开浏览器（channel={channel}）：{str(e).splitlines()[0]}", code="env.browser-launch",
                  fix="确认本机装了 Chrome（或把 browser.channel 改成 msedge）")

    anchors = dedupe([to_anchor(n, i + 1, page_name) for i, n in enumerate(nodes)])
    facts = {
        "schemaVersion": 1,
        "page": page_name,
        "url": url,
        "title": title,
        "screenshot": f".aat/facts/{page_name}.png",
        "anchors": anchors,
        "stats": {"nodes": len(nodes), "anchors": len(anchors)},
    }
    out = root / ".aat" / "facts" / f"{page_name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"data": {**facts, "path": str(out.relative_to(root).as_posix())}, "exitCode": EXIT["OK"]}


def flags_session(browser_cfg: dict, override: str | None = None) -> str | None:
    """复用命名会话（`-s=<name>`）：人工登录过一次后，后续命令都接同一个浏览器。"""
    return override or browser_cfg.get("cliSession") or None


def _recon_cli(root: Path, url: str, page_name: str, browser_cfg: dict, headed: bool = False,
               auth_state: str | None = None, session: str | None = None) -> dict:
    """用 @playwright/cli 探页面：run-code 跑同一份 COLLECT_JS，截图交给 CLI。"""
    from aatpy.core.clidriver import CliDriver, CliError

    cli = CliDriver(browser_cfg.get("cli") or None, timeout=int(browser_cfg.get("timeout") or 120),
                    session=flags_session(browser_cfg))
    shot_rel = f".aat/facts/{page_name}.png"
    shot_abs = root / shot_rel
    shot_abs.parent.mkdir(parents=True, exist_ok=True)
    try:
        if auth_state:
            state_file = Path(auth_state)
            if not state_file.is_absolute():
                state_file = root / state_file
            if not state_file.is_file():
                raise env(f"找不到登录态文件：{auth_state}", code="env.auth-state-missing",
                          fix="先用 playwright-cli state-save 存一份，或用 --auth-state 指定路径")
            cli.apply_storage_state(state_file, url)
        else:
            cli.open(url, headed=headed)
        nodes = cli.run_code(f"async page => {{ return JSON.stringify(await page.evaluate({COLLECT_JS})); }}") or []
        title = cli.run_code("async page => await page.title()") or ""
        cli.screenshot(shot_abs)
    except CliError as e:
        raise env(f"playwright-cli 执行失败：{e}", code="env.cli-failed",
                  fix="先单独跑一次 `npx -y @playwright/cli open <url>` 看它是否可用")
    finally:
        cli.close()

    anchors = dedupe([to_anchor(n, i + 1, page_name) for i, n in enumerate(nodes)])
    facts = {
        "schemaVersion": 1,
        "page": page_name,
        "url": url,
        "title": title if isinstance(title, str) else "",
        "screenshot": shot_rel,
        "driver": "cli",
        "anchors": anchors,
        "stats": {"nodes": len(nodes), "anchors": len(anchors)},
    }
    out = root / ".aat" / "facts" / f"{page_name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"data": {**facts, "path": str(out.relative_to(root).as_posix())}, "exitCode": EXIT["OK"]}


def render(d):
    lines = [f"探查完成：{d['page']}（{d['title']}）",
             f"  锚点 {d['stats']['anchors']} 个（候选节点 {d['stats']['nodes']}）",
             f"  写入 {d['path']}", ""]
    for a in d["anchors"][:10]:
        lines.append(f"  {a['id']:<20} {a['stability']:<7} {a.get('role', '-')} / {a.get('name', '')}")
    if len(d["anchors"]) > 10:
        lines.append(f"  …… 还有 {len(d['anchors']) - 10} 个")
    return "\n".join(lines)
