"""失败归因：规则先给候选，模型只做修正。

规则与置信度**照抄 v0.2.0 的 Node 实现**（`git show v0.2.0:agent-auto-test/src/core/triage.mjs`），
只做两处语言适配：
- JS 正则 → Python `re`（同样的 pattern 文本）
- `applyDecisions` 的「只认本轮 runId + 统计 ignoredDecisions」是 v0.2.0 修复后的行为（#27），一并保留
"""
import json
import re
from pathlib import Path

RULES = [
    {"id": "net-error", "re": r"net::ERR_|ECONNRESET|ECONNREFUSED|ENOTFOUND|socket hang up",
     "class": "C", "confidence": 0.85, "why": "网络层错误，通常是环境/网络抖动"},
    # 用例跑完但收尾卡死：context teardown 超时 / browserContext.close 被本机安全删除钩子拦
    # （v0.9.3 实测：safe-delete / genie-trash ETIMEDOUT → `Tearing down "context" exceeded...`）
    {"id": "teardown-timeout", "re": r"Tearing down .*exceeded the test timeout|browserContext\.close|safe-delete|genie-trash|ETIMEDOUT",
     "class": "C", "confidence": 0.8,
     "why": "context teardown 超时 / 关闭浏览器失败（本机安全删除钩子等环境问题），断言可能已通过；Node 执行器可设 runner.options.tracing=off 绕过 trace 清理冲突"},
    {"id": "rate-limit", "re": r"\b(429|502|503)\b|rate limit|too many requests",
     "class": "C", "confidence": 0.8, "why": "被限流或网关错误，不是产品逻辑问题"},
    {"id": "locator-missing", "re": r"strict mode violation|located? [^\n]*not found|waiting for (locator|selector)|resolved to 0 elements|element\(s\) not found",
     "class": "A", "confidence": 0.7, "why": "定位器失效，多半是用例/锚点问题，先手工过一遍再定性"},
    # 正则同时覆盖 JS 与 Python 两套 matcher（本仓库现在生成的是 Python 用例）
    {"id": "assertion-failed", "re": r"expect\([^)]*\)\.(toBe|toHave|toContain|toMatch|to_be|to_have|to_contain|to_match)[A-Za-z_]*\(",
     "class": "B", "confidence": 0.55, "why": "断言不通过；若手工复现同样失败，按产品缺陷处理"},
    {"id": "api-business-error", "re": r"code:\s*(?!0\b)\d+|business error|业务异常|data\s*=\s*null",
     "class": "B", "confidence": 0.6, "why": "接口返回业务错误码或空数据，可能是产品缺陷"},
    {"id": "timeout-no-network", "re": r"Timeout \d+ms exceeded|timed out",
     "class": "C", "confidence": 0.5, "why": "超时但证据里没有请求记录，先怀疑环境"},
    {"id": "assertion-value-mismatch", "re": r"Expected (?:string|value|to have)|toHaveText|toHaveValue|toBe\(|to_have_text|to_have_value|to_have_count",
     "class": "B", "confidence": 0.6, "why": "断言值与实际不一致，若接口返回同样值则可能是产品缺陷"},
]

_COMPILED = [(r, re.compile(r["re"], re.IGNORECASE)) for r in RULES]
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    """去掉 Playwright 终端输出里的 ANSI 颜色码（Node 执行器的 error 文本带色码）。"""
    return _ANSI_RE.sub("", str(text or ""))


def classify(error_message: str) -> list[dict]:
    """返回该消息命中的候选（保持规则表顺序，与 Node 一致）。"""
    msg = strip_ansi(error_message)
    return [
        {"class": rule["class"], "rule": rule["id"], "confidence": rule["confidence"], "why": rule["why"]}
        for rule, rx in _COMPILED if rx.search(msg)
    ]


def _error_parts(err) -> tuple[str, str, str]:
    """归一失败用例的 error：docs 的 dict（pytest / 新 Node）或旧 Node 的裸字符串。

    Node 执行器在 v0.9.2 及以前把 cases[].error 写成字符串，triage 却按 dict
    调用 .get() → pipeline / triage 崩（AttributeError）。这里两种都认。
    """
    if isinstance(err, dict):
        return (str(err.get("message") or ""), str(err.get("signature") or ""),
                str(err.get("stackFirstLine") or ""))
    if isinstance(err, str):
        first = strip_ansi(err).strip().splitlines()[0][:800] if err.strip() else ""
        return first, re.sub(r"\d+", "N", first)[:200], first
    return "", "", ""


def triage_run(run_doc: dict, events_dir: Path | None = None) -> dict:
    """events_dir 保留参数位（v0.2.0 的规则只看错误文本，不读事件流）。"""
    items = []
    for c in run_doc.get("cases") or []:
        if c.get("status") != "failed":
            continue
        message, signature, stack = _error_parts(c.get("error"))
        msg = f"{message} {stack}"
        candidates = classify(msg)
        items.append({
            "caseId": c.get("id"),
            "title": c.get("title", ""),
            "errorSignature": signature,
            "ruleHits": [cd["rule"] for cd in candidates],
            "candidates": candidates,
            "evidence": [],
        })
    return {
        "schemaVersion": 1,
        "runId": run_doc.get("runId"),
        "items": items,
        "stillUndetermined": [i["caseId"] for i in items],
    }


def _decision_payload(d: dict) -> dict:
    """决策的 payload；兼容旧版把业务字段再包一层 `payload` 的记录。"""
    payload = d.get("payload") or {}
    if isinstance(payload.get("payload"), dict) and not payload.get("caseId"):
        return payload["payload"]
    return payload


def apply_decisions(triage_doc: dict, decisions: list[dict]) -> dict:
    """只合并**同一轮**的决策：没有 runId 的历史决策也不应用（防跨轮污染）。"""
    by_case = {}
    ignored = 0
    for d in decisions:
        if d.get("kind") != "triage":
            continue
        payload = _decision_payload(d)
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
        payload = _decision_payload(d)
        rule_top = (it.get("candidates") or [{}])[0].get("class", "未定性")
        items.append({
            **it,
            "class": payload.get("class", "未定性"),
            "rationale": d.get("rationale", ""),
            "action": payload.get("action", ""),
            "decisionId": d.get("decisionId"),
            "ruleAgreement": rule_top == payload.get("class", "未定性"),
        })
    still = [i["caseId"] for i in items if not i.get("class") or i["class"] == "未定性"]
    return {**triage_doc, "items": items, "stillUndetermined": still, "ignoredDecisions": ignored}
