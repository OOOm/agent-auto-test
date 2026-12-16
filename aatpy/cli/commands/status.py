"""status —— 现在走到哪一步、下一条该跑什么、有没有跑偏。

弱模型的典型失败不是不会用命令，而是"忘了自己在流程的哪一段"。这个命令只回答三件事：
状态、下一步、跑偏警告（比如自己写了脚本、没建会话、改了工具源码）。
"""
import hashlib
import json
from pathlib import Path

from aatpy.core.errors import EXIT

meta = {"name": "status", "summary": "当前进度 + 下一步命令 + 跑偏警告",
        "usage": "aatpy status [--json]"}

OFFPATH_SUFFIXES = (".js", ".mjs", ".py", ".ps1")
# 生成物 / 工具自身不是"跑偏脚本"
IGNORE_DIRS = {"tests", "support", "sessions", "node_modules", ".venv", ".deps", ".aat",
               "test-report", "dist", "tools", "aatpy"}


def run(ctx):
    root = Path(ctx["root"])
    aat = root / ".aat"
    warnings: list[str] = []
    steps: list[tuple[str, bool, str]] = []

    has_session = (aat / "session.json").is_file()
    steps.append(("会话目录", has_session, "aatpy session new --name <任务> 或 session adopt"))
    if not has_session:
        warnings.append("当前目录不是会话目录（名字应为 <时间戳>-<任务名>，放在 sessions/ 下）")

    plan = root / "plan.json"
    has_plan = plan.is_file()
    steps.append(("清单 plan.json", has_plan, "写 plan.json（或用 aatpy smoke --pages 生成）"))

    has_lock = (aat / "plan.lock.json").is_file()
    steps.append(("清单已冻结", has_lock, "aatpy plan lock"))
    if has_plan and not has_lock:
        warnings.append("plan.json 存在但没冻结：gen 会拒绝（aatpy plan lock）")

    facts = list((aat / "facts").glob("*.json")) if (aat / "facts").is_dir() else []
    steps.append(("页面事实卡", bool(facts), "aatpy recon --url <url>（需登录先 aatpy login）"))

    has_gen = (aat / "gen.json").is_file()
    steps.append(("已生成用例", has_gen, "aatpy gen"))

    runs = sorted((aat / "runs").glob("*/results.json")) if (aat / "runs").is_dir() else []
    steps.append(("跑过一轮", bool(runs), "aatpy run（或 aatpy smoke）"))

    has_report = (root / "test-report" / "report.html").is_file()
    steps.append(("出了报告", has_report, "aatpy report --html --check"))

    # 跑偏检测：根目录出现脚本（排除工具/生成物/会话目录）
    scripts = [p.name for p in root.iterdir()
               if p.is_file() and p.suffix.lower() in OFFPATH_SUFFIXES
               and not p.name.startswith(("conftest", "pytest", "make_report"))]
    if scripts:
        warnings.append("根目录有临时脚本：" + "、".join(scripts[:5]) +
                        "（不要写脚本替代命令；探索用 aatpy do，批量用 aatpy smoke）")

    # 工具自身是否被改过（安装时写了 manifest）
    tampered = _tampered(root)
    if tampered:
        warnings.append("工具文件被改过：" + "、".join(tampered[:5]) +
                        "（不要改工具源码；把命令+报错告诉用户）")

    # 下一步 = 第一个没完成的步骤；全完成 → 空串（不再让已经出过报告的再去 report，0.9.6 反馈 3）
    nxt = next((cmd for _, ok, cmd in steps if not ok), "")
    return {"data": {"root": str(root), "steps": [
        {"name": n, "done": ok, "command": cmd} for n, ok, cmd in steps],
        "next": nxt, "warnings": warnings}, "exitCode": EXIT["OK"]}


def _tampered(root: Path) -> list[str]:
    manifest = root / "aatpy" / "manifest.json"
    if not manifest.is_file():
        return []
    try:
        recorded = json.loads(manifest.read_text(encoding="utf-8"))
    except Exception:
        return []
    changed = []
    for rel, want in recorded.items():
        f = root / rel
        if not f.is_file():
            changed.append(rel + "(缺失)")
            continue
        got = hashlib.sha256(f.read_bytes()).hexdigest()
        if got != want:
            changed.append(rel)
    return changed


def render(d):
    lines = [f"项目：{d['root']}", ""]
    for s in d["steps"]:
        lines.append(f"  [{'x' if s['done'] else ' '}] {s['name']}" +
                     ("" if s["done"] else f"    → {s['command']}"))
    if d["warnings"]:
        lines += ["", "需要注意："]
        lines += [f"  ! {w}" for w in d["warnings"]]
    if d.get("next"):
        lines += ["", f"下一步：{d['next']}"]
    else:
        lines += ["", "全部步骤已完成：看 test-report/report.html；重跑复核用 aatpy pipeline --check"]
    return "\n".join(lines)
