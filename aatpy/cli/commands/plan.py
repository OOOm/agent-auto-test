"""plan —— lint / lock。"""
import hashlib
import json
from pathlib import Path

from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, content
from aatpy.core.facts import load_facts
from aatpy.core.plan import PlanError, lint, load_plan, plan_hash, schema_violations

meta = {"name": "plan", "summary": "plan lint / plan lock", "usage": "aatpy plan lint|lock [--json]"}


def run(ctx):
    sub = ctx.get("sub") or "lint"
    root = ctx["root"]
    try:
        plan = load_plan(root)
    except PlanError as e:
        raise content(str(e), code="content.plan-bad-json", fix="先写 plan.json（docs/03 有结构）")

    facts = load_facts(root)
    config = load_config(root)
    violations = schema_violations(plan) + lint(plan, facts=facts, config=config)
    if sub == "lint":
        return {"data": {"violations": violations, "cases": len(plan.get("cases") or [])},
                "exitCode": EXIT["CONTENT"] if violations else EXIT["OK"]}

    if sub == "lock":
        if violations:
            return {"data": {"locked": False, "violations": violations}, "exitCode": EXIT["CONTENT"]}
        digest = plan_hash(plan)
        out = Path(root) / ".aat" / "plan.lock.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        from datetime import datetime, timezone
        doc = {"schemaVersion": 1, "hash": digest, "cases": len(plan.get("cases") or []),
               "lockedAt": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
        out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"data": {"locked": True, "hash": digest, "cases": len(plan.get("cases") or []),
                         "path": ".aat/plan.lock.json"}, "exitCode": EXIT["OK"]}

    raise content(f"未知子命令 plan {sub}", code="usage.unknown-subcommand", fix="用 lint 或 lock")


def render(d):
    if "violations" in d and not d.get("locked"):
        if not d["violations"]:
            return f"清单 OK：{d['cases']} 条用例，0 违规。"
        return "清单有问题：\n" + "\n".join(
            f"  [{v['rule']}] {v['caseId'] or '-'}：{v['message']}\n      修复：{v['fixHint']}" for v in d["violations"])
    return f"已冻结：{d['path']}\n  hash：{d['hash']}\n  用例：{d['cases']} 条"
