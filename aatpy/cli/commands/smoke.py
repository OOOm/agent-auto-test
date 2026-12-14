"""smoke —— 页面清单冒烟：给一串页面，自动生成"能打开"的用例并跑完出报告。

真实场景里最常见的一句是"把这几个页面点一遍"。以前要手写 plan（还得先有锚点），
现在只要一份清单：

    aatpy smoke --pages pages.json      # [{"id":"P1","title":"派工人员","url":"/#/personManage"}]
    aatpy smoke --from-facts home       # 从 recon 产物里取所有链接

生成的用例只用 `url` 断言（页面确实跳到了那个地址），不加锚点——冒烟只回答"通不通"。
"""
import json
import re
from pathlib import Path

from aatpy.cli.commands import gen as gen_cmd
from aatpy.cli.commands import run as run_cmd
from aatpy.cli.commands import verify as verify_cmd
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, content, usage

meta = {"name": "smoke", "summary": "页面清单冒烟（生成 → 跑 → 出报告）",
        "usage": "aatpy smoke (--pages <json> | --from-facts <page>) [--name <feature>] [--smoke] [--headed] [--json]"}


def _pages_from_file(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("pages") or []
    out = []
    for i, row in enumerate(data, start=1):
        url = row.get("url") or row.get("href")
        if not url:
            continue
        out.append({"id": row.get("id") or f"P{i:02d}",
                    "title": row.get("title") or url, "url": url})
    return out


def _pages_from_facts(facts_path: Path) -> list[dict]:
    facts = json.loads(facts_path.read_text(encoding="utf-8"))
    seen, out = set(), []
    for a in facts.get("anchors") or []:
        url = a.get("href") or ""
        name = (a.get("name") or "").strip()
        if not url or not url.startswith(("#", "/")) or url in seen:
            continue
        seen.add(url)
        out.append({"id": f"M{len(out) + 1:02d}", "title": name or url, "url": url})
    return out


def _build_plan(pages: list[dict], feature: str) -> dict:
    return {
        "schemaVersion": 1,
        "feature": feature,
        "notCovered": [
            {"what": "search（搜索）", "reason": "冒烟只验证页面可达，查询逻辑需要单独写 plan"},
            {"what": "paging（分页）", "reason": "冒烟不翻页"},
            {"what": "boundary（边界）", "reason": "冒烟不做边界值"},
            {"what": "validation（校验）", "reason": "冒烟不校验表单规则"},
            {"what": "permission（权限）", "reason": "冒烟不切账号验权限"},
            {"what": "flow（流程）", "reason": "冒烟只到页面，不跑完整业务流程"},
            {"what": "内容正确性", "reason": "只验证 URL 可达，不校验列表数据"},
        ],
        "cases": [{
            "id": f"CASE-{i:02d}",
            "title": p["title"],
            "priority": "P0",
            "category": "render",
            "tags": ["@smoke"],
            "steps": [{"action": "goto", "value": p["url"]}],
            "assert": {"type": "url", "pattern": p["url"]},
        } for i, p in enumerate(pages, start=1)],
    }


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    pages_file = flags.get("pages")
    from_facts = flags.get("from-facts")
    if not pages_file and not from_facts:
        raise usage("要给页面清单", code="usage.missing-arg",
                    fix="aatpy smoke --pages pages.json（[{\"title\":\"派工人员\",\"url\":\"/#/personManage\"}]）")

    if pages_file:
        src = Path(pages_file)
        if not src.is_absolute():
            src = root / src
        if not src.is_file():
            raise content(f"找不到清单：{pages_file}", code="content.pages-missing")
        pages = _pages_from_file(src)
        feature = flags.get("name") or src.stem
    else:
        facts = root / ".aat" / "facts" / f"{from_facts}.json"
        if not facts.is_file():
            raise content(f"找不到事实卡：.aat/facts/{from_facts}.json", code="content.facts-missing",
                          fix="先跑 aatpy recon --url <首页> --name <页面名>")
        pages = _pages_from_facts(facts)
        feature = f"冒烟-{from_facts}"

    if not pages:
        raise content("清单里没有可用页面", code="content.no-pages",
                      fix="每项要有 url（从 / 或 # 开头）；--from-facts 需要锚点里有链接")

    plan = _build_plan(pages, feature)
    (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 冒烟清单本身就是这次任务的边界 → 自动落一条 scope 决策（否则 lock 会被拦）
    scope = {"url": pages[0]["url"], "env": "由 smoke 生成的页面清单",
             "scope": [p["title"] for p in pages],
             "notInScope": ["内容正确性", "交互与边界"],
             "acceptance": "每个页面都能打开且没被踢回登录页",
             "rationale": f"smoke 命令按 {len(pages)} 条页面清单生成，只验证可达性。"}
    scope_path = root / ".aat" / "smoke-scope.json"
    scope_path.write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")
    from aatpy.cli.commands import decide as decide_cmd
    decide_cmd.run({**ctx, "flags": {"kind": "scope", "file": str(scope_path)}})

    from aatpy.cli.commands import plan as plan_cmd
    lock = plan_cmd.run({**ctx, "sub": "lock", "flags": {**flags}})
    if lock["exitCode"]:
        raise content("冒烟清单没能冻结", code="content.lock-failed", fix="看 plan lint 的报错")

    gen_cmd.run({**ctx, "flags": {k: v for k, v in flags.items() if k in ("force",)}})
    verify_cmd.run({**ctx, "flags": {}})
    result = run_cmd.run({**ctx, "flags": {k: v for k, v in flags.items() if k in ("smoke", "headed")}})
    summary = (result.get("data") or {}).get("summary") or {}

    report_path = None
    from aatpy.cli.commands import report as report_cmd
    rep = report_cmd.run({**ctx, "flags": {"html": True}})
    report_path = (rep.get("data") or {}).get("htmlPath")

    ok = summary.get("failed", 0) == 0 and summary.get("total", 0) > 0
    return {"data": {"pages": len(pages), "summary": summary,
                     "runId": (result.get("data") or {}).get("runId"),
                     "report": report_path}, "exitCode": EXIT["OK"] if ok else EXIT["CONTENT"]}


def render(d):
    s = d.get("summary") or {}
    lines = [f"页面冒烟：{d['pages']} 条清单 → 跑完 {s.get('total', 0)} 条",
             f"  {s.get('passed', 0)} 通过 / {s.get('failed', 0)} 失败 / {s.get('skipped', 0)} 跳过"]
    if d.get("runId"):
        lines.append(f"  run-id：{d['runId']}")
    if d.get("report"):
        lines.append(f"  报告：{d['report']}")
    return "\n".join(lines)
