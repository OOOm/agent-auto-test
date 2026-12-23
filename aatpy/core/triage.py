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
     "why": "context teardown 超时 / 关闭浏览器失败（本机 safe-delete 钩子等环境问题），"
            "断言可能已通过；修法：.aat/config.json 的 runner.options.tracing=\"off\" 且 workers=1 "
            "→ aatpy gen → aatpy run（新的 session new/init 默认已是这两个值）；"
            "也可本轮 aatpy run --trace off --workers 1 重跑。"},
    {"id": "rate-limit", "re": r"\b(429|502|503)\b|rate limit|too many requests",
     "class": "C", "confidence": 0.8, "why": "被限流或网关错误，不是产品逻辑问题"},
    # v0.9.18 / #184：测试级超时（与后续 timeout-no-network 同时命中，先给更具体的候选）
    {"id": "test-timeout", "re": r"Test timeout of \d+ms exceeded",
     "class": "A", "confidence": 0.4,
     "why": "测试级超时：先看最后一步/等待条件；慢页面可用 steps[].waitUntil=domcontentloaded/"
            "steps[].timeout/runner.options.timeout/run --timeout"},
    {"id": "test-timeout-env", "re": r"Test timeout of \d+ms exceeded",
     "class": "C", "confidence": 0.3,
     "why": "页面/环境慢也可能撞测试级超时；先看 trace 与最后一步"},
    {"id": "locator-timeout",
     "re": r"locator\.[A-Za-z]+\s*:.*Timeout \d+ms exceeded|locator resolved to",
     "class": "A", "confidence": 0.8,
     "why": "定位器等待超时（被遮挡/不可见/不稳定）：先看 Call log 的 intercepts pointer events、"
            "最后一步与锚点"},
    {"id": "locator-missing", "re": r"strict mode violation|located? [^\n]*not found|waiting for (locator|selector)|resolved to 0 elements|element\(s\) not found",
     "class": "A", "confidence": 0.7, "why": "定位器失效，多半是用例/锚点问题，先手工过一遍再定性"},
    # 正则同时覆盖 JS 与 Python 两套 matcher（本仓库现在生成的是 Python 用例）
    {"id": "assertion-failed", "re": r"expect\([^)]*\)\.(toBe|toHave|toContain|toMatch|to_be|to_have|to_contain|to_match)[A-Za-z_]*\(|inputValueContains",
     "class": "B", "confidence": 0.55, "why": "断言不通过；若手工复现同样失败，按产品缺陷处理"},
    {"id": "api-business-error", "re": r"code:\s*(?!0\b)\d+|business error|业务异常|data\s*=\s*null",
     "class": "B", "confidence": 0.6, "why": "接口返回业务错误码或空数据，可能是产品缺陷"},
    {"id": "timeout-no-network", "re": r"Timeout \d+ms exceeded|timed out",
     "class": "C", "confidence": 0.5,
     "why": "超时（规则只看错误文本，不读取 events）：先看 Call log/最后一步与等待条件，再怀疑环境或页面慢"},
    {"id": "assertion-value-mismatch", "re": r"Expected (?:string|value|to have)|toHaveText|toHaveValue|toBe\(|to_have_text|to_have_value|to_have_count",
     "class": "B", "confidence": 0.6, "why": "断言值与实际不一致，若接口返回同样值则可能是产品缺陷"},
]

_COMPILED = [(r, re.compile(r["re"], re.IGNORECASE)) for r in RULES]
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# v0.9.18 / #184：triage 的 trace 提示（runner.options.tracing=off 时这些规则命中 → traceHint）
TIMEOUT_RULE_IDS = frozenset({
    "timeout-no-network", "test-timeout", "test-timeout-env", "locator-timeout", "teardown-timeout",
})

