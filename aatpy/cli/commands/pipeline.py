"""pipeline —— 一条命令跑完：gen → verify → run → [triage] → report。

只编排，不发明：每一步都调既有命令的 run()，退出码原样透传，失败即停。
"""
from aatpy.cli.commands import gen as gen_cmd
from aatpy.cli.commands import report as report_cmd
from aatpy.cli.commands import run as run_cmd
from aatpy.cli.commands import triage as triage_cmd
from aatpy.cli.commands import verify as verify_cmd
from aatpy.cli.commands.session import session_hint
from aatpy.core.errors import EXIT

meta = {"name": "pipeline", "summary": "一条命令跑完 gen → verify → run → report",
        "usage": "aatpy pipeline [--smoke] [--check] [--json]"}


def run(ctx):
    steps = []
    hint = session_hint(ctx["root"])

    def step(label, mod, patch=None):
        sub_ctx = {**ctx, **(patch or {}), "flags": {**ctx["flags"], **((patch or {}).get("flags") or {})}}
        result = mod.run(sub_ctx)
        item = {"step": label, "exitCode": result.get("exitCode", 0), "data": result.get("data") or {}}
        steps.append(item)
        return item

    def stop(at):
        return {"data": {"ok": False, "stoppedAt": at, "steps": steps,
                         "runId": None, "report": None, "htmlPath": None,
                         "sessionHint": hint}, "exitCode": 1}

    r = step("gen", gen_cmd)
    if r["exitCode"]:
        return stop("gen")

    r = step("verify", verify_cmd)
    if r["exitCode"]:
        return stop("verify")

    r = step("run", run_cmd)
    run_data = r["data"]
    failed = (run_data.get("summary") or {}).get("failed", 0)
    if r["exitCode"] not in (0, 1):
        return stop("run")

    if failed:
        step("triage", triage_cmd, {"sub": None, "flags": {"apply": False}})

    r = step("report", report_cmd, {"flags": {"html": True, "check": bool(ctx["flags"].get("check")),
                                              "run": run_data.get("runId")}})
    report_data = r["data"]
    ok = not failed and not report_data.get("problems")
    return {"data": {"ok": ok, "stoppedAt": None, "steps": steps,
                     "runId": run_data.get("runId"), "summary": run_data.get("summary"),
                     "report": report_data.get("path"), "htmlPath": report_data.get("htmlPath"),
                     "problems": report_data.get("problems") or [],
                     "sessionHint": hint},
            "exitCode": EXIT["OK"] if ok else EXIT["CONTENT"]}


def render(d):
    if d.get("stoppedAt"):
        lines = [f"pipeline 在「{d['stoppedAt']}」停下。", ""]
        lines += [f"  {s['step']}  exit {s['exitCode']}" for s in d["steps"]]
        if d.get("sessionHint"):
            lines += ["", d["sessionHint"]]
        return "\n".join(lines)
    lines = ["pipeline 完成。" if d["ok"] else "pipeline 完成，但有失败/闸门问题。", ""]
    for s in d["steps"]:
        extra = ""
        if s["step"] == "run" and s["data"].get("summary"):
            sm = s["data"]["summary"]
            extra = f"  {sm.get('passed', 0)}/{sm.get('total', 0)} 通过"
        if s["step"] == "triage":
            extra = f"  {len(s['data'].get('items') or [])} 条待定性"
        lines.append(f"  {s['step']:<7} exit {s['exitCode']}{extra}")
    if d.get("runId"):
        lines += ["", f"run-id：{d['runId']}"]
    if d.get("htmlPath"):
        lines.append(f"报告：{d['htmlPath']}")
    if d.get("problems"):
        lines += ["", "闸门问题："] + [f"  - {p}" for p in d["problems"]]
    if d.get("sessionHint"):
        lines += ["", d["sessionHint"]]
    return "\n".join(lines)
