"""浏览器会话解析、标识与审计封装（W1 基础设施）。"""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from aatpy.cli.main import main
from aatpy.core.audit import (EVENTS, BrowserAudit, create_logger, redact_argv)
from aatpy.core.browser_session import (DEFAULT_SESSION, SESSION_MAX_LEN, browser_session_id,
                                        resolve_session)
from aatpy.core.config import DEFAULTS
from aatpy.core.errors import AatError

DEFAULT_ID = browser_session_id(DEFAULT_SESSION)


def _run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class SessionIdTest(unittest.TestCase):
    def test_id_is_deterministic_and_stable(self):
        first = browser_session_id("login")
        self.assertEqual(first, browser_session_id("login"), "同名跨命令必须稳定")
        self.assertEqual(first, first)
        self.assertTrue(first.startswith("bs-"))
        self.assertEqual(len(first), 3 + 12)
        self.assertNotEqual(first, browser_session_id("smoke"))

    def test_id_matches_spec_formula(self):
        import hashlib
        want = "bs-" + hashlib.sha256("登录会话".encode("utf-8")).hexdigest()[:12]
        self.assertEqual(browser_session_id("登录会话"), want, "会话名按 UTF-8 求 sha256")


class ResolveSessionTest(unittest.TestCase):
    def test_flag_wins_over_everything(self):
        name, sid, source = resolve_session(
            {"session": "login"}, {"browser": {"cliSession": "cfg"}}, fallback="question")
        self.assertEqual((name, source), ("login", "flag"))
        self.assertEqual(sid, browser_session_id("login"))

    def test_question_fallback_wins_over_config(self):
        name, sid, source = resolve_session(
            {}, {"browser": {"cliSession": "cfg"}}, fallback="from-q")
        self.assertEqual((name, source), ("from-q", "question"))
        self.assertEqual(sid, browser_session_id("from-q"))

    def test_config_used_when_no_flag_or_fallback(self):
        name, sid, source = resolve_session({}, {"browser": {"cliSession": "from-cfg"}})
        self.assertEqual((name, source), ("from-cfg", "config"))
        self.assertEqual(sid, browser_session_id("from-cfg"))

    def test_default_when_nothing_configured(self):
        for cfg in ({}, {"browser": {}}, DEFAULTS):
            name, sid, source = resolve_session({}, cfg)
            self.assertEqual((name, source, sid), (DEFAULT_SESSION, "default", DEFAULT_ID), cfg)

    def test_invalid_flag_is_usage_bad_value(self):
        for value in (True, "", "   ", "x" * (SESSION_MAX_LEN + 1), "a\x00b", "a\nb"):
            with self.subTest(value=repr(value)):
                with self.assertRaises(AatError) as e:
                    resolve_session({"session": value}, {})
                self.assertEqual(e.exception.code, "usage.bad-value")
                self.assertEqual(e.exception.exit_code, 2)
                self.assertIn("--session", e.exception.fix)

    def test_max_len_and_chinese_names_allowed(self):
        long_ok = "会" * SESSION_MAX_LEN
        name, _, source = resolve_session({"session": long_ok}, {})
        self.assertEqual((name, source), (long_ok, "flag"))
        name, _, source = resolve_session({"session": "登录-1.a_b"}, {})
        self.assertEqual((name, source), ("登录-1.a_b", "flag"))

    def test_bad_config_type_is_content_config_bad(self):
        for value in (123, "", "  ", None, True, "x" * (SESSION_MAX_LEN + 1)):
            with self.subTest(value=repr(value)):
                with self.assertRaises(AatError) as e:
                    resolve_session({}, {"browser": {"cliSession": value}})
                self.assertEqual(e.exception.code, "content.config-bad")
                self.assertEqual(e.exception.exit_code, 1)
                self.assertIn("browser.cliSession", e.exception.fix)

    def test_bad_config_still_reported_when_flag_given(self):
        with self.assertRaises(AatError) as e:
            resolve_session({"session": "login"}, {"browser": {"cliSession": 7}})
        self.assertEqual(e.exception.code, "content.config-bad")


