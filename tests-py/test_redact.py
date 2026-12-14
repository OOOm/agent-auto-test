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
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})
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
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})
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


# ================================================================ ATO-2026-006：N7-A / N8 ①/③ / ②④⑤


class LabelPolicyTest(unittest.TestCase):
    """N7-A：plan 派生 shot 标签策略（结构遮罩 + URL/已知凭据清洗；幂等）。"""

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
                      "登录页", "业务标签：订单 123", "订单列表-已审批"):
            self.assertEqual(core_redact.redact_label(clean), clean)
        dirty = "登录页 https://alice:secret@h/p?token=TOK&phone=13800138000"
        out = core_redact.redact_label(dirty)
        self.assertIn("登录页 https://h/p?token=***&phone=13800138000", out)
        self.assertNotIn("alice", out)
        self.assertNotIn("TOK", out)

    def test_known_secrets_and_relative_userinfo(self):
        out = core_redact.redact_label("完成：goto //alice:secret@h/x?token=TOK", secrets=["fake.example"])
        self.assertEqual(out, "完成：goto //h/x?token=***")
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

    def test_template_relative_nested_parity(self):
        urls = [
            "/p?token=RELTOK77&phone=13800138000", "?token=RELTOK77", "#/r?token=RELTOK77",
            "#token=RELTOK77", "//alice:secret@h/p?token=RELTOK77", "path?token=RELTOK77",
            "https://site/?next=https://alice:secret@h/x?token=INNERTOK88&phone=1",
            "https://site/?next=%2Fp%3Ftoken%3DINNERTOK88%26phone%3D1",
            "https://site/?next=/p?token=INNERTOK88&phone=1",
        ]
        for url in urls:
            self.assertEqual(tpl.redact_url(url), core_redact.redact_url(url), url)
        texts = ["failed /p?token=RELTOK77&phone=1)", "#/r?token=RELTOK77",
                 "https://site/?next=https://alice:secret@h/x?token=INNERTOK88&phone=1"]
        for text in texts:
            self.assertEqual(tpl.redact_text(text), core_redact.redact_text(text), text)


