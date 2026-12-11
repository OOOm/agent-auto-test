"""doctor —— 环境自检。缺件 = exit 3。"""
import shutil
import sys
from pathlib import Path

from aatpy.core.errors import EXIT

meta = {"name": "doctor", "summary": "环境自检", "usage": "aatpy doctor [--json]"}

# 优先用系统 Chrome（公司机标配），Edge 作为兜底；两个都没有才报阻塞
CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Users\Public\Google\Chrome\Application\chrome.exe",
]
EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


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
    for channel, paths in (("chrome", CHROME_PATHS), ("msedge", EDGE_PATHS)):
        hit = next((Path(p) for p in paths if Path(p).exists()), None)
        if hit:
            return {"name": "browser", "ok": True, "blocking": True,
                    "detail": f"{channel}: {hit}", "fix": ""}
    return {"name": "browser", "ok": False, "blocking": True,
            "detail": "没找到系统 Chrome，也没有 Edge",
            "fix": "确认这台机器装了 Google Chrome（公司机通常有）；也可以用 Edge"}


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


def run(ctx):
    probes = [probe_python(), probe_playwright(), probe_browser(), probe_pytest()]
    blocking = [p["name"] for p in probes if p["blocking"] and not p["ok"]]
    return {"data": {"ok": not blocking, "blocking": blocking, "probes": probes},
            "exitCode": EXIT["OK"] if not blocking else EXIT["ENV"]}


def render(d):
    lines = ["环境自检" + ("：通过" if d["ok"] else "：有问题"), ""]
    for p in d["probes"]:
        mark = "OK " if p["ok"] else ("阻塞" if p["blocking"] else "警告")
        lines.append(f"  [{mark}] {p['name']:<12} {p['detail']}")
        if not p["ok"] and p["fix"]:
            lines.append(f"         修复：{p['fix']}")
    return "\n".join(lines)
