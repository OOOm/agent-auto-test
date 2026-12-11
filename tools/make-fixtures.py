#!/usr/bin/env python3
"""
生成解析器用的样例文件（真实的 xlsx / docx 结构，不是纯文本伪装）。

    python3 tools/make-fixtures.py

产物落到 test/fixtures/svn-repo/：
    cases/采购订单-测试用例.xlsx   3 个业务 sheet + 1 个说明 sheet + 合并单元格 + 日期列
    manual/采购订单-操作手册.docx  标题层级 + 列表步骤 + 字面编号步骤 + 表格 + 图片

为什么用 Python 生成而不是手工造：合并单元格、numPr 编号、图片关系（r:embed）
这些必须由真实 Office 库写出，手写 XML 容易造出"只在样例里成立"的假文件。
"""
from __future__ import annotations

import datetime
import random
import struct
import zlib
from pathlib import Path

from docx import Document
from docx.shared import Pt
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
CASES_DIR = ROOT / "test" / "fixtures" / "svn-repo" / "cases"
MANUAL_DIR = ROOT / "test" / "fixtures" / "svn-repo" / "manual"

HEADER = [
    "用例编号", "用例标题", "所属模块", "前置条件",
    "操作步骤", "预期结果", "优先级", "用例类型", "更新日期",
]


def _fill_sheet(ws, title_row: str, meta_row: str, cases: list[list], header_at: int):
    """header_at 用 1 基行号，刻意让不同 sheet 的表头不在同一行。"""
    widths = [12, 34, 14, 26, 40, 40, 8, 10, 12]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    if header_at > 1:
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(HEADER))
        ws.cell(row=1, column=1, value=title_row).font = Font(size=14, bold=True)
        ws.cell(row=1, column=1).alignment = Alignment(horizontal="center")
    if header_at > 2:
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=3)
        ws.cell(row=2, column=1, value=meta_row)

    for c, name in enumerate(HEADER, start=1):
        cell = ws.cell(row=header_at, column=c, value=name)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for r, row in enumerate(cases, start=header_at + 1):
        for c, value in enumerate(row, start=1):
            cell = ws.cell(row=r, column=c, value=value)
            cell.alignment = Alignment(vertical="top", wrap_text=True)


def make_xlsx() -> Path:
    CASES_DIR.mkdir(parents=True, exist_ok=True)
    path = CASES_DIR / "采购订单-测试用例.xlsx"
    wb = Workbook()

    # ---- sheet 1：订单列表，表头在第 3 行（上面是标题 + 编制信息），并带纵向合并单元格
    ws = wb.active
    ws.title = "订单列表"
    day = datetime.date(2026, 11, 20)
    rows = [
        ["TC-ORD-001", "订单列表首屏加载", "订单列表", "已登录，账号有订单查看权限",
         "进入「采购管理 → 订单列表」", "列表显示 10 行，分页显示「第 1 / 5 页」", "P0", "功能", day],
        ["TC-ORD-002", "按订单号精确查询", "订单列表", "已登录，存在订单 DD2026110801",
         "1. 在订单号输入框输入 DD2026110801\n2. 点击「查询」",
         "结果仅 1 行，订单号一致，状态为「待审批」", "P0", "功能", day],
        ["TC-ORD-003", "按状态筛选", "订单列表", "已登录，存在多种状态订单",
         "状态选择「已审批」后点击查询", "每行状态列均为「已审批」", "P1", "功能", day],
        ["TC-ORD-004", "查询无结果时显示空态", "订单列表", "已登录",
         "输入不存在的订单号 ZZ99999999 后查询", "显示「暂无数据」，表格为空", "P2", "功能", day],
        ["TC-ORD-005", "翻页与末页按钮禁用", "订单列表", "已登录，订单超过 10 条",
         "点击「下一页」直到最后一页", "最后一页时「下一页」按钮置灰不可点", "P1", "功能", day],
    ]
    # 第 5、6 行"所属模块"纵向合并（真实用例表里很常见）
    rows[3][2] = rows[4][2]
    _fill_sheet(ws, "采购订单模块 测试用例", "编制人：张三    日期：2026-11-20", rows, header_at=3)
    ws.merge_cells(start_row=7, start_column=3, end_row=8, end_column=3)

    # ---- sheet 2：新建订单，表头就在第 1 行
    ws2 = wb.create_sheet("新建订单")
    rows2 = [
        ["TC-NEW-001", "必填项为空时拦截提交", "新建订单", "已登录，进入新建订单页",
         "订单号、供应商留空，直接点击「保存」", "提示「订单号不能为空」，页面停留在新建页", "P0", "校验", day],
        ["TC-NEW-002", "保存成功后回列表可见", "新建订单", "已登录",
         "填写合法订单号后点击「保存」", "跳转列表页，新订单出现在首行，状态「待审批」", "P0", "功能", day],
        ["TC-NEW-003", "金额格式非法时拦截", "新建订单", "已登录",
         "金额输入「abc」后保存", "提示「金额格式不正确」", "P1", "校验", day],
    ]
    _fill_sheet(ws2, "", "", rows2, header_at=1)

    # ---- sheet 3：审批流，步骤里带字面编号
    ws3 = wb.create_sheet("审批流")
    rows3 = [
        ["TC-APR-001", "提交审批后状态变更", "审批流", "已有待审批订单",
         "1. 打开订单详情\n2. 点击「提交审批」\n3. 刷新列表",
         "状态由「待审批」变为「审批中」", "P0", "流程", day],
        ["TC-APR-002", "审批通过后不可再修改", "审批流", "订单已审批通过",
         "打开订单详情查看操作按钮", "「编辑」按钮不可见或置灰", "P1", "权限", day],
    ]
    _fill_sheet(ws3, "", "", rows3, header_at=1)

    # ---- sheet 4：说明页，不是用例表，解析器应识别并跳过
    ws4 = wb.create_sheet("说明")
    ws4["A1"] = "说明"
    ws4["A2"] = "1. 本文件由测试组维护，变更请走评审。"
    ws4["A3"] = "2. 优先级 P0 为冒烟必测。"

    wb.save(path)
    return path


