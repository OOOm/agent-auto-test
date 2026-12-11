"""replay —— 回放某次运行的 trace。

只读 docs/03 的 run 结构；打开走 `python -m playwright show-trace`（Python 绑定的 CLI）。
没有 trace 就明确说原因，不猜。
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from aatpy.core.errors import EXIT, content, usage

meta = {"name": "replay", "summary": "回放某次运行的 trace", "usage": "aatpy replay [run-id] [--case CASE-01] [--list] [--print] [--json]"}


def _latest(root: Path) -> str | None:
    d = root / ".aat" / "runs"
    if not d.is_dir():
        return None
    ids = sorted(p.name for p in d.iterdir() if (p / "results.json").exists())
    return ids[-1] if ids else None


def _traces(root: Path, run_id: str) -> list[dict]:
    f = root / ".aat" / "runs" / run_id / "results.json"
    if not f.exists():
        raise content(f"没有这一轮的结果：{run_id}", code="content.run-not-found",
                      fix="aatpy log list 看现有 run-id，或先跑 aatpy run")
    doc = json.loads(f.read_text(encoding="utf-8"))
    out = []
    for c in doc.get("cases") or []:
        trace = (c.get("artifacts") or {}).get("trace")
        if trace:
            out.append({"caseId": c["id"], "title": c.get("title", ""), "status": c.get("status"), "trace": trace})
    return out


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    run_id = (ctx["positional"][1] if len(ctx["positional"]) > 1 else None) or flags.get("run") or _latest(root)
    if not run_id:
        raise content("还没有可回放的运行", code="content.no-run", fix="先跑 aatpy run")

    traces = _traces(root, run_id)
    if not traces:
        raise content(f"run {run_id} 没有 trace", code="content.no-trace",
                      fix="run 时加 runner.options.tracing=on / retain-on-failure（或项目 config 的 --tracing）")

    picked = [t for t in traces if t["caseId"] == flags["case"]] if flags.get("case") else traces
    if not picked:
        raise usage(f"这一轮没有用例 {flags['case']} 的 trace", code="usage.case-no-trace",
                    fix=f"可回放：{', '.join(t['caseId'] for t in traces)}")

    items = [{**t, "abs": str((root / t["trace"]).resolve())} for t in picked]
    if flags.get("list") or (flags.get("json") and not flags.get("print")):
        return {"data": {"runId": run_id, "traces": items}, "exitCode": EXIT["OK"]}

    first = items[0]
    cmd = [sys.executable, "-m", "playwright", "show-trace", first["abs"]]
    if flags.get("print"):
        return {"data": {"runId": run_id, "trace": first["abs"], "command": " ".join(cmd),
                         "launched": False, "total": len(items)}, "exitCode": EXIT["OK"]}

    if shutil.which("python") is None and shutil.which("python3") is None:
        raise usage("本机没有 python", code="usage.no-python", fix="用 --print 拿命令自己跑")
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"data": {"runId": run_id, "trace": first["abs"], "command": " ".join(cmd),
                     "launched": True, "opened": first["caseId"], "total": len(items)}, "exitCode": EXIT["OK"]}


def render(d):
    if "traces" in d:
        lines = [f"run {d['runId']} 可回放 {len(d['traces'])} 条：", ""]
        lines += [f"  {t['caseId']}  {t['status']:<8} {t['trace']}" for t in d["traces"]]
        lines += ["", "回放：aatpy replay --case <CASE-nn>"]
        return "\n".join(lines)
    if not d["launched"]:
        return f"回放命令：\n  {d['command']}\n  trace：{d['trace']}"
    return f"已打开回放：{d['opened']}\n  trace：{d['trace']}\n  这一轮共 {d['total']} 条，用 --case 换一条。"
