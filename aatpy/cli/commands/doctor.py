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
        return {"name": "playwright", "ok": False, "blocking": True,
                "detail": f"导入失败：{type(e).__name__}",
                "fix": "离线安装：pip install --no-index --find-links wheels -r requirements.txt"}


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
    probes = [probe_python(), probe_playwright(), probe_browser(), probe_pytest(), probe_target(ctx)]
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
    if (d.get("session") or {}).get("hint"):
        lines += ["", d["session"]["hint"]]
    return "\n".join(lines)