class RelativeUrlTest(unittest.TestCase):
    """N8 ①：自由文本/记录里的受限相对 URL 凭据脱敏（path/phone/JS 保留）。"""

    def test_relative_forms_redacted(self):
        cases = {
            "call /p?token=RELTOK77&phone=13800138000 end":
                "call /p?token=***&phone=13800138000 end",
            "call /p#token=RELTOK77 end": "call /p#token=*** end",
            "call ?token=RELTOK77&phone=13800138000 end": "call ?token=***&phone=13800138000 end",
            "call #/route?token=RELTOK77&phone=13800138000 end":
                "call #/route?token=***&phone=13800138000 end",
            "call #token=RELTOK77 end": "call #token=*** end",
            "call //alice:secret@h/p?token=RELTOK77 end": "call //h/p?token=*** end",
            "call //alice:secret@h/p end": "call //h/p end",
            "call a/b?token=RELTOK77 end": "call a/b?token=*** end",
            "see https://h/x?token=ABSOK88&phone=1.": "see https://h/x?token=***&phone=1.",
        }
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(core_redact.redact_text(raw), want)
        self.assertNotIn("RELTOK77", core_redact.redact_text("x /p?token=RELTOK77"))
        self.assertNotIn("alice", core_redact.redact_text("x //alice:secret@h/p"))

    def test_negative_forms_not_mangled(self):
        clean = [
            "/api/orders", "#section", "token=ab", "path/only", "a?x=1",
            "const stores = [{origin, sessionStorage}]; location.origin; return 1;",
            "jQuery ready; foo?bar:baz", "phone=13800138000",
        ]
        for s in clean:
            self.assertEqual(core_redact.redact_text(s), s, s)
            self.assertEqual(core_redact.scrub_text(s), s, s)

    def test_scrub_text_and_record_relative(self):
        out = core_redact.scrub_text("failed at /p?token=RELTOK77&phone=13800138000; host h")
        self.assertIn("/p?token=***&phone=13800138000", out)
        self.assertNotIn("RELTOK77", out)
        rec = core_redact.redact_record({
            "text": "err /p?next=https://alice:secret@h/x?token=INNERTOK88&phone=1",
            "url": "/p?token=RELTOK77", "phone": "13800138000",
        })
        self.assertIn("/p?next=https://h/x?token=***&phone=1", rec["text"])
        self.assertNotIn("alice", rec["text"])
        self.assertNotIn("INNERTOK88", rec["text"])
        self.assertEqual(rec["url"], "/p?token=***")
        self.assertEqual(rec["phone"], "13800138000")

    def test_known_relative_value_and_userinfo_collected(self):
        vals = core_redact.url_secrets("/p?token=RELTOK77")
        self.assertIn("RELTOK77", vals)
        out = core_redact.scrub_text("raw echo RELTOK77 in /p?token=RELTOK77", vals)
        self.assertNotIn("RELTOK77", out)
        self.assertIn("/p?token=***", out)
        vals = core_redact.url_secrets("//alice:secret@h/p?token=RELTOK77")
        self.assertIn("alice:secret@h", vals)
        self.assertIn("RELTOK77", vals)
        out = core_redact.scrub_text("echo secret@h /p?token=RELTOK77", vals)
        self.assertNotIn("secret@h", out)
        self.assertNotIn("RELTOK77", out)

    def test_boundary_residuals_unchanged(self):
        # 顶层非 http(s) scheme（无 query）/ 无 URL 形态的裸 userinfo / 裸短片段：按设计保留（residual）
        for s in ("ftp://alice:secret@h/p", "login as alice:secret@h failed",
                  "token=ab", "secret@h", "ws://alice:secret@h/socket"):
            self.assertEqual(core_redact.redact_text(s), s)

    def test_template_collector_relative_events(self):
        class Page:
            def on(self, *args):
                pass
        class Req:
            resource_type = "xhr"; method = "GET"
            url = "/p?token=RELTOK77&phone=13800138000"
        class Msg:
            type = "error"; text = "failed /p?token=RELTOK77&phone=13800138000"
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("AAT_EVIDENCE_DIR")
            os.environ["AAT_EVIDENCE_DIR"] = d
            try:
                c = tpl._Collector(Page())
                c._on_request(Req())
                c._on_console(Msg())
                c.write("CASE-01")
            finally:
                if old is None:
                    os.environ.pop("AAT_EVIDENCE_DIR", None)
                else:
                    os.environ["AAT_EVIDENCE_DIR"] = old
            text = (Path(d) / "CASE-01.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("RELTOK77", text)
        self.assertIn("token=***", text)
        self.assertIn("phone=13800138000", text)


class NestedUrlTest(unittest.TestCase):
    """N8 ③：非敏感参数内 URL 形态值递归脱敏（depth ≤2、一次 decode、保留外层 key/非敏感项/路径）。"""

    def test_any_non_sensitive_param_raw_inner(self):
        cases = {
            "https://site/?next=https://alice:secret@h/x?token=INNERTOK88&phone=1":
                "https://site/?next=https://h/x?token=***&phone=1",
            "https://site/?redirect=/p?token=INNERTOK88&phone=1":
                "https://site/?redirect=/p?token=***&phone=1",
            "https://site/?return=https://alice:secret@h/x?token=INNERTOK88&phone=1&page=2":
                "https://site/?return=https://h/x?token=***&phone=1&page=2",
            "https://site/?next=//alice:secret@h/x?token=INNERTOK88&phone=1":
                "https://site/?next=//h/x?token=***&phone=1",
            "https://site/?next=https://alice:secret@h/x#token=INNERTOK88&phone=1":
                "https://site/?next=https://h/x#token=***&phone=1",
        }
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(core_redact.redact_url(raw), want)

    def test_encoded_inner_once(self):
        enc = "https://site/?next=https%3A%2F%2Falice%3Asecret%40h%2Fx%3Ftoken%3DINNERTOK88%26phone%3D1"
        out = core_redact.redact_url(enc)
        self.assertNotIn("INNERTOK88", out)
        self.assertNotIn("alice", out)
        self.assertNotIn("secret", out)
        self.assertIn("next=https%3A%2F%2Fh%2Fx%3Ftoken%3D%2A%2A%2A%26phone%3D1", out)
        from urllib.parse import unquote
        decoded = unquote(out)
        self.assertIn("token=***", decoded)
        self.assertIn("phone=1", decoded)
        self.assertIn("/x", decoded)

    def test_depth_two_masked_depth_three_residual(self):
        d2 = "https://a/?n=https://b/?n=https://c/?token=DEPTH2TOK&phone=1"
        self.assertNotIn("DEPTH2TOK", core_redact.redact_url(d2))
        self.assertIn("token=***", core_redact.redact_url(d2))
        self.assertIn("phone=1", core_redact.redact_url(d2))
        d3 = "https://a/?n=https://b/?n=https://c/?n=https://d/?token=DEPTH3TOK&phone=1"
        out = core_redact.redact_url(d3)
        self.assertIn("DEPTH3TOK", out, "depth>2 为 residual（保留）")
        self.assertIn("token=***", core_redact.redact_url(d2))

    def test_scrub_text_nested_and_r10_order(self):
        inner = "https://alice:secret@h/x?token=INNERTOK88&phone=1"
        text = "Error: https://site.example/?next=" + inner + "&page=2"
        out = core_redact.scrub_text(text, [inner])
        self.assertIn("next=***", out, "R10：已知 URL 形态内层值仍整段 ***")
        self.assertNotIn("INNERTOK88", out)
        # 未知内层 URL：递归脱敏，保留 next= 与非敏感项
        out2 = core_redact.scrub_text(text, [])
        self.assertIn("next=https://h/x?token=***&phone=1", out2)
        self.assertNotIn("alice", out2)
        self.assertNotIn("INNERTOK88", out2)
        self.assertIn("phone=1", out2)
        self.assertIn("page=2", out2)

    def test_url_secrets_recursive_raw_and_encoded(self):
        raw = "https://site/?next=https://alice:secret@h/x?token=INNERTOK88&phone=1"
        vals = core_redact.url_secrets(raw)
        for want in ("INNERTOK88", "alice:secret@h", "secret@h", "alice@h", "alice", "secret"):
            self.assertIn(want, vals)
        self.assertNotIn("phone=1", " ".join(vals))
        enc = "https://site/?next=https%3A%2F%2Falice%3Asecret%40h%2Fx%3Ftoken%3DINNERTOK88%26phone%3D1"
        vals = core_redact.url_secrets(enc)
        self.assertIn("INNERTOK88", vals)
        self.assertIn("alice:secret@h", vals)
        self.assertNotIn("13800138000", " ".join(vals))

    def test_real_path_and_phone_preserved(self):
        out = core_redact.redact_url(
            "https://site/real/path?next=https://alice:secret@h/keep/path?token=INNERTOK88&phone=13800138000&x=1")
        self.assertIn("https://site/real/path?next=https://h/keep/path?token=***&phone=13800138000&x=1", out)
        self.assertIn("phone=13800138000", out)
        self.assertIn("/keep/path", out)


class ShortValueBoundaryTest(unittest.TestCase):
    """N8 ②：`<3` 短值不用于已知值/裸片段替换；完整 URL 内敏感参数仍结构遮罩。"""

    def test_structural_mask_even_for_short_values(self):
        self.assertEqual(core_redact.redact_url("/?token=ab"), "/?token=***")
        self.assertEqual(core_redact.redact_url("?token=ab"), "?token=***")
        self.assertEqual(core_redact.redact_text("call /p?token=ab&phone=1"), "call /p?token=***&phone=1")

    def test_short_values_not_collected_or_globally_replaced(self):
        self.assertEqual(core_redact.url_secrets("https://h/?token=ab"), [])
        self.assertEqual(core_redact.redact_text("token=ab"), "token=ab")
        self.assertEqual(core_redact.scrub_text("failed token=ab secret@h", []), "failed token=ab secret@h")
        # 结构遮罩仍有效（与阈值无关）
        self.assertIn("token=***", core_redact.redact_text("failed /p?token=ab"))


class ResidualBoundaryTest(unittest.TestCase):
    """N8 ④ 旧文件不改 / ⑤ baseUrl 运行期透传；N7-B raw 边界。"""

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
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})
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


