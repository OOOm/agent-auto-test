"""xlsx 解析：工作簿 → 每个 sheet 一张"用例表"。

约定（来自真实用例表的形态，与 Node 版 `src/ingest/xlsx.mjs` 一致）：
  - 一个 sheet 一个模块，模块名默认取 sheet 名
  - 表头不一定在第 1 行（上面常有标题行、编制人行）
  - 有跨行合并单元格（"所属模块"合并两行很常见）
  - 列名不统一 → 走 columns 的同义词表
"""
import math
import re
from datetime import datetime, timedelta, timezone

from aatpy.ingest.columns import match_header_row, normalize_priority, split_steps
from aatpy.ingest.xml import attr, child, children, find_all, first, leaf_text, parse_xml
from aatpy.ingest.zip import read_text, read_zip

HEADER_SCAN_ROWS = 12
MIN_HEADER_FIELDS = 2
BUILTIN_DATE_IDS = {14, 15, 16, 17, 18, 19, 20, 21, 22, 45, 46, 47}
_CELL_REF = re.compile(r"^([A-Z]+)(\d+)$")
_MERGE_REF = re.compile(r"^([A-Z]+)(\d+):([A-Z]+)(\d+)$")


def parse_xlsx(buf: bytes, file: str = "(inline)", module_from_sheet: bool = True,
               only_sheet: list[str] | None = None) -> dict:
    """解析 xlsx。only_sheet：只处理这些名字的 sheet（`ingest --sheet`；空/None = 全部）。"""
    files = read_zip(buf)
    workbook_xml = read_text(files, "xl/workbook.xml")
    if not workbook_xml:
        raise ValueError(f"{file}: 缺少 xl/workbook.xml，不是有效的 xlsx")

    rels_xml = read_text(files, "xl/_rels/workbook.xml.rels") or ""
    rel_target = {}
    for rel in find_all(parse_xml(rels_xml), "Relationship"):
        rel_target[attr(rel, "Id")] = attr(rel, "Target")

    shared = _parse_shared_strings(read_text(files, "xl/sharedStrings.xml"))
    date_styles = _parse_styles(read_text(files, "xl/styles.xml"))

    wb = parse_xml(workbook_xml)
    sheets = []
    warnings = []
    wanted = [str(x).strip() for x in (only_sheet or []) if str(x).strip()]
    all_names = [attr(n, "name") or "(未命名)" for n in find_all(wb, "sheet")]
    missing = [n for n in wanted if n not in all_names]
    if missing:
        warnings.append({"code": "sheet.not-found",
                         "message": f"没有这些 sheet：{'、'.join(missing)}；可用：{'、'.join(all_names)}"})

    for sheet_node in find_all(wb, "sheet"):
        name = attr(sheet_node, "name") or "(未命名)"
        if wanted and name not in wanted:
            continue
        rid = attr(sheet_node, "id")
        target = _normalize_target(rel_target.get(rid))
        xml = read_text(files, target) if target else None

        if not xml:
            warnings.append({"code": "sheet.unreadable", "sheet": name,
                             "message": f"找不到 sheet 数据：{target or rid}"})
            continue

        sheet = _parse_sheet(xml, name=name, shared=shared, date_styles=date_styles, file=file)
        if module_from_sheet:
            sheet["module"] = name
        sheets.append(sheet)
        warnings.extend(sheet["warnings"])

    return {"file": file, "sheets": sheets, "warnings": warnings}


def _normalize_target(target):
    if not target:
        return None
    clean = target.replace("\\", "/").lstrip("/")
    return clean if clean.startswith("xl/") else f"xl/{clean}"


def _parse_shared_strings(xml):
    if not xml:
        return []
    root = parse_xml(xml)
    out = []
    for si in find_all(root, "si"):
        text = "".join(leaf_text(t) for t in children(si, "t")) or leaf_text(si)
        out.append(text)
    return out


