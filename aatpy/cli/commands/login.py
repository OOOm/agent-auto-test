"""login —— 一次人工登录，之后全自动。

验证码/扫码只能人做，但**只需要做一次**：
这个命令开一个可见窗口，你登录；它检测到登录成功后把 storageState 存成文件，
后续 `recon` / `run` / `smoke` 都用这个文件，无头跑、不用再登。
"""
import json
import time
from pathlib import Path

from aatpy.core.clidriver import CliDriver, CliError
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, env, usage

meta = {"name": "login", "summary": "开可见窗口人工登录一次，保存登录态",
        "usage": "aatpy login --url <登录页> [--save auth-state.json] [--session <名>] [--timeout 300] [--json]"}

POLL_SECONDS = 2


def _snapshot(cli) -> dict:
    """当前页面指纹：URL + localStorage 键数 + 是否还有密码框。"""
    info = cli.run_code(
        "async page => JSON.stringify({"
        "url: page.url(),"
        "keys: await page.evaluate(() => Object.keys(localStorage).length),"
        "pwd: await page.locator('input[type=password]').count()"
        "})") or {}
    return info if isinstance(info, dict) else {}


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    url = flags.get("url")
    if not url:
        raise usage("需要登录页地址", code="usage.missing-arg",
                    fix="aatpy login --url http://your-site/#/login")

    cfg = load_config(root) or {}
    browser = cfg.get("browser") or {}
    save = Path(flags.get("save") or browser.get("authState") or "auth-state.json")
    if not save.is_absolute():
        save = root / save
    timeout = int(flags.get("timeout") or 300)
    session = flags.get("session") or browser.get("cliSession")

    cli = CliDriver(browser.get("cli") or None, timeout=120, session=session)
    try:
        cli.open(url, headed=True)
        before = _snapshot(cli)
        deadline = time.time() + timeout
        logged_in = False
        while time.time() < deadline:
            time.sleep(POLL_SECONDS)
            now = _snapshot(cli)
            if not now:
                continue
            # 登录成功的判据：URL 变了，或 localStorage 多了键，或密码框消失
            if (now.get("url") != before.get("url")
                    or int(now.get("keys") or 0) > int(before.get("keys") or 0)
                    or (int(before.get("pwd") or 0) > 0 and int(now.get("pwd") or 0) == 0)):
                logged_in = True
                break
        if not logged_in:
            raise env(f"等了 {timeout} 秒没检测到登录完成", code="human.login-timeout",
                      fix="在打开的窗口里完成登录后重跑；或调大 --timeout")

        save.parent.mkdir(parents=True, exist_ok=True)
        cli.save_state(save)
        now = _snapshot(cli)
        return {"data": {"saved": str(save.relative_to(root)) if save.is_relative_to(root) else str(save),
                         "url": now.get("url", ""), "session": session,
                         "next": f'--auth-state {save.name} 或配置 browser.authState'},
                "exitCode": EXIT["OK"]}
    except CliError as e:
        raise env(f"登录流程失败：{e}", code="env.login-failed",
                  fix="先手工跑一次 `playwright-cli open <登录页>` 看是否正常")


def render(d):
    return (f"登录态已保存：{d['saved']}\n"
            f"  当前页面：{d.get('url', '')}\n"
            f"  之后用它：{d['next']}\n"
            f"  （文件含凭据，别提交到版本库）")