# v0.9.19 / #189：safe-delete 清理假红的可执行修法（固定模板文本，不含页面值/secrets）
SAFE_DELETE_TOKEN = "SAFE_DELETE_BULK_CONFIRM_REQUIRED"
_TEARDOWN_EXCEEDED_RE = re.compile(r"Tearing down .*exceeded")
SAFE_DELETE_MESSAGE = (
    "疑似 safe-delete 清理假红（命中 {cases}）。修法：把 .aat/config.json 的 runner.options 设为 "
    "\"tracing\": \"off\" 与 \"workers\": 1 → aatpy gen → aatpy run；"
    "新的 aatpy session new / init 默认已是这两个值。"
    "也可本轮直接 aatpy run --trace off --workers 1 重跑（不改 config）。"
)


def safe_delete_hint(run_doc: dict) -> dict | None:
    """从本轮 failed case 的错误文本里找 safe-delete / teardown 超时 → 可执行 fix；无命中 None。"""
    cases: list[str] = []
    for c in (run_doc or {}).get("cases") or []:
        if not isinstance(c, dict) or c.get("status") != "failed":
            continue
        message, _signature, stack, detail = _error_parts(c.get("error"))
        msg = detail if detail.strip() else f"{message} {stack}"
        if SAFE_DELETE_TOKEN in msg or _TEARDOWN_EXCEEDED_RE.search(msg):
            cid = c.get("id")
            if cid and cid not in cases:
                cases.append(cid)
    if not cases:
        return None
    return {"code": "safe-delete-fix", "cases": cases,
            "message": SAFE_DELETE_MESSAGE.format(cases="、".join(cases))}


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


def _error_parts(err) -> tuple[str, str, str, str]:
    """归一失败用例的 error：docs 的 dict（pytest / 新 Node）或旧 Node 的裸字符串。

    Node 执行器在 v0.9.2 及以前把 cases[].error 写成字符串，triage 却按 dict
    调用 .get() → pipeline / triage 崩（AttributeError）。这里两种都认。
    """
    if isinstance(err, dict):
        return (str(err.get("message") or ""), str(err.get("signature") or ""),
                str(err.get("stackFirstLine") or ""), str(err.get("detail") or ""))
    if isinstance(err, str):
        first = strip_ansi(err).strip().splitlines()[0][:800] if err.strip() else ""
        return first, re.sub(r"\d+", "N", first)[:200], first, ""
    return "", "", "", ""


def triage_run(run_doc: dict, events_dir: Path | None = None,
               tracing: str | None = None) -> dict:
    """events_dir 保留参数位（v0.2.0 的规则只看错误文本，不读事件流）。

    tracing：本轮 runner.options.tracing（旧键 trace 也算，只认显式 "off"）。
    tracing=="off" 且有超时类规则命中 → additive 顶层 traceHint。
    """
    items = []
    for c in run_doc.get("cases") or []:
        if c.get("status") != "failed":
            continue
        message, signature, stack, detail = _error_parts(c.get("error"))
        msg = detail if detail.strip() else f"{message} {stack}"
        candidates = classify(msg)
        items.append({
            "caseId": c.get("id"),
            "title": c.get("title", ""),
            "errorSignature": signature,
            "ruleHits": [cd["rule"] for cd in candidates],
            "candidates": candidates,
            "evidence": [],
        })
    doc = {
        "schemaVersion": 1,
        "runId": run_doc.get("runId"),
        "items": items,
        "stillUndetermined": [i["caseId"] for i in items],
    }
    if tracing == "off":
        cases = [i["caseId"] for i in items
                 if TIMEOUT_RULE_IDS.intersection(i.get("ruleHits") or [])]
        if cases:
            doc["traceHint"] = {
                "code": "trace-off",
                "cases": cases,
                "message": '本轮 runner.options.tracing="off"：超时类失败没有 trace。'
                           '重跑：aatpy run --trace retain-on-failure。'
                           'batch-smoke profile 为绕 safe-delete 清理假红才设 off，'
                           '代价是失败时少一份 trace。',
            }
    return doc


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
