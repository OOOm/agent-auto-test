"""把 plan.draft.json 尽量补成可跑的清单；补不了的产出一个"问题"（带截图候选）。"""
import json
import re
from pathlib import Path

from aatpy.core.match import match, normalize, parse_step

# 预期 → 断言：只做有把握的三类
COUNT_RE = re.compile(r"(?:显示|共|仅)\s*(\d+)\s*(?:行|条|个|项)")
TEXT_RE = re.compile(r'[「“"]([^」”"]+)[」”"]')
URL_WORDS = ("跳转", "进入", "打开")


def expected_to_assert(text: str) -> dict:
    """从一句预期里判断断言类型；判断不了返回 {}。"""
    raw = str(text or "")
    m = COUNT_RE.search(raw)
    if m:
        return {"type": "count", "expected": int(m.group(1)), "_why": f"预期含「{m.group(0)}」"}
    quoted = TEXT_RE.findall(raw)
    if quoted and not any(w in raw for w in URL_WORDS):
        return {"type": "text", "expected": quoted[0], "_why": f"预期含文案「{quoted[0]}」"}
    if any(w in raw for w in URL_WORDS):
        return {"type": "url", "_why": "预期描述跳转（url 需要人工给 pattern）"}
    return {}


def fill_case(draft: dict, source: dict, facts: list[dict]) -> dict:
    """返回 {case, questions}；questions 里的条目需要问人。"""
    anchors = [a for f in facts for a in (f.get("anchors") or [])]
    case = {k: v for k, v in draft.items() if k != "draft"}
    steps, questions = [], []

    for i, raw in enumerate(source.get("steps") or [], start=1):
        parsed = parse_step(raw)
        if not parsed:
            questions.append({"kind": "step-unparsed", "caseId": draft["id"], "step": i,
                              "text": raw, "why": "认不出动作（既不是点击/输入，也不是进入/选择）"})
            steps.append({"_unresolved": raw})
            continue
        if parsed["action"] == "goto":
            steps.append({"action": "goto", "value": parsed["target"]})
            continue
        result = match(parsed["target"], parsed["action"], anchors)
        if result["status"] == "matched":
            step = {"action": parsed["action"], "anchorId": result["anchorId"],
                    "_match": {"score": result["score"], "why": result["why"]}}
            if parsed.get("value"):
                step["value"] = parsed["value"]
            steps.append(step)
        else:
            questions.append({"kind": "anchor-" + result["status"], "caseId": draft["id"], "step": i,
                              "text": raw, "target": parsed["target"], "action": parsed["action"],
                              "why": result["why"], "candidates": result["candidates"]})
            steps.append({"action": parsed["action"], "anchorId": "", "_unresolved": raw})

    assertion = expected_to_assert(source.get("expected"))
    if assertion:
        need = assertion["type"] != "url"
        target = normalize(source.get("expected"))
        result = match(_assert_target(source), "click", anchors) if need else {"status": "n/a", "candidates": []}
        if need and result["status"] != "matched":
            questions.append({"kind": "assert-anchor", "caseId": draft["id"],
                              "text": source.get("expected"), "target": result.get("target", ""),
                              "why": "断言要指到具体元素（表格/提示/分页）", "candidates": result.get("candidates") or []})
            assertion = {}
        else:
            if need:
                assertion["anchorId"] = result["anchorId"]
            assertion = {k: v for k, v in assertion.items() if not k.startswith("_")}
    else:
        questions.append({"kind": "assert-unparsed", "caseId": draft["id"], "text": source.get("expected"),
                          "why": "预期里没有可判定的数量/文案/跳转"})

    case["steps"] = steps
    case["assert"] = assertion or {"type": "visible"}
    if questions:
        case["draft"] = True
    return {"case": case, "questions": questions}


def _assert_target(source: dict) -> str:
    """断言落在哪个元素：优先预期里的文案，其次取最后一步的目标。"""
    quoted = TEXT_RE.findall(source.get("expected") or "")
    if quoted:
        return normalize(quoted[0])
    steps = source.get("steps") or []
    if steps:
        return normalize(parse_step(steps[-1]).get("target", ""))
    return ""


def fill_plan(draft: dict, sources: dict, facts: list[dict]) -> dict:
    by_key = {c.get("key"): c for c in sources.get("cases") or []}
    out_cases, all_questions = [], []
    for d in draft.get("cases") or []:
        src = by_key.get(d.get("sourceKey")) or {}
        filled = fill_case(d, src, facts)
        out_cases.append(filled["case"])
        all_questions.extend(filled["questions"])
    return {"plan": {**draft, "cases": out_cases}, "questions": all_questions}
