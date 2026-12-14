"""把 ingest 的 cases.json 变成 plan 草稿。

只做机械映射（标题/优先级/分类/来源），**不猜锚点和期望**：
草稿带 `draft: true`，`plan lint` 会拦下，逼人或模型补完锚点与期望再冻结。
"""
import json
import re
from pathlib import Path

CATEGORY_RULES = [
    (r"查询|搜索|筛选", "search"),
    (r"分页|翻页|下一页|上一页", "paging"),
    (r"校验|必填|为空|超长|非法|格式", "validation"),
    (r"权限|无权|角色|越权", "permission"),
    (r"新建|保存|提交|编辑|删除", "flow"),
    (r"首屏|列表|渲染|显示", "render"),
]


def infer_category(case: dict) -> str:
    text = f"{case.get('module') or ''} {case.get('title') or ''} {' '.join(case.get('steps') or [])}"
    for pattern, category in CATEGORY_RULES:
        if re.search(pattern, text):
            return category
    return "flow"


def to_plan_case(case: dict, index: int) -> dict:
    priority = case.get("priority")
    if priority not in ("P0", "P1", "P2", "P3"):
        priority = "P1"
    return {
        "id": f"CASE-{index:02d}",
        "title": (case.get("title") or "").strip() or f"来自 {case.get('key')}",
        "priority": priority,
        "category": infer_category(case),
        "steps": [],
        "assert": {"type": "visible"},
        "sourceKey": case.get("key"),
        "draft": True,
    }


def build_draft(cases_doc: dict) -> dict:
    cases = cases_doc.get("cases") or []
    modules = sorted({c.get("module") or "未分模块" for c in cases})
    return {
        "schemaVersion": 1,
        "feature": "、".join(modules)[:60] or "来自 Excel 的用例",
        "notCovered": [
            {"what": "TODO", "reason": "导入草稿：请写清这一轮不测哪些，以及为什么"},
        ],
        "cases": [to_plan_case(c, i + 1) for i, c in enumerate(cases)],
    }


def load_cases(root: Path) -> dict:
    p = Path(root) / ".aat" / "sources" / "cases.json"
    if not p.exists():
        raise FileNotFoundError(str(p))
    return json.loads(p.read_text(encoding="utf-8"))
