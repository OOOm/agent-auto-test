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
PROBE_SHEET_FIELDS = {"name", "ok", "headerRow", "rowCount", "fields", "unmapped"}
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


if __name__ == "__main__":
    unittest.main()
