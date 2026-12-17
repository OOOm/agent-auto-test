"""把 ingest 的 cases.json 变成 plan 草稿。

机械映射（标题/优先级/分类/来源）+ **从「预期/通过标准」文本抽断言草案**（v0.9.11，R2）：
url（预期URL(hash) 列）→ minRows（「至少 N 条数据行」）→ contains（功能名 / 引号文案）→
notContains（错误文案 / 「不出现「X」」）。抽不出的保留 `assert: {"type":"visible"}` 占位。

草稿带 `draft: true`，`plan lint` 会拦下，逼人或模型确认/补完锚点与期望再冻结。
**只抽取、不发明**：判断不了的一律不写（宁可留占位）。
唯一例外：`minRows` 的空态防护默认值（仍标 draft 待人确认）。
"""
import json
import re
from pathlib import Path

# 常见错误文案（「不含系统异常/操作失败/…等错误提示」）；可在 plan 里删改
ERROR_TEXTS = ("系统异常", "操作失败", "服务异常", "页面不存在")
_URL_KEY_RE = re.compile(r"url|hash", re.I)
_MIN_ROWS_RE = re.compile(r"至少\s*(?:返回|有|显示|保留|包含)?\s*(\d+)\s*条?\s*(?:数据行|数据|行|记录)")
_QUOTE_RE = re.compile(r"[「“\"]([^」”\"]+)[」”\"]")
_NEG_BEFORE = ("不出现", "不包含", "不含", "不显示", "不能出现", "不应出现", "没有", "无")
_PLACEHOLDERS = ("待确认", "待补", "TBD", "tbd")


def _hash_like(value: str) -> bool:
    v = value.strip()
    return v.startswith("#") or v.startswith("/") or "://" in v


def draft_asserts(case: dict) -> list[dict]:
    """从 expected（通过标准）与未识别列生成断言草案；抽不出返回 []。

    顺序 = 等待型在前（minRows）→ 再正文 contains / notContains（R4：等待型断言前置）。
    """
    out: list[dict] = []
    seen: set = set()

    def add(one: dict) -> None:
        key = (one.get("type"), one.get("expected"), one.get("pattern"))
        if key not in seen:
            seen.add(key)
            out.append(one)

    text = str(case.get("expected") or "")
    unmapped = case.get("unmappedValues") or {}

    # 1) URL：未识别列里名字带 URL/hash 的（如「预期URL(hash)」列）；「待确认」不算
    for key, value in unmapped.items():
        if not _URL_KEY_RE.search(str(key)):
            continue
        v = str(value or "").strip()
        if not v or v in _PLACEHOLDERS or not _hash_like(v):
            continue
        add({"type": "url", "pattern": v if "://" in v else f"**/{v}"})
        break

    # 2) 「至少 N 条数据行」→ minRows（放最前：先等数据，后面的 notContains 才不抢跑）
    m = _MIN_ROWS_RE.search(text)
    if m:
        n = int(m.group(1))
        if n >= 1:
            add({"type": "minRows", "expected": n})
            # v0.9.16（#176 C）：minRows 与空态防护成对（文档/SKILL 一直要求）。
            # 原文没提「暂无数据」→ 紧跟 minRows 补默认防护（R4：等待型在前、notContains 在后）；
            # 原文提到「暂无数据」→ 交给既有引号/错误词表抽取（避免重复，也不和「出现「暂无数据」」打架）。
            # 只写进 draft（draft:true 仍要人确认）：页面空态文案不同就改成实际文案或删掉。
            if "暂无数据" not in text:
                add({"type": "notContains", "expected": "暂无数据"})

    # 3) 出现「功能名」→ 用 二级菜单 / 标题 去「查询」后缀 当功能名
    if "功能名" in text:
        name = ""
        for key, value in unmapped.items():
            if "二级菜单" in str(key) or "功能名" in str(key):
                name = str(value or "").strip()
                if name:
                    break
        if not name:
            name = re.sub(r"(查询|列表|页面)$", "", str(case.get("title") or "")).strip()
        if name and name not in _PLACEHOLDERS:
            add({"type": "contains", "expected": name})

    # 4) 引号文案：看前面几个字是不是否定 → notContains，否则 contains
    for q in _QUOTE_RE.findall(text):
        q = q.strip()
        if not q:
            continue
        idx = text.find(q)
        before = text[max(0, idx - 8): idx]
        neg = any(w in before for w in _NEG_BEFORE)
        add({"type": "notContains" if neg else "contains", "expected": q})

    # 5) 错误文案词表 → notContains
    for w in ERROR_TEXTS:
        if w in text:
            add({"type": "notContains", "expected": w})

    return out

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
    asserts = draft_asserts(case)
    return {
        "id": f"CASE-{index:02d}",
        "title": (case.get("title") or "").strip() or f"来自 {case.get('key')}",
        "priority": priority,
        "category": infer_category(case),
        "steps": [],
        # v0.9.11 R2：能从 expected 抽出来的断言直接给草案；抽不出 → 还是 visible 占位（draft 会拦）
        "assert": asserts if asserts else {"type": "visible"},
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
