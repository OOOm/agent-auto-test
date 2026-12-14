"""plan —— lint / lock。"""
import hashlib
import json
from pathlib import Path

from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, AatError, content, env
from aatpy.core.facts import load_facts
from aatpy.core.plan import (PlanBadJson, PlanError, PlanMissing, PlanSchemaTooNew,
                             lint, load_plan, plan_hash, schema_violations)

meta = {"name": "plan", "summary": "plan draft / lint / lock", "usage": "aatpy plan draft|lint|lock [--json]"}


def _has_scope_decision(root: Path) -> bool:
    d = Path(root) / ".aat" / "decisions"
    if not d.is_dir():
        return False
    for f in d.glob("*.json"):
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("kind") == "scope":
                return True
        except Exception:
            continue
    return False


def run(ctx):
    sub = ctx.get("sub") or "lint"
    root = ctx["root"]

    if sub == "draft":
        from aatpy.core.draft import build_draft, load_cases
        try:
            cases_doc = load_cases(root)
        except FileNotFoundError:
            raise content("还没有导入用例：先跑 aatpy ingest --source <目录>",
                          code="content.sources-missing", fix="aatpy ingest --source <用例目录> --probe 先看认到了什么")
        draft = build_draft(cases_doc)
        out = root / "plan.draft.json"
        out.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"data": {"path": "plan.draft.json", "cases": len(draft["cases"]),
                         "modules": sorted({c.get("category") for c in draft["cases"]})},
                "exitCode": EXIT["OK"]}

    try:
        plan = load_plan(root)
    except PlanSchemaTooNew as e:
        raise env(str(e), code="env.schema-too-new", fix="升级工具，或把 plan 的 schemaVersion 降回 1")
    except PlanMissing as e:
        raise content(str(e), code="content.plan-missing", fix="先写 plan.json（docs/03 有结构）")
    except PlanBadJson as e:
        raise content(str(e), code="content.plan-bad-json", fix="plan.json 不是合法 JSON，修好再跑")
    except PlanError as e:
        raise content(str(e), code="content.plan-bad-json", fix="检查 plan.json")

    if not isinstance(plan, dict):
        return {"data": {"violations": [{"rule": "plan.shape", "caseId": None,
                                         "message": "plan 不是对象", "fixHint": "plan.json 顶层必须是对象"}]},
                "exitCode": EXIT["CONTENT"]}

    facts = load_facts(root)
    config = load_config(root)
    violations = schema_violations(plan) + lint(plan, facts=facts, config=config)
    if sub == "lint":
        return {"data": {"violations": violations, "cases": len(plan.get("cases") or [])},
                "exitCode": EXIT["CONTENT"] if violations else EXIT["OK"]}

    if sub == "lock":
        # 固化的入口：没记录任务边界（6 个问题）就不许冻结清单
        if not _has_scope_decision(root):
            raise content(
                "还没有记录这次任务的边界：先回答开工 6 问，再 decide --kind scope --file scope.json",
                code="content.scope-missing",
                fix=("6 个问题：①测哪个流程/页面（URL）②哪个环境 ③怎么登录 "
                     "④哪些必须测、哪些不测 ⑤什么算通过 ⑥能不能造数据。"
                     "模板见 init 生成的 scope.example.json"),
            )
        if violations:
            return {"data": {"locked": False, "violations": violations}, "exitCode": EXIT["CONTENT"]}
        digest = plan_hash(plan)
        out = Path(root) / ".aat" / "plan.lock.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        from datetime import datetime, timezone
        doc = {"schemaVersion": 1, "hash": digest, "cases": len(plan.get("cases") or []),
               "lockedAt": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
        out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        locked_at = json.loads(out.read_text(encoding="utf-8")).get("lockedAt")
        return {"data": {"locked": True, "hash": digest, "cases": len(plan.get("cases") or []),
                         "path": ".aat/plan.lock.json", "schemaVersion": 1,
                         "lockedAt": locked_at}, "exitCode": EXIT["OK"]}

    raise content(f"未知子命令 plan {sub}", code="usage.unknown-subcommand", fix="用 draft / lint / lock")


def render(d):
    if "path" in d and d["path"] == "plan.draft.json":
        cats = "、".join(d.get("modules") or [])
        return (f"已生成草稿：{d['path']}（{d['cases']} 条，分类：{cats or '-'}）\n"
                f"  下一步：照 .aat/sources/cases.json 的步骤/预期补 steps 与 assert，\n"
                f"  再 recon 取锚点、删掉 draft 标记，最后 plan lint → plan lock。")
    if "violations" in d and not d.get("locked"):
        if not d["violations"]:
            return f"清单 OK：{d['cases']} 条用例，0 违规。"
        return "清单有问题：\n" + "\n".join(
            f"  [{v['rule']}] {v['caseId'] or '-'}：{v['message']}\n      修复：{v['fixHint']}" for v in d["violations"])
    return f"已冻结：{d['path']}\n  hash：{d['hash']}\n  用例：{d['cases']} 条"