def _parse_styles(xml):
    """日期样式判定：内置格式号 + 自定义格式里出现 y/m/d/h/s（排除引号与方括号里的字面量）。"""
    if not xml:
        return []
    root = parse_xml(xml)

    custom = {}
    for nf in find_all(root, "numFmt"):
        try:
            custom[int(attr(nf, "numFmtId"))] = attr(nf, "formatCode") or ""
        except (TypeError, ValueError):
            continue

    cell_xfs = first(root, "cellXfs")
    if cell_xfs is None:
        return []

    styles = []
    for xf in children(cell_xfs, "xf"):
        try:
            fmt_id = int(attr(xf, "numFmtId") or 0)
        except (TypeError, ValueError):
            styles.append(False)
            continue
        if fmt_id in BUILTIN_DATE_IDS:
            styles.append(True)
            continue
        code = custom.get(fmt_id)
        if not code:
            styles.append(False)
            continue
        bare = re.sub(r'"[^"]*"', "", code)
        bare = re.sub(r"\[[^\]]*\]", "", bare)
        styles.append(bool(re.search(r"[ymdhs]", bare, re.I)))
    return styles


def _excel_serial_to_date(serial: float):
    # Excel 1900 系统：序列号 1 = 1900-01-01，且包含 1900-02-29 这个不存在的闰日
    ms = math.floor((serial - 25569) * 86400 * 1000 + 0.5)
    try:
        d = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=ms)
    except (OverflowError, ValueError):
        return None
    return d.strftime("%Y-%m-%d")


