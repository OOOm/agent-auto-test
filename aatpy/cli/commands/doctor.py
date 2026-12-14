"""doctor —— 环境自检。缺件 = exit 3。"""
import shutil
import sys
from pathlib import Path

from aatpy.cli.commands.session import session_hint
from aatpy.core.errors import EXIT

meta = {"name": "doctor", "summary": "环境自检", "usage": "aatpy doctor [--json]"}

# 优先用系统 Chrome（公司机标配），Edge 作为兜底；两个都没有才报阻塞
CHROME_PATHS_WIN = [
    r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",   # 非管理员安装最常见
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]
EDGE_PATHS_WIN = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
CHROME_PATHS_POSIX = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]


def _candidates():
    """返回 [(channel, 路径或命令)]，按平台给候选。"""
    if sys.platform == "win32":
        out = [("chrome", p.replace("%LOCALAPPDATA%", str(Path.home() / "AppData/Local"))) for p in CHROME_PATHS_WIN]
        out += [("msedge", p) for p in EDGE_PATHS_WIN]
        return out
    out = [("chrome", p) for p in CHROME_PATHS_POSIX]
    for exe in ("google-chrome", "chromium", "msedge"):
        hit = shutil.which(exe)
        if hit:
            label = "msedge" if "edge" in exe.lower() else "chrome"
            out.append((label, hit))
    return out


def probe_python():
    v = sys.version_info
    ok = (v.major, v.minor) >= (3, 10)
    return {"name": "python", "ok": ok, "blocking": True,
            "detail": f"{v.major}.{v.minor}.{v.micro}", "fix": "" if ok else "需要 Python 3.10+"}


def probe_playwright():
    try:
        import playwright  # noqa: F401
        from playwright.sync_api import sync_playwright  # noqa: F401
        from importlib.metadata import version
        return {"name": "playwright", "ok": True, "blocking": True,
                "detail": version("playwright"), "fix": ""}
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        cli = probe_cli({})
        if cli["ok"]:
            return {"name": "playwright", "ok": True, "blocking": False,
                    "detail": f"Python 版不可用（{msg.splitlines()[0][:50]}），但 {cli['detail']} 可用",
                    "fix": "新建工程默认走 Node 执行器（runner.kind=playwright-node）；"
                           "Python 执行器需要另装 greenlet，受限机器上不要用"}
        # 公司机常见：Device Guard / 应用控制拦新写入的原生扩展（greenlet 的 .pyd）
        if "greenlet" in msg.lower() or "device guard" in msg.lower() or "4551" in msg:
            return {"name": "playwright", "ok": False, "blocking": True,
                    "detail": f"原生扩展被应用控制策略拦截（{msg.splitlines()[0][:80]}）",
                    "fix": ("这台机器的 Device Guard 不允许加载新写入的 greenlet 原生扩展。"
                            "三条路：①把包根的 IT-WHITELIST.md 给 IT 申请按哈希放行 "
                            "greenlet/_greenlet.cp312-win_amd64.pyd；"
                            "②让 IT 信任整条 Python 目录；③换一台未启用应用控制的机器。" +
                            "（重装依赖没用，别试）")}
        return {"name": "playwright", "ok": False, "blocking": True,
                "detail": f"导入失败：{msg[:100]}",
                "fix": "离线安装：pip install --no-index --find-links wheels -r requirements.txt"}


