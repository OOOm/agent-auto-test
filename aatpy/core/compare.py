"""report --compare：两次运行的结果对比（独立 compare.md + --json；不改默认报告）。"""
import json

SCHEMA_VERSION = 1
_MODES = ("fresh", "from-assets", "mixed")


def _summary(run: dict) -> dict:
    s = run.get("summary") if isinstance(run.get("summary"), dict) else {}
    out = {}
    for k in ("total", "passed", "failed", "skipped"):
        v = s.get(k, 0)
        out[k] = v if isinstance(v, int) and not isinstance(v, bool) else 0
    return out


def _prov(run: dict) -> dict:
    p = run.get("provenance")
    if not isinstance(p, dict) or p.get("mode") not in _MODES:
        return {"mode": "unknown", "assetDigest": None, "freshReconPages": []}
    digest = p.get("assetDigest") if isinstance(p.get("assetDigest"), str) else None
    pages = [str(x) for x in p.get("freshReconPages") or [] if isinstance(x, str)]
    return {"mode": p["mode"], "assetDigest": digest, "freshReconPages": pages}


def _case_maps(run: dict, warnings: list[str]) -> dict[str, str | None]:
    cases = run.get("cases")
    if not isinstance(cases, list):
        cases = []
    out: dict[str, str | None] = {}
    for c in cases:
        if not isinstance(c, dict):
            continue
        cid = c.get("id")
        if not isinstance(cid, str) or not cid:
            continue
        if cid in out:
            if "duplicate-case-id" not in warnings:
                warnings.append("duplicate-case-id")
            continue
        status = c.get("status")
        out[cid] = status if isinstance(status, str) else None
    return out


def build_compare(base_doc: dict, current_doc: dict, base_run_id: str, current_run_id: str) -> dict:
    warnings: list[str] = []
    base_cases = _case_maps(base_doc, warnings)
    cur_cases = _case_maps(current_doc, warnings)
    groups = {k: [] for k in ("fixed", "regressed", "new", "removed", "unchanged", "changed")}
    for cid in sorted(set(base_cases) | set(cur_cases)):
        in_b, in_c = cid in base_cases, cid in cur_cases
        b, c = base_cases.get(cid), cur_cases.get(cid)
        if in_b and not in_c:
            groups["removed"].append({"id": cid, "base": b, "current": None})
        elif in_c and not in_b:
            groups["new"].append({"id": cid, "base": None, "current": c})
        elif b == c:
            groups["unchanged"].append({"id": cid, "base": b, "current": c})
        elif b == "failed" and c == "passed":
            groups["fixed"].append({"id": cid, "base": b, "current": c})
        elif b == "passed" and c == "failed":
            groups["regressed"].append({"id": cid, "base": b, "current": c})
        else:
            groups["changed"].append({"id": cid, "base": b, "current": c})
    b_sum, c_sum = _summary(base_doc), _summary(current_doc)
    delta = {k: c_sum[k] - b_sum[k] for k in b_sum}
    bp, cp = _prov(base_doc), _prov(current_doc)
    same_digest = None
    if bp["assetDigest"] is not None and cp["assetDigest"] is not None:
        same_digest = bp["assetDigest"] == cp["assetDigest"]
    if bp["mode"] == "unknown" or cp["mode"] == "unknown":
        changed = None
    else:
        changed = (bp["mode"], bp["assetDigest"], bp["freshReconPages"]) != \
                  (cp["mode"], cp["assetDigest"], cp["freshReconPages"])
    return {
        "schemaVersion": SCHEMA_VERSION,
        "baseRunId": base_run_id,
        "currentRunId": current_run_id,
        "sameRun": base_run_id == current_run_id,
        "summary": {"base": b_sum, "current": c_sum, "delta": delta},
        "cases": {"baseTotal": len(base_cases), "currentTotal": len(cur_cases), **groups},
        "provenance": {"base": bp, "current": cp, "sameAssetDigest": same_digest, "changed": changed},
        "collectError": {"base": bool(base_doc.get("collectError")), "current": bool(current_doc.get("collectError"))},
        "warnings": warnings,
    }


def _v(value) -> str:
    return "—" if value is None or value == "" else str(value)


def render_markdown(cmp: dict) -> str:
    s = cmp["summary"]
    cases = cmp["cases"]
    prov = cmp["provenance"]
    lines = [
        f"# 运行对比 · {cmp['baseRunId']} → {cmp['currentRunId']}",
        "",
        f"- 基准 run-id：`{cmp['baseRunId']}`",
        f"- 当前 run-id：`{cmp['currentRunId']}`",
        f"- 同一运行：{'是' if cmp['sameRun'] else '否'}",
        "",
        "## 汇总",
        "",
        "| 指标 | 基准 | 当前 | 变化 |",
        "|---|---|---|---|",
    ]
    for k, name in (("total", "总数"), ("passed", "通过"), ("failed", "失败"), ("skipped", "跳过")):
        d = s["delta"][k]
        lines.append(f"| {name} | {s['base'][k]} | {s['current'][k]} | {'+' if d > 0 else ''}{d} |")
    lines += ["", "## 状态迁移", "", "| 迁移 | 数量 |", "|---|---|"]
    labels = (("fixed", "修复（failed→passed）"), ("regressed", "回归（passed→failed）"),
              ("new", "新增（仅当前）"), ("removed", "移除（仅基准）"),
              ("unchanged", "未变（状态相同）"), ("changed", "变化（其它状态迁移）"))
    for key, label in labels:
        lines.append(f"| {label} | {len(cases[key])} |")
    for key, label in labels:
        lines += ["", f"### {label}", ""]
        if not cases[key]:
            lines.append("—")
            continue
        lines += ["| 用例 | 基准 | 当前 |", "|---|---|---|"]
        for item in cases[key]:
            lines.append(f"| `{item['id']}` | {_v(item['base'])} | {_v(item['current'])} |")
    lines += ["", "## 来源", "", "| 运行 | 模式 | assetDigest | 新增/变化页 |", "|---|---|---|---|"]
    for side, name in (("base", "基准"), ("current", "当前")):
        p = prov[side]
        pages = "、".join(p["freshReconPages"]) if p["freshReconPages"] else "—"
        lines.append(f"| {name} | {p['mode']} | {_v(p['assetDigest'])} | {pages} |")
    lines += ["", f"- sameAssetDigest：{_v('是' if prov['sameAssetDigest'] is True else '否' if prov['sameAssetDigest'] is False else None)}",
              f"- changed：{_v('是' if prov['changed'] is True else '否' if prov['changed'] is False else None)}"]
    lines += ["", "## collectError", "",
              f"- 基准：{'true' if cmp['collectError']['base'] else 'false'}",
              f"- 当前：{'true' if cmp['collectError']['current'] else 'false'}"]
    if cmp.get("warnings"):
        lines += ["", "## 警告", ""] + [f"- `{w}`" for w in cmp["warnings"]]
    lines += ["", "> 说明：差异仅描述两次运行，不构成质量结论；独立文件不改变默认报告。", ""]
    return "\n".join(lines)


def validate_run_doc(doc) -> bool:
    """compare 用：结果根必须是对象，casual `cases` 若存在必须是 list。"""
    if not isinstance(doc, dict):
        return False
    if "cases" in doc and not isinstance(doc.get("cases"), list):
        return False
    return True