def _parse_sheet(xml, *, name, shared, date_styles, file):
    root = parse_xml(xml)
    warnings = []
    grid = {}  # "r:c" → value（1 基）

    for row in find_all(root, "row"):
        try:
            row_no = int(attr(row, "r"))
        except (TypeError, ValueError):
            row_no = 0
        for cell in children(row, "c"):
            ref = attr(cell, "r") or ""
            m = _CELL_REF.match(ref)
            if not m:
                continue
            col = _col_to_index(m.group(1))
            row_idx = int(m.group(2)) or row_no
            value = _cell_value(cell, shared=shared, date_styles=date_styles)
            if value is None or value == "":
                continue
            grid[f"{row_idx}:{col}"] = value

    for merge in find_all(root, "mergeCell"):
        m = _MERGE_REF.match(attr(merge, "ref") or "")
        if not m:
            continue
        c1, r1 = _col_to_index(m.group(1)), int(m.group(2))
        c2, r2 = _col_to_index(m.group(3)), int(m.group(4))
        head = grid.get(f"{r1}:{c1}")
        if head is None:
            continue
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                grid.setdefault(f"{r}:{c}", head)

    max_row = _max_key(grid, 0)
    max_col = _max_key(grid, 1)

    # 1) 找表头行
    header_row = None
    header = None
    scan_to = min(max_row, HEADER_SCAN_ROWS)
    for r in range(1, scan_to + 1):
        cells = [grid.get(f"{r}:{c}", "") for c in range(1, max_col + 1)]
        hit = match_header_row(cells)
        # v0.9.11：用例表表头必须命中 id 或 title 之一（没有编号/标题的「表」多半是说明页）；
        # 光看命中字段数 ≥2 不够（0.9.10 回归：说明页的「通过标准」行曾命中 expected+module）。
        if (hit["score"] >= MIN_HEADER_FIELDS
                and ("id" in hit["mapping"] or "title" in hit["mapping"])
                and (header is None or hit["score"] > header["score"])):
            header_row = r
            header = hit

    if header_row is None:
        return {
            "name": name,
            "ok": False,
            "headerRow": None,
            "mapping": {},
            "unmatched": [],
            "rowCount": 0,
            "cases": [],
            "warnings": [{"code": "sheet.no-header", "sheet": name,
                          "message": "未识别到用例表头（需命中 ≥2 列且含「用例编号/标题」类列），按非用例 sheet 跳过"}],
        }

    # 2) 取行
    cases = []
    seen_ids = set()
    unmatched = header.get("unmatched") or []
    for r in range(header_row + 1, max_row + 1):
        def pick(field):
            idx = header["mapping"].get(field)
            if idx is None:
                return ""
            return str(grid.get(f"{r}:{idx + 1}", "")).strip()

        case_id = pick("id")
        title = pick("title")
        steps_raw = pick("steps")
        expected = pick("expected")

        if not case_id and not title and not steps_raw and not expected:
            continue

        row_warnings = []
        if not case_id:
            row_warnings.append("缺用例编号")
        if not title:
            row_warnings.append("缺用例标题")
        if not expected:
            row_warnings.append("缺预期结果")
        if case_id and case_id in seen_ids:
            row_warnings.append(f"用例编号重复：{case_id}")
        if case_id:
            seen_ids.add(case_id)

        if row_warnings:
            warnings.append({"code": "row.incomplete", "sheet": name, "row": r,
                             "message": "；".join(row_warnings)})

        steps = split_steps(steps_raw)
        if not steps and not expected:
            continue

        case = {
            "rowId": r,
            "id": case_id,
            "title": title,
            "module": name if "module" not in header["mapping"] else (pick("module") or name),
            "precondition": pick("precondition"),
            "steps": steps,
            "expected": expected,
            "priority": normalize_priority(pick("priority")),
            "type": pick("type"),
            "date": pick("date"),
            "author": pick("author"),
            "warnings": row_warnings,
        }
        # 未识别列（如「通过标准」「二级菜单（功能名）」）的每行值保真带出：
        # 只收录非空单元格；没有未识别列或全空时不写该键（fixture / 旧工程形状不变）。
        if unmatched:
            unmapped_values = {}
            for item in unmatched:
                key = item["text"]
                value = str(grid.get(f"{r}:{item['index'] + 1}", "")).strip()
                if value:
                    unmapped_values[key] = value
            if unmapped_values:
                case["unmappedValues"] = unmapped_values
        cases.append(case)

    result_warnings = list(warnings)
    if header["unmatched"]:
        result_warnings.append({
            "code": "header.unmatched",
            "sheet": name,
            "message": f"未识别的列：{'、'.join(u['text'] for u in header['unmatched'])}",
        })

    return {
        "name": name,
        "ok": len(cases) > 0,
        "headerRow": header_row,
        "mapping": header["mapping"],
        "unmatched": header["unmatched"],
        "fields": header["fields"],
        "rowCount": len(cases),
        "cases": cases,
        "warnings": result_warnings,
    }


def _max_key(grid, dim: int) -> int:
    max_value = 0
    for key in grid:
        value = int(key.split(":")[dim])
        if value > max_value:
            max_value = value
    return max_value


def _col_to_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n


def _cell_value(cell, *, shared, date_styles):
    cell_type = attr(cell, "t") or "n"

    if cell_type == "inlineStr":
        is_node = child(cell, "is")
        if is_node is None:
            return ""
        return "".join(leaf_text(t) for t in children(is_node, "t")) or leaf_text(is_node)

    v_node = child(cell, "v")
    raw = leaf_text(v_node).strip() if v_node is not None else ""
    if not raw:
        return ""

    if cell_type == "s":
        try:
            idx = int(raw)
        except ValueError:
            return ""
        return shared[idx] if 0 <= idx < len(shared) else ""
    if cell_type == "b":
        return "TRUE" if raw == "1" else "FALSE"
    if cell_type in ("str", "e"):
        return raw

    try:
        num = float(raw)
    except ValueError:
        return raw
    if not math.isfinite(num):
        return raw

    try:
        style_idx = int(attr(cell, "s") if attr(cell, "s") is not None else 0)
    except (TypeError, ValueError):
        style_idx = -1
    if 0 <= style_idx < len(date_styles) and date_styles[style_idx]:
        iso = _excel_serial_to_date(num)
        if iso:
            return iso
    return raw
