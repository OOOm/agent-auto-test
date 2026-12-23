"""triage —— 规则初判失败原因；--apply 合并本轮决策。"""
import json
from pathlib import Path

from aatpy.core.decide import load_decisions
from aatpy.core.errors import EXIT, content
from aatpy.core.config import load_config
from aatpy.core.triage import apply_decisions, triage_run

meta = {"name": "triage", "summary": "失败归因：规则初判 + apply", "usage": "aatpy triage [--run <id>] [--apply] [--json]"}


def _latest(root: Path) -> str | None:
    d = root / ".aat" / "runs"
    if not d.is_dir():
        return None
    ids = sorted(p.name for p in d.iterdir() if (p / "results.json").exists())
    return ids[-1] if ids else None


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    run_id = flags.get("run") or _latest(root)
    if not run_id:
        raise content("没有可归因的运行结果", code="content.no-run", fix="先跑 aatpy run")

    results = root / ".aat" / "runs" / run_id / "results.json"
    if not results.exists():
        raise content(f"没有这一轮的结果：{run_id}", code="content.run-not-found", fix="aatpy log list 看现有 run-id")
    run_doc = json.loads(results.read_text(encoding="utf-8"))

    opts = ((load_config(root).get("runner") or {}).get("options") or {})
    tracing = opts.get("tracing") if "tracing" in opts else opts.get("trace")
    doc = triage_run(run_doc, events_dir=root / ".aat" / "runs" / run_id / "events",
                     tracing=tracing if isinstance(tracing, str) else None)

    if flags.get("apply"):
        doc = apply_decisions(doc, load_decisions(root))
        out = root / ".aat" / "triage.json"
        out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"data": {**doc, "path": ".aat/triage.json"},
                "exitCode": EXIT["CONTENT"] if doc["stillUndetermined"] else EXIT["OK"]}

    return {"data": doc, "exitCode": EXIT["OK"]}


def render(d):
    if not d.get("items"):
        return "这一轮没有失败用例。"
    lines = [f"run {d['runId']}：{len(d['items'])} 条失败待定性", ""]
    for it in d["items"]:
        top = (it.get("candidates") or [{}])[0]
        # 不带 --apply 的 items 没有 class 字段（规则只给 candidates）；有也统一按未定性标注，
        # 否则默认 `aatpy triage` 会打印 "None"。
        mark = it.get("class") if it.get("class") not in (None, "未定性") else f"未定性（候选 {top.get('class', '-')}）"
        conf = top.get("confidence", "-")
        lines.append(f"  {it['caseId']}  {mark}  置信 {conf}  {','.join(it.get('ruleHits') or []) or '无规则命中'}")
        if top.get("why"):
            lines.append(f"      规则理由：{top['why']}")
        if it.get("rationale"):
            lines.append(f"      定性依据：{it['rationale']}")
    if d.get("ignoredDecisions"):
        lines.append(f"  （忽略了 {d['ignoredDecisions']} 条非本轮的旧决策）")
    hint = d.get("traceHint")
    if isinstance(hint, dict) and hint.get("message"):
        lines.append("")
        lines.append(f"提示：{hint['message']}")
    if d.get("stillUndetermined"):
        lines.append("")
        lines.append("下一步：aatpy decide --kind triage --file <json>，然后 aatpy triage --apply")
    return "\n".join(lines)