class RedactArgvTest(unittest.TestCase):
    def test_password_stdin_does_not_mask_next_argument(self):
        argv = ["login", "--password-stdin", "--save", "auth.json", "--json"]
        out = redact_argv(argv)
        self.assertEqual(out, argv, "--password-stdin 是布尔 flag，不能吃掉 --save")

    def test_password_env_value_is_masked(self):
        out = redact_argv(["login", "--password-env", "AAT_LOGIN_PASSWORD", "--url", "http://x"])
        self.assertNotIn("AAT_LOGIN_PASSWORD", " ".join(out))
        self.assertIn("--password-env", out)
        self.assertIn("***", out)
        self.assertIn("http://x", out, "后续普通参数不能被误伤")

    def test_password_and_captcha_still_masked(self):
        out = redact_argv(["login", "--password", "S3cret!", "--captcha", "1870"])
        joined = " ".join(out)
        self.assertNotIn("S3cret!", joined)
        self.assertNotIn("1870", joined)

    def test_save_only_is_not_sensitive(self):
        argv = ["login", "--save-only", "--save", "auth.json", "--session", "login"]
        self.assertEqual(redact_argv(argv), argv)

    def test_do_fill_positional_value_is_masked(self):
        self.assertEqual(redact_argv(["do", "fill", "密码框", "Sec!ret9", "--json"]),
                         ["do", "fill", "密码框", "***", "--json"])
        self.assertEqual(redact_argv(["do", "fill", "密码框", "Sec!ret9", "--session", "login"]),
                         ["do", "fill", "密码框", "***", "--session", "login"])
        self.assertEqual(redact_argv(["do", "--session", "login", "fill", "密码框", "Sec!ret9"]),
                         ["do", "--session", "login", "fill", "密码框", "***"])
        self.assertEqual(redact_argv(["do", "fill", "--url", "http://x", "密码框", "Sec!ret9"]),
                         ["do", "fill", "--url", "http://x", "密码框", "***"])
        self.assertEqual(redact_argv(["do", "fill", "密码框", "Sec!ret9"], command="do"),
                         ["do", "fill", "密码框", "***"])
        # 额外位置参数也一并打码，避免多写的值漏进日志
        self.assertEqual(redact_argv(["do", "fill", "标签", "v1", "v2"]),
                         ["do", "fill", "标签", "***", "***"])

    def test_other_do_actions_and_commands_keep_positional_values(self):
        self.assertEqual(redact_argv(["do", "click", "查询"]), ["do", "click", "查询"])
        self.assertEqual(redact_argv(["do", "goto", "http://x/a"]), ["do", "goto", "http://x/a"])
        # 不是 do 命令时，同样的 fill 位置参数不动（避免误伤普通参数）
        self.assertEqual(redact_argv(["plan", "fill", "标签", "值"]), ["plan", "fill", "标签", "值"])
        self.assertEqual(redact_argv(["other", "fill", "标签", "值"], command="other"),
                         ["other", "fill", "标签", "值"])

    def test_create_logger_masks_do_fill_value_in_command_start(self):
        with tempfile.TemporaryDirectory() as d:
            logger = create_logger(d, "do", ["do", "fill", "密码框", "Sec!ret9", "--json"])
            logger.end(0)
            events = _events(next((Path(d) / ".aat" / "logs").glob("*.jsonl")))
            self.assertEqual(events[0]["argv"], ["do", "fill", "密码框", "***", "--json"])
            self.assertNotIn("Sec!ret9", json.dumps(events, ensure_ascii=False))


class EventTableTest(unittest.TestCase):
    def test_events_contract(self):
        self.assertEqual(EVENTS, ("command.start", "command.end", "file.write",
                                  "browser.session", "browser.action", "human.intervention"))


class BrowserAuditTest(unittest.TestCase):
    def test_session_and_action_and_human_payloads(self):
        with tempfile.TemporaryDirectory() as d:
            logger = create_logger(d, "do", ["do", "close"])
            audit = BrowserAudit(logger, browser_session="login",
                                 browser_session_id=browser_session_id("login"))
            audit.session("flag")
            audit.action("click", target="查询", evidence=".aat/explore/x/click-1.png")
            audit.human("captcha", "requested", image=".aat/login/captcha.png")
            logger.end(0)
            events = _events(next((Path(d) / ".aat" / "logs").glob("*.jsonl")))
            self.assertEqual([e["event"] for e in events],
                             ["command.start", "browser.session", "browser.action",
                              "human.intervention", "command.end"])
            session, action, human = events[1], events[2], events[3]
            self.assertEqual(session["driver"], "cli")
            self.assertEqual(session["browserSessionId"], browser_session_id("login"))
            self.assertEqual(session["browserSession"], "login")
            self.assertEqual(session["source"], "flag")
            self.assertEqual(action["action"], "click")
            self.assertTrue(action["ok"])
            self.assertEqual(action["target"], "查询")
            self.assertEqual(action["browserSessionId"], browser_session_id("login"))
            self.assertEqual(human["kind"], "captcha")
            self.assertEqual(human["phase"], "requested")
            self.assertEqual(human["image"], ".aat/login/captcha.png")

    def test_noop_without_logger(self):
        audit = BrowserAudit(None)
        self.assertIsNone(audit.session("default"))
        self.assertIsNone(audit.action("open", target="http://x"))
        self.assertIsNone(audit.human("manual-login", "completed"))
        self.assertIsNone(audit.run_id)

    def test_error_truncated_and_unknown_fields_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            logger = create_logger(d, "do", ["do", "click"])
            audit = BrowserAudit(logger, browser_session="s", browser_session_id="bs-x")
            audit.action("fill", ok=False, target="标签", error="e" * 900,
                         value="绝密填充值", page_text="整页正文")
            logger.end(1)
            action = _events(next((Path(d) / ".aat" / "logs").glob("*.jsonl")))[1]
            self.assertEqual(len(action["error"]), 300)
            self.assertNotIn("value", action)
            self.assertNotIn("page_text", action)
            self.assertEqual(action["target"], "标签")

    def test_pytest_driver_has_null_session_fields(self):
        with tempfile.TemporaryDirectory() as d:
            logger = create_logger(d, "recon", ["recon"])
            audit = BrowserAudit(logger, browser_session=None, browser_session_id=None, driver="pytest")
            audit.session("driver")
            logger.end(0)
            events = _events(next((Path(d) / ".aat" / "logs").glob("*.jsonl")))
            self.assertEqual(events[1]["driver"], "pytest")
            self.assertIsNone(events[1]["browserSessionId"])
            self.assertIsNone(events[1]["browserSession"])
            self.assertEqual(events[1]["source"], "driver")


class NoLogTest(unittest.TestCase):
    def test_no_log_never_creates_logs_dir(self):
        with tempfile.TemporaryDirectory() as d:
            code, _, err = _run_main(["plan", "lint", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(code, 1, err)
            self.assertFalse((Path(d) / ".aat" / "logs").exists())


if __name__ == "__main__":
    unittest.main()
