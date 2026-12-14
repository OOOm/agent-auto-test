"""report —— 渲染交付物 + 交付闸门。"""
import json
import shutil
from pathlib import Path

from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, content
from aatpy.core.plan import PlanError, load_plan
from aatpy.core.redact import redact_jsonl
from aatpy.core.report import check, render_markdown
from aatpy.core.report_html import render as render_html

meta = {"name": "report", "summary": "渲染交付物 + --check", "usage": "aatpy report [--run <id>] [--check] [--html] [--json]"}


def _latest_run(root: Path) -> str | None:
    d = root / ".aat" / "runs"
    if not d.is_dir():
        return None
    ids = sorted(p.name for p in d.iterdir() if (p / "results.json").exists())
    return ids[-1] if ids else None


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    run_id = flags.get("run") or _latest_run(root)
    if not run_id:
        raise content("没有可交付的运行结果", code="content.no-run", fix="先跑 aatpy run")

    run_doc = json.loads((root / ".aat" / "runs" / run_id / "results.json").read_text(encoding="utf-8"))
    triage = None
    triage_file = root / ".aat" / "triage.json"
    notice = None
    if triage_file.exists():
        triage = json.loads(triage_file.read_text(encoding="utf-8"))
        if triage.get("runId") and triage["runId"] != run_doc.get("runId"):
            notice = f"归因来自另一次运行（{triage['runId']}），已忽略；先跑 aatpy triage --apply"
            triage = None
    try:
        plan = load_plan(root)
    except PlanError:
        plan = None
    config = load_config(root)

    out_dir = root / (config.get("report") or {}).get("outDir", "test-report")
    out_dir.mkdir(parents=True, exist_ok=True)

    # 证据跟着报告走：事件流复制前再脱敏一次（老 run 里可能已有脏数据，
    # 不能只指望采集端；截图属于页面内容，外发前仍需人工审查）
    ev_dst = out_dir / "evidence"
    shutil.rmtree(ev_dst, ignore_errors=True)
    src = root / ".aat" / "runs" / run_id
    for sub in ("shots", "events"):
        if not (src / sub).is_dir():
            continue
        if sub == "events":
            (ev_dst / sub).mkdir(parents=True, exist_ok=True)
            for f in sorted((src / sub).iterdir()):
                if not f.is_file():
                    continue
                if f.suffix == ".jsonl":
                    redact_jsonl(f, ev_dst / sub / f.name)
                else:
                    shutil.copy2(f, ev_dst / sub / f.name)
        else:
            shutil.copytree(src / sub, ev_dst / sub)

    text = render_markdown(run_doc, triage, plan)
    (out_dir / "summary.md").write_text(text, encoding="utf-8")

    problems = check(run_doc, triage, plan, text)

    html_path = None
    html_notice = None
    target = out_dir / "report.html"
    had_html = target.exists()
    if target.exists():
        target.unlink()
    if flags.get("html"):
        target.write_text(render_html(run_doc, triage, plan, problems, bool(flags.get("check"))), encoding="utf-8")
        html_path = str(target.relative_to(root).as_posix())
    elif had_html:
        html_notice = "上一轮的 HTML 报告已移除（本轮证据已重建）。要网页版请加 --html。"

    data = {"runId": run_id, "path": "test-report/summary.md", "problems": problems, "ok": not problems}
    if html_path:
        data["htmlPath"] = html_path
    if notice:
        data["triageNotice"] = notice
    if html_notice:
        data["htmlNotice"] = html_notice
    return {"data": data, "exitCode": EXIT["CONTENT"] if (flags.get("check") and problems) else EXIT["OK"]}


def render(d):
    lines = [f"报告已生成：{d['path']}" + ("（交付闸门通过）" if d["ok"] else "")]
    if d.get("htmlPath"):
        lines.append(f"HTML：{d['htmlPath']}")
    if d.get("triageNotice"):
        lines.append(f"注意：{d['triageNotice']}")
    if d.get("htmlNotice"):
        lines.append(f"提示：{d['htmlNotice']}")
    if not d["ok"]:
        lines.append("")
        lines.append("交付闸门未通过，缺这些：")
        lines += [f"  {i + 1}. {p}" for i, p in enumerate(d["problems"])]
    return "\n".join(lines)