class N7EvidenceCopyTest(unittest.TestCase):
    """N7-A 产物矩阵：旧 run 再洗、源 raw、PNG/trace 字节不变、坏行跳过、其余字段保留。"""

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
                               env={"PYTHONPATH": str(ROOT)})
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            evidence_dir = root / "test-report" / "evidence" / "shots"
            copied_lines = (evidence_dir / "index.jsonl").read_text(encoding="utf-8").splitlines()
            copied = [json.loads(x) for x in copied_lines]
            summary = (root / "test-report" / "summary.md").read_text(encoding="utf-8")
            html = (root / "test-report" / "report.html").read_text(encoding="utf-8")
            # 源 raw 完全不变
            self.assertEqual(source_index.read_text(encoding="utf-8"), source_text)
            self.assertEqual(results_path.read_text(encoding="utf-8"), results_text)
            self.assertIn("010400", source_text, "源 index 保持 raw")
            # evidence index：坏行跳过、其他字段保留、label 清洗
            self.assertEqual(len(copied), 3, "坏行不进入归档副本")
            self.assertEqual(copied[0]["extra"], "keep-me")
            self.assertEqual(copied[0]["ts"], "t1")
            self.assertEqual(copied[0]["label"], "完成：fill ***")
            self.assertEqual(copied[1]["label"], "完成：goto https://h/p?token=***&phone=13800138000")
            self.assertEqual(copied[2]["label"], "断言前：text")
            # report 输出清洁
            for text in (summary, html, r.stdout + r.stderr):
                for bad in ("010400", "alice", "TOK"):
                    self.assertNotIn(bad, text)
            self.assertIn("phone=13800138000", summary)
            self.assertIn("phone=13800138000", html)
            # PNG / trace 字节不变（源与归档均原样）
            self.assertEqual((evidence_dir / "CASE-01-01-001.png").read_bytes(), png1.read_bytes())
            self.assertEqual((evidence_dir / "CASE-01-02-001.png").read_bytes(), png2.read_bytes())
            archived_trace = root / "test-report/evidence/traces/CASE-01/trace.zip"
            self.assertEqual(archived_trace.read_bytes(), trace.read_bytes())
            self.assertEqual(png1.read_bytes(), b"\x89PNG\r\n\x1a\nPNG1-BYTES")
            # --json 不输出标签
            self.assertNotIn("完成：", r.stdout)

    def test_old_node_raw_events_nested_cleaned_only_in_copy(self):
        run_id = "R-NODE-OLD"
        inner = "https://alice:secret@h/x?token=INNERTOK88&phone=1"
        dirty = {"schemaVersion": 1, "kind": "console",
                 "text": "failed https://site.example/?next=" + inner}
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
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})
            self.assertEqual(r.returncode, 0, r.stderr)
            copied = (root / "test-report/evidence/events/CASE-01.jsonl").read_text(encoding="utf-8")
            after_src = src_event.read_text(encoding="utf-8")
        self.assertEqual(after_src, src_text, "Node 源 raw events 不改")
        self.assertNotIn("alice", copied)
        self.assertNotIn("INNERTOK88", copied)
        self.assertIn("next=https://h/x?token=***&phone=1", copied)
        self.assertIn("phone=1", copied)


