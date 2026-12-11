"""失败归因：规则给候选，模型定性质，apply 合并。

规则来源：docs/03 的 class A/B/C 定义 + 事件流（console/pageerror/xhr）。
规则只给**候选**，最终定性必须落 `decide --kind triage`（带 rationale 与证据）。
"""
import json
import re
from pathlib import Path

CLASSES = ("A", "B", "C")

# 规则名要稳定：它们是日后调参的数据来源（docs/03）
RULES = {
    "pageerror": {"class": "A", "confidence": 0.9, "why": "页面抛了 JS 异常"},
    "api-5xx": {"class": "A", "confidence": 0.85, "why": "接口 5xx"},
    "api-business-error": {"class": "A", "confidence": 0.8, "why": "接口返回业务错误码"},
    "assertion-value-mismatch": {"class": "A", "confidence": 0.6, "why": "断言值与实际不一致"},
    "console-error": {"class": "B", "confidence": 0.4, "why": "控制台报错（也可能是测试代码问题）"},
    "locator-not-found": {"class": "B", "confidence": 0.7, "why": "元素找不到：定位器或页面变了"},
    "timeout": {"class": "B", "confidence": 0.5, "why": "超时：可能抖动、也可能真慢"},
    "assertion-failed": {"class": "B", "confidence": 0.35, "why": "断言失败（原因待定）"},
}


def _events_of(events_path: Path | None) -> list[dict]:
    if not events_path or not Path(events_path).exists():
        return []
    rows = []
    for line in Path(events_path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def classify(case: dict, events: list[dict]) -> list[dict]:
    """返回候选（按置信度降序），至少一条。"""
    hits: dict[str, float] = {}

    def hit(rule: str):
        hits[rule] = max(hits.get(rule, 0.0), RULES[rule]["confidence"])

    msg = " ".join(str((case.get("error") or {}).get(k, "")) for k in ("message", "stackFirstLine")).lower()

    for ev in events:
        kind = ev.get("kind")
        if kind == "pageerror":
            hit("pageerror")
        elif kind == "console" and ev.get("type") == "error":
            hit("console-error")
        elif kind == "response":
            status = int(ev.get("status") or 0)
            if status >= 500:
                hit("api-5xx")
            elif status >= 400:
                hit("api-business-error")

    if "timeout" in msg or "timed out" in msg:
        hit("timeout")
    if "not found" in msg or "strict mode violation" in msg or "no element" in msg:
        hit("locator-not-found")
    if "to_have_text" in msg or "to_have_count" in msg or "expected" in msg and "received" in msg:
        hit("assertion-value-mismatch")
    if "assertionerror" in msg or "expect(" in msg:
        hit("assertion-failed")
    if not hits:
        hit("assertion-failed")

    order = {"A": 0, "B": 1, "C": 2}
    candidates = [
        {"class": RULES[r]["class"], "confidence": round(hits[r], 2), "ruleHits": [r],
         "rationale": RULES[r]["why"]}
        for r in hits
    ]
    candidates.sort(key=lambda c: (order.get(c["class"], 9), -c["confidence"]))
    return candidates


def triage_run(run_doc: dict, events_dir: Path | None = None) -> dict:
    items = []
    for c in run_doc.get("cases") or []:
        if c.get("status") != "failed":
            continue
        events_path = None
        if events_dir:
            p = Path(events_dir) / f"{c['id']}.jsonl"
            events_path = p if p.exists() else None
        candidates = classify(c, _events_of(events_path))
        items.append({
            "caseId": c["id"],
            "title": c.get("title", ""),
            "class": "未定性",
            "confidence": candidates[0]["confidence"],
            "ruleHits": sorted({r for cand in candidates for r in cand["ruleHits"]}),
            "candidates": candidates,
            "evidence": [{"kind": "results", "path": f".aat/runs/{run_doc.get('runId')}/results.json"}],
        })
    return {
        "schemaVersion": 1,
        "runId": run_doc.get("runId"),
        "items": items,
        "stillUndetermined": [i["caseId"] for i in items],
    }


def apply_decisions(triage_doc: dict, decisions: list[dict]) -> dict:
    """只合并**同一轮**的决策：没有 runId 的历史决策也不应用（防跨轮污染）。"""
    by_case = {}
    ignored = 0
    for d in decisions:
        if d.get("kind") != "triage":
            continue
        payload = d.get("payload") or {}
        if payload.get("runId") != triage_doc.get("runId"):
            ignored += 1
            continue
        if payload.get("caseId"):
            by_case[payload["caseId"]] = d

    items = []
    for it in triage_doc.get("items") or []:
        d = by_case.get(it["caseId"])
        if not d:
            items.append({**it, "class": "未定性"})
            continue
        payload = d.get("payload") or {}
        rule_top = (it.get("candidates") or [{}])[0].get("class")
        items.append({
            **it,
            "class": payload.get("class", "未定性"),
            "rationale": d.get("rationale", ""),
            "action": payload.get("action", ""),
            "decisionId": d.get("decisionId"),
            "ruleAgreement": rule_top == payload.get("class"),
        })
    undetermined = [i["caseId"] for i in items if not i.get("class") or i["class"] == "未定性"]
    return {**triage_doc, "items": items, "stillUndetermined": undetermined, "ignoredDecisions": ignored}
