"""列名同义词表：用例表的列名是"人写的"，各团队写法差别很大。

这张表是解析器的唯一可调项——新公司新写法只改这里，不动解析逻辑。
规则与 Node 版 `src/ingest/columns.mjs` 逐条对齐：

  匹配：先精确（100）、再前缀（60）、最后包含（40）；同分取更长的同义词
  一列只能映射到一个字段；同一字段被多列命中时保留分数高的，其余进 unmatched
"""
import re

FIELD_SYNONYMS = {
    "id": ["用例编号", "编号", "用例id", "caseid", "case id", "序号", "用例序号", "用例号", "tc编号"],
    "title": ["用例标题", "标题", "用例名称", "测试点", "功能点", "用例描述", "标题描述", "场景", "title"],
    "module": ["所属模块", "模块", "功能模块", "子模块", "菜单位置", "菜单", "业务模块"],
    "precondition": ["前置条件", "预置条件", "前提条件", "前置", "准备工作", "precondition"],
    "steps": ["操作步骤", "测试步骤", "步骤", "执行步骤", "测试过程", "操作", "step", "steps"],
    "expected": ["预期结果", "期望结果", "预期", "结果", "测试结果", "expected",
                 "通过标准", "验收标准", "通过条件"],
    "priority": ["优先级", "重要级别", "级别", "优先", "priority", "严重程度"],
    "type": ["用例类型", "类型", "测试类型", "用例类别", "category"],
    "date": ["更新日期", "修改日期", "日期", "更新时间", "update date"],
    "author": ["编制人", "作者", "编写人", "owner", "designer", "责任人"],
}

# 表头单元格归一后最多多少字。超过就当不了表头：长句里的「菜单」「操作」等词会误中
# 同义词 —— 0.9.10 实测「说明与复用」第 11 行「通过标准 | 点击菜单进入页面…」被当表头
# （通过标准→expected + 长句里含「菜单」→module），15 行全成噪声 case（v0.9.11 修）。
HEADER_CELL_MAX = 30
# 原始文本（未去括号）也不能太长：normalize 会去掉括号内容，长句可能被「洗短」后误中。
HEADER_CELL_MAX_RAW = 40

_RE_SPACE = re.compile(r"[\s\u3000]+")
_RE_PAREN = re.compile(r"[（(][^）)]*[）)]")
_RE_STRIP = re.compile(r"[【】\[\]*:：]")

PRIORITY_ALIASES = {
    "高": "P0",
    "中": "P1",
    "低": "P2",
    "紧急": "P0",
    "严重": "P0",
    "p0": "P0",
    "p1": "P1",
    "p2": "P2",
    "p3": "P3",
    "0": "P0",
    "1": "P1",
    "2": "P2",
    "3": "P3",
}

_STEP_NUMBER = re.compile(r"^(?:\d{1,2}[.、)）]|[①②③④⑤⑥⑦⑧⑨⑩])\s*")
_STEP_SPLIT = re.compile(r"\s*(?=(?:\d{1,2}[.、)）]|[①②③④⑤⑥⑦⑧⑨⑩]))")


def normalize_header(text) -> str:
    """表头规范化：去空白/全角空格/括号/冒号/星号，统一小写。"""
    if text is None:
        return ""
    out = _RE_SPACE.sub("", str(text))
    out = _RE_PAREN.sub("", out)
    out = _RE_STRIP.sub("", out)
    return out.lower()


def match_field(header_text):
    if len(str(header_text or "").strip()) > HEADER_CELL_MAX_RAW:
        return None
    norm = normalize_header(header_text)
    if not norm:
        return None
    if len(norm) > HEADER_CELL_MAX:
        return None

    best = None
    for field, synonyms in FIELD_SYNONYMS.items():
        for syn in synonyms:
            s = normalize_header(syn)
            if not s:
                continue
            if norm == s:
                score = 100
            elif norm.startswith(s):
                score = 60
            elif s in norm:
                score = 40
            else:
                continue
            score += min(len(s), 8)
            if best is None or score > best["score"]:
                best = {"field": field, "score": score, "synonym": syn}
    return best


def match_header_row(cells):
    """一行表头的识别结果：{mapping: {字段: 列下标}, unmatched: [{index, text}], score, fields}"""
    mapping: dict[str, int] = {}
    unmatched = []
    by_field: dict[str, dict] = {}

    for index, text in enumerate(cells):
        hit = match_field(text)
        if not hit:
            if normalize_header(text):
                unmatched.append({"index": index, "text": str(text).strip()})
            continue
        prev = by_field.get(hit["field"])
        if prev and prev["score"] >= hit["score"]:
            unmatched.append({"index": index, "text": str(text).strip()})
            continue
        if prev:
            unmatched.append({"index": prev["index"], "text": str(prev["text"]).strip()})
        by_field[hit["field"]] = {"index": index, "score": hit["score"], "text": text}

    for field, info in by_field.items():
        mapping[field] = info["index"]

    return {"mapping": mapping, "unmatched": unmatched, "score": len(by_field), "fields": list(by_field)}


def normalize_priority(raw) -> str:
    text = "" if raw is None else str(raw).strip().lower()
    if not text:
        return ""
    return PRIORITY_ALIASES.get(text, "" if raw is None else str(raw).strip())


def split_steps(raw):
    """步骤拆分：先按换行；单行时按 `1.` `1、` `1)` `①` 这类字面编号。"""
    text = re.sub(r"\r\n?", "\n", "" if raw is None else str(raw)).strip()
    if not text:
        return []

    lines = [line.strip() for line in text.split("\n")]
    lines = [line for line in lines if line]
    if len(lines) > 1:
        return [s for s in (_strip_numbering(line) for line in lines) if s]

    numbered = [s.strip() for s in _STEP_SPLIT.split(text)]
    numbered = [s for s in numbered if s]
    if len(numbered) > 1:
        return [s for s in (_strip_numbering(s) for s in numbered) if s]

    return [text]


def _strip_numbering(line: str) -> str:
    return _STEP_NUMBER.sub("", line).strip()


def apply_synonym_overrides(overrides) -> None:
    """配置里追加同义词：`.aat/config.json` → sources.columns，追加到最前（优先匹配）。"""
    if not isinstance(overrides, dict):
        return
    for field, synonyms in overrides.items():
        if not isinstance(synonyms, list):
            continue
        current = FIELD_SYNONYMS.get(field, [])
        extra = [s for s in synonyms if isinstance(s, str) and s.strip() and s not in current]
        if not extra:
            continue
        FIELD_SYNONYMS[field] = extra + current