# ================================================================ ATO-2026-006 CODE-REVIEW-001 修复（B1/B2/O1/O2/O3）


class KnownUrlBoundaryTest(unittest.TestCase):
    """B1：结构/片段/前缀型 known 值不得破坏 URL 语法或截断/泄漏 token（R10 完整 URL 仍整段）。"""

    def test_structural_and_prefix_known_values_do_not_leak_absolute_url(self):
        text = "Error: https://alice:secret@h/x?token=TOK77&phone=13800138000 failed"
        for known in ("/", "?", "#", "//", "://", "https://", "x?", "/p?", "/p?token=",
                      "?token=", "#token=", "/p?token=S", "https://h/p?token=S"):
            with self.subTest(known=known):
                out = core_redact.scrub_text(text, [known])
                for bad in ("TOK77", "ECRET99", "alice", "secret@h", "secret:"):
                    self.assertNotIn(bad, out)
                self.assertIn("https://h/x", out, "URL host/path 结构保持")
                self.assertIn("token=***", out)
                self.assertIn("phone=13800138000", out)

    def test_fragment_known_values_do_not_leak_fragment_token(self):
        text = "Error: https://alice:secret@h/x#token=FRAGTOK88 failed"
        for known in ("#", "#token=", "/x#", "https://h/x#token=S"):
            with self.subTest(known=known):
                out = core_redact.scrub_text(text, [known])
                for bad in ("FRAGTOK88", "alice", "secret@h", "FRAG"):
                    self.assertNotIn(bad, out)
                self.assertIn("https://h/x", out)
                self.assertIn("#token=***", out)

    def test_relative_url_prefix_known_values(self):
        cases = [
            ("Error: /p?token=SECRET99&phone=1 failed", "/p?token=S"),
            ("Error: /p?token=SECRET99&phone=1 failed", "?"),
            ("Error: #/r?token=FRAGTOK88&phone=1 failed", "#token="),
            ("Error: //alice:secret@h/x?token=SECRET99&phone=1 failed", "//"),
        ]
        for text, known in cases:
            with self.subTest(text=text, known=known):
                out = core_redact.scrub_text(text, [known])
                for bad in ("SECRET99", "ECRET99", "FRAGTOK88", "alice", "secret@h"):
                    self.assertNotIn(bad, out)
                self.assertIn("token=***", out)
                self.assertIn("phone=1", out)
                self.assertNotIn("***token=", out, "不得破坏 ?/# 后语法（如 /x***token=）")
                self.assertNotIn("https:******", out)

    def test_r10_full_absolute_known_value_still_whole(self):
        inner = "https://u:p@example.com/SECRETPATH99"
        out = core_redact.scrub_text("Error: https://site.example/?next=" + inner + "&phone=1", [inner])
        self.assertEqual(out, "Error: https://site.example/?next=***&phone=1")
        for bad in ("SECRETPATH99", "u:p@example.com", "example.com"):
            self.assertNotIn(bad, out)

    def test_r10_path_secret_known_whole_at_boundary(self):
        text = 'Error: fill failed; js=fill("https://example.com/reset/SECRETPATH99")'
        out = core_redact.scrub_text(text, ["https://example.com/reset/SECRETPATH99"])
        self.assertEqual(out, 'Error: fill failed; js=fill("***")')
        self.assertNotIn("SECRETPATH99", out)

    def test_r7_host_and_phone_preserved_explicit(self):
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


