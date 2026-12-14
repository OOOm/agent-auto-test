"""gen —— 由已冻结的 plan + facts 生成 pytest 用例。"""
import json
from pathlib import Path

from aatpy.core.errors import EXIT, content, env
from aatpy.core.facts import load_facts
from aatpy.core.gen import UnsupportedAssert, assert_lock_matches, plan_files, write_files
from aatpy.core.plan import PlanBadJson, PlanMissing, PlanSchemaTooNew, load_plan

meta = {"name": "gen", "summary": "由 plan + facts 生成 pytest 用例", "usage": "aatpy gen [--force] [--json]"}


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    try:
        plan = load_plan(root)
    except PlanSchemaTooNew as e:
        raise env(str(e), code="env.schema-too-new", fix="升级工具，或把 schemaVersion 降回 1")
    except PlanMissing as e:
        raise env(str(e), code="content.plan-missing", fix="先写 plan.json")
    except PlanBadJson as e:
        raise env(str(e), code="content.plan-bad-json", fix="plan.json 不是合法 JSON")

    facts = load_facts(root)
    if not facts:
        raise env("没有事实卡，无法渲染 locator", code="content.facts-missing", fix="先跑 aat recon --url <url>")

    try:
        assert_lock_matches(root, plan)
    except ValueError as e:
        raise env(str(e), code="content.plan-changed", fix="重新 aat plan lock，或在 plan 里改回去")

    try:
        files = plan_files(plan, facts)
    except UnsupportedAssert as e:
        raise content(str(e), code="content.assert-unsupported",
                      fix=e.fix or "改 plan 里的断言类型，或先跑 aatpy recon 补锚点")

    manifest_path = root / ".aat" / "gen.json"
    previous = {}
    if manifest_path.exists():
        try:
            previous = {f["path"]: f["sha256"] for f in json.loads(manifest_path.read_text(encoding="utf-8")).get("files", [])}
        except Exception:
            previous = {}

    result = write_files(root, files, previous=previous, force=bool(flags.get("force")))

    if not flags.get("dry-run"):
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest = {
            "schemaVersion": 1,
            "files": [{"path": f["path"], "sha256": __import__("aatpy.core.gen", fromlist=["sha256"]).sha256(f["content"])} for f in files],
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {"data": {**result, "files": [f["path"] for f in files]}, "exitCode": EXIT["OK"]}


def render(d):
    lines = [f"生成 {len(d['written'])} 个文件" if d["written"] else "没有文件需要写入"]
    for w in d["written"]:
        lines.append(f"  + {w['path']}  ({w['bytes']} B)")
    for s in d["skipped"]:
        lines.append(f"  = {s['path']}  跳过：{s['reason']}")
    return "\n".join(lines)
