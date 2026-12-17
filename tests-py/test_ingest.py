"""ingest B1（标准库 unittest）：xlsx/docx 解析、probe、落盘字段与 Node 对齐、坏文件。"""
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aatpy.cli.main import main
from aatpy.ingest.columns import match_header_row, normalize_priority, split_steps
from aatpy.ingest.docx import parse_docx
from aatpy.ingest.index import _mtime_iso, _rel, discover, ingest, probe
from aatpy.ingest.xlsx import parse_xlsx

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "test" / "fixtures" / "svn-repo"
XLSX = FIXTURE / "cases" / "采购订单-测试用例.xlsx"
DOCX = FIXTURE / "manual" / "采购订单-操作手册.docx"

# 与 Node 版 src/ingest 的产物字段逐个对齐（REV 用这份清单对拍）
CASE_FIELDS = {"rowId", "id", "title", "module", "precondition", "steps", "expected",
               "priority", "type", "date", "author", "warnings",
               "sourceFile", "sourceSheet", "key"}
CASES_DOC_FIELDS = {"schemaVersion", "generatedAt", "source", "totals", "cases", "sheets"}
MANUAL_DOC_FIELDS = {"schemaVersion", "generatedAt", "source", "totals", "manuals"}
INDEX_DOC_FIELDS = {"schemaVersion", "generatedAt", "inputs", "skipped", "warnings"}
PROBE_XLSX_FIELDS = {"path", "bytes", "sha256", "kind", "sheets", "warnings"}
PROBE_SHEET_FIELDS = {"name", "ok", "headerRow", "rowCount", "fields", "unmapped", "unmappedSamples"}
PROBE_DOCX_FIELDS = {"path", "bytes", "sha256", "kind", "title", "outline", "stats",
                     "tables", "quotedTexts", "warnings"}


def _run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class XlsxTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parsed = parse_xlsx(XLSX.read_bytes(), file="cases.xlsx")
        cls.sheets = {s["name"]: s for s in cls.parsed["sheets"]}

    def test_all_sheets_read_in_order(self):
        self.assertEqual([s["name"] for s in self.parsed["sheets"]], ["订单列表", "新建订单", "审批流", "说明"])

    def test_header_row_not_first(self):
        self.assertEqual(self.sheets["订单列表"]["headerRow"], 3)
        self.assertEqual(self.sheets["新建订单"]["headerRow"], 1)

    def test_standard_columns_mapped(self):
        sheet = self.sheets["订单列表"]
        for field in ("id", "title", "module", "precondition", "steps", "expected",
                      "priority", "type", "date"):
            self.assertIsInstance(sheet["mapping"][field], int, f"缺字段 {field}")
        self.assertEqual(sheet["unmatched"], [])
        self.assertEqual(sheet["fields"], ["id", "title", "module", "precondition", "steps",
                                           "expected", "priority", "type", "date"])

    def test_non_case_sheet_skipped_with_warning(self):
        note = self.sheets["说明"]
        self.assertFalse(note["ok"])
        self.assertIsNone(note["headerRow"])
        self.assertTrue(any(w["code"] == "sheet.no-header" and w["sheet"] == "说明"
                            for w in self.parsed["warnings"]))

    def test_case_rows_and_content(self):
        sheet = self.sheets["订单列表"]
        self.assertEqual(sheet["rowCount"], 5)
        first = sheet["cases"][0]
        self.assertEqual(first["id"], "TC-ORD-001")
        self.assertEqual(first["title"], "订单列表首屏加载")
        self.assertEqual(first["priority"], "P0")
        self.assertEqual(first["type"], "功能")
        self.assertEqual(first["module"], "订单列表")

    def test_merged_cells_filled(self):
        merged = [c for c in self.sheets["订单列表"]["cases"] if c["id"] in ("TC-ORD-004", "TC-ORD-005")]
        self.assertEqual(len(merged), 2)
        for case in merged:
            self.assertEqual(case["module"], "订单列表")

    def test_date_column_is_iso(self):
        self.assertEqual(self.sheets["订单列表"]["cases"][0]["date"], "2026-11-20")

    def test_multiline_steps_split(self):
        case = next(c for c in self.sheets["订单列表"]["cases"] if c["id"] == "TC-ORD-002")
        self.assertEqual(len(case["steps"]), 2)
        self.assertIn("DD2026110801", case["steps"][0])
        self.assertIn("查询", case["steps"][1])

    def test_missing_workbook_xml_raises(self):
        bad = _zip_bytes({"xl/sharedStrings.xml": b"<sst/>"})
        with self.assertRaises(ValueError) as ctx:
            parse_xlsx(bad, file="bad.xlsx")
        self.assertIn("缺少 xl/workbook.xml", str(ctx.exception))


class DocxTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parsed = parse_docx(DOCX.read_bytes(), file="manual.docx")

    def test_title_and_outline(self):
        self.assertEqual(self.parsed["title"], "采购订单操作手册")
        query = next(s for s in self.parsed["outline"] if s["heading"] == "1.1 查询订单")
        self.assertEqual(query["path"], ["采购订单操作手册", "一、订单列表", "1.1 查询订单"])

    def test_numbered_list_steps(self):
        section = next(s for s in self.parsed["sections"] if s["heading"] == "1.1 查询订单")
        self.assertEqual([s["marker"] for s in section["steps"]], ["1.", "2.", "3."])
        self.assertEqual(section["steps"][1]["text"], "点击「查询」按钮，列表按条件刷新")
        self.assertEqual(section["steps"][1]["source"], "list")

    def test_literal_number_steps(self):
        section = next(s for s in self.parsed["sections"] if s["heading"] == "2.1 填写表单")
        self.assertEqual(len(section["steps"]), 3)
        self.assertEqual(section["steps"][0]["source"], "literal")
        self.assertEqual(section["steps"][0]["marker"], "1.")
        self.assertTrue(section["steps"][0]["text"].startswith("点击列表页右上角"))

    def test_tables(self):
        field_table = next(t for t in self.parsed["tables"] if t["header"] == ["字段", "说明", "是否必填", "格式"])
        self.assertEqual(field_table["rows"][0][0], "订单号")
        self.assertEqual(field_table["section"], "1.2 字段说明")
        perm = next(t for t in self.parsed["tables"] if t["header"] == ["角色", "新建", "审批", "查看"])
        self.assertEqual(len(perm["rows"]), 3)

    def test_images(self):
        self.assertEqual(len(self.parsed["images"]), 1)
        self.assertTrue(self.parsed["images"][0]["embedded"])
        self.assertGreater(self.parsed["images"][0]["bytes"], 0)

    def test_quoted_texts(self):
        texts = [q["text"] for q in self.parsed["quotedTexts"]]
        for expected in ("采购管理 → 订单列表", "订单号不能为空", "金额格式不正确", "新建订单"):
            self.assertIn(expected, texts)

    def test_stats(self):
        stats = self.parsed["stats"]
        self.assertEqual(stats["sections"], 8)
        self.assertEqual(stats["steps"], 6)
        self.assertEqual(stats["tables"], 2)
        self.assertEqual(stats["images"], 1)

    def test_missing_document_xml_raises(self):
        bad = _zip_bytes({"word/styles.xml": b"<styles/>"})
        with self.assertRaises(ValueError) as ctx:
            parse_docx(bad, file="bad.docx")
        self.assertIn("缺少 word/document.xml", str(ctx.exception))


class ColumnsTest(unittest.TestCase):
    def test_synonyms_and_unmatched(self):
        hit = match_header_row(["编号", "测试点", "预置条件", "执行步骤", "期望结果", "级别"])
        self.assertEqual(hit["score"], 6)
        self.assertEqual(hit["unmatched"], [])

        miss = match_header_row(["用例编号", "标题", "自定义A", "自定义B"])
        self.assertEqual(miss["score"], 2)
        self.assertEqual([u["text"] for u in miss["unmatched"]], ["自定义A", "自定义B"])

    def test_split_steps(self):
        self.assertEqual(split_steps("1. 打开页面\n2. 点击保存"), ["打开页面", "点击保存"])
        self.assertEqual(split_steps("①进入 ②填写"), ["进入", "填写"])
        self.assertEqual(split_steps("单步操作"), ["单步操作"])
        self.assertEqual(split_steps(""), [])

    def test_normalize_priority(self):
        self.assertEqual(normalize_priority("高"), "P0")
        self.assertEqual(normalize_priority("p1"), "P1")
        self.assertEqual(normalize_priority("P2"), "P2")
        self.assertEqual(normalize_priority(""), "")