class NestedResidualBoundaryTest(unittest.TestCase):
    """O2/O7：N8 ③ 未覆盖的 scheme-less 裸 userinfo / 混合编码 / 顶层编码 userinfo 明列 residual。"""

    def test_scheme_less_nested_userinfo_residual(self):
        # 非敏感参数值以 `alice:secret@host/...` 开头：不是 `://`/`//`/`/`/`?`/`#`/`path?` 形态，
        # `_is_url_form` 不识别 → ③ 不递归（residual；docs/06 N8 / matrix 明列，不宣称已洗）。
        outer = "https://site/?next=alice:secret@site.example/path?token=INNERTOK88&phone=1"
        self.assertEqual(core_redact.redact_url(outer), outer)
        text = "Error: " + outer
        out = core_redact.redact_text(text)
        self.assertEqual(out, text)
        for residual in ("alice:secret@site.example", "INNERTOK88"):
            self.assertIn(residual, out)
        self.assertIn("phone=1", out)

    def test_mixed_encoding_and_top_level_encoded_userinfo_residual(self):
        mixed = "https://site/?next=https://alice:secret@h/path%3Ftoken%3DINNERTOK88%26phone%3D1"
        out = core_redact.redact_url(mixed)
        self.assertNotIn("alice", out)
        self.assertNotIn("secret@h", out)
        self.assertIn("INNERTOK88", out, "混合编码内层 path 为 residual（docs/06 N8）")
        self.assertIn("path%3Ftoken", out)
        top = "https://alice%3Asecret%40h/path?token=TOK77"
        out2 = core_redact.redact_url(top)
        self.assertIn("token=***", out2)
        self.assertIn("alice%3Asecret%40h", out2, "顶层 percent-encoded userinfo 为 residual")
        self.assertNotIn("TOK77", out2)

    def test_goto_naked_userinfo_username_residual(self):
        # O7：`alice:secret@host/...` 无 scheme；password 组合/token 被已知值+URL 规则清洗，username 仍保留（residual）
        out = core_redact.redact_label("完成：goto alice:secret@site.example/path?token=RELTOK77")
        self.assertEqual(out, "完成：goto alice:***@site.example/path?token=***")
        self.assertNotIn("RELTOK77", out)
        self.assertNotIn("secret", out)
        self.assertIn("alice", out, "username residual 已在 docs/06 O2/O7 明列")
        nested = "完成：goto https://site/?next=alice:secret@site.example/path?token=INNERTOK88&phone=1"
        self.assertEqual(core_redact.redact_label(nested), nested, "嵌套裸 userinfo residual（未识别）")


class MultilineLabelBoundaryTest(unittest.TestCase):
    """O1：多行 `完成：` 标签也走结构策略（旧/手工标签不能借换行漏出非 URL 值）。"""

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


class ShotsIndexBadRowTest(unittest.TestCase):
    """B2/O3：归档 evidence/shots/index.jsonl 只保留 object+字符串 label；O3 stale index 既有行为。"""

    def _run_report(self, root: Path, run_id: str):
        return subprocess.run([sys.executable, "-m", "aatpy", "report", "--run", run_id, "--json"],
                              cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})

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
        # O3（既有行为，文档明示）：当前 run 没有 shots/index.jsonl 时，不清理上一轮遗留的
        # test-report/evidence/shots/index.jsonl；外发前需重新生成报告或手动清理旧 test-report/。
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


