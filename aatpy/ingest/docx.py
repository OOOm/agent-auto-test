"""docx 解析：操作手册 → 章节树 + 步骤 + 表格 + 图片 + 引号里的文案。

与 Node 版 `src/ingest/docx.mjs` 对齐。为什么这些字段：手册的价值在于
  - 菜单路径（决定前置步骤）
  - 字段说明表（决定填什么、哪些必填）
  - 提示文案（「订单号不能为空」这类，直接就是断言期望值）
  - 权限表（决定权限矩阵用例）
"""
import re

from aatpy.ingest.xml import attr, child, children, find_all, first, local_name, parse_xml
from aatpy.ingest.zip import find_entry, read_text, read_zip

HEADING_STYLE = re.compile(r"^(?:heading|标题)\s*(\d)$", re.I)
LITERAL_NUMBER = re.compile(r"^(\d{1,2})[.、)）]\s*(.+)$", re.S)
QUOTED_TEXT = re.compile(r"[「“\"]([^「」“”\"]{1,40})[」”\"]")


def parse_docx(buf: bytes, file: str = "(inline)") -> dict:
    files = read_zip(buf)
    xml = read_text(files, "word/document.xml")
    if not xml:
        raise ValueError(f"{file}: 缺少 word/document.xml，不是有效的 docx")

    styles = _parse_styles(read_text(files, "word/styles.xml"))
    rels = _parse_rels(read_text(files, "word/_rels/document.xml.rels"))

    root = parse_xml(xml)
    body = first(root, "body")
    if body is None:
        raise ValueError(f"{file}: document.xml 里没有 body")

    notes = []
    sections = []
    current = None
    stack = []  # 标题栈：[{level, text}]
    counters = {}  # "numId:ilvl" → 已出现次数

    def start_section(level, heading):
        nonlocal current
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        stack.append({"level": level, "text": heading})
        section = {
            "level": level,
            "heading": heading,
            "path": [s["text"] for s in stack],
            "paragraphs": [],
            "steps": [],
            "tables": [],
            "images": [],
        }
        sections.append(section)
        current = section
        return section

    def ensure_section():
        return current if current is not None else start_section(0, "(文档开头)")

    for node in body:
        tag = local_name(node.tag)

        if tag == "p":
            text = _paragraph_text(node).replace("\u00a0", " ").strip()
            style_id = attr(child(child(node, "pPr"), "pStyle"), "val")
            level = _heading_level(style_id, styles)

            if level is not None:
                if text:
                    start_section(level, text)
                continue

            if not text:
                continue
            section = ensure_section()

            own_num_pr = child(child(node, "pPr"), "numPr")
            if own_num_pr is not None:
                num = {
                    "numId": attr(child(own_num_pr, "numId"), "val") or "0",
                    "ilvl": attr(child(own_num_pr, "ilvl"), "val") or "0",
                    "source": "paragraph",
                }
            else:
                num = _resolve_numbering(style_id, styles)

            literal = LITERAL_NUMBER.match(text)

            if num is not None or literal:
                if literal:
                    marker = f"{literal.group(1)}."
                    step_text = literal.group(2).strip()
                else:
                    marker = ""
                    step_text = text

                if num is not None:
                    key = f"{num['numId']}:{num['ilvl']}"
                    n = counters.get(key, 0) + 1
                    counters[key] = n
                    marker = f"{n}."
                    step_text = _strip_numbering(text)

                section["steps"].append({
                    "marker": marker,
                    "text": step_text,
                    "source": "list" if num is not None else "literal",
                })
            else:
                section["paragraphs"].append(text)
            continue

        if tag == "tbl":
            table = _parse_table(node)
            ensure_section()["tables"].append(table)

    # 图片：整篇统计一次（关系表在 rels 里，正文用 r:embed 引用）
    images = []
    for blip in find_all(root, "blip"):
        embed = attr(blip, "embed")
        target = rels.get(embed)
        if not target:
            continue
        path = re.sub(r"^/?word/", "", target, count=1).replace("\\", "/")
        entry = find_entry(files, f"word/{path}")
        if entry is None:
            entry = find_entry(files, path)
        images.append({
            "relId": embed,
            "path": f"word/{path}",
            "bytes": len(entry) if entry is not None else 0,
            "embedded": entry is not None,
        })

    quoted_texts = _extract_quoted_text(sections)
    all_tables = [dict(t, section=s["heading"]) for s in sections for t in s["tables"]]

    if not sections:
        notes.append({"code": "docx.empty", "message": "没有解析到任何章节（可能整篇没有标题样式）"})

    return {
        "file": file,
        "title": _find_title(sections),
        "outline": [{"level": s["level"], "heading": s["heading"], "path": s["path"]} for s in sections],
        "sections": sections,
        "tables": all_tables,
        "images": images,
        "quotedTexts": quoted_texts,
        "stats": {
            "sections": len(sections),
            "steps": sum(len(s["steps"]) for s in sections),
            "tables": len(all_tables),
            "images": len(images),
            "quotedTexts": len(quoted_texts),
        },
        "warnings": notes,
    }