def _png_bytes() -> bytes:
    """手搓一个 8x8 纯色 PNG，避免依赖外部素材。"""
    width = height = 8
    raw = b"".join(b"\x00" + bytes([32, 96, 160]) * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def make_docx() -> Path:
    MANUAL_DIR.mkdir(parents=True, exist_ok=True)
    path = MANUAL_DIR / "采购订单-操作手册.docx"
    png = MANUAL_DIR / "_screenshot.png"
    png.write_bytes(_png_bytes())

    doc = Document()
    doc.add_heading("采购订单操作手册", level=0)
    doc.add_paragraph("适用版本：V2.3    更新日期：2026-11-20    适用范围：采购管理模块")

    doc.add_heading("一、订单列表", level=1)
    doc.add_paragraph("订单列表用于查看与检索采购订单，入口为「采购管理 → 订单列表」。")

    doc.add_heading("1.1 查询订单", level=2)
    # 自动编号列表（numPr）——解析器要从编号关系还原出步骤序号
    for text in (
        "在顶部搜索区输入订单号或选择状态",
        "点击「查询」按钮，列表按条件刷新",
        "点击任意一行可进入订单详情",
    ):
        doc.add_paragraph(text, style="List Number")
    doc.add_picture(str(png), width=Pt(120))

    doc.add_heading("1.2 字段说明", level=2)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, ("字段", "说明", "是否必填", "格式")):
        cell.text = text
    for row in (
        ("订单号", "采购订单唯一编号", "是", "DD + 8 位数字"),
        ("供应商", "下拉选择，来源于供应商主数据", "是", "—"),
        ("金额", "含税总金额", "是", "两位小数"),
        ("状态", "待审批 / 审批中 / 已审批 / 已驳回", "否", "枚举"),
    ):
        cells = table.add_row().cells
        for cell, text in zip(cells, row):
            cell.text = text

    doc.add_heading("二、新建订单", level=1)
    doc.add_heading("2.1 填写表单", level=2)
    # 字面编号（不是 List 样式）——真实手册里同样常见，解析器要两种都认
    for text in (
        "1. 点击列表页右上角「新建订单」。",
        "2. 填写订单号、供应商、金额，其中订单号与供应商为必填。",
        "3. 点击「保存」，成功后将回到列表页并在首行看到新订单。",
    ):
        doc.add_paragraph(text)

    doc.add_heading("2.2 校验规则", level=2)
    doc.add_paragraph("订单号为空时提示「订单号不能为空」；金额非数字时提示「金额格式不正确」。")

    doc.add_heading("三、权限说明", level=1)
    perm = doc.add_table(rows=1, cols=4)
    perm.style = "Table Grid"
    for cell, text in zip(perm.rows[0].cells, ("角色", "新建", "审批", "查看")):
        cell.text = text
    for row in (
        ("采购员", "可以", "不可以", "可以"),
        ("审批人", "不可以", "可以", "可以"),
        ("管理员", "可以", "可以", "可以"),
    ):
        cells = perm.add_row().cells
        for cell, text in zip(cells, row):
            cell.text = text

    doc.save(path)
    png.unlink(missing_ok=True)
    return path


if __name__ == "__main__":
    random.seed(42)
    x = make_xlsx()
    d = make_docx()
    print(f"xlsx: {x}  ({x.stat().st_size} bytes)")
    print(f"docx: {d}  ({d.stat().st_size} bytes)")
