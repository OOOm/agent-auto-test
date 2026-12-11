"""plan 的读取与校验（与 Node 版同规则，docs/03）。"""
import json
import re
from pathlib import Path

ASSERT_TYPES = {"text", "visible", "hidden", "count", "url", "value", "attribute", "custom"}
ACTIONS = {"goto", "fill", "click", "select", "check", "press", "upload", "hover", "waitForResponse"}
PRIORITIES = {"P0", "P1", "P2", "P3"}
NEEDS_EXPECTED = {"text", "value", "attribute"}
CASE_ID = re.compile(r"^CASE-\d+$")


class PlanError(Exception):
    pass

def load_plan(root: Path) -> dict:
    p = Path(root) / "plan.json"
    if not p.exists():
        raise PlanError("没有 plan.json")
    return json.loads(p.read_text(encoding="utf-8"))

def lint(plan: dict) -> list[dict]:
    out = []

    def add(rule, case_id, message, fix):
        out.append({"rule": rule, "caseId": case_id, "message": message, "fixHint": fix})

    if plan.get("schemaVersion") != 1:
        add("schema", None, f"schemaVersion 必须是 1，实际 {plan.get('schemaVersion')!r}", "改成 1")
    cases = plan.get("cases") or []
    if not cases:
        add("plan.empty", None, "清单里没有用例", "至少写一条：case 要有步骤与期望")
    if not (plan.get("notCovered") or []):
        add("coverage.not-covered", None, "notCovered 为空：必须写清这一轮没测什么", "写一条 {what, reason}")

    for c in cases:
        cid = c.get("id")
        if not cid or not CASE_ID.match(str(cid)):
            add("case.id", cid, "用例 id 必须形如 CASE-01", "改成 CASE-01、CASE-02…")
        if c.get("priority") not in PRIORITIES:
            add("case.priority", cid, f"优先级 {c.get('priority')!r} 不在 P0–P3", "补 priority")
        a = c.get("assert")
        if not a:
            add("assert.missing", cid, "没有断言（没有断言的用例不算用例）", "加 assert")
        else:
            t = a.get("type")
            if t not in ASSERT_TYPES:
                add("assert.type", cid, f"断言类型 {t!r} 不在词表", f"用 {sorted(ASSERT_TYPES)}")
            elif t in NEEDS_EXPECTED and a.get("expected") in (None, ""):
                add("assert.expected", cid, f"{t} 断言必须有 expected", "写预期值")
            elif t == "url" and not (a.get("pattern") or a.get("expected")):
                add("assert.expected", cid, "url 断言必须有 pattern", '如 "**/list.html"')
            elif t == "custom" and c.get("needsHumanReview") is not True:
                add("assert.custom", cid, "custom 断言必须标 needsHumanReview: true", "标上")
        for i, s in enumerate(c.get("steps") or []):
            if s.get("action") not in ACTIONS:
                add("step.action", cid, f"第 {i + 1} 步的 action={s.get('action')!r} 不在词表", f"用 {sorted(ACTIONS)}")
    return out
