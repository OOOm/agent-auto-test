"""Excel 报告（xlsx）—— v0.9.12 R2（#142）。

纯标准库（zipfile + 手写最小 OOXML，不新增依赖）。数据源与 summary.md / report.html 一致：
同一份 run / triage / plan / problems；**不另造字段、不嵌入截图**（只给相对路径）。
"""
from __future__ import annotations

import re
import zipfile
from io import BytesIO
from xml.sax.saxutils import escape as _xml_escape

from aatpy.core.redact import redact_label
from aatpy.core.report import env_summary, provenance_summary

SHEETS = ("汇总", "用例明细", "失败归因", "覆盖", "证据索引")
_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_MAX_CELL = 32000


def _clean(value) -> str:
    text = "" if value is None else str(value)
    return _BAD_XML.sub("", text)[:_MAX_CELL]


def _col_letter(index: int) -> str:
    """0 基列号 → 列字母（0→A，25→Z，26→AA）。"""
    letters = ""
    n = index + 1
    while n:
        n, r = divmod(n - 1, 26)
        letters = chr(65 + r) + letters
    return letters


def _cell_ref(col: int, row: int) -> str:
    return f"{_col_letter(col)}{row}"


def _cell_xml(value, col: int, row: int, style: int | None = None) -> str:
    if value is None:
        return ""
    st = f' s="{style}"' if style is not None else ""
    if isinstance(value, bool):
        value = "是" if value else "否"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{_cell_ref(col, row)}"{st}><v>{value}</v></c>'
    text = _clean(value)
    if text == "":
        return ""
    return (f'<c r="{_cell_ref(col, row)}"{st} t="inlineStr"><is>'
            f'<t xml:space="preserve">{_xml_escape(text)}</t></is></c>')


def _sheet_xml(rows: list[list], widths: list[int] | None = None) -> str:
    cols = ""
    if widths:
        cols = "<cols>" + "".join(
            f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths, start=1)
        ) + "</cols>"
    body = []
    for r_i, row in enumerate(rows, start=1):
        cells = "".join(_cell_xml(v, c_i, r_i, 1 if r_i == 1 else None) for c_i, v in enumerate(row))
        body.append(f'<row r="{r_i}">{cells}</row>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
            + cols + "<sheetData>" + "".join(body) + "</sheetData></worksheet>")


def sheets_data(run: dict, triage: dict | None, plan: dict | None, problems: list[str], scrub=None) -> list[list]:
    """五张表的行（第一行是表头）。`scrub` 可选：对每个字符串值再清洗（如 URL/凭据脱敏）。"""
    def S(value) -> str:
        text = _clean(value)
        return scrub(text) if scrub else text

    s = run.get("summary") or {}
    feature = (plan or {}).get("feature", "")
    ok = not problems
    summary_rows: list[list] = [
        ["字段", "值"],
        ["run-id", S(run.get("runId") or "")],
        ["功能", S(feature)],
        ["环境", S(env_summary(run))],
        ["开始时间", S(run.get("startedAt") or "")],
        ["总数", s.get("total", 0)],
        ["通过", s.get("passed", 0)],
        ["失败", s.get("failed", 0)],
        ["跳过", s.get("skipped", 0)],
        ["耗时(ms)", run.get("durationMs", 0)],
        ["交付闸门", "通过" if ok else f"未通过（{len(problems)} 项）"],
    ]
    for i, p in enumerate(problems, start=1):
        summary_rows.append([f"问题 {i}", S(p)])
    if isinstance(run.get("provenance"), dict):
        summary_rows.append(["来源", S(provenance_summary(run["provenance"]))])

    detail_rows: list[list] = [["用例", "标题", "状态", "耗时(ms)", "证据数", "错误"]]
    for c in run.get("cases") or []:
        shots = (c.get("artifacts") or {}).get("shots") or []
        err = c.get("error")
        msg = err.get("message") if isinstance(err, dict) else (err or "")
        detail_rows.append([S(c.get("id") or ""), S(c.get("title") or ""), S(c.get("status") or ""),
                            c.get("durationMs") or 0, len(shots), S(msg)])

    triage_rows: list[list] = [["用例", "定性", "依据", "建议动作"]]
    for item in (triage or {}).get("items") or []:
        triage_rows.append([S(item.get("caseId") or ""), S(item.get("class") or "未定性"),
                            S(item.get("rationale") or "-"), S(item.get("action") or "-")])

    cover_rows: list[list] = [["没测什么", "原因"]]
    for n in (plan or {}).get("notCovered") or []:
        cover_rows.append([S(n.get("what") or ""), S(n.get("reason") or "")])

    evidence_rows: list[list] = [["用例", "step", "label", "图片相对路径", "事件流", "trace"]]
    for c in run.get("cases") or []:
        cid = S(c.get("id") or "")
        arts = c.get("artifacts") or {}
        events = f"evidence/events/{cid}.jsonl" if arts.get("events") else ""
        trace = f"evidence/traces/{cid}/trace.zip" if arts.get("trace") else ""
        shots = c.get("shotIndex") or []
        if not shots:
            if events or trace:
                evidence_rows.append([cid, "", "", "", events, trace])
            continue
        for sh in shots:
            step = sh.get("step")
            evidence_rows.append([cid, step if isinstance(step, int) and not isinstance(step, bool) else "",
                                  S(redact_label(sh.get("label") or "")),
                                  f"evidence/shots/{sh.get('file')}", events, trace])

    return [summary_rows, detail_rows, triage_rows, cover_rows, evidence_rows]


_STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
           '<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font>'
           '<font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>'
           '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
           '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
           '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
           '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
           '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
           '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
           '</styleSheet>')

_WIDTHS = [[22, 60], [12, 44, 10, 10, 8, 60], [12, 12, 40, 24], [24, 60], [12, 8, 40, 30, 30, 30]]


def build_xlsx(run: dict, triage: dict | None, plan: dict | None, problems: list[str], scrub=None) -> bytes:
    """生成 xlsx 字节（5 个 sheet）。纯标准库；不嵌入截图。"""
    parts = sheets_data(run, triage, plan, problems, scrub=scrub)
    n = len(SHEETS)
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1, n + 1))
          + '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
          '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>')
    wb_sheets = "".join(
        f'<sheet name="{_xml_escape(name)}" sheetId="{i}" r:id="rId{i}"/>' for i, name in enumerate(SHEETS, start=1))
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f'<sheets>{wb_sheets}</sheets></workbook>')
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, n + 1))
               + f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
               '</Relationships>')

    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/styles.xml", _STYLES)
        for i, rows in enumerate(parts, start=1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(rows, _WIDTHS[i - 1]))
    return buf.getvalue()
