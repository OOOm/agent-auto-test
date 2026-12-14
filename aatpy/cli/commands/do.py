"""do —— 探索原语：不写 plan，直接对当前会话做一次动作，证据照记。

为什么有它：真实工作里 90% 是"点一下、看看、截个图"。以前只能写一次性 JS 脚本，
既不可复用也进不了报告。do 把这些动作变成命令，证据落在 `.aat/explore/<ts>/`。

只做"探索"该有的事：不冻结清单、不出报告——要固化就去写 plan。
"""
import json
import time
from pathlib import Path

from aatpy.core.clidriver import CliDriver
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, AatError, env, usage

meta = {"name": "do", "summary": "探索动作（goto/click/fill/press/shot/snapshot）",
        "usage": "aatpy do <goto|click|fill|press|shot|snapshot> [参数...] [--session <名>] [--json]"}


def _client(root: Path, flags: dict) -> CliDriver:
    cfg = load_config(root) or {}
    browser = cfg.get("browser") or {}
    return CliDriver(browser.get("cli") or None, session=flags.get("session") or browser.get("cliSession"))


def _ensure_open(cli, action, fn):
    """会话没开时先 open 一次再重试——用户不必记住顺序。"""
    try:
        return fn()
    except Exception as e:
        if "is not open" not in str(e):
            raise
        cli.open("about:blank", headed=False)
        return fn()


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    parts = [p for p in (ctx.get("positional") or []) if p != "do"]
    action = parts[0] if parts else None
    if not action:
        raise usage("要做什么动作？", code="usage.missing-arg",
                    fix="aatpy do goto <url> | click <文字> | fill <标签> <值> | press <键> | shot | snapshot")

    cli = _client(root, flags)
    out_dir = root / ".aat" / "explore" / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    log = out_dir / "actions.jsonl"

    def record(kind: str, **kw) -> None:
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"kind": kind, **kw}, ensure_ascii=False) + "\n")

    try:
        if action == "goto":
            url = parts[1] if len(parts) > 1 else flags.get("url")
            if not url:
                raise usage("goto 需要 URL", code="usage.missing-arg", fix="aatpy do goto http://...")
            cli.open(url, headed=bool(flags.get("headed")))
            shot = out_dir / "goto.png"
            cli.screenshot(shot)
            record("goto", url=url, shot=str(shot.relative_to(root)))
            return {"data": {"action": "goto", "url": url, "shot": str(shot.relative_to(root)),
                             "dir": str(out_dir.relative_to(root))}, "exitCode": EXIT["OK"]}

        if action == "click":
            text = parts[1] if len(parts) > 1 else None
            if not text:
                raise usage("click 需要元素文字", code="usage.missing-arg",
                            fix='aatpy do click "查询"')
            _ensure_open(cli, action, lambda: cli.run_code(
                f"async page => {{ await page.getByText({json.dumps(text, ensure_ascii=False)}).first().click(); return 1; }}"))
            shot = out_dir / f"click-{len(list(out_dir.glob('click-*.png'))) + 1}.png"
            cli.screenshot(shot)
            record("click", text=text, shot=str(shot.relative_to(root)))
            return {"data": {"action": "click", "text": text, "shot": str(shot.relative_to(root)),
                             "dir": str(out_dir.relative_to(root))}, "exitCode": EXIT["OK"]}

        if action == "fill":
            if len(parts) < 3:
                raise usage("fill 需要 标签 和 值", code="usage.missing-arg",
                            fix='aatpy do fill "请输入用户名" 010400')
            label, value = parts[1], parts[2]
            _ensure_open(cli, action, lambda: cli.run_code(
                "async page => { await page.getByPlaceholder(%s).fill(%s); return 1; }"
                % (json.dumps(label, ensure_ascii=False), json.dumps(value, ensure_ascii=False))))
            record("fill", label=label, value="***")
            return {"data": {"action": "fill", "label": label,
                             "dir": str(out_dir.relative_to(root))}, "exitCode": EXIT["OK"]}

        if action == "press":
            key = parts[1] if len(parts) > 1 else "Enter"
            _ensure_open(cli, action, lambda: cli.run_code(
                f"async page => {{ await page.keyboard.press({json.dumps(key)}); return 1; }}"))
            record("press", key=key)
            return {"data": {"action": "press", "key": key,
                             "dir": str(out_dir.relative_to(root))}, "exitCode": EXIT["OK"]}

        if action == "shot":
            name = parts[1] if len(parts) > 1 else f"shot-{len(list(out_dir.glob('shot-*.png'))) + 1}"
            shot = out_dir / f"{name}.png"
            _ensure_open(cli, action, lambda: cli.screenshot(shot))
            record("shot", shot=str(shot.relative_to(root)))
            return {"data": {"action": "shot", "shot": str(shot.relative_to(root)),
                             "dir": str(out_dir.relative_to(root))}, "exitCode": EXIT["OK"]}

        if action == "snapshot":
            url = _ensure_open(cli, action, lambda: cli.run_code("async page => await page.url()")) or ""
            title = cli.run_code("async page => await page.title()") or ""
            nodes = cli.run_code(
                "async page => JSON.stringify(await page.evaluate(() => "
                "[...document.querySelectorAll('a,button,input,select,[role],table,h1,h2,h3')]"
                ".filter(e => e.offsetWidth || e.offsetHeight)"
                ".map(e => ({tag: e.tagName.toLowerCase(), text: (e.innerText || e.getAttribute('placeholder') || '').trim().slice(0, 40)})))))") or []
            (out_dir / "snapshot.json").write_text(json.dumps(nodes, ensure_ascii=False, indent=2), encoding="utf-8")
            record("snapshot", url=url, count=len(nodes))
            return {"data": {"action": "snapshot", "url": url, "title": title, "nodes": len(nodes),
                             "path": str((out_dir / "snapshot.json").relative_to(root)),
                             "dir": str(out_dir.relative_to(root))}, "exitCode": EXIT["OK"]}

        raise usage(f"不认识的动作：{action}", code="usage.bad-value",
                    fix="goto / click / fill / press / shot / snapshot")
    except AatError:
        raise                       # usage/content 原样冒上去，别裹成 env
    except Exception as e:
        record("error", action=action, error=str(e)[:300])
        raise env(f"动作失败：{e}", code="env.do-failed", fix="看 .aat/explore/ 下的 actions.jsonl")


def render(d):
    if d.get("url"):
        return f"已打开：{d['url']}\n  截图：{d.get('shot', '-')}\n  证据目录：{d['dir']}"
    if d.get("nodes") is not None:
        return f"快照：{d['nodes']} 个可交互元素（{d.get('title', '')}）\n  写入 {d['path']}"
    return f"完成：{d['action']}\n  截图：{d.get('shot', '-')}\n  证据目录：{d['dir']}"
