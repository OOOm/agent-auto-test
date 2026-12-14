"""P1 批次 B：错误路径 / 参数契约 / 静默降级 / 决策脱敏（标准库 unittest）。

每条都断言错误码与退出码，宁可测到"用户看到什么"，不只测内部函数返回值。
"""
import hashlib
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


class UnknownFlagTest(unittest.TestCase):
    """P1-8：参数白名单之外一律 usage.unknown-flag，不再静默忽略。"""

    def test_unknown_flags_are_rejected(self):
        cases = [
            (["run", "--case", "CASE-02"], "--case"),
            (["run", "--repeat", "3"], "--repeat"),
            (["plan", "lint", "--typo"], "--typo"),
            (["verify", "--dir", "tests"], "--dir"),
            (["gen", "--out", "x"], "--out"),
            (["report", "--workers", "4"], "--workers"),
            (["plan", "lint", "-x"], "-x"),
        ]
        for argv, needle in cases:
            with self.subTest(argv=argv), tempfile.TemporaryDirectory() as d:
                code, out, err = run_main([*argv, "--cwd", d, "--no-log", "--json"])
                self.assertEqual(code, 2, f"{argv}: {err}")
                self.assertEqual(json.loads(out)["error"]["code"], "usage.unknown-flag", argv)
                self.assertIn("未知参数", err)
                self.assertIn(needle, err, "报错要点名是哪个参数")
                self.assertIn("修复：", err, "fix 要列出可用参数")

    def test_known_flags_still_work(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_main(["version", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 0, err)
            self.assertIn("version", json.loads(out))


class TracingCompatTest(unittest.TestCase):
    """P1-8：统一读 runner.options.tracing；旧键 trace 仍生效但提示迁移。"""

    def _run(self, options):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            write_json(root / ".aat" / "config.json",
                       {"runner": {"kind": "pytest", "options": options},
                        "browser": {"driver": "pytest"}})
            seen = {}

            def fake(cmd, **kwargs):
                seen["cmd"] = cmd
                arg = next(a for a in cmd if a.startswith("--json-report-file="))
                Path(arg.split("=", 1)[1]).write_text(json.dumps({"tests": []}), encoding="utf-8")
                return _Proc(5, "no tests ran")

            err = io.StringIO()
            with redirect_stderr(err), patch.object(run_cmd.subprocess, "run", side_effect=fake):
                with self.assertRaises(AatError):
                    run_cmd.run({"root": root, "flags": {}, "sub": None, "positional": [], "command": "run"})
            return seen["cmd"], err.getvalue()

    def test_tracing_key_is_used_without_warning(self):
        cmd, err = self._run({"tracing": "on"})
        self.assertIn("--tracing=on", cmd)
        self.assertNotIn("warning", err)

    def test_legacy_trace_key_works_with_deprecation_warning(self):
        cmd, err = self._run({"trace": "retain-on-failure"})
        self.assertIn("--tracing=retain-on-failure", cmd)
        self.assertIn("warning", err)
        self.assertIn("runner.options.tracing", err, "提示要写清新的键名")


class ForbidPatternsTest(unittest.TestCase):
    """P1-8：guards.forbidPatterns 必须真的接进 verify。"""

    def test_config_patterns_are_enforced(self):
        body = GOOD_TEST + "    page.waitForTimeout(3000)\n"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / "tests/a.py").write_text(body, encoding="utf-8")
            write_json(root / ".aat" / "gen.json",
                       {"schemaVersion": 1, "files": [{"path": "tests/a.py", "sha256": sha256(body)}]})

            # 没配置时不该报（内置词表只有下划线版）
            plain = run_main(["verify", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(plain[0], 0, plain[2])

            write_json(root / ".aat" / "config.json", {"guards": {"forbidPatterns": ["waitForTimeout"]}})
            code, out, err = run_main(["verify", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 1, err)
            hits = [v for v in json.loads(out)["violations"] if "waitForTimeout" in v["message"]]
            self.assertEqual(len(hits), 1, json.loads(out)["violations"])
            self.assertEqual(hits[0]["rule"], "spec.forbidden")
            self.assertIn("forbidPatterns", hits[0]["fixHint"])


class _Proc:
    def __init__(self, rc, stderr=""):
        self.returncode = rc
        self.stdout = ""
        self.stderr = stderr


class ConfigBadTest(unittest.TestCase):
    """P1-11：坏 .aat/config.json 不再静默用默认值继续跑。"""

    def test_main_reports_config_bad(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".aat").mkdir()
            (Path(d) / ".aat/config.json").write_text("{bad json", encoding="utf-8")
            code, out, err = run_main(["version", "--cwd", d, "--json"])
            self.assertEqual(code, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.config-bad")
            self.assertIn(".aat/config.json", err, "报错要带文件路径")
            self.assertIn("第 1 行", err)
            self.assertIn("修复：", err)
            self.assertNotIn("internal.unexpected", err)

    def test_command_does_not_fall_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_json(root / "plan.json", {"schemaVersion": 1, "feature": "f", "cases": []})
            (root / ".aat").mkdir()
            (root / ".aat/config.json").write_text("{bad json", encoding="utf-8")
            code, out, err = run_main(["plan", "lint", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.config-bad")

    def test_non_object_config_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".aat").mkdir()
            (Path(d) / ".aat/config.json").write_text("[]", encoding="utf-8")
            code, _, err = run_main(["version", "--cwd", d, "--json"])
            self.assertEqual(code, 1, err)
            self.assertIn("content.config-bad", err)


class FactsBadTest(unittest.TestCase):
    """P1-11：坏事实卡不再静默 skip，报 content.facts-bad 并列出文件。"""

    def test_bad_facts_json_is_listed(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_json(root / "plan.json", {"schemaVersion": 1, "feature": "f", "cases": []})
            (root / ".aat/facts").mkdir(parents=True)
            (root / ".aat/facts/bad.json").write_text("{oops", encoding="utf-8")
            code, out, err = run_main(["plan", "lint", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.facts-bad")
            self.assertIn("bad.json", err)
            self.assertIn("修复：", err)
            self.assertNotIn("internal.unexpected", err)


class AnnotateWarningTest(unittest.TestCase):
    """P1-11：标注图渲染失败不阻断，但必须在 stderr 留一行 warning。"""

    def _project(self, d):
        root = Path(d)
        write_json(root / "plan.draft.json", {
            "schemaVersion": 1, "feature": "演示",
            "notCovered": [{"what": "TODO", "reason": "草稿"}],
            "cases": [{"id": "CASE-01", "title": "审批", "priority": "P0", "category": "flow",
                       "steps": [], "assert": {"type": "visible"}, "sourceKey": "订单列表#1",
                       "draft": True}],
        })
        write_json(root / ".aat/sources/cases.json", {"cases": [{
            "key": "订单列表#1", "title": "审批", "module": "订单列表", "priority": "P0",
            "steps": ["点击「已审批」"], "expected": "",
        }]})
        write_json(root / ".aat/facts/index.json", {
            "page": "index", "url": "http://x/", "screenshot": ".aat/facts/index.png",
            "anchors": [
                {"id": "anchor-index-1", "name": "已审批", "role": "button", "rect": {"x": 1, "y": 2, "w": 3, "h": 4}},
                {"id": "anchor-index-2", "name": "已审批", "role": "button", "rect": {"x": 5, "y": 6, "w": 7, "h": 8}},
            ],
        })
        (root / ".aat/facts/index.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        return root

    def test_render_failure_warns_but_does_not_block(self):
        with tempfile.TemporaryDirectory() as d:
            self._project(d)
            with patch("aatpy.core.annotate.render", return_value=False):
                code, out, stderr = run_main(["plan", "fill", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 0, stderr)
            self.assertIn("warning", stderr)
            self.assertIn("不阻断", stderr)
            questions = json.loads(out)["questions"]
            self.assertTrue(any(q.get("candidates") for q in questions), "要有可问的候选")
            self.assertFalse(any(q.get("screenshot") for q in questions), "渲染失败不该有 screenshot")

    def test_render_success_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            self._project(d)
            with patch("aatpy.core.annotate.render", return_value=True):
                code, out, stderr = run_main(["plan", "fill", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 0, stderr)
            self.assertNotIn("warning", stderr)
            with_cand = [q for q in json.loads(out)["questions"] if q.get("candidates")]
            self.assertTrue(with_cand and with_cand[0].get("screenshot"))


class DecideRedactTest(unittest.TestCase):
    """P1-12：decide 的 payload/rationale 落盘与 --json 回显复用 core/redact。"""

    DIRTY = "https://alice:S3cretPwd@h.example.com/api/order?token=TOK987&phone=13800138000"

    def test_payload_and_rationale_are_redacted(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            payload = {
                "caseId": "CASE-01",
                "account": "test01",
                "password": "Passw0rd!",
                "token": "TOK987",
                "secret": "S3cretPwd",
                "url": self.DIRTY,
                "note": f"回调失败：{self.DIRTY}",
                "rationale": f"登录后 {self.DIRTY} 返回 500，手工复现同样失败，属于产品缺陷。",
            }
            write_json(root / "decision.json", payload)

            code, out, err = run_main(["decide", "--kind", "case", "--file", "decision.json",
                                       "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            p = data["payload"]
            self.assertEqual((p["password"], p["token"], p["secret"]), ("***", "***", "***"))
            self.assertIn("token=***", p["url"])
            self.assertNotIn("alice", p["url"])
            self.assertNotIn("S3cretPwd", p["url"])
            self.assertIn("phone=13800138000", p["url"], "非凭据参数不误伤（DECISION-003）")
            self.assertEqual(p["account"], "test01", "业务字段保持原样")
            self.assertIn("token=***", data["rationale"])
            for secret in ("S3cretPwd", "TOK987", "Passw0rd!"):
                self.assertNotIn(secret, out, f"--json 回显里不该有 {secret}")
                self.assertNotIn(secret, err)

            stored_path = root / data["path"]
            stored_text = stored_path.read_text(encoding="utf-8")
            for secret in ("S3cretPwd", "TOK987", "Passw0rd!"):
                self.assertNotIn(secret, stored_text, f"落盘文件里不该有 {secret}")
            stored = json.loads(stored_text)
            self.assertIn("token=***", stored["rationale"])
            expected_hash = "sha256:" + hashlib.sha256(
                json.dumps(stored["payload"], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            self.assertEqual(stored["inputsHash"], expected_hash,
                             "inputsHash 必须是脱敏后内容的 hash（否则与落盘内容对不上）")


class ParameterSurfaceTest(unittest.TestCase):
    """T11：参数面收紧与 --help 行为（v0.9.0）。"""

    def test_smoke_rejects_removed_session_and_report_flags(self):
        with tempfile.TemporaryDirectory() as d:
            for argv, flag in (
                (["smoke", "--session", "login"], "--session"),
                (["smoke", "--report"], "--report"),
            ):
                with self.subTest(flag=flag):
                    code, out, err = run_main([*argv, "--cwd", d, "--no-log", "--json"])
                    self.assertEqual(code, 2, err)
                    data = json.loads(out)
                    self.assertEqual(data["error"]["code"], "usage.unknown-flag")
                    self.assertIn(flag, err)
                    self.assertIn("--pages", err, "fix 要列出 smoke 真正接受的参数")
                    self.assertIn("--from-facts", err)
                    self.assertNotIn("--report", err.split("只接受：")[-1])
                    self.assertNotIn("--session", err.split("只接受：")[-1])

    def test_help_with_command_prints_usage_and_does_not_execute(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_main(["plan", "--help", "--cwd", d])
            self.assertEqual(code, 0, err)
            self.assertIn("plan", out)
            self.assertIn("用法：", out)
            self.assertFalse((Path(d) / ".aat" / "logs").exists(), "--help 不执行命令、不建日志")
            self.assertFalse((Path(d) / "plan.json").exists())
            # 同一目录不带 --help 时确实会执行（没有 plan → 报错），反证上面的 0 不是"没跑"
            code, out, err = run_main(["plan", "lint", "--cwd", d, "--no-log"])
            self.assertEqual(code, 1)
            self.assertIn("content.plan-missing", err)

    def test_help_without_command_and_no_args(self):
        code, out, err = run_main(["--help"])
        self.assertEqual(code, 0)
        self.assertIn("aatpy", out)
        for cmd in ("do", "login", "smoke", "status", "log"):
            self.assertIn(cmd, out)
        code, out, err = run_main([])
        self.assertEqual(code, 2)
        self.assertIn("用法：", out)

    def test_log_session_flag_is_accepted(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_main(["log", "--session", "login", "list", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["runs"], [])

    def test_do_bad_session_value_is_usage(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_main(["do", "attach", "--session", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