def _paragraph_text(node) -> str:
    # 段落里的文本分散在多个 w:r/w:t；w:tab 与 w:br 要还原成空白/换行
    out = []

    def walk(n):
        for c in n:
            name = local_name(c.tag)
            if name == "t":
                out.append(c.text or "")
            elif name == "tab":
                out.append("\t")
            elif name in ("br", "cr"):
                out.append("\n")
            elif name == "instrText":
                continue  # 域代码不参与正文
            else:
                walk(c)

    walk(node)
    return "".join(out)


def _heading_level(style_id, styles):
    if not style_id:
        return None
    info = styles.get(style_id) or {}
    name = info.get("name") or style_id
    if re.fullmatch(r"title", name, re.I) or re.fullmatch(r"title", style_id, re.I):
        return 0
    m = HEADING_STYLE.match(name) or HEADING_STYLE.match(style_id)
    if m:
        return min(int(m.group(1)), 9)
    if info.get("outlineLvl") is not None:
        return min(info["outlineLvl"] + 1, 9)
    return None


def _parse_styles(xml):
    styles = {}
    if not xml:
        return styles
    root = parse_xml(xml)
    for style in find_all(root, "style"):
        style_id = attr(style, "styleId") or attr(style, "Id")
        if not style_id:
            continue
        name = attr(child(style, "name"), "val") or style_id
        outline = attr(child(child(style, "pPr"), "outlineLvl"), "val")
        num_pr = child(child(style, "pPr"), "numPr")
        styles[style_id] = {
            "name": name,
            "outlineLvl": None if outline is None else int(outline),
            "basedOn": attr(child(style, "basedOn"), "val"),
            "numId": attr(child(num_pr, "numId"), "val") if num_pr is not None else None,
            "ilvl": (attr(child(num_pr, "ilvl"), "val") or "0") if num_pr is not None else None,
        }
    return styles


def _resolve_numbering(style_id, styles):
    """沿 basedOn 链找样式上的编号定义（Word 的"List Number"就是这么挂的）。"""
    for _ in range(5):
        if not style_id:
            return None
        info = styles.get(style_id)
        if not info:
            return None
        if info.get("numId"):
            return {"numId": info["numId"], "ilvl": info.get("ilvl") or "0", "source": "style"}
        style_id = info.get("basedOn")
    return None


def _parse_rels(xml):
    rels = {}
    if not xml:
        return rels
    for rel in find_all(parse_xml(xml), "Relationship"):
        rels[attr(rel, "Id")] = attr(rel, "Target") or ""
    return rels


def _parse_table(node):
    rows = [[_cell_text(tc) for tc in children(tr, "tc")] for tr in children(node, "tr")]

    non_empty = [row for row in rows if any(row)]
    header = non_empty[0] if non_empty else []
    body = [row for row in non_empty[1:] if any(row)]

    return {
        "header": header,
        "rows": body,
        "columnCount": max([0, *[len(row) for row in rows]]),
        "hasImages": len(find_all(node, "blip")) > 0,
    }


def _cell_text(tc) -> str:
    parts = [(_paragraph_text(p)).strip() for p in children(tc, "p")]
    return " ".join(part for part in parts if part)


def _extract_quoted_text(sections):
    """把「」/“”/"..." 里的短语当作可能的产品文案（提示语、菜单名、按钮名）。"""
    seen = {}
    order = []

    def push(text, from_heading):
        clean = text.strip()
        if not clean or len(clean) > 40:
            return
        if clean not in seen:
            seen[clean] = {"text": clean, "sections": []}
            order.append(clean)
        if from_heading not in seen[clean]["sections"]:
            seen[clean]["sections"].append(from_heading)

    for section in sections:
        texts = [
            *section["paragraphs"],
            *[s["text"] for s in section["steps"]],
            *[cell for t in section["tables"] for row in [t["header"], *t["rows"]] for cell in row],
        ]
        for text in texts:
            for m in QUOTED_TEXT.finditer(text):
                push(m.group(1), section["heading"])

    return [seen[text] for text in order]


def _find_title(sections):
    level0 = next((s for s in sections if s["level"] == 0), None)
    if level0 is not None and level0["heading"] != "(文档开头)":
        return level0["heading"]
    return sections[0]["heading"] if sections else ""


def _strip_numbering(text: str) -> str:
    return re.sub(r"^(?:\d{1,2}[.、)）]|[①-⑩])\s*", "", text).strip()