class R10KnownUrlRegressionTest(unittest.TestCase):
    """B1-A/B1-B（CODE-REVIEW-002）：完整 URL old-main R10 + 结构/片段/前缀 known 值不得删 ?/#。"""

    SECRET = "https://example.com/MYSECRET99"

    def test_b1a_full_url_known_followed_by_punctuation_chinese_continuation(self):
        cases = {
            f"Error: at {self.SECRET}. failed": "Error: at ***. failed",
            f"Error: at {self.SECRET}: timeout": "Error: at ***: timeout",
            f"失败：{self.SECRET}。": "失败：***。",
            f"失败：{self.SECRET}，请重试": "失败：***，请重试",
            f"失败：{self.SECRET}：超时": "失败：***：超时",
            f"失败：{self.SECRET}）": "失败：***）",
            f"Error: at {self.SECRET}... failed": "Error: at ***... failed",
            f"Error: at {self.SECRET}/more failed": "Error: at ***/more failed",
            f"Error: https://site.example/?next={self.SECRET}.&phone=1":
                "Error: https://site.example/?next=***.&phone=1",
            f"Error: https://site.example/?next={self.SECRET}，请重试":
                "Error: https://site.example/?next=***，请重试",
        }
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                out = core_redact.scrub_text(raw, [self.SECRET])
                self.assertEqual(out, want)
                self.assertNotIn("MYSECRET99", out)

    def test_b1a_full_url_known_followed_by_colon_port_like_still_masked(self):
        # `:8080` 是 URL 续写，不是句末；old main R10 仍整段 ***（不泄漏 path secret）
        raw = f"Error: at {self.SECRET}:8080 failed"
        out = core_redact.scrub_text(raw, [self.SECRET])
        self.assertNotIn("MYSECRET99", out)
        self.assertIn("***", out)

    def test_b1b_structural_known_multi_param_short_token(self):
        cases = [
            ("Error: https://alice:secret@h/p?token=S&token=SECRET99 failed", ["?token=S"]),
            ("Error: https://alice:secret@h/p?token=S&token=SECRET99 failed", ["/p?token=S"]),
            ("Error: https://alice:secret@h/p?token=S&token=SECRET99 failed", ["p?token=S"]),
            ("Error: https://alice:secret@h/p#token=S&token=FRAGTOK88 failed", ["#token=S"]),
            ("Error: https://alice:secret@h/p?&token=SECRET99 failed", ["?"]),
            ("Error: https://alice:secret@h/p?token=&token=SECRET99 failed", ["?token="]),
            ("Error: https://alice:secret@h/p?token=S&phone=13800138000&token=AB failed", ["?token=S"]),
        ]
        for raw, known in cases:
            with self.subTest(raw=raw, known=known):
                out = core_redact.scrub_text(raw, [known])
                for bad in ("SECRET99", "FRAGTOK88", "token=AB", "alice", "secret@h", "https://h/p***"):
                    self.assertNotIn(bad, out)
                self.assertIn("token=***", out)
                self.assertRegex(out, r"https://h/(?:p[?#]|p\?token=)")
        self.assertIn("phone=13800138000",
                      core_redact.scrub_text("Error: https://alice:secret@h/p?token=S&phone=13800138000&token=AB failed", ["?token=S"]))

    def test_b1b_nested_next_and_comma_separated(self):
        for sep in ("&", ","):
            with self.subTest(sep=sep):
                raw = (f"Error: https://alice:secret@h/p?token=S{sep}"
                       "next=https://u:pass@t/x?token=INNER88 failed")
                out = core_redact.scrub_text(raw, ["?token=S"])
                for bad in ("INNER88", "u:pass", "alice", "secret@h"):
                    self.assertNotIn(bad, out)
                self.assertIn("token=***", out)
        # 非逗号敏感首参：token 段整体遮罩，不泄漏后续 next userinfo
        raw = "Error: https://alice:secret@h/p?token=S,next=https://u:pass@t/x?token=INNER88 failed"
        self.assertNotIn("u:pass", core_redact.scrub_text(raw, ["?token=S"]))

    def test_b1b_full_url_sensitive_prefix_followed_alnum_no_leak(self):
        raw = "Error: https://h/p?token=SECRET99 failed"
        out = core_redact.scrub_text(raw, ["https://h/p?token=S"])
        self.assertNotIn("SECRET99", out)
        self.assertNotIn("ECRET99", out)
        self.assertIn("token=***", out)
