"""plan —— lint / lock。"""
import hashlib
import json
import sys
from pathlib import Path

from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, AatError, content, env
from aatpy.core.facts import load_facts
from aatpy.core.plan import (PlanBadJson, PlanError, PlanMissing, PlanSchemaTooNew,
                             anchor_snapshot, credential_warnings, lint, load_plan, load_plan_lock,
                             plan_hash, schema_violations)

meta = {"name": "plan", "summary": "plan draft / fill / lint / lock", "usage": "aatpy plan draft|fill|lint|lock [--json]"}


def _annotate_questions(root: Path, qdir: Path, questions: list[dict], facts: list[dict], config: dict) -> None:
    """给每条有候选的问题画一张标注图（候选框上编号），问人时直接发图。

    画图失败不阻断流程（问人这件事不能被截图卡住），但必须在 stderr 留一行
    warning：否则用户以为"问了但没图"，不知道少了什么。
    """
    from aatpy.core.annotate import render
    shot_by_anchor = {}
    for f in facts:
        shot = f.get("screenshot")
        if not shot:
            continue
        for a in f.get("anchors") or []:
            shot_by_anchor[a["id"]] = (root / shot, a)
    channel = (config.get("browser") or {}).get("channel", "chrome")
    failed, first_why = 0, ""
    for i, q in enumerate(questions, start=1):
        cands = q.get("candidates") or []
        if not cands:
            continue
        shot, _ = shot_by_anchor.get(cands[0]["anchorId"], (None, None))
        if not shot or not shot.exists():
            failed += 1
            first_why = first_why or "事实卡没有截图"
            continue
        out = qdir / f"{q['caseId']}-{i:02d}.png"
        label = f"{q['caseId']}：{q.get('text', '')[:40]} —— 截图里哪个是目标？（编号作答）"
        try:
            ok = render(shot, cands, label, out, channel=channel)
        except Exception as err:  # 画图是副作用，失败不阻断
            ok, first_why = False, first_why or f"{type(err).__name__}: {err}"
        if ok:
            q["screenshot"] = str(out.relative_to(root).as_posix())
        else:
            failed += 1
            first_why = first_why or "render 返回失败"
    if failed:
        print(f"warning: {failed} 个问题没画出标注图（{first_why}）；"
              "不阻断，问题照常列出，拿不准的用文字问用户", file=sys.stderr)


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

    if sub == "fill":
        from aatpy.core.fill import fill_plan
        draft_path = root / "plan.draft.json"
        if not draft_path.exists():
            raise content("没有 plan.draft.json：先跑 aatpy plan draft",
                          code="content.draft-missing", fix="aatpy plan draft（从 .aat/sources/cases.json 生成草稿）")
        from aatpy.core.draft import load_cases
        try:
            sources = load_cases(root)
        except FileNotFoundError:
            raise content("没有导入用例：先跑 aatpy ingest --source <目录>", code="content.sources-missing")
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
        result = fill_plan(draft, sources, load_facts(root))
        filled = result["plan"]
        (root / "plan.json").write_text(json.dumps(filled, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        qdir = root / ".aat" / "questions"
        qdir.mkdir(parents=True, exist_ok=True)
        facts = load_facts(root)
        _annotate_questions(root, qdir, result["questions"], facts, load_config(root))
        (qdir / "questions.json").write_text(json.dumps(result["questions"], ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8")
        done = [c for c in filled["cases"] if not c.get("draft")]
        return {"data": {"path": "plan.json", "total": len(filled["cases"]),
                         "filled": len(done), "questions": result["questions"],
                         "questionsPath": ".aat/questions/questions.json",
                         "cases": [{"id": c["id"], "draft": bool(c.get("draft"))} for c in filled["cases"]]},
                "exitCode": EXIT["OK"]}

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
    # lint 读 lock 才有 anchor.stale；lock 自己不传（重新 lock 永不被这条卡死）
    lock = load_plan_lock(root) if sub == "lint" else None
    violations = schema_violations(plan) + lint(plan, facts=facts, config=config, lock=lock)
    if sub == "lint":
        data = {"violations": violations, "cases": len(plan.get("cases") or [])}
        warnings = credential_warnings(plan)
        if warnings:
            data["warnings"] = warnings
        return {"data": data, "exitCode": EXIT["CONTENT"] if violations else EXIT["OK"]}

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
        snap = anchor_snapshot(plan, facts)
        if snap:
            doc.update(snap)
        out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        locked_at = json.loads(out.read_text(encoding="utf-8")).get("lockedAt")
        data = {"locked": True, "hash": digest, "cases": len(plan.get("cases") or []),
                "path": ".aat/plan.lock.json", "schemaVersion": 1,
                "lockedAt": locked_at}
        if snap:
            data.update(snap)
        return {"data": data, "exitCode": EXIT["OK"]}

    raise content(f"未知子命令 plan {sub}", code="usage.unknown-subcommand", fix="用 draft / lint / lock")


def render(d):
    if "questions" in d:
        lines = [f"补全结果：{d['filled']}/{d['total']} 条可跑，还剩 {len(d['questions'])} 个问题", ""]
        for q in d["questions"][:12]:
            cands = "、".join(f"{i+1}.{c.get('name') or c.get('anchorId')}"
                              for i, c in enumerate(q.get("candidates") or []))
            lines.append(f"  {q['caseId']}  {q['kind']}：{q.get('text', '')[:40]}")
            if cands:
                lines.append(f"      候选：{cands}")
        lines += ["", f"问题清单：{d['questionsPath']}（把拿不准的锚点带截图问用户）"]
        return "\n".join(lines)
    if "path" in d and d["path"] == "plan.draft.json":
        cats = "、".join(d.get("modules") or [])
        return (f"已生成草稿：{d['path']}（{d['cases']} 条，分类：{cats or '-'}）\n"
                f"  下一步：照 .aat/sources/cases.json 的步骤/预期补 steps 与 assert，\n"
                f"  再 recon 取锚点、删掉 draft 标记，最后 plan lint → plan lock。")
    if "violations" in d and not d.get("locked"):
        if not d["violations"]:
            text = f"清单 OK：{d['cases']} 条用例，0 违规。"
            for w in d.get("warnings") or []:
                text += f"\n  警告 [{w['rule']}] {w['caseId'] or '-'}：{w['message']}\n      建议：{w['fixHint']}"
            return text
        text = "清单有问题：\n" + "\n".join(
            f"  [{v['rule']}] {v['caseId'] or '-'}：{v['message']}\n      修复：{v['fixHint']}" for v in d["violations"])
        for w in d.get("warnings") or []:
            text += f"\n  警告 [{w['rule']}] {w['caseId'] or '-'}：{w['message']}\n      建议：{w['fixHint']}"
        return text
    lines = [f"已冻结：{d['path']}", f"  hash：{d['hash']}", f"  用例：{d['cases']} 条"]
    if d.get("anchorDigest"):
        lines.append(f"  锚点摘要：{d['anchorDigest']}（{d['anchorCount']} 个被引用锚点）")
    return "\n".join(lines)
