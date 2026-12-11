"""plan —— lint / lock。"""
import hashlib
import json
from pathlib import Path

from aatpy.core.errors import EXIT, content
from aatpy.core.plan import PlanError, lint, load_plan

meta = {"name": "plan", "summary": "plan lint / plan lock", "usage": "aatpy plan lint|lock [--json]"}


def run(ctx):
    sub = ctx.get("sub") or "lint"
    root = ctx["root"]
    try:
        plan = load_plan(root)
    except PlanError as e:
        raise content(str(e), code="content.plan-missing", fix="先写 plan.json（docs/03 有结构）")

    violations = lint(plan)
    if sub == "lint":
        return {"data": {"violations": violations, "cases": len(plan.get("cases") or [])},
                "exitCode": EXIT["CONTENT"] if violations else EXIT["OK"]}

    if sub == "lock":
        if violations:
            return {"data": {"locked": False, "violations": violations}, "exitCode": EXIT["CONTENT"]}
        canonical = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        digest = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
        out = Path(root) / ".aat" / "plan.lock.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"schemaVersion": 1, "hash": digest, "cases": len(plan.get("cases") or [])},
                                  ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"data": {"locked": True, "hash": digest, "cases": len(plan.get("cases") or []),
                         "path": ".aat/plan.lock.json"}, "exitCode": EXIT["OK"]}

    raise content(f"未知子命令 plan {sub}", code="usage.bad-sub", fix="用 lint 或 lock")


def render(d):
    if "violations" in d and not d.get("locked"):
        if not d["violations"]:
            return f"清单 OK：{d['cases']} 条用例，0 违规。"
        return "清单有问题：\n" + "\n".join(
            f"  [{v['rule']}] {v['caseId'] or '-'}：{v['message']}\n      修复：{v['fixHint']}" for v in d["violations"])
    return f"已冻结：{d['path']}\n  hash：{d['hash']}\n  用例：{d['cases']} 条"