class OrchestrationTest(unittest.TestCase):
    def test_rel_is_posix_relative(self):
        self.assertEqual(_rel(Path("/repo"), Path("/repo/cases/a.xlsx")), "cases/a.xlsx")

    def test_rel_falls_back_to_absolute_on_cross_drive(self):
        # Windows 跨盘符时 os.path.relpath 抛 ValueError；用 mock 在任意平台覆盖该分支
        path = Path("D:/svn/cases/a.xlsx")
        with patch("aatpy.ingest.index.os.path.relpath",
                   side_effect=ValueError("path is on mount 'D:', start on mount 'C:'")):
            rel = _rel(Path("C:/repo"), path)
        self.assertEqual(rel, "D:/svn/cases/a.xlsx")
        self.assertNotIn("\\", rel)

    def test_mtime_rounds_to_nearest_millisecond(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.xlsx"
            p.write_bytes(b"x")
            os.utime(p, ns=(1_700_000_000_123_400_000, 1_700_000_000_123_400_000))
            self.assertEqual(_mtime_iso(p), "2023-11-14T22:13:20.123Z")
            os.utime(p, ns=(1_700_000_000_123_600_000, 1_700_000_000_123_600_000))
            self.assertEqual(_mtime_iso(p), "2023-11-14T22:13:20.124Z")

    def test_discover_sorts_case_insensitively_then_by_original(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in ("Zeta.xlsx", "alpha.xlsx", "Beta.xlsx"):
                shutil.copy(XLSX, root / name)
            names = [Path(f["path"]).name for f in discover(root)["found"]]
            self.assertEqual(names, ["alpha.xlsx", "Beta.xlsx", "Zeta.xlsx"])

    def test_discover_skips_svn_lock_and_flags_old_office(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".svn").mkdir()
            (root / ".svn" / "hidden.xlsx").write_bytes(b"x")
            (root / "~$lock.xlsx").write_bytes(b"x")
            (root / "old.xls").write_bytes(b"x")
            shutil.copy(XLSX, root / "ok.xlsx")

            found, skipped = discover(root)["found"], discover(root)["skipped"]
            self.assertEqual([Path(f["path"]).name for f in found], ["ok.xlsx"])
            self.assertEqual([Path(s["path"]).name for s in skipped], ["old.xls"])
            self.assertIn("另存为", skipped[0]["reason"])

    def test_probe_shape_matches_node(self):
        report = probe(str(FIXTURE), cwd=str(REPO))
        self.assertEqual(report["source"], "test/fixtures/svn-repo")
        self.assertEqual(len(report["files"]), 2)
        self.assertEqual(report["skipped"], [])

        cases_file = next(f for f in report["files"] if f["kind"] == "cases")
        self.assertEqual(set(cases_file), PROBE_XLSX_FIELDS)
        self.assertEqual(len(cases_file["sha256"]), 16)
        self.assertEqual(len(cases_file["sheets"]), 4)
        for sheet in cases_file["sheets"]:
            self.assertEqual(set(sheet), PROBE_SHEET_FIELDS)
        self.assertEqual(sum(1 for s in cases_file["sheets"] if s["ok"]), 3)

        manual = next(f for f in report["files"] if f["kind"] == "manual")
        self.assertEqual(set(manual), PROBE_DOCX_FIELDS)
        self.assertEqual(manual["title"], "采购订单操作手册")
        self.assertGreaterEqual(manual["stats"]["steps"], 6)
        self.assertEqual(set(manual["tables"][0]), {"section", "header", "rows"})

    def test_probe_accepts_single_file(self):
        report = probe(str(XLSX), cwd=str(REPO))
        self.assertEqual(len(report["files"]), 1)
        self.assertEqual(report["files"][0]["kind"], "cases")
        self.assertEqual(set(report["files"][0]), PROBE_XLSX_FIELDS)

    def test_ingest_accepts_single_file(self):
        with tempfile.TemporaryDirectory() as d:
            result = ingest(str(XLSX), cwd=d)
            self.assertEqual(result["totals"]["cases"], 10)
            self.assertEqual(result["totals"]["manuals"], 0)
            self.assertEqual(result["totals"]["caseSheets"], 3)

    def test_ingest_artifacts_fields_match_node(self):
        with tempfile.TemporaryDirectory() as d:
            result = ingest(str(FIXTURE), cwd=d)
            self.assertEqual(result["outDir"], ".aat/sources")
            self.assertEqual(set(result), {"outDir", "totals", "warnings", "skipped", "inputs"})
            self.assertEqual(result["totals"], {"files": 1, "sheets": 4, "caseSheets": 3, "cases": 10,
                                                "manuals": 1, "manualSections": 8})

            sources = Path(d) / ".aat" / "sources"
            self.assertEqual(sorted(p.name for p in sources.iterdir()),
                             ["cases.json", "index.json", "manual.json"])

            cases = json.loads((sources / "cases.json").read_text(encoding="utf-8"))
            self.assertEqual(set(cases), CASES_DOC_FIELDS)
            self.assertEqual(len(cases["cases"]), 10)
            for case in cases["cases"]:
                self.assertEqual(set(case), CASE_FIELDS)
                self.assertTrue(case["sourceSheet"] and case["key"])
                self.assertEqual(case["key"], f"{case['sourceSheet']}#{case['rowId']}")

            manual = json.loads((sources / "manual.json").read_text(encoding="utf-8"))
            self.assertEqual(set(manual), MANUAL_DOC_FIELDS)
            self.assertEqual(len(manual["manuals"]), 1)

            index = json.loads((sources / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(set(index), INDEX_DOC_FIELDS)
            self.assertEqual(len(index["inputs"]), 2)
            for item in index["inputs"]:
                self.assertEqual(set(item), {"path", "bytes", "sha256", "mtime", "kind"})
                self.assertRegex(item["sha256"], r"^[0-9a-f]{64}$")
                self.assertRegex(item["mtime"], r"^\d{4}-\d{2}-\d{2}T.*Z$")

    def test_cli_writes_sources_and_logs(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = _run_main(["ingest", "--source", str(FIXTURE), "--cwd", d, "--json"])
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertFalse(payload["probe"])
            self.assertEqual(payload["totals"]["cases"], 10)

            sources = Path(d) / ".aat" / "sources"
            self.assertTrue((sources / "cases.json").exists())
            # .aat/ingest.json 已删除：没有消费方，只保留 Node 版同款 sources/
            self.assertFalse((Path(d) / ".aat" / "ingest.json").exists())

            events = [json.loads(line) for line in
                      next((Path(d) / ".aat" / "logs").glob("*.jsonl")).read_text(encoding="utf-8").splitlines()]
            self.assertEqual(events[0]["event"], "command.start")
            self.assertEqual(events[-1]["event"], "command.end")
            self.assertEqual(events[-1]["exitCode"], 0)
            written = [e["path"] for e in events if e["event"] == "file.write"]
            self.assertNotIn(".aat/ingest.json", written)
            self.assertIn(".aat/sources/cases.json", written)

    def test_cli_render_reports_skipped_old_formats(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "svn"
            root.mkdir()
            (root / "old.xls").write_bytes(b"x")
            (root / "old.doc").write_bytes(b"x")
            shutil.copy(XLSX, root / "ok.xlsx")

            code, out, err = _run_main(["ingest", "--source", str(root), "--cwd", d,
                                        "--no-log"])
            self.assertEqual(code, 0, err)
            self.assertIn("跳过 2 个旧格式文件（.xls/.doc）", out)
            # skipped 落在 index.json 里
            index = json.loads((Path(d) / ".aat" / "sources" / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(len(index["skipped"]), 2)

    def test_cli_probe_does_not_write(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = _run_main(["ingest", "--source", str(FIXTURE), "--probe", "--cwd", d, "--json"])
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertTrue(payload["probe"])
            # source 是相对 --cwd 的路径（与 Node 版 relative(cwd, root) 一致）
            self.assertFalse(payload["source"].startswith("/"))
            self.assertTrue(payload["source"].endswith("test/fixtures/svn-repo"))
            self.assertFalse((Path(d) / ".aat" / "sources").exists())

    def test_bad_files_report_parse_failed(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad"
            bad.mkdir()
            (bad / "坏文件.xlsx").write_bytes(b"not a zip at all")
            (bad / "坏手册.docx").write_bytes(b"nope")

            report = probe(str(bad), cwd=d)
            self.assertEqual(len(report["files"]), 2)
            for item in report["files"]:
                self.assertIn("不是有效的 zip", item["error"])

            result = ingest(str(bad), cwd=d)
            self.assertEqual(result["totals"]["cases"], 0)
            self.assertEqual([w["code"] for w in result["warnings"]], ["parse.failed", "parse.failed"])

            code, _, err = _run_main(["ingest", "--source", str(bad), "--cwd", d, "--json"])
            self.assertEqual(code, 1, err)

    def test_missing_source_is_usage_error(self):
        with tempfile.TemporaryDirectory() as d:
            code, _, err = _run_main(["ingest", "--cwd", d, "--json"])
            self.assertEqual(code, 2)
            self.assertIn("usage.missing-arg", err)

            code, _, err = _run_main(["ingest", "--source", "nope", "--cwd", d, "--json"])
            self.assertEqual(code, 2)
            self.assertIn("usage.bad-path", err)




def _make_xlsx(sheet_name: str, rows: list[list[str]]) -> bytes:
    """最小合成 xlsx（inlineStr，无需 sharedStrings）：rows[0] 是表头。"""
    def col_letter(index: int) -> str:
        letters = ""
        n = index + 1
        while n:
            n, rem = divmod(n - 1, 26)
            letters = chr(65 + rem) + letters
        return letters

    def esc(text: str) -> str:
        return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    row_xml = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            if value is None or value == "":
                continue
            ref = f"{col_letter(c)}{r}"
            cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{esc(value)}</t></is></c>')
        row_xml.append(f'<row r="{r}">{"".join(cells)}</row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<sheetData>{"".join(row_xml)}</sheetData></worksheet>')
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f'<sheets><sheet name="{esc(sheet_name)}" sheetId="1" r:id="rId1"/></sheets></workbook>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/></Relationships>')
    return _zip_bytes({
        "xl/workbook.xml": workbook.encode("utf-8"),
        "xl/_rels/workbook.xml.rels": rels.encode("utf-8"),
        "xl/worksheets/sheet1.xml": sheet.encode("utf-8"),
    })


UNMAPPED_HEADER = ["用例编号", "用例标题", "所属模块", "操作步骤", "预期结果", "通过标准", "二级菜单（功能名）"]
UNMAPPED_ROWS = [
    ["TC-01", "列表展示", "订单", "1. 打开列表", "看到列表", "A1值", ""],
    ["TC-02", "查询", "订单", "1. 输入条件\n2. 点查询", "看到结果", "", "菜单B"],
    ["TC-03", "分页", "订单", "1. 翻页", "看到第二页", "A3值", "菜单C"],
    ["TC-04", "导出", "订单", "1. 点导出", "下载文件", "A4值", ""],
    ["TC-05", "详情", "订单", "1. 点行", "看到详情", "A5值", "菜单E"],
]


class ExpectedStandardSynonymTest(unittest.TestCase):
    """2.5（0.9.6 反馈）：Excel 把「预期URL(hash)」和「通过标准」分两列 → 通过标准要能被认成 expected。"""

    def test_through_standard_beats_url_hash_column(self):
        header = ["用例编号", "用例标题", "所属模块", "操作步骤", "预期URL(hash)", "通过标准"]
        row = ["TC-01", "查询", "订单", "1. 点查询", "#/auxiliary",
               "页面出现「查询」按钮，无「系统异常」"]
        parsed = parse_xlsx(_make_xlsx("查询用例", [header, row]), file="合成.xlsx")
        sheet = parsed["sheets"][0]
        case = sheet["cases"][0]
        self.assertEqual(case["expected"], "页面出现「查询」按钮，无「系统异常」")
        self.assertEqual(case.get("unmappedValues"), {"预期URL(hash)": "#/auxiliary"})

    def test_existing_expected_still_wins_when_both_exist(self):
        """两列都叫「预期结果」「通过标准」时：先到的「预期结果」仍赢（既有行为不变）。"""
        header = ["用例编号", "用例标题", "所属模块", "操作步骤", "预期结果", "通过标准"]
        row = ["TC-01", "查询", "订单", "1. 点查询", "看到结果", "A1值"]
        parsed = parse_xlsx(_make_xlsx("查询用例", [header, row]), file="合成.xlsx")
        case = parsed["sheets"][0]["cases"][0]
        self.assertEqual(case["expected"], "看到结果")
        self.assertIn("通过标准", case.get("unmappedValues") or {})


class SheetMisjudgeRegressionTest(unittest.TestCase):
    """0.9.11 R1（0.9.10 回归）：说明/复用类 sheet 被当用例表（13 → 28 条噪声）。

    根因：0.9.10 给 expected 加了「通过标准」同义词；表头扫描扫到「通过标准 | 点击菜单…」这一行
    （通过标准→expected；长句里含「菜单」→module）命中 2 列就当表头 → 下面 15 行全成 case。
    """

    def _note_sheet_rows(self):
        rows = [["项目", "内容"], ["名称", "辅助人管理查询类冒烟"]]
        rows += [["字段", f"值{i}"] for i in range(1, 9)]          # 凑到第 10 行
        rows.append(["通过标准", "点击菜单进入页面（URL hash 到达预期值），按页面查询条件执行一次查询"
                                 "（必填项取默认值/可用值），查询结果表格至少返回 1 条数据行；不校验分页边界。"])
        rows += [["重跑-step1", "npx -y @playwright/cli -s=smoke open ..."] for _ in range(15)]
        return rows

    def test_long_sentence_is_not_a_header_cell(self):
        from aatpy.ingest.columns import match_field
        self.assertIsNone(match_field(
            "点击菜单进入页面（URL hash 到达预期值），按页面查询条件执行一次查询（必填项取默认值/可用值）"))
        self.assertEqual(match_field("通过标准")["field"], "expected", "短表头照常认")

    def test_note_sheet_is_not_a_case_sheet(self):
        doc = parse_xlsx(_make_xlsx("说明与复用", self._note_sheet_rows()), file="合成.xlsx")
        sheet = doc["sheets"][0]
        self.assertFalse(sheet["ok"], "说明与复用 不该被当用例表")
        self.assertEqual(sheet["cases"], [])
        self.assertIsNone(sheet["headerRow"])
        self.assertTrue(any(w["code"] == "sheet.no-header" for w in sheet["warnings"]))

    def test_header_without_id_or_title_is_skipped(self):
        """表头只有 步骤/预期 没有 用例编号/标题 → 不是用例表（判定要求命中 id 或 title）。"""
        doc = parse_xlsx(_make_xlsx("备注", [["操作步骤", "预期结果"], ["点查询", "看到列表"]]),
                         file="合成.xlsx")
        self.assertFalse(doc["sheets"][0]["ok"])

    def test_real_13_case_workbook_still_parses_13(self):
        """源 xlsx（核对包）经修复后：用例 sheet 13 条；说明与复用 sheet 跳过（若本地有核对包）。"""
        src = REPO / ".cache" / "verify-20261216-2round" / "源用例" / "辅助人管理查询冒烟-测试用例-13条.xlsx"
        if not src.is_file():
            self.skipTest("核对包不在（.cache 不入库）")
        doc = parse_xlsx(src.read_bytes(), file="real.xlsx")
        by = {s["name"]: s for s in doc["sheets"]}
        self.assertEqual(len(by["用例"]["cases"]), 13)
        self.assertFalse(by["说明与复用"]["ok"], "0.9.10 的回归在这份真实表上必须修好")
        self.assertEqual(sum(1 for s in doc["sheets"] if s["ok"]), 1)

    def test_only_sheet_filter(self):
        doc = parse_xlsx(XLSX.read_bytes(), file="cases.xlsx", only_sheet=["订单列表"])
        self.assertEqual([s["name"] for s in doc["sheets"]], ["订单列表"])
        self.assertTrue(doc["sheets"][0]["ok"])
        none = parse_xlsx(XLSX.read_bytes(), file="cases.xlsx", only_sheet=["不存在"])
        self.assertEqual(none["sheets"], [])
        self.assertTrue(any(w["code"] == "sheet.not-found" for w in none["warnings"]))


class IngestSheetFlagTest(unittest.TestCase):
    """0.9.11 R1：`ingest/probe --sheet` 指定只处理哪些 sheet。"""

    def test_ingest_sheet_flag_limits_cases(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = _run_main(["ingest", "--source", str(FIXTURE), "--sheet", "订单列表",
                                        "--cwd", d, "--json"])
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertEqual(payload["totals"]["cases"], 5)
            self.assertEqual(payload["totals"]["caseSheets"], 1)

    def test_probe_sheet_flag(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = _run_main(["ingest", "--source", str(FIXTURE), "--probe",
                                        "--sheet", "订单列表", "--cwd", d, "--json"])
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            f = next(f for f in payload["files"] if f["kind"] == "cases")
            self.assertEqual([s["name"] for s in f["sheets"]], ["订单列表"])

    def test_sheet_flag_without_value_is_usage_error(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = _run_main(["ingest", "--source", str(FIXTURE), "--sheet", "--cwd", d,
                                        "--json"])
            self.assertEqual(code, 2, err)


class UnmappedValuesTest(unittest.TestCase):
    """未识别列的值保真（#92 二-2）：cases[].unmappedValues + probe unmappedSamples。"""

    def test_parsed_cases_keep_unmapped_values_per_row(self):
        parsed = parse_xlsx(_make_xlsx("查询用例", [UNMAPPED_HEADER, *UNMAPPED_ROWS]), file="合成.xlsx")
        sheet = parsed["sheets"][0]
        self.assertTrue(sheet["ok"])
        self.assertEqual(sorted(u["text"] for u in sheet["unmatched"]),
                         ["二级菜单（功能名）", "通过标准"], "两个未识别列都要报")
        cases = {c["id"]: c for c in sheet["cases"]}
        self.assertEqual(cases["TC-01"]["unmappedValues"], {"通过标准": "A1值"})
        self.assertEqual(cases["TC-02"]["unmappedValues"], {"二级菜单（功能名）": "菜单B"})
        self.assertEqual(cases["TC-04"]["unmappedValues"], {"通过标准": "A4值"})
        self.assertEqual(cases["TC-05"]["unmappedValues"], {"通过标准": "A5值", "二级菜单（功能名）": "菜单E"})
        # TC-02 的「通过标准」为空：字典里不出现空单元格
        self.assertNotIn("通过标准", cases["TC-02"]["unmappedValues"])

    def test_no_unmatched_columns_keeps_old_case_shape(self):
        parsed = parse_xlsx(XLSX.read_bytes(), file="cases.xlsx")
        for sheet in parsed["sheets"]:
            for case in sheet["cases"]:
                self.assertNotIn("unmappedValues", case, "fixture 无未识别列，形状不变")

    def test_probe_reports_unmapped_samples_up_to_three(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "查询.xlsx"
            path.write_bytes(_make_xlsx("查询用例", [UNMAPPED_HEADER, *UNMAPPED_ROWS]))
            report = probe(str(path), cwd=d)
        self.assertEqual(len(report["files"]), 1)
        sheet = report["files"][0]["sheets"][0]
        self.assertEqual(set(sheet), PROBE_SHEET_FIELDS)
        self.assertEqual(sheet["unmapped"], ["通过标准", "二级菜单（功能名）"])
        self.assertEqual(sheet["unmappedSamples"],
                         {"通过标准": ["A1值", "A3值", "A4值"],
                          "二级菜单（功能名）": ["菜单B", "菜单C", "菜单E"]})

    def test_probe_unmapped_samples_is_empty_dict_without_unmatched(self):
        report = probe(str(FIXTURE), cwd=str(REPO))
        cases_file = next(f for f in report["files"] if f["kind"] == "cases")
        for sheet in cases_file["sheets"]:
            self.assertIn("unmappedSamples", sheet)
            self.assertEqual(sheet["unmappedSamples"], {})

    def test_ingest_carries_unmapped_values_and_keeps_shape(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "查询.xlsx"
            path.write_bytes(_make_xlsx("查询用例", [UNMAPPED_HEADER, *UNMAPPED_ROWS]))
            result = ingest(str(path), cwd=d)
            self.assertEqual(result["totals"]["files"], 1)
            self.assertEqual(result["totals"]["cases"], 5)
            cases = json.loads((Path(d) / ".aat" / "sources" / "cases.json").read_text(encoding="utf-8"))
            self.assertEqual(len(cases["cases"]), 5)
            self.assertEqual(cases["sheets"][0]["unmapped"], ["通过标准", "二级菜单（功能名）"])
            by_id = {c["id"]: c for c in cases["cases"]}
            self.assertEqual(by_id["TC-01"]["unmappedValues"], {"通过标准": "A1值"})
            self.assertEqual(by_id["TC-05"]["unmappedValues"],
                             {"通过标准": "A5值", "二级菜单（功能名）": "菜单E"})
            for case in cases["cases"]:
                self.assertTrue(case["sourceSheet"] and case["key"])

    def test_single_file_probe_and_ingest_only_touch_that_file(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            src.mkdir()
            target = src / "one.xlsx"
            target.write_bytes(_make_xlsx("查询用例", [UNMAPPED_HEADER, *UNMAPPED_ROWS]))
            shutil.copy(XLSX, src / "two.xlsx")
            self.assertEqual(len(probe(str(src), cwd=d)["files"]), 2, "目录模式会扫两个文件")

            code, out, err = _run_main(["ingest", "--source", str(target), "--probe", "--cwd", d, "--json"])
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertEqual(payload["probe"], True)
            self.assertEqual(len(payload["files"]), 1)
            self.assertTrue(payload["files"][0]["path"].endswith("one.xlsx"))

            code, out, err = _run_main(["ingest", "--source", str(target), "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertEqual(payload["totals"]["files"], 1)
            self.assertEqual(payload["totals"]["cases"], 5)
            index = json.loads((Path(d) / ".aat" / "sources" / "index.json").read_text(encoding="utf-8"))
            self.assertEqual([Path(i["path"]).name for i in index["inputs"]], ["one.xlsx"],
                             "单文件模式不处理兄弟文件")

    def test_file_flag_is_rejected_and_documented_alternative_is_source(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = _run_main(["ingest", "--file", str(XLSX), "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.unknown-flag")
            self.assertIn("--source", err, "未知参数 fix 要提示用 --source")
            self.assertIn("--file", err)


class IngestStaleTest(unittest.TestCase):
    """#168 C1：ingest 旧 index vs 当前磁盘源文件 → 非阻断过期提示 + staleInputs。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "cases").mkdir()
        self.xlsx = self.root / "cases" / "采购订单.xlsx"
        shutil.copy(XLSX, self.xlsx)

    def tearDown(self):
        self.tmp.cleanup()

    def bump_xlsx(self, path=None, token="v2"):
        """改 xlsx zip 内容（新增一个无害成员）→ 文件 sha 变，仍是合法 xlsx。"""
        path = Path(path or self.xlsx)
        with zipfile.ZipFile(path) as zf:
            entries = {name: zf.read(name) for name in zf.namelist()}
        entries[f"xl/aat-changed-{token}.txt"] = f"changed-{token}".encode("utf-8")
        path.write_bytes(_zip_bytes(entries))

    def ingest(self, *extra, cwd=None):
        return _run_main(["ingest", "--source", "cases", "--cwd", str(cwd or self.root),
                          *extra])

    def test_ingest_warns_when_excel_changed_since_last_ingest(self):
        import hashlib
        code, out, err = self.ingest("--json", "--no-log")
        self.assertEqual(code, 0, err)
        first = json.loads(out)
        self.assertNotIn("staleInputs", first, "首次 ingest 无旧 index → 不提示")
        self.assertNotIn("Excel 已变更", err)
        index_path = self.root / ".aat" / "sources" / "index.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        rel = index["inputs"][0]["path"]
        self.assertEqual(rel, "cases/采购订单.xlsx")
        old_sha = index["inputs"][0]["sha256"]
        self.bump_xlsx(token="v2")
        new_sha = hashlib.sha256(self.xlsx.read_bytes()).hexdigest()
        self.assertNotEqual(old_sha, new_sha)
        # 改 xlsx 后再 ingest：stderr/JSON staleInputs 都提示，exit 0
        code, out, err = self.ingest("--json", "--no-log")
        self.assertEqual(code, 0, err)
        self.assertIn("Excel 已变更", err)
        self.assertIn("重新 ingest", err)
        self.assertIn(rel, err)
        payload = json.loads(out)
        self.assertEqual(payload["staleInputs"], [rel])
        index2 = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertEqual(index2["inputs"][0]["sha256"], new_sha, "本次 ingest 已刷新为新 sha")
        # 未再改 → 幂等：不再提示
        code, out, err = self.ingest("--json", "--no-log")
        self.assertEqual(code, 0, err)
        self.assertNotIn("staleInputs", json.loads(out))
        self.assertNotIn("Excel 已变更", err)
        # 文本 render 也带提示（再改一次）
        self.bump_xlsx(token="v3")
        code, text, err = self.ingest("--no-log")
        self.assertEqual(code, 0, err)
        self.assertIn("Excel 已变更", text)
        self.assertIn("过期提示：", text)
        self.assertIn("本次 ingest 已按最新文件刷新", text)

    def test_ingest_stale_resolves_dotdot_input_paths(self):
        proj = self.root / "proj"
        proj.mkdir()
        src = self.root / "cases-out"
        src.mkdir()
        xlsx = src / "订单.xlsx"
        shutil.copy(XLSX, xlsx)
        code, out, err = _run_main(["ingest", "--source", "../cases-out", "--cwd", str(proj),
                                    "--json", "--no-log"])
        self.assertEqual(code, 0, err)
        index_path = proj / ".aat" / "sources" / "index.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        rel = index["inputs"][0]["path"]
        self.assertEqual(rel, "../cases-out/订单.xlsx")
        self.bump_xlsx(xlsx, token="proj")
        code, out, err = _run_main(["ingest", "--source", "../cases-out", "--cwd", str(proj),
                                    "--json", "--no-log"])
        self.assertEqual(code, 0, err)
        self.assertIn("Excel 已变更", err)
        self.assertEqual(json.loads(out)["staleInputs"], [rel],
                         "../ 形态的 inputs[].path 按项目 root 解析成功")

    def test_ingest_stale_skips_missing_file_and_bad_index(self):
        code, out, err = self.ingest("--json", "--no-log")
        self.assertEqual(code, 0, err)
        index_path = self.root / ".aat" / "sources" / "index.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        # (a) 旧 index 指向不存在的文件（换机器/移走）→ 静默跳过、不误报
        index["inputs"][0]["path"] = "cases/已移走.xlsx"
        index_path.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
        code, out, err = self.ingest("--json", "--no-log")
        self.assertEqual(code, 0, err)
        self.assertNotIn("Excel 已变更", err)
        self.assertNotIn("staleInputs", json.loads(out))
        # (b) 坏 JSON / inputs 非 list / 项缺字段 → 静默跳过，ingest 照常
        for raw in ("{bad", json.dumps({"inputs": "nope"}),
                    json.dumps({"inputs": [{"path": "cases/采购订单.xlsx"}]})):
            with self.subTest(raw=raw):
                index_path.write_text(raw, encoding="utf-8")
                code, out, err = self.ingest("--json", "--no-log")
                self.assertEqual(code, 0, err)
                self.assertNotIn("Excel 已变更", err)
                self.assertNotIn("staleInputs", json.loads(out))
                self.assertEqual(set(json.loads(index_path.read_text(encoding="utf-8"))),
                                 INDEX_DOC_FIELDS)

    def test_ingest_stale_nonblocking_and_shape(self):
        code, out, err = self.ingest("--json", "--no-log")
        self.assertEqual(code, 0, err)
        first_payload = json.loads(out)
        self.bump_xlsx(token="shape")
        code, out, err = self.ingest("--json", "--no-log")
        self.assertEqual(code, 0, "stale 绝不阻断 ingest")
        payload = json.loads(out)
        self.assertEqual(payload["staleInputs"], ["cases/采购订单.xlsx"])
        self.assertEqual(payload["warnings"], first_payload["warnings"], "解析警告列表形状不变")
        index = json.loads((self.root / ".aat" / "sources" / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(set(index), INDEX_DOC_FIELDS)
        for item in index["inputs"]:
            self.assertEqual(set(item), {"path", "bytes", "sha256", "mtime", "kind"})
        # --probe 不检测、不提示、不落盘
        self.bump_xlsx(token="probe")
        before = (self.root / ".aat" / "sources" / "index.json").read_bytes()
        code, out, err = _run_main(["ingest", "--source", "cases", "--probe", "--cwd", str(self.root),
                                    "--json", "--no-log"])
        self.assertEqual(code, 0, err)
        self.assertNotIn("Excel 已变更", err)
        self.assertNotIn("staleInputs", json.loads(out))
        self.assertEqual((self.root / ".aat" / "sources" / "index.json").read_bytes(), before,
                         "probe 不落盘、不刷新 index")




if __name__ == "__main__":
    unittest.main()
