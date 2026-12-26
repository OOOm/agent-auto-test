"""凭据脱敏：证据端、报告复制、审计日志共用一套规则（标准库 unittest）。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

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
                    "/api/x?token=SECRET&phone=1",
                    "https://h/#/home?token=FRAG&phone=13800138000",
                    "https://h/#access_token=FRAG&token_type=bearer",
                    "https://h/#/login", "https://h/path#section"):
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

    def test_fragment_credentials_redacted_in_events(self):
        """R8：hash 路由/ fragment 里的 token 也不进事件流（但路由与 phone 保留）。"""
        class FragReq:
            resource_type = "xhr"
            method = "GET"
            url = "https://site.example/#/home?token=FRAGTOK123&phone=13800138000"

        class FragMsg:
            type = "error"
            text = "failed at https://site.example/#/home?token=FRAGTOK123&phone=13800138000"

        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("AAT_EVIDENCE_DIR")
            os.environ["AAT_EVIDENCE_DIR"] = d
            try:
                collector = tpl._Collector(self._Page())
                collector._on_request(FragReq())
                collector._on_console(FragMsg())
                collector.write("CASE-01")
            finally:
                if old is None:
                    os.environ.pop("AAT_EVIDENCE_DIR", None)
                else:
                    os.environ["AAT_EVIDENCE_DIR"] = old
            text = (Path(d) / "CASE-01.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("FRAGTOK123", text)
        self.assertIn("#/home?token=***", text)
        self.assertIn("phone=13800138000", text)


class FragmentUrlTest(unittest.TestCase):
    """R8：hash 路由 / fragment 里的敏感 query 键也按同一词表打码。"""

    def test_hash_route_query_redacted(self):
        self.assertEqual(
            core_redact.redact_url("https://site.example/#/home?token=TOK&phone=13800138000"),
            "https://site.example/#/home?token=***&phone=13800138000")
        self.assertEqual(
            core_redact.redact_url("https://site.example/path#access_token=TOK&token_type=bearer"),
            "https://site.example/path#access_token=***&token_type=bearer")
        self.assertEqual(
            core_redact.redact_url("https://u:p@site.example/#/home?token=TOK&x=1"),
            "https://site.example/#/home?token=***&x=1")

    def test_plain_fragments_are_preserved(self):
        self.assertEqual(core_redact.redact_url("https://site.example/#/login"),
                         "https://site.example/#/login")
        self.assertEqual(core_redact.redact_url("https://site.example/path#section"),
                         "https://site.example/path#section")
        self.assertEqual(core_redact.redact_url("https://site.example/#/home?phone=13800138000"),
                         "https://site.example/#/home?phone=13800138000")

    def test_redact_text_handles_fragment_url(self):
        out = core_redact.redact_text(
            "redirect https://site.example/#/home?token=FRAGTOK&phone=1 failed")
        self.assertNotIn("FRAGTOK", out)
        self.assertIn("https://site.example/#/home?token=***&phone=1", out)


class UrlSecretsTest(unittest.TestCase):
    """R7：从 URL 提取无 scheme 也会被回显的凭据片段（userinfo/query/fragment）。"""

    def test_userinfo_and_query_values_collected(self):
        url = "https://alice:secret@fake.example/?token=TOK&x=1&phone=13800138000"
        got = core_redact.url_secrets(url)
        self.assertIn("alice", got)
        self.assertIn("secret", got)
        self.assertIn("TOK", got)
        self.assertIn("secret@fake.example", got, "InvalidURL 会把 pass@host 当 port 片段回显")
        self.assertIn("alice:secret@fake.example", got)
        self.assertNotIn("13800138000", got, "非凭据参数 phone 不收集")
        self.assertEqual(got, sorted(got, key=len, reverse=True))
        msg = core_redact.scrub_text("connect failed for " + url, got)
        self.assertIn("https://fake.example/?token=***&x=1&phone=13800138000", msg)
        self.assertNotIn("secret@fake.example", msg)

    def test_percent_encoded_and_fragment_values(self):
        got = core_redact.url_secrets("https://u:p%40ss@h.example/?token=a%20b&phone=1")
        self.assertIn("p%40ss", got)
        self.assertIn("p@ss", got)
        self.assertIn("a b", got)
        self.assertIn("a%20b", got)
        frag = core_redact.url_secrets("https://site.example/#/home?token=FRAGTOK&phone=111")
        self.assertEqual(frag, ["FRAGTOK"])
        acc = core_redact.url_secrets("https://site.example/#access_token=ACC123&token_type=bearer")
        self.assertEqual(acc, ["ACC123"], "token_type 不是凭据参数")
        self.assertEqual(core_redact.url_secrets("https://site.example/#/login"), [])
        self.assertEqual(core_redact.url_secrets("https://site.example/order/list?phone=138"), [])
        self.assertEqual(core_redact.url_secrets(""), [])

    def test_scrub_text_scheme_less_fragments_and_host_preserved(self):
        values = core_redact.url_secrets(
            "https://alice:secret@fake.example/login?token=TOK&x=1&phone=13800138000")
        invalid = core_redact.scrub_text(
            "InvalidURL: nonnumeric port: 'secret@fake.example'", values)
        self.assertNotIn("secret@fake.example", invalid)
        self.assertIn("InvalidURL", invalid)
        echo = core_redact.scrub_text("Error: unauthorized token=TOK while phone=13800138000", values)
        self.assertEqual(echo, "Error: unauthorized token=*** while phone=13800138000")
        full = core_redact.scrub_text(
            "Error: open failed for https://alice:secret@fake.example/login?token=TOK&x=1", values)
        self.assertEqual(full, "Error: open failed for https://fake.example/login?token=***&x=1",
                         "完整 URL 保持 host，只脱 userinfo/token（不被组合片段整段吃掉）")

    def test_short_tokens_not_collected(self):
        self.assertEqual(core_redact.url_secrets("https://h/?token=ab"), [])
        self.assertEqual(core_redact.url_secrets(None), [])


class R10ScrubOrderingTest(unittest.TestCase):
    """R10：URL 形态/URL 内的已知敏感值也必须被替换，同时保留 R7 的 host 诊断。"""

    def test_url_shaped_values_replaced_whole(self):
        for secret in ("https://example.com/MyDoSecret99",
                       "https://example.com/reset/SECRETPATH99",
                       "https://u:p@example.com/SECRETPATH99"):
            with self.subTest(secret=secret):
                text = 'Error: fill failed; js=fill("%s")' % secret
                out = core_redact.scrub_text(text, [secret])
                self.assertEqual(out, 'Error: fill failed; js=fill("***")')
                self.assertNotIn("SECRETPATH99", out)
                self.assertNotIn("MyDoSecret99", out)
                self.assertNotIn("u:p@example.com", out)

    def test_url_shaped_value_escaped_and_percent_encoded_echo(self):
        val = 'https://example.com/My"Passw0rd!'
        escaped = json.dumps(val, ensure_ascii=False)[1:-1]
        out = core_redact.scrub_text('Error: js=fill("%s")' % escaped, [val])
        self.assertEqual(out, 'Error: js=fill("***")')
        self.assertNotIn("Passw0rd", out)
        spaces = "https://example.com/My Passw0rd!"
        encoded = quote(spaces, safe="")
        out2 = core_redact.scrub_text('Error: js=fill("%s")' % encoded, [spaces])
        self.assertEqual(out2, 'Error: js=fill("***")')
        self.assertNotIn("Passw0rd", out2)

    def test_known_value_inside_url_path_and_nonsecret_query(self):
        text = ('Error: at https://site.example/reset/SECRETPATH99?q=MyDoSecret99'
                '&phone=13800138000; js=fill("SECRETPATH99")')
        out = core_redact.scrub_text(text, ["SECRETPATH99", "MyDoSecret99"])
        self.assertEqual(out, 'Error: at https://site.example/reset/***?q=***'
                              '&phone=13800138000; js=fill("***")')
        self.assertNotIn("SECRETPATH99", out)
        self.assertNotIn("MyDoSecret99", out)
        self.assertIn("phone=13800138000", out, "非凭据参数保留")

    def test_url_shaped_password_captcha_auth_state_token(self):
        # 密码 / 验证码答案本身是 URL
        for label, secret in [("password", "https://example.com/MyPassw0rd!"),
                              ("captcha", "https://example.com/CaptchaSecret99")]:
            with self.subTest(label=label):
                out = core_redact.scrub_text('Error: js=fill("%s")' % secret, [secret])
                self.assertEqual(out, 'Error: js=fill("***")')
        # auth-state 的 cookie 值是 URL（auth_state_secrets → scrub_text）
        cookie = "https://auth.example/COOKIEURLSECRET"
        values = core_redact.auth_state_secrets({"cookies": [{"value": cookie}]})
        self.assertEqual(values, [cookie])
        out = core_redact.scrub_text("Error: goto failed; cookie=" + cookie, values)
        self.assertEqual(out, "Error: goto failed; cookie=***")
        self.assertNotIn("COOKIEURLSECRET", out)
        # URL 形态的 token 值（url_secrets 从 query 取出）
        token_url = "https://res.example/TOKENVALUE99"
        vals = core_redact.url_secrets("https://site.example/?token=" + token_url)
        self.assertEqual(vals, [token_url])
        out = core_redact.scrub_text("Error: token " + token_url + " failed", vals)
        self.assertEqual(out, "Error: token *** failed")
        self.assertNotIn("TOKENVALUE99", out)

    def test_url_shaped_value_inside_another_url(self):
        inner = "https://u:p@example.com/SECRETPATH99"
        text = "Error: https://site.example/?next=" + inner + "&phone=1"
        out = core_redact.scrub_text(text, [inner])
        self.assertEqual(out, "Error: https://site.example/?next=***&phone=1")
        self.assertNotIn("SECRETPATH99", out)
        self.assertNotIn("u:p@example.com", out)

    def test_r7_host_diagnostics_preserved_with_url_shaped_secret(self):
        url = "https://alice:secret@fake.example/login?token=TOK&x=1&phone=13800138000"
        vals = core_redact.url_secrets(url) + ["https://example.com/MyPassw0rd!"]
        text = ("Error: open failed for " + url +
                '; js=fill("https://example.com/MyPassw0rd!")')
        out = core_redact.scrub_text(text, vals)
        self.assertIn("Error: open failed for https://fake.example/login?token=***&x=1", out)
        self.assertIn('js=fill("***")', out)
        self.assertNotIn("alice", out)
        self.assertNotIn("secret", out)
        self.assertNotIn("TOK", out)
        self.assertNotIn("MyPassw0rd", out)
        self.assertIn("phone=13800138000", out)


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
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(r.returncode, 0, r.stderr)
            copied = (root / "test-report" / "evidence" / "events" / "CASE-01.jsonl").read_text(encoding="utf-8")
            self.assertIn("token=***", copied)
            self.assertNotIn("SECRET", copied)
            self.assertNotIn("alice:S3cretPwd", copied)
            self.assertIn("phone=13800138000", copied)


    def test_report_scrubs_base_url_secrets_in_summary_and_html(self):
        """R7 扫尾：report 写 summary.md / report.html 前按 baseUrl 凭据再洗一遍（含 case title/error）。"""
        run_id = "20261214-120000-urls"
        base = "https://alice:secret@fake.example/?token=TOK&phone=13800138000"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            (root / ".aat" / "config.json").write_text(json.dumps({"baseUrl": base}), encoding="utf-8")
            run_dir = root / ".aat" / "runs" / run_id
            (run_dir / "events").mkdir(parents=True)
            (run_dir / "events" / "CASE-01.jsonl").write_text(json.dumps({
                "schemaVersion": 1, "kind": "console",
                "text": "failed at secret@fake.example token=TOK phone=13800138000",
            }, ensure_ascii=False) + "\n", encoding="utf-8")
            (run_dir / "results.json").write_text(json.dumps({
                "schemaVersion": 1, "runId": run_id, "startedAt": "2026-12-14T12:00:00+08:00",
                "fingerprint": {"os": "darwin-arm64"},
                "summary": {"total": 1, "passed": 0, "failed": 1, "skipped": 0},
                "cases": [{
                    "id": "CASE-01",
                    "title": "打开 https://alice:secret@fake.example/x?token=TOK&phone=13800138000",
                    "status": "failed",
                    "error": {"message": "boom https://alice:secret@fake.example/x?token=TOK&phone=13800138000"},
                }],
            }), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--html", "--json"],
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(r.returncode, 0, r.stderr)
            summary = (root / "test-report" / "summary.md").read_text(encoding="utf-8")
            html = (root / "test-report" / "report.html").read_text(encoding="utf-8")
            events = (root / "test-report" / "evidence" / "events" / "CASE-01.jsonl").read_text(encoding="utf-8")
        for text in (summary, html, events):
            for bad in ("alice", "secret", "TOK", "secret@fake.example"):
                self.assertNotIn(bad, text)
            self.assertIn("token=***", text)
            self.assertIn("phone=13800138000", text)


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


class AuthStateSecretsTest(unittest.TestCase):
    """R4：从 auth-state 结构里收齐 cookie/localStorage/sessionStorage 值（含兜底与去重）。"""

    STATE = {
        "cookies": [{"name": "sid", "value": "COOKIE_SECRET_123", "domain": "fake"},
                    {"name": "empty", "value": ""}, {"name": "short", "value": "x"}],
        "origins": [{"origin": "https://fake.example",
                     "localStorage": [{"name": "token", "value": "LS_SECRET_456"}],
                     "sessionStorage": [{"name": "token", "value": "SS_SECRET_789"},
                                        {"name": "dup", "value": "LS_SECRET_456"}]}],
        "extra": {"refreshToken": "RT_SECRET_000", "theme": "dark"},
    }

    def test_collects_value_fields_and_sensitive_key_extras(self):
        got = core_redact.auth_state_secrets(self.STATE)
        self.assertEqual(set(got), {"COOKIE_SECRET_123", "LS_SECRET_456", "SS_SECRET_789",
                                    "RT_SECRET_000"})
        self.assertNotIn("x", got, "过短值不做全局替换（state-apply 有安全摘要兜底）")
        self.assertNotIn("dark", got, "普通业务字段（theme）不收集")
        self.assertNotIn("https://fake.example", got)
        self.assertEqual(got[0], "COOKIE_SECRET_123", "按长度倒序，长值先替换")
        self.assertEqual(core_redact.auth_state_secrets({"cookies": "bad", "origins": [None]}), ["bad"],
                         "键名像凭据的兜底收集（cookies）")
        self.assertEqual(core_redact.auth_state_secrets({"note": ["x", 1], "origin": "https://h"}), [])
        self.assertEqual(core_redact.auth_state_secrets(None), [])

    def test_scrub_text_removes_auth_values_and_js_escapes(self):
        state = {"cookies": [{"value": 'Coo"kie\\Val-1'}],
                 "origins": [{"localStorage": [{"value": "LOCAL-2"}]}]}
        values = core_redact.auth_state_secrets(state)
        secret = 'Coo"kie\\Val-1'
        escaped = json.dumps(secret, ensure_ascii=False)[1:-1]
        raw = ('Error: addCookies failed: page.context().addCookies([{"value":"' + escaped + '"}])'
               ' localStorage.setItem("k","LOCAL-2")')
        out = core_redact.scrub_text(raw, values)
        self.assertNotIn(secret, out)
        self.assertNotIn(escaped, out)
        self.assertNotIn("Val-1", out)
        self.assertNotIn("LOCAL-2", out)
        self.assertIn("addCookies failed", out)
        self.assertIn("***", out)


class MainOutputSanitizationTest(unittest.TestCase):
    """G8：main 在输出前统一兜底脱敏（成功/失败、--json/stderr、internal）。"""

    def _run(self, mod, argv):
        import contextlib
        import io
        from aatpy.cli import main as main_mod
        out, err = io.StringIO(), io.StringIO()
        with patch.object(main_mod, "load", return_value=mod), \
                patch.object(main_mod, "create_logger", return_value=None):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = main_mod.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_error_output_redacts_url_in_message_and_fix(self):
        from unittest.mock import patch
        from aatpy.core.errors import env

        class Mod:
            @staticmethod
            def run(ctx):
                raise env("失败：https://alice:secret@h/x?token=TOK&ok=1", code="env.test",
                          fix="看 https://alice:secret@h/y?token=TOK")

        rc, out, err = self._run(Mod, ["version", "--json", "--no-log"])
        self.assertEqual(rc, 3)
        text = out + err
        for bad in ("alice", "secret", "TOK"):
            self.assertNotIn(bad, text)
        self.assertIn("https://h/x?token=***&ok=1", text)
        self.assertIn("https://h/y?token=***", text)
        self.assertEqual(json.loads(out)["error"]["code"], "env.test")

    def test_success_output_redacts_url_in_json(self):
        class Mod:
            @staticmethod
            def run(ctx):
                return {"data": {"url": "https://alice:secret@h/x?token=TOK&ok=1",
                                 "note": "非凭据 phone=13800138000 保留"}, "exitCode": 0}

        rc, out, err = self._run(Mod, ["version", "--json", "--no-log"])
        self.assertEqual(rc, 0, err)
        self.assertNotIn("alice", out)
        self.assertNotIn("secret", out)
        self.assertNotIn("TOK", out)
        data = json.loads(out)
        self.assertEqual(data["url"], "https://h/x?token=***&ok=1")
        self.assertIn("phone=13800138000", data["note"], "非凭据 query 参数不误伤")

    def test_fragment_credentials_redacted_in_output(self):
        class Mod:
            @staticmethod
            def run(ctx):
                return {"data": {"url": "https://alice:secret@h/#/home?token=TOK&phone=1"},
                        "exitCode": 0}

        rc, out, err = self._run(Mod, ["version", "--json", "--no-log"])
        self.assertEqual(rc, 0, err)
        self.assertNotIn("alice", out)
        self.assertNotIn("secret", out)
        self.assertNotIn("TOK", out)
        data = json.loads(out)
        self.assertEqual(data["url"], "https://h/#/home?token=***&phone=1")

    def test_internal_error_redacts_url(self):
        class Mod:
            @staticmethod
            def run(ctx):
                raise ValueError("boom https://alice:secret@h/x?token=TOK")

        rc, out, err = self._run(Mod, ["version", "--json", "--no-log"])
        self.assertEqual(rc, 1)
        self.assertNotIn("alice", out + err)
        self.assertNotIn("TOK", out + err)
        self.assertIn("token=***", out + err)


# ================================================================ ATO-2026-006（final fallback）：N7-A/B2/O1/O2-docs/O3 + old-main R1–R10


class LabelPolicyTest(unittest.TestCase):
    """N7-A：plan 派生 shot 标签策略（结构遮罩 + old-main URL/已知凭据清洗；幂等）。"""

    def test_structured_action_values(self):
        cases = {
            "完成：click anchor-1": "完成：click anchor-1",
            "完成：fill anchor-1": "完成：fill anchor-1",
            "完成：check anchor-1": "完成：check anchor-1",
            "完成：hover anchor-1": "完成：hover anchor-1",
            "完成：fill 010400": "完成：fill ***",
            "完成：upload C:\\secret\\a.pdf": "完成：upload ***",
            "完成：select 已审批": "完成：select ***",
            "完成：press Enter": "完成：press Enter",
            "完成：press Control+A": "完成：press Control+A",
            "完成：press a": "完成：press a",
            "完成：press S3cr3tKey": "完成：press ***",
        }
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(core_redact.redact_label(raw), want)

    def test_press_whitelist_and_combos(self):
        for ok in ("Enter", "Tab", "Escape", "Backspace", "F12", "Digit5", "KeyA", "Numpad7",
                   "Shift+Control+Enter", "Control+A", "Alt+Tab", "Meta+KeyA", "Space", "1", "z"):
            self.assertEqual(core_redact.redact_label(f"完成：press {ok}"), f"完成：press {ok}")
        for bad in ("S3cr3tKey", "Control+S3cr3tKey", "Control", "Enter+", "Control++A", "MyKey"):
            self.assertEqual(core_redact.redact_label(f"完成：press {bad}"), "完成：press ***")
        self.assertEqual(core_redact.redact_label("完成：press anchor-abc"), "完成：press anchor-abc")

    def test_goto_and_wait_for_response_urls(self):
        cases = {
            "完成：goto https://alice:secret@h/p?token=TOK&phone=13800138000":
                "完成：goto https://h/p?token=***&phone=13800138000",
            "完成：goto /p?token=RELTOK77&phone=13800138000":
                "完成：goto /p?token=***&phone=13800138000",
            "完成：goto /p?next=https://u:p@h/x?token=INNERTOK88&phone=1":
                "完成：goto /p?next=https://h/x?token=***&phone=1",
            "完成：goto /": "完成：goto /",
            "完成：goto": "完成：goto",
            "完成：waitForResponse **/api/order?token=RELTOK77":
                "完成：waitForResponse **/api/order?token=***",
            "完成：waitForResponse **/api/order?token=RELTOK77&phone=13800138000":
                "完成：waitForResponse **/api/order?token=***&phone=13800138000",
        }
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(core_redact.redact_label(raw), want)

    def test_assertion_and_free_text_preserved(self):
        for clean in ("断言前：text", "断言前：url+contains+notContains+visible",
                      "断言后：全部断言通过",
                      "登录页", "业务标签：订单 123", "订单列表-已审批"):
            self.assertEqual(core_redact.redact_label(clean), clean)
        dirty = "登录页 https://alice:secret@h/p?token=TOK&phone=13800138000"
        out = core_redact.redact_label(dirty)
        self.assertIn("登录页 https://h/p?token=***&phone=13800138000", out)
        self.assertNotIn("alice", out)
        self.assertNotIn("TOK", out)

    def test_known_secrets_and_old_main_relative_userinfo(self):
        # old-main：无 scheme 的 `//u:p@host` 由已知 userinfo 变体整段/组合替换（host 一起被 ***，属 ① residual）
        out = core_redact.redact_label("完成：goto //alice:secret@h/x?token=TOK", secrets=["fake.example"])
        self.assertEqual(out, "完成：goto //***/x?token=***")
        out = core_redact.redact_label("完成：click 文本 MySecretValue99", secrets=["MySecretValue99"])
        self.assertEqual(out, "完成：click 文本 ***")
        self.assertEqual(core_redact.redact_label("完成：fill MySecretValue99", secrets=["MySecretValue99"]),
                         "完成：fill ***")

    def test_idempotent_and_no_js_stripping(self):
        samples = [
            "完成：click anchor-1", "完成：fill 010400", "完成：upload C:\\secret\\a.pdf",
            "完成：press S3cr3tKey", "完成：goto https://alice:secret@h/p?token=TOK&phone=13800138000",
            "完成：goto /p?next=https://u:p@h/x?token=INNERTOK88&phone=1",
            "完成：waitForResponse **/api/order?token=RELTOK77", "断言前：text", "登录页",
            "完成：goto const stores = [{origin, location.origin}]; token=ab",
        ]
        for s in samples:
            once = core_redact.redact_label(s)
            self.assertEqual(core_redact.redact_label(once), once, s)
        js = "完成：goto const stores = [{origin, location.origin}]; token=ab"
        self.assertIn("const stores", core_redact.redact_label(js))
        self.assertIn("location.origin", core_redact.redact_label(js))


class MultilineLabelBoundaryTest(unittest.TestCase):
    """O1：多行 `完成：` 标签也走结构策略。"""

    def test_multiline_fill_upload_select_press(self):
        cases = {
            "完成：fill line1\nline2": "完成：fill ***",
            "完成：upload C:\\secret\\a.pdf\nsecond": "完成：upload ***",
            "完成：select 已审批\n备注": "完成：select ***",
            "完成：press Enter\nS3cr3tKey": "完成：press ***",
            "完成：fill anchor-1\nline2": "完成：fill ***",
            "完成：fill anchor-1": "完成：fill anchor-1",
        }
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                out = core_redact.redact_label(raw)
                self.assertEqual(out, want)
                self.assertEqual(core_redact.redact_label(out), out)

    def test_multiline_goto_url_cleaned_and_business_text_kept(self):
        out = core_redact.redact_label("完成：goto /p?token=TOK77\n&phone=13800138000")
        self.assertEqual(out, "完成：goto /p?token=***\n&phone=13800138000")
        free = core_redact.redact_label("多行业务标签\n第二行")
        self.assertEqual(free, "多行业务标签\n第二行")


class N7EvidenceCopyTest(unittest.TestCase):
    """N7-A 产物矩阵：旧 run 再洗、源 raw、PNG/trace 字节不变、坏行跳过、字段保留。"""

    def test_old_dirty_run_report_copy_and_source_raw(self):
        run_id = "R-OLD-DIRTY"
        dirty_shots = [
            {"schemaVersion": 1, "caseId": "CASE-01", "step": 1,
             "label": "完成：fill 010400", "file": "CASE-01-01-001.png", "ts": "t1", "extra": "keep-me"},
            {"schemaVersion": 1, "caseId": "CASE-01", "step": 2,
             "label": "完成：goto https://alice:secret@h/p?token=TOK&phone=13800138000",
             "file": "CASE-01-02-001.png", "ts": "t2"},
            {"schemaVersion": 1, "caseId": "CASE-01", "step": 99,
             "label": "断言前：text", "file": "CASE-01-99-001.png", "ts": "t3"},
        ]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            rd = root / ".aat" / "runs" / run_id
            (rd / "shots").mkdir(parents=True)
            (rd / "test-results" / "x").mkdir(parents=True)
            png1 = rd / "shots" / "CASE-01-01-001.png"
            png2 = rd / "shots" / "CASE-01-02-001.png"
            png1.write_bytes(b"\x89PNG\r\n\x1a\nPNG1-BYTES")
            png2.write_bytes(b"\x89PNG\r\n\x1a\nPNG2-BYTES")
            trace = rd / "test-results" / "x" / "trace.zip"
            trace.write_bytes(b"PK\x03\x04TRACE-BYTES")
            source_index = rd / "shots" / "index.jsonl"
            source_text = ("\n".join(json.dumps(x, ensure_ascii=False) for x in dirty_shots)
                           + "\n{not-json-line\n\n")
            source_index.write_text(source_text, encoding="utf-8")
            results = {
                "schemaVersion": 1, "runId": run_id, "startedAt": "2026-12-14T10:00:00+08:00",
                "durationMs": 1, "fingerprint": {"python": "3.12.14"},
                "evidence": {"enabled": True, "source": "runner"},
                "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
                "cases": [{
                    "id": "CASE-01", "title": "t", "status": "passed", "durationMs": 1,
                    "artifacts": {"shots": [f".aat/runs/{run_id}/shots/CASE-01-01-001.png"],
                                  "trace": f".aat/runs/{run_id}/test-results/x/trace.zip"},
                    "shotIndex": [dict(x) for x in dirty_shots],
                }],
            }
            results_path = rd / "results.json"
            results_text = json.dumps(results, ensure_ascii=False)
            results_path.write_text(results_text, encoding="utf-8")
            (root / "plan.json").write_text(json.dumps({
                "schemaVersion": 1, "feature": "f",
                "notCovered": [{"what": "x", "reason": "y"}], "cases": [{"id": "CASE-01"}]},
                ensure_ascii=False), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--run", run_id,
                                "--html", "--json"], cwd=root, capture_output=True, text=True,
                               env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            evidence_dir = root / "test-report" / "evidence" / "shots"
            copied_lines = (evidence_dir / "index.jsonl").read_text(encoding="utf-8").splitlines()
            copied = [json.loads(x) for x in copied_lines]
            summary = (root / "test-report" / "summary.md").read_text(encoding="utf-8")
            html = (root / "test-report" / "report.html").read_text(encoding="utf-8")
            self.assertEqual(source_index.read_text(encoding="utf-8"), source_text)
            self.assertEqual(results_path.read_text(encoding="utf-8"), results_text)
            self.assertIn("010400", source_text, "源 index 保持 raw")
            self.assertEqual(len(copied), 3, "坏 JSON 行不进入归档副本")
            self.assertEqual(copied[0]["extra"], "keep-me")
            self.assertEqual(copied[0]["ts"], "t1")
            self.assertEqual(copied[0]["label"], "完成：fill ***")
            self.assertEqual(copied[1]["label"], "完成：goto https://h/p?token=***&phone=13800138000")
            self.assertEqual(copied[2]["label"], "断言前：text")
            for text in (summary, html, r.stdout + r.stderr):
                for bad in ("010400", "alice", "TOK"):
                    self.assertNotIn(bad, text)
            self.assertIn("phone=13800138000", summary)
            self.assertIn("phone=13800138000", html)
            self.assertEqual((evidence_dir / "CASE-01-01-001.png").read_bytes(), png1.read_bytes())
            self.assertEqual((evidence_dir / "CASE-01-02-001.png").read_bytes(), png2.read_bytes())
            archived_trace = root / "test-report/evidence/traces/CASE-01/trace.zip"
            self.assertEqual(archived_trace.read_bytes(), trace.read_bytes())
            self.assertEqual(png1.read_bytes(), b"\x89PNG\r\n\x1a\nPNG1-BYTES")
            self.assertNotIn("完成：", r.stdout)

    def test_old_node_raw_events_absolute_cleaned_only_in_copy(self):
        run_id = "R-NODE-OLD"
        dirty = {"schemaVersion": 1, "kind": "console",
                 "text": "failed https://alice:secret@h/x?token=INNERTOK88&phone=1"}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            rd = root / ".aat" / "runs" / run_id
            (rd / "events").mkdir(parents=True)
            src_event = rd / "events" / "CASE-01.jsonl"
            src_text = json.dumps(dirty, ensure_ascii=False) + "\n"
            src_event.write_text(src_text, encoding="utf-8")
            (rd / "results.json").write_text(json.dumps({
                "schemaVersion": 1, "runId": run_id, "startedAt": "2026-12-14T10:00:00+08:00",
                "fingerprint": {"runner": "playwright-node"},
                "evidence": {"enabled": True, "source": "runner"},
                "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0},
                "cases": [{"id": "CASE-01", "status": "passed", "artifacts": {"events": f".aat/runs/{run_id}/events/CASE-01.jsonl"}}],
            }), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--json"],
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(r.returncode, 0, r.stderr)
            copied = (root / "test-report/evidence/events/CASE-01.jsonl").read_text(encoding="utf-8")
            after_src = src_event.read_text(encoding="utf-8")
        self.assertEqual(after_src, src_text, "Node 源 raw events 不改")
        self.assertNotIn("alice", copied)
        self.assertNotIn("INNERTOK88", copied)
        self.assertIn("https://h/x?token=***&phone=1", copied)
        self.assertIn("phone=1", copied)


class ShotsIndexBadRowTest(unittest.TestCase):
    """B2/O3：归档 evidence/shots/index.jsonl 只保留 object+字符串 label；O3 stale index 既有行为。"""

    def _run_report(self, root: Path, run_id: str):
        return subprocess.run([sys.executable, "-m", "aatpy", "report", "--run", run_id, "--json"],
                              cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})

    def test_non_object_and_non_string_label_rows_skipped(self):
        run_id = "R-B2-BADROWS"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            rd = root / ".aat" / "runs" / run_id
            (rd / "shots").mkdir(parents=True)
            rows = [
                '{"schemaVersion": 1, "caseId": "CASE-01", "step": 1, "label": "完成：fill CANARYFILL010400", "file": "CASE-01-01-001.png", "extra": "keep-me"}',
                '"CANARY_STRING_ROW"',
                '["CANARY_LIST_ROW"]',
                '123',
                '{"label": ["CANARY_ARRAY_LABEL"], "file": "b.png"}',
                '{"label": 123, "file": "c.png"}',
                '{"label": null, "file": "d.png"}',
                '{"file": "e.png"}',
                '{not-json CANARY_BAD',
            ]
            source_text = "\n".join(rows) + "\n"
            src = rd / "shots" / "index.jsonl"
            src.write_text(source_text, encoding="utf-8")
            (rd / "results.json").write_text(json.dumps({
                "schemaVersion": 1, "runId": run_id, "startedAt": "2026-12-14T10:00:00+08:00",
                "durationMs": 1, "fingerprint": {"python": "3.12.14"},
                "evidence": {"enabled": True, "source": "runner"},
                "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
                "cases": [{"id": "CASE-01", "title": "t", "status": "passed", "durationMs": 1,
                           "artifacts": {"shots": [f".aat/runs/{run_id}/shots/CASE-01-01-001.png"]},
                           "shotIndex": []}],
            }), encoding="utf-8")
            (root / "plan.json").write_text(json.dumps({
                "schemaVersion": 1, "feature": "f",
                "notCovered": [{"what": "x", "reason": "y"}], "cases": [{"id": "CASE-01"}]}),
                encoding="utf-8")
            r = self._run_report(root, run_id)
            self.assertEqual(r.returncode, 0, r.stderr)
            idx_path = root / "test-report" / "evidence" / "shots" / "index.jsonl"
            lines = idx_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1, "仅合法 object + 字符串 label 行保留")
            obj = json.loads(lines[0])
            self.assertEqual(obj["label"], "完成：fill ***")
            self.assertEqual(obj["extra"], "keep-me")
            self.assertEqual(obj["schemaVersion"], 1)
            text = idx_path.read_text(encoding="utf-8") + r.stdout + r.stderr
            for bad in ("CANARY_STRING_ROW", "CANARY_LIST_ROW", "CANARY_ARRAY_LABEL",
                        "CANARYFILL010400", "CANARY_BAD", '"label": 123', '"file": "e.png"'):
                self.assertNotIn(bad, text)
            self.assertEqual(src.read_text(encoding="utf-8"), source_text, "源 index 保持 raw")

    def test_report_without_source_index_keeps_stale_evidence_index(self):
        run_id = "R-B2-NOINDEX"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            rd = root / ".aat" / "runs" / run_id
            rd.mkdir(parents=True)
            (rd / "results.json").write_text(json.dumps({
                "schemaVersion": 1, "runId": run_id, "startedAt": "2026-12-14T10:00:00+08:00",
                "durationMs": 1, "fingerprint": {"python": "3.12.14"},
                "evidence": {"enabled": False, "source": "runner"},
                "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
                "cases": [{"id": "CASE-01", "title": "t", "status": "passed", "durationMs": 1}],
            }), encoding="utf-8")
            (root / "plan.json").write_text(json.dumps({
                "schemaVersion": 1, "feature": "f",
                "notCovered": [{"what": "x", "reason": "y"}], "cases": [{"id": "CASE-01"}]}),
                encoding="utf-8")
            stale = root / "test-report" / "evidence" / "shots" / "index.jsonl"
            stale.parent.mkdir(parents=True)
            stale_text = '{"label": "完成：fill OLDSTALECANARY99"}\n'
            stale.write_text(stale_text, encoding="utf-8")
            r = self._run_report(root, run_id)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(stale.is_file(), "O3：当前 run 无源 index 时旧归档 index 不被清理（既有行为）")
            self.assertEqual(stale.read_text(encoding="utf-8"), stale_text)


class ResidualBoundaryTest(unittest.TestCase):
    """N8 ④ 旧文件不改 / ⑤ baseUrl 运行期；N7-B raw 边界（old-main 行为）。"""

    def test_old_logs_and_runs_not_rewritten(self):
        old = json.dumps({"event": "probe", "ts": "2026-12-14T00:00:00+08:00",
                          "data": {"url": "https://alice:secret@h/x?token=OLDTOKEN99", "phone": "13800138000"}},
                         ensure_ascii=False)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat" / "logs").mkdir(parents=True)
            (root / ".aat" / "runs" / "R-OLD").mkdir(parents=True)
            (root / ".aat" / "logs" / "R-OLD.jsonl").write_text(old + "\n", encoding="utf-8")
            (root / ".aat" / "runs" / "R-OLD" / "results.json").write_text(old, encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "aatpy", "log", "show", "R-OLD", "--json"],
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("OLDTOKEN99", r.stdout + r.stderr)
            self.assertNotIn("alice", r.stdout + r.stderr)
            self.assertIn("token=***", r.stdout)
            self.assertIn('"phone": "13800138000"', r.stdout)
            self.assertEqual((root / ".aat" / "logs" / "R-OLD.jsonl").read_text(encoding="utf-8"), old + "\n")
            self.assertEqual((root / ".aat" / "runs" / "R-OLD" / "results.json").read_text(encoding="utf-8"), old)

    def test_baseurl_runtime_passthrough_but_output_scrubbed(self):
        from aatpy.core import runner
        base = "https://alice:secret@h/base?token=TOK&phone=13800138000"
        cmd = runner.build_command("tests", "r.json", False, base_url=base)
        self.assertIn("--base-url=" + base, cmd, "⑤ baseUrl 运行期透传保持（accepted residual）")
        vals = core_redact.url_secrets(base)
        out = core_redact.scrub_text("base=" + base, vals)
        self.assertNotIn("alice", out)
        self.assertNotIn("secret", out)
        self.assertNotIn("TOK", out)
        self.assertIn("phone=13800138000", out)


class ShortValueBoundaryTest(unittest.TestCase):
    """N8 ②：`<3` 短值不用于已知值/裸片段替换；完整 URL 内敏感参数仍结构遮罩。"""

    def test_structural_mask_even_for_short_values(self):
        self.assertEqual(core_redact.redact_url("/?token=ab"), "/?token=***")
        self.assertEqual(core_redact.redact_url("?token=ab"), "?token=***")
        self.assertEqual(core_redact.redact_url("/p?token=ab&phone=1"), "/p?token=***&phone=1")

    def test_short_values_not_collected_or_globally_replaced(self):
        self.assertEqual(core_redact.url_secrets("https://h/?token=ab"), [])
        self.assertEqual(core_redact.redact_text("token=ab"), "token=ab")
        self.assertEqual(core_redact.scrub_text("failed token=ab secret@h", []), "failed token=ab secret@h")
        # N8 ① residual（old-main）：自由文本中的相对 URL 不会被 redact_text 识别；完整 URL 内仍结构遮罩
        self.assertEqual(core_redact.redact_text("failed /p?token=ab"), "failed /p?token=ab")
        self.assertIn("token=***", core_redact.redact_url("/p?token=ab"))


class NestedResidualBoundaryTest(unittest.TestCase):
    """N8 ①/③ final fallback：相对 URL / 嵌套 URL 为 accepted residual（old-main 行为，不宣称已修）。"""

    def test_relative_url_text_residual_old_main(self):
        # old-main：redact_text 只处理绝对 URL；自由文本/相对 URL 中的 token 不自动结构遮罩（① residual）
        for raw in ("Error: /p?token=RELTOK77&phone=13800138000 failed",
                    "Error: ?token=RELTOK77 failed",
                    "Error: #/route?token=RELTOK77 failed",
                    "Error: //alice:secret@h/x?token=RELTOK77 failed",
                    "Error: path?token=RELTOK77 failed"):
            with self.subTest(raw=raw):
                out = core_redact.redact_text(raw)
                self.assertEqual(out, raw)
                self.assertIn("RELTOK77", out)
        # 已知相对值作为 fill/know 值仍整段 ***（R1/R2）；但自由文本未知相对 URL 是 residual
        self.assertEqual(core_redact.scrub_text('fill("/p?token=RELTOK77")', ["/p?token=RELTOK77"]),
                         'fill("***")')

    def test_nested_redirect_residual_old_main(self):
        outer = "https://site/?next=https://u:p@h/x?token=INNERTOK88&phone=1"
        self.assertEqual(core_redact.redact_url(outer), outer)
        self.assertEqual(core_redact.redact_text("Error: " + outer), "Error: " + outer)
        # 顶层绝对 URL 本身的凭据仍按 old-main 规则遮罩；嵌套内层不递归（③ residual）
        top = core_redact.redact_url("https://alice:secret@h/x?token=TOK77&phone=1")
        self.assertEqual(top, "https://h/x?token=***&phone=1")

    def test_mixed_encoding_and_top_level_encoded_userinfo_residual(self):
        mixed = "https://site/?next=https://alice:secret@h/path%3Ftoken%3DINNERTOK88%26phone%3D1"
        out = core_redact.redact_url(mixed)
        self.assertEqual(out, mixed, "嵌套/混合编码为 ③ residual（old-main 不递归）")
        top = "https://alice%3Asecret%40h/path?token=TOK77"
        out2 = core_redact.redact_url(top)
        self.assertIn("token=***", out2)
        self.assertIn("alice%3Asecret%40h", out2, "顶层 percent-encoded userinfo residual")
        self.assertNotIn("TOK77", out2)

    def test_goto_naked_userinfo_residual_old_main(self):
        # O7：old-main 对 scheme-less `alice:secret@host/...` 的 password/host 组合与 token 清洗，username 保留
        out = core_redact.redact_label("完成：goto alice:secret@site.example/path?token=RELTOK77")
        self.assertEqual(out, "完成：goto alice:***/path?token=***")
        self.assertNotIn("RELTOK77", out)
        self.assertNotIn("secret", out)
        self.assertIn("alice", out, "username residual（docs/06 N8 O2/O7）")


class OldMainFallbackRegressionTest(unittest.TestCase):
    """Final fallback：R1–R10 old-main 回归 + ①/③ residual 记录（B1-C 不再出现）。"""

    def test_r1_r2_structural_known_values_fill_context_whole(self):
        values = ["#secret", "//secret", "?secret", "https://", "x?secret", "?", "/", "#", "//",
                  "://", "x?", "?token=", "/p?token=SECRET99", "?token=SECRET99",
                  "#token=SECRET99", "p?token=SECRET99", "/p?token=S"]
        for value in values:
            with self.subTest(value=value):
                raw = f'Error: fill failed: fill("{value}")'
                out = core_redact.scrub_text(raw, [value])
                self.assertEqual(out, 'Error: fill failed: fill("***")')
                self.assertNotIn(value, out) if len(value) > 2 else None

    def test_r10_absolute_url_punctuation_chinese_continuation_old_main(self):
        secret = "https://example.com/MYSECRET99"
        cases = {
            f"Error: at {secret}. failed": "Error: at ***. failed",
            f"Error: at {secret}: timeout": "Error: at ***: timeout",
            f"失败：{secret}。": "失败：***。",
            f"失败：{secret}，请重试": "失败：***，请重试",
            f"失败：{secret}：超时": "失败：***：超时",
            f"失败：{secret}）": "失败：***）",
            f"Error: at {secret}... failed": "Error: at ***... failed",
            f"Error: at {secret}/more failed": "Error: at ***/more failed",
            f"Error: https://site.example/?next={secret}.&phone=1":
                "Error: https://site.example/?next=***.&phone=1",
        }
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                out = core_redact.scrub_text(raw, [secret])
                self.assertEqual(out, want)
                self.assertNotIn("MYSECRET99", out)

    def test_r7_host_and_phone_preserved_old_main(self):
        url = "https://alice:secret@fake.example/login?token=TOK&x=1&phone=13800138000"
        vals = core_redact.url_secrets(url) + ["https://example.com/MyPassw0rd!"]
        text = ("Error: open failed for " + url +
                '; js=fill("https://example.com/MyPassw0rd!")')
        out = core_redact.scrub_text(text, vals)
        self.assertIn("Error: open failed for https://fake.example/login?token=***&x=1", out)
        self.assertIn('js=fill("***")', out)
        self.assertIn("phone=13800138000", out)
        for bad in ("alice", "secret", "TOK", "MyPassw0rd"):
            self.assertNotIn(bad, out)
