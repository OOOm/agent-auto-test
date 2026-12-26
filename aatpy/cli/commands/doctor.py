"""doctor —— 环境自检：只支持 Node 执行器（playwright-node + CLI 驱动）；缺件 = exit 3。

- 公共：`python`、`browser`（阻塞）、`target`（非阻塞）
- `browser-driver`：只支持 `cli` → 探 `@playwright/cli`
- `runner.kind=playwright-node`：`node`、`playwright-test`（阻塞）
- `runner.kind=pytest`（已移除）或未知：追加阻塞探针 `runner`

任一阻塞探针失败 → `ok:false`、`blocking` 列名字、exit 3；`fix` 必须可执行。
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from aatpy.cli.commands.session import session_hint
from aatpy.core.errors import EXIT

meta = {"name": "doctor", "summary": "环境自检", "usage": "aatpy doctor [--json]"}

NODE_FIX = "装 Node.js（有网装 Node.js，或用离线包随包 node/）"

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


def probe_cli(cfg):
    """driver=cli：探 @playwright/cli 是否可用（不依赖 greenlet，公司机被拦时用它）。"""
    from aatpy.core.clidriver import resolve_command
    command = (cfg.get("browser") or {}).get("cli") or None
    try:
        argv = resolve_command(command)
        proc = subprocess.run(argv + ["--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except FileNotFoundError:
        return {"name": "browser-driver", "ok": False, "blocking": True,
                "detail": f"找不到 CLI：{command or 'npx -y @playwright/cli'}",
                "fix": "装 Node；或用随包安装（node/node_modules 存在时自动用它），"
                       "也可在 .aat/config.json 写 browser.cli"}
    except Exception as e:
        return {"name": "browser-driver", "ok": False, "blocking": True,
                "detail": f"CLI 启动失败：{type(e).__name__}", "fix": f"手动跑一次 {command} --version"}
    if proc.returncode != 0:
        return {"name": "browser-driver", "ok": False, "blocking": True,
                "detail": f"CLI 不可用：{(proc.stderr or proc.stdout).strip()[:80]}",
                "fix": f"手动跑一次 {' '.join(argv)} --version 看报错（确认 Node 与 @playwright/cli 已装好）"}
    return {"name": "browser-driver", "ok": True, "blocking": True,
            "detail": f"cli {proc.stdout.strip()[:20]}", "fix": ""}


def probe_browser_driver(cfg):
    """只支持 browser.driver=cli（@playwright/cli）；pytest 驱动已移除。"""
    driver = (cfg.get("browser") or {}).get("driver") or "cli"
    if driver == "cli":
        return probe_cli(cfg)
    return {"name": "browser-driver", "ok": False, "blocking": True,
            "detail": f"不支持的 browser.driver：{driver}（pytest 驱动已移除）"
                      if driver == "pytest" else f"未知 browser.driver：{driver}",
            "fix": "只支持 cli（@playwright/cli）：改 .aat/config.json 的 browser.driver=cli"}


def probe_browser():
    for channel, path in _candidates():
        if Path(path).exists():
            return {"name": "browser", "ok": True, "blocking": True,
                    "detail": f"{channel}: {path}", "fix": ""}
    return {"name": "browser", "ok": False, "blocking": True,
            "detail": "没找到系统 Chrome，也没有 Edge",
            "fix": "确认这台机器装了 Google Chrome（公司机通常有）；有 Edge 的话把 browser.channel 设成 msedge"}


def probe_node():
    """runner.kind=playwright-node：Node 必须可用且能跑起来。"""
    exe = shutil.which("node")
    if not exe:
        return {"name": "node", "ok": False, "blocking": True,
                "detail": "没找到 node（不在 PATH）", "fix": NODE_FIX}
    try:
        proc = subprocess.run([exe, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except Exception as e:
        return {"name": "node", "ok": False, "blocking": True,
                "detail": f"node 启动失败：{type(e).__name__}: {str(e)[:80]}",
                "fix": NODE_FIX}
    if proc.returncode != 0:
        return {"name": "node", "ok": False, "blocking": True,
                "detail": f"node --version 失败：{(proc.stderr or proc.stdout).strip()[:80]}",
                "fix": NODE_FIX}
    return {"name": "node", "ok": True, "blocking": True,
            "detail": (proc.stdout or "").strip()[:40] or "ok", "fix": ""}


def probe_playwright_test(root):
    """runner.kind=playwright-node：@playwright/test 必须可用（项目 node_modules 或随包 AATPY_NODE）。"""
    candidates = [Path(root) / "node_modules" / "@playwright" / "test" / "cli.js"]
    node_root = os.environ.get("AATPY_NODE") or ""
    if node_root:
        candidates.append(Path(node_root) / "@playwright" / "test" / "cli.js")
    for path in candidates:
        if path.is_file():
            return {"name": "playwright-test", "ok": True, "blocking": True,
                    "detail": str(path), "fix": ""}
    return {"name": "playwright-test", "ok": False, "blocking": True,
            "detail": "没找到 @playwright/test（项目 node_modules 与随包 AATPY_NODE 都没有）",
            "fix": "有网时在项目里 npm i -D @playwright/test；或用离线包随包 node/node_modules"}


def probe_target(ctx):
    from aatpy.core.config import load_config
    from aatpy.core.net import reachable
    from aatpy.core.redact import redact_url, scrub_text, url_secrets
    base = (load_config(ctx["root"]) or {}).get("baseUrl")
    if not base:
        return {"name": "target", "ok": True, "blocking": False,
                "detail": "没配 baseUrl（跳过连通性检查）", "fix": ""}
    ok, why = reachable(base)
    demo = base.rstrip("/") == "http://127.0.0.1:4173"
    # R7：why 可能回显无 scheme 的凭据片段；reachable 已清洗，这里再用 URL 值兜底
    detail = scrub_text(f"{redact_url(base)} → {why}", url_secrets(base))
    return {"name": "target", "ok": ok, "blocking": False,
            "detail": detail + ("（还是演示默认地址，记得改成你的站点）" if demo else ""),
            "fix": "" if ok else "站点连不上：确认地址/端口、是否要走 VPN、服务是否已启动"}


def _build_probes(ctx, cfg: dict) -> list[dict]:
    """按 `runner.kind` × `browser.driver` 组装探针（顺序固定，docs/02 与 SKILL 同步）。"""
    browser_cfg = cfg.get("browser") or {}
    runner_cfg = cfg.get("runner") or {}
    driver = browser_cfg.get("driver") or "cli"
    kind = runner_cfg.get("kind") or "playwright-node"
    probes = [probe_python(), probe_browser(), probe_browser_driver(cfg)]
    if kind == "playwright-node":
        probes += [probe_node(), probe_playwright_test(ctx["root"])]
    else:
        detail = (f"runner.kind={kind!r} 不受支持：pytest 执行器栈已移除"
                  if kind == "pytest" else f"未知 runner.kind：{kind}")
        probes.append({"name": "runner", "ok": False, "blocking": True,
                       "detail": detail,
                       "fix": "只支持 playwright-node（Node 栈）：改 .aat/config.json 的 runner.kind"})
    probes.append(probe_target(ctx))
    return probes


def run(ctx):
    from aatpy.core.config import load_config
    cfg = load_config(ctx["root"]) or {}
    probes = _build_probes(ctx, cfg)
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
