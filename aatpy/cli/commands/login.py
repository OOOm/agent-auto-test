"""login —— 一次人工登录，之后全自动。

流程：开可见窗口 → 填账号密码 → 截验证码 → **本地 OCR 试一次**
     → 成功就提交并验证 → 存登录态
     → 失败就把验证码图片抛出来，问用户"这是多少"（exit 4）

人只需要回答一次；之后 `recon` / `run` / `smoke` 都用存下来的登录态，无头跑。
"""
import json
import time
from pathlib import Path

from aatpy.core import ocr
from aatpy.core.clidriver import CliDriver, CliError
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, env, usage

meta = {"name": "login", "summary": "登录一次：本地 OCR 试验证码，失败就问你",
        "usage": 'aatpy login --url <登录页> [--captcha-selector <css>] [--captcha <码>] '
                 '[--save auth-state.json] [--session <名>] [--json]'}

POLL_SECONDS = 2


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
    captcha_sel = flags.get("captcha-selector")
    given = flags.get("captcha")
    shot_dir = root / ".aat" / "login"
    shot_dir.mkdir(parents=True, exist_ok=True)
    captcha_png = shot_dir / "captcha.png"

    cli = CliDriver(browser.get("cli") or None, timeout=120, session=session)
    try:
        cli.open(url, headed=True)
        before = _snapshot(cli)
        ocr_text, backend = None, ""

        if captcha_sel:
            if not cli.element_screenshot(captcha_sel, captcha_png):
                raise env(f"找不到验证码元素：{captcha_sel}", code="content.captcha-not-found",
                          fix="用 --captcha-selector '#captcha' 之类的 CSS 选择器；先 aatpy do snapshot 看看页面")
            if given:
                ocr_text, backend = str(given), "用户提供"
            else:
                ocr_text, backend = ocr.recognize(captcha_png)
            if not ocr_text:
                # 认不出就把图交给会话，让人回答（不是错误，是"需要人"）
                question = {"kind": "captcha", "image": str(captcha_png.relative_to(root)),
                            "url": url,
                            "ask": "这个图片的验证码是多少？",
                            "then": f"aatpy login --url {url} --captcha <答案> --save {save.name}"}
                (shot_dir / "question.json").write_text(
                    json.dumps(question, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                raise env(question["ask"], code="human.captcha-required",
                          fix=f"看图回答后重跑：{question['then']}")

            # 有码就填进去（选择器由用户给；没有就只填账号密码，交给人工点登录）
            if flags.get("captcha-input"):
                cli.run_code("async page => { await page.locator(%s).first().fill(%s); return 1; }"
                             % (json.dumps(flags["captcha-input"]), json.dumps(ocr_text)))
            if flags.get("submit"):
                cli.run_code("async page => { await page.locator(%s).first().click(); return 1; }"
                             % json.dumps(flags["submit"]))

        deadline = time.time() + timeout
        logged_in = given is not None and not captcha_sel
        while not logged_in and time.time() < deadline:
            time.sleep(POLL_SECONDS)
            now = _snapshot(cli)
            if _logged_in(before, now):
                logged_in = True
                break

        if not logged_in:
            raise env(f"等了 {timeout} 秒没检测到登录完成", code="human.login-timeout",
                      fix="在打开的窗口里完成登录后重跑；或调大 --timeout")

        cli.save_state(save)
        now = _snapshot(cli)
        return {"data": {"saved": str(save), "url": now.get("url", ""), "session": session,
                         "ocr": {"text": ocr_text, "backend": backend} if ocr_text else None,
                         "captchaImage": str(captcha_png.relative_to(root)) if captcha_sel else None},
                "exitCode": EXIT["OK"]}
    except CliError as e:
        raise env(f"登录流程失败：{e}", code="env.login-failed",
                  fix="先手工跑一次 `playwright-cli open <登录页>` 看是否正常")


def render(d):
    lines = [f"登录态已保存：{d['saved']}", f"  当前页面：{d.get('url', '')}"]
    if d.get("ocr"):
        lines.append(f"  验证码：{d['ocr']['text']}（OCR 后端：{d['ocr']['backend']}）")
    if d.get("captchaImage"):
        lines.append(f"  验证码截图：{d['captchaImage']}")
    lines += ["  之后 recon / run / smoke 都会用它，无头跑", "  （文件含凭据，别提交到版本库）"]
    return "\n".join(lines)
