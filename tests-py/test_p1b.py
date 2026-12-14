"""P1 批次 B：错误路径 / 参数契约 / 静默降级 / 决策脱敏（标准库 unittest）。

每条都断言错误码与退出码，宁可测到"用户看到什么"，不只测内部函数返回值。
"""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aatpy.cli.commands import ingest as ingest_cmd
from aatpy.cli.commands import run as run_cmd
from aatpy.cli.main import main
from aatpy.core.errors import AatError
from aatpy.core.gen import sha256

RUN_ID = "20261214-100000-p1b"
GOOD_TEST = ("from playwright.sync_api import expect\n\n"
             "def test_case_01(page):\n    expect(page.locator('#a')).to_be_visible()\n")


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def write_json(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def run_doc(**over) -> dict:
    doc = {
        "schemaVersion": 1, "runId": RUN_ID, "startedAt": "2026-12-14T10:00:00+08:00", "durationMs": 10,
        "fingerprint": {"os": "darwin-arm64", "browser": "chrome", "runner": "pytest-playwright/1.66"},
        "evidence": {"enabled": True, "source": "runner"},
        "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
        "cases": [{"id": "CASE-01", "title": "可用", "status": "passed", "durationMs": 10}],
    }
    doc.update(over)
    return doc


class DecideInputErrorTest(unittest.TestCase):
    """P1-5：decide 读文件前先 exists()/try json，缺文件与坏 JSON 都是 usage.*。"""

    def test_missing_file_is_usage_bad_file(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_main(["decide", "--kind", "case", "--file", "nope.json",
                                       "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-file")
            self.assertIn("usage.bad-file", err)
            self.assertIn("nope.json", err, "报错要带路径")
            self.assertIn("修复：", err)
            self.assertNotIn("internal.unexpected", err)

    def test_bad_json_is_usage_bad_json(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "bad.json").write_text("{not json", encoding="utf-8")
            code, out, err = run_main(["decide", "--kind", "case", "--file", "bad.json",
                                       "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-json")
            self.assertIn("bad.json", err)
            self.assertIn("第 1 行", err, "坏 JSON 要指到行列")
            self.assertNotIn("internal.unexpected", err)


class ReportRunNotFoundTest(unittest.TestCase):
    """P1-5：report --run 指向不存在的一轮 → content.run-not-found，而不是 FileNotFound。"""

    def test_unknown_run_id_is_content_run_not_found(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_main(["report", "--run", "nope", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.run-not-found")
            self.assertIn("修复：", err)
            self.assertNotIn("internal.unexpected", err)
            self.assertNotIn("FileNotFoundError", err)


class RunFlagTypeTest(unittest.TestCase):
    """P1-5：run 的 --run 拿到布尔（漏写值）→ usage.bad-value，不是 TypeError。"""

    def test_boolean_run_is_usage_bad_value(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_main(["run", "--run", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
            self.assertIn("--run", err)
            self.assertNotIn("internal.unexpected", err)
            self.assertNotIn("TypeError", err)


class IngestSourceBadTest(unittest.TestCase):
    """P1-5：输入源的 ValueError 映射成 content.source-bad（不再落 internal）。"""

    def test_value_error_is_content_source_bad(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "cases"
            source.mkdir()
            with patch.object(ingest_cmd, "run_probe", side_effect=ValueError("目录不存在：/gone")):
                code, out, err = run_main(["ingest", "--source", str(source), "--probe",
                                           "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.source-bad")
            self.assertIn("目录不存在", err)
            self.assertIn("修复：", err)
            self.assertNotIn("internal.unexpected", err)


class IngestNoCasesTest(unittest.TestCase):
    """P1-5：0 条用例 exit 1 时 stderr 要有 content.no-cases + 可执行 fix。"""

    def test_zero_cases_explains_how_to_fix(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "empty"
            source.mkdir()
            code, out, err = run_main(["ingest", "--source", str(source), "--cwd", d,
                                       "--no-log", "--json"])
            self.assertEqual(code, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.no-cases")
            self.assertIn("content.no-cases", err)
            self.assertIn("表头", err)
            self.assertIn("同义词", err)
            self.assertIn(".xls", err, "旧格式也要提")
            self.assertIn("修复：", err)


class VerifyNotGeneratedTest(unittest.TestCase):
    """P1-5：没有/空 gen.json → content.not-generated，不再 checked:0 假绿。"""

    def test_missing_manifest_is_content_not_generated(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_main(["verify", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.not-generated")
            self.assertIn("aatpy gen", err, "fix 要指向 gen")
            self.assertNotIn("internal.unexpected", err)

    def test_empty_manifest_is_content_not_generated(self):
        with tempfile.TemporaryDirectory() as d:
            write_json(Path(d) / ".aat" / "gen.json", {"schemaVersion": 1, "files": []})
            code, out, err = run_main(["verify", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.not-generated")


class ReportOutDirTest(unittest.TestCase):
    """P1-5：自定义 report.outDir 时返回的 path 必须按实际目录算。"""

    def test_custom_out_dir_path_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run_dir = root / ".aat" / "runs" / RUN_ID
            write_json(run_dir / "results.json", run_doc())
            write_json(root / ".aat" / "config.json", {"report": {"outDir": "custom-report"}})

            code, out, err = run_main(["report", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertEqual(data["path"], "custom-report/summary.md")
            self.assertTrue((root / "custom-report" / "summary.md").exists())


if __name__ == "__main__":
    unittest.main()
