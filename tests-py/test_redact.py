"""凭据脱敏：证据端、报告复制、审计日志共用一套规则（标准库 unittest）。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from aatpy.core import redact as core_redact
from aatpy.core.audit import create_logger
from aatpy.templates import evidence as tpl

ROOT = Path(__file__).resolve().parents[1]
DIRTY_URL = "https://alice:S3cretPwd@h.example.com/api/order?token=SECRET&phone=13800138000&page=2"
EXPECTED = "https://h.example.com/api/order?token=***&phone=13800138000&page=2"


class UrlTest(unittest.TestCase):
    def test_userinfo_and_sensitive_params_removed(self):
        out = core_redact.redact_url(DIRTY_URL)
        self.assertEqual(out, EXPECTED)
        self.assertNotIn("alice", out)
        self.assertNotIn("S3cretPwd", out)
        self.assertNotIn("SECRET", out)

    def test_path_is_not_redacted(self):
        self.assertEqual(core_redact.redact_url("https://u:p@h/a/b/c?token=x"),
                         "https://h/a/b/c?token=***")
        self.assertEqual(core_redact.redact_url("/api/x?token=SECRET&phone=1"),
                         "/api/x?token=***&phone=1")

    def test_credential_key_fields_are_blanked(self):
        rec = core_redact.redact_record({"password": "pw", "sessionid": "sid", "phone": "13800138000"})
        self.assertEqual(rec, {"password": "***", "sessionid": "***", "phone": "13800138000"})

    def test_template_uses_same_rule(self):
        for url in (DIRTY_URL, "https://u:p@h/x", "https://h/a?key=k&ok=1",
                    "https://h/a?access_token=abc&pwd=x", "http://[::1/x",
                    "/api/x?token=SECRET&phone=1"):
            self.assertEqual(tpl.redact_url(url), core_redact.redact_url(url), url)


class EvidenceCollectorTest(unittest.TestCase):
    class _Page:
        def on(self, *args):
            pass

    class _Req:
        resource_type = "xhr"
        method = "GET"
        url = DIRTY_URL

    class _Msg:
        type = "error"
        text = "request failed: " + DIRTY_URL

    def test_events_jsonl_has_no_credentials(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("AAT_EVIDENCE_DIR")
            os.environ["AAT_EVIDENCE_DIR"] = d
            try:
                collector = tpl._Collector(self._Page())
                collector._on_request(self._Req())
                collector._on_console(self._Msg())
                collector.write("CASE-01")
            finally:
                if old is None:
                    os.environ.pop("AAT_EVIDENCE_DIR", None)
                else:
                    os.environ["AAT_EVIDENCE_DIR"] = old

            text = (Path(d) / "CASE-01.jsonl").read_text(encoding="utf-8")
            self.assertIn("token=***", text)
            self.assertIn("phone=13800138000", text)  # 非凭据参数不误伤
            self.assertNotIn("SECRET", text)
            self.assertNotIn("alice:S3cretPwd", text)


class ReportCopyTest(unittest.TestCase):
    def test_old_dirty_events_are_redacted_before_copy(self):
        run_id = "20261211-120000-abcd"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run_dir = root / ".aat" / "runs" / run_id
            (run_dir / "events").mkdir(parents=True)
            dirty = {"schemaVersion": 1, "kind": "request", "url": DIRTY_URL,
                     "text": "console: " + DIRTY_URL}
            (run_dir / "events" / "CASE-01.jsonl").write_text(
                json.dumps(dirty, ensure_ascii=False) + "\n", encoding="utf-8")
            (run_dir / "results.json").write_text(json.dumps({
                "schemaVersion": 1, "runId": run_id, "startedAt": "2026-12-11T12:00:00+08:00",
                "fingerprint": {"os": "darwin-arm64"},
                "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0},
                "cases": [{"id": "CASE-01", "status": "passed"}],
            }), encoding="utf-8")

            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--json"],
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})
            self.assertEqual(r.returncode, 0, r.stderr)
            copied = (root / "test-report" / "evidence" / "events" / "CASE-01.jsonl").read_text(encoding="utf-8")
            self.assertIn("token=***", copied)
            self.assertNotIn("SECRET", copied)
            self.assertNotIn("alice:S3cretPwd", copied)
            self.assertIn("phone=13800138000", copied)


class DefaultLogTest(unittest.TestCase):
    def test_credentials_redacted_without_redact_logs(self):
        with tempfile.TemporaryDirectory() as d:
            logger = create_logger(d, "recon", ["recon", "--url", DIRTY_URL])
            logger.event("probe", {"url": DIRTY_URL, "password": "pw123", "phone": "13800138000"})
            logger.end(0)
            text = next((Path(d) / ".aat" / "logs").glob("*.jsonl")).read_text(encoding="utf-8")
            self.assertNotIn("alice:S3cretPwd", text)
            self.assertNotIn("SECRET", text)
            self.assertNotIn("pw123", text)
            self.assertIn("token=***", text)
            self.assertIn("phone=13800138000", text)  # DECISION-003：其余业务数据保持原样
            self.assertFalse(json.loads(text.splitlines()[0])["redacted"])


if __name__ == "__main__":
    unittest.main()


class ScrubTest(unittest.TestCase):
    """R1/R2：外部 CLI 错误文本回显 run-code JS 时，已知敏感值先清洗再落盘/输出。"""

    def test_scrub_text_raw_escaped_and_url(self):
        value = 'Leak"Me\\42'
        escaped = json.dumps(value, ensure_ascii=False)[1:-1]
        ascii_escaped = json.dumps(value, ensure_ascii=True)[1:-1]
        raw = f'Error: fill failed: page.locator("#p").fill("{escaped}") at https://u:p@h/x?token=TOK'
        out = core_redact.scrub_text(raw, [value])
        self.assertNotIn("Leak", out)
        self.assertNotIn(escaped, out)
        self.assertNotIn(ascii_escaped, out)
        self.assertIn("***", out)
        self.assertIn("at https://h/x?token=***", out, "URL 里的凭据也一并洗掉")
        self.assertIn("fill failed", out, "非敏感上下文保留")
        self.assertEqual(core_redact.scrub_text("plain text", []), "plain text")
        self.assertEqual(core_redact.scrub_text("plain text", [None, "", 123]), "plain text")

    def test_scrub_text_short_and_cjk_values(self):
        out = core_redact.scrub_text('fill("密码是：中文答案")', ["中文答案"])
        self.assertNotIn("中文答案", out)
        self.assertIn("***", out)
        out = core_redact.scrub_text('fill("abcdef")', ["abc", "abcdef"])
        self.assertEqual(out, 'fill("***")', "长值先替换，避免短值把长值切碎")

    def test_scrub_exception_keeps_contract_and_cleans_message(self):
        from aatpy.core.clidriver import CliError
        from aatpy.core.errors import AatError

        aat_err = AatError("env.cli-timeout", 'CLI 超时：run-code async page => fill("Secret!9")',
                           fix="调大 timeout", detail={"stderr": "echo Secret!9"})
        safe = core_redact.scrub_exception(aat_err, ["Secret!9"])
        self.assertIsInstance(safe, AatError)
        self.assertEqual((safe.code, safe.exit_code, safe.fix), ("env.cli-timeout", 3, "调大 timeout"))
        self.assertNotIn("Secret!9", safe.message)
        self.assertNotIn("Secret!9", json.dumps(safe.detail, ensure_ascii=False))
        self.assertIn("timeout", safe.fix)

        cli_err = CliError('Error: fill failed: fill("Secret!9")')
        safe_cli = core_redact.scrub_exception(cli_err, ["Secret!9"])
        self.assertIsInstance(safe_cli, CliError)
        self.assertNotIn("Secret!9", str(safe_cli))
        self.assertIn("fill failed", str(safe_cli))

        plain = ValueError("boom Secret!9")
        self.assertIs(core_redact.scrub_exception(plain, ["Secret!9"]), plain)