def probe_cli(cfg):
    """driver=cli：探 @playwright/cli 是否可用（不依赖 greenlet，公司机被拦时用它）。"""
    import shlex
    import subprocess
    from aatpy.core.clidriver import resolve_command
    command = (cfg.get("browser") or {}).get("cli") or None
    try:
        argv = resolve_command(command)
        proc = subprocess.run(argv + ["--version"], capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return {"name": "playwright", "ok": False, "blocking": True,
                "detail": f"找不到 CLI：{command or 'npx -y @playwright/cli'}",
                "fix": "装 Node；或用随包安装（node/node_modules 存在时自动用它），"
                       "也可在 .aat/config.json 写 browser.cli"}
    except Exception as e:
        return {"name": "playwright", "ok": False, "blocking": True,
                "detail": f"CLI 启动失败：{type(e).__name__}", "fix": f"手动跑一次 {command} --version"}
    if proc.returncode != 0:
        return {"name": "playwright", "ok": False, "blocking": True,
                "detail": f"CLI 不可用：{(proc.stderr or proc.stdout).strip()[:80]}",
                "fix": f"手动跑一次 {' '.join(argv)} --version 看报错"}
    return {"name": "playwright", "ok": True, "blocking": True, "detail": f"cli {proc.stdout.strip()[:20]}", "fix": ""}


def ocr_note() -> str:
    """本地 OCR 是可选能力：有就写进输出，没有就不提（不改探针数量与退出码）。"""
    from aatpy.core import ocr as ocr_mod
    backends = ocr_mod.available()
    return ("本地 OCR：" + "、".join(backends)) if backends else ""


def probe_browser():
    for channel, path in _candidates():
        if Path(path).exists():
            return {"name": "browser", "ok": True, "blocking": True,
                    "detail": f"{channel}: {path}", "fix": ""}
    return {"name": "browser", "ok": False, "blocking": True,
            "detail": "没找到系统 Chrome，也没有 Edge",
            "fix": "确认这台机器装了 Google Chrome（公司机通常有）；有 Edge 的话把 browser.channel 设成 msedge"}


def probe_pytest():
    ok = shutil.which("pytest") is not None
    try:
        from importlib.metadata import version
        version("pytest")
        ok = True
        detail = version("pytest")
    except Exception:
        ok = False
        detail = "未安装"
    return {"name": "pytest", "ok": ok, "blocking": False, "detail": detail,
            "fix": "" if ok else "离线安装 pytest（run 需要它执行用例）"}


def probe_target(ctx):
    from aatpy.core.config import load_config
    from aatpy.core.net import reachable
    base = (load_config(ctx["root"]) or {}).get("baseUrl")
    if not base:
        return {"name": "target", "ok": True, "blocking": False,
                "detail": "没配 baseUrl（跳过连通性检查）", "fix": ""}
    ok, why = reachable(base)
    return {"name": "target", "ok": ok, "blocking": False, "detail": f"{base} → {why}",
            "fix": "" if ok else "站点连不上：确认地址/端口、是否要走 VPN、服务是否已启动"}


def run(ctx):
    from aatpy.core.config import load_config
    cfg = load_config(ctx["root"]) or {}
    driver = (cfg.get("browser") or {}).get("driver") or "cli"
    playwright_probe = probe_cli(cfg) if driver == "cli" else probe_playwright()
    probes = [probe_python(), playwright_probe, probe_browser(), probe_pytest(), probe_target(ctx)]
    blocking = [p["name"] for p in probes if p["blocking"] and not p["ok"]]
    hint = session_hint(ctx["root"])
    return {"data": {"ok": not blocking, "blocking": blocking, "probes": probes,
                     "session": {"ok": hint is None, "hint": hint}},
            "exitCode": EXIT["OK"] if not blocking else EXIT["ENV"]}


def render(d):
    lines = ["环境自检" + ("：通过" if d["ok"] else "：有问题"), ""]
    for p in d["probes"]:
        mark = "OK " if p["ok"] else ("阻塞" if p["blocking"] else "警告")
        lines.append(f"  [{mark}] {p['name']:<12} {p['detail']}")
        if not p["ok"] and p["fix"]:
            lines.append(f"         修复：{p['fix']}")
    note = ocr_note()
    if note:
        lines += ["", f"  {note}（验证码可自动识别；认不出会问你）"]
    if (d.get("session") or {}).get("hint"):
        lines += ["", d["session"]["hint"]]
    return "\n".join(lines)
