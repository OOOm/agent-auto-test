"""CLI 驱动（@playwright/cli）：不依赖 greenlet 的那条路。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aatpy.core.clidriver import CliDriver, CliError  # noqa: E402
from aatpy.core.errors import AatError  # noqa: E402

ALERT_BLOCKED = (
    'run-code is blocked by an open "alert" dialog with message '
    '"系统有新版本可用，点击确定刷新页面，获取最新功能和改进！"; '
    'run dialog-accept or dialog-dismiss first.'
)


def fake_run(stdout="", returncode=0, stderr=""):
    return mock.Mock(returncode=returncode, stdout=stdout, stderr=stderr)


def run_code_js(args):
    """mock CliDriver._run 时把 run-code 的 --filename 参数换成文件内容（调用时文件还在）。

    Windows 上 run-code 的 JS 一律走 --filename（cmd.exe 会拆含元字符的 inline JS），
    其它平台小 JS 仍是 inline；断言统一用这个函数取 JS。
    """
    if args and args[0] == "run-code" and len(args) > 1 and str(args[1]).startswith("--filename="):
        try:
            return (args[0], Path(args[1].split("=", 1)[1]).read_text(encoding="utf-8")) + tuple(args[2:])
        except OSError:
            return args
    return args


class CliDriverTest(unittest.TestCase):
    def test_run_code_parses_json_string(self):
        d = CliDriver("fake-cli")
        out = json.dumps(json.dumps({"title": "x", "n": 2})) + "\n### Ran Playwright code\n"
        with mock.patch("subprocess.run", return_value=fake_run(stdout=out)):
            self.assertEqual(d.run_code("async page => 1"), {"title": "x", "n": 2})

    def test_run_code_plain_string(self):
        d = CliDriver("fake-cli")
        with mock.patch("subprocess.run", return_value=fake_run(stdout=json.dumps("hello") + "\n")):
            self.assertEqual(d.run_code("async page => 'hello'"), "hello")

    def test_large_run_code_goes_through_filename_file(self):
        """0.9.6 实测：72 KB auth-state 的 JS 拼在 argv 里 → WinError 206 → 误报缺 node。长 JS 走文件。"""
        d = CliDriver("fake-cli")
        js = "async page => ({" + "x" * 7000 + "})"
        seen = {}

        def fake(cmd, **kw):
            seen["cmd"] = cmd
            path = next((a.split("=", 1)[1] for a in cmd if a.startswith("--filename=")), None)
            seen["path"] = path
            if path:
                seen["content"] = Path(path).read_text(encoding="utf-8")
            return fake_run(stdout=json.dumps("ok") + "\n")

        with mock.patch("subprocess.run", side_effect=fake):
            out = d.run_code(js)
        self.assertEqual(out, "ok")
        self.assertTrue(any(a.startswith("--filename=") for a in seen["cmd"]), "长 JS 走 --filename")
        self.assertEqual(seen["content"], js)
        self.assertFalse(Path(seen["path"]).exists(), "临时文件用完即删")

    def test_small_run_code_inline_except_windows(self):
        d = CliDriver("fake-cli")
        with mock.patch("subprocess.run", return_value=fake_run(stdout=json.dumps(1) + "\n")) as m:
            self.assertEqual(d.run_code("async page => 1"), 1)
        cmdline = " ".join(m.call_args[0][0])
        if sys.platform == "win32":
            self.assertIn("--filename", cmdline, "Windows 上 JS 永远走 --filename，避开 cmd.exe 拆解")
        else:
            self.assertNotIn("--filename", cmdline)

    def test_winerror_206_maps_to_cli_too_long_not_missing_cli(self):
        d = CliDriver("fake-cli")
        err = FileNotFoundError("[WinError 206] 文件名或扩展名太长")
        err.winerror = 206
        with mock.patch("subprocess.run", side_effect=err):
            with self.assertRaises(AatError) as caught:
                d.open("http://x/")
        self.assertEqual(caught.exception.code, "env.cli-too-long")
        self.assertNotIn("找不到 CLI 命令", caught.exception.message)

    def test_nonzero_exit_raises(self):
        d = CliDriver("fake-cli")
        with mock.patch("subprocess.run", return_value=fake_run(returncode=1, stderr="boom")):
            with self.assertRaises(CliError):
                d.open("http://x/")

    def test_timeout_maps_to_env_error(self):
        import subprocess as sp
        d = CliDriver("fake-cli", timeout=1)
        with mock.patch("subprocess.run", side_effect=sp.TimeoutExpired("x", 1)):
            with self.assertRaises(Exception) as e:
                d.open("http://x/")
            self.assertIn("timeout", str(e.exception.code))

    def test_timeout_message_is_safe_summary_without_js_or_url(self):
        """R4：超时消息只报子命令名，绝不拼 run-code 的 JS 或带凭据 URL。"""
        import subprocess as sp
        d = CliDriver("fake-cli", timeout=1)
        with mock.patch("subprocess.run", side_effect=sp.TimeoutExpired("x", 1)):
            with self.assertRaises(AatError) as caught:
                d.run_code('async page => fill("SECRET_VALUE")')
        msg = str(caught.exception)
        self.assertEqual(caught.exception.code, "env.cli-timeout")
        self.assertIn("run-code", msg)
        self.assertIn("参数已省略", msg)
        self.assertNotIn("SECRET_VALUE", msg)
        self.assertNotIn("async page", msg)
        with mock.patch("subprocess.run", side_effect=sp.TimeoutExpired("x", 1)):
            with self.assertRaises(AatError) as caught2:
                d.open("https://alice:secret@h/x?token=TOK")
        msg2 = str(caught2.exception)
        self.assertIn("open", msg2)
        for bad in ("alice", "secret", "TOK", "https://"):
            self.assertNotIn(bad, msg2)

    def test_open_passes_url(self):
        d = CliDriver("fake-cli")
        with mock.patch("subprocess.run", return_value=fake_run()) as run:
            d.open("http://127.0.0.1:4173/index.html")
            calls = [c[0][0] for c in run.call_args_list]
            opened = next(c for c in calls if c[1] == "open")
            self.assertEqual(opened[:2], ["fake-cli", "open"])
            self.assertIn("http://127.0.0.1:4173/index.html", opened)
            self.assertTrue(any(c[1] == "dialog-dismiss" for c in calls),
                            "open 之后要关一次弹窗（站点常有版本更新 alert）")


class ReconCliTest(unittest.TestCase):
    def test_recon_via_cli_writes_same_facts_and_keeps_session(self):
        from aatpy.cli.commands import recon
        from aatpy.core.browser_session import browser_session_id as recon_session_id
        import tempfile

        nodes = [{"tag": "button", "role": "button", "text": "查询", "visible": True,
                  "rect": {"x": 1, "y": 2, "w": 3, "h": 4}}]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            (root / ".aat" / "config.json").write_text(
                json.dumps({"browser": {"driver": "cli", "cli": "fake-cli"}}), encoding="utf-8")
            created = []

            class FakeDriver:
                def __init__(self, *a, **k):
                    self.session = k.get("session")
                    self.closed = False
                    created.append(self)

                def navigate(self, url, headed=False):
                    return True

                def current_url(self, timeout=15):
                    return "http://x/"

                def run_code(self, js, timeout=None, dialog_retry=False):
                    if "COLLECT" in js or "querySelectorAll" in js:
                        return nodes
                    return "标题"

                def dismiss_dialog(self):
                    pass

                def screenshot(self, path):
                    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n")

                def close(self):
                    self.closed = True

            with mock.patch("aatpy.core.clidriver.CliDriver", FakeDriver):
                r = recon.run({"root": root, "flags": {"url": "http://x/", "driver": "cli",
                                                       "session": "login"}, "sub": None})
            facts = json.loads((root / ".aat" / "facts" / "x.json").read_text(encoding="utf-8"))
            self.assertEqual(facts["driver"], "cli")
            self.assertEqual(facts["title"], "标题")
            self.assertEqual(len(facts["anchors"]), 1)
            self.assertEqual(facts["anchors"][0]["rect"], {"x": 1, "y": 2, "w": 3, "h": 4})
            self.assertTrue((root / ".aat" / "facts" / "x.png").is_file())
            self.assertEqual(facts["browserSession"], "login")
            self.assertEqual(facts["browserSessionId"], recon_session_id("login"))
            self.assertEqual(created[-1].session, "login", "recon 必须把 --session 传给 CLI（修旧 bug）")
            self.assertFalse(created[-1].closed, "recon 成功也不许隐式 close 会话")


if __name__ == "__main__":
    unittest.main()


class VendoredNodeTest(unittest.TestCase):
    """随包 node/ 目录：有就用它，没有才退回 npx。"""

    def test_uses_vendored_cli_when_present(self):
        import tempfile
        from aatpy.core.clidriver import resolve_command
        with tempfile.TemporaryDirectory() as d:
            js = Path(d) / "@playwright" / "cli" / "playwright-cli.js"
            js.parent.mkdir(parents=True)
            js.write_text("", encoding="utf-8")
            self.assertEqual(resolve_command(None, node_root=d), ["node", str(js)])

    def test_falls_back_to_npx_without_vendored(self):
        from aatpy.core.clidriver import DEFAULT_CLI, resolve_command
        import shlex
        with __import__("tempfile").TemporaryDirectory() as d:
            self.assertEqual(resolve_command(None, node_root=d), shlex.split(DEFAULT_CLI))

    def test_run_node_prefers_vendored_test_cli(self):
        import tempfile
        from aatpy.core import node_runner
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cli = root / "node_modules" / "@playwright" / "test" / "cli.js"
            cli.parent.mkdir(parents=True)
            cli.write_text("", encoding="utf-8")
            seen = {}

            def fake(cmd, **kw):
                seen["cmd"] = cmd
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(node_runner.subprocess, "run", side_effect=fake):
                node_runner.run_node(root, root / "run", {})
            self.assertEqual(seen["cmd"][:2], ["node", str(cli)])


class CliDriverSessionTest(unittest.TestCase):
    """会话原语：current_url / is_open / navigate / dialog（不启动真浏览器）。"""

    def test_list_command_also_injects_session(self):
        """ATO-2026-029 R6：browser.cli 配成参数数组时也必须注入 -s=<session>。"""
        self.assertEqual(CliDriver(["fake"], session="login").argv,
                         ["fake", "-s=login"])
        self.assertEqual(CliDriver(["fake"]).argv, ["fake"])
        self.assertEqual(CliDriver(["node", "/x/playwright-cli.js"], session="login").argv,
                         ["node", "/x/playwright-cli.js", "-s=login"])
        self.assertEqual(
            CliDriver(["node", "/x/playwright-cli.js", "--config", "/cfg"],
                      session="s2").argv,
            ["node", "/x/playwright-cli.js", "-s=s2", "--config", "/cfg"])
        self.assertEqual(CliDriver([sys.executable, "/x/fake_cli.py"], session="s").argv,
                         [sys.executable, "/x/fake_cli.py", "-s=s"])
        self.assertEqual(CliDriver(["npx", "-y", "@playwright/cli"], session="s").argv,
                         ["npx", "-y", "@playwright/cli", "-s=s"])
        self.assertEqual(CliDriver("fake-cli", session="s").argv, ["fake-cli", "-s=s"])
        # 配置命令已显式含 -s=/--session：以配置为准、不重复注入（REV-29 m6）
        for argv in (["fake", "-s=login"], ["fake", "--session=login"],
                     ["fake", "-s", "login"], ["fake", "--session", "login"],
                     ["node", "/x/playwright-cli.js", "-s=login"],
                     ["npx", "-y", "@playwright/cli", "--session", "login"]):
            with self.subTest(argv=argv):
                self.assertEqual(CliDriver(argv, session="default").argv, argv)
        self.assertEqual(CliDriver("fake-cli -s=login", session="default").argv,
                         ["fake-cli", "-s=login"])

    def test_cwd_is_passed_to_subprocess_and_defaults_to_none(self):
        """ATO-2026-029 R12：CliDriver cwd 透传 subprocess（缺省 None 保持旧行为）。"""
        with tempfile.TemporaryDirectory() as d:
            drv = CliDriver(["fake"], cwd=d)
            self.assertEqual(drv.cwd, d)
            with mock.patch("subprocess.run", return_value=fake_run(stdout="ok")) as run:
                drv._run("open", "http://x")
            self.assertEqual(run.call_args.kwargs.get("cwd"), d)
        self.assertIsNone(CliDriver(["fake"]).cwd)
        with mock.patch("subprocess.run", return_value=fake_run(stdout="ok")) as run:
            CliDriver(["fake"])._run("open", "http://x")
        self.assertIsNone(run.call_args.kwargs.get("cwd"))

    def test_current_url_returns_url_when_open(self):
        d = CliDriver(["fake"])
        with mock.patch.object(d, "run_code", return_value="http://x/home") as rc:
            self.assertEqual(d.current_url(), "http://x/home")
            self.assertIn("page.url()", rc.call_args[0][0])
            self.assertEqual(rc.call_args.kwargs.get("timeout"), 15)

    def test_current_url_returns_none_when_not_open(self):
        d = CliDriver(["fake"])
        with mock.patch.object(d, "run_code", side_effect=CliError("Error: browser is not open")):
            self.assertIsNone(d.current_url())

    def test_current_url_reraises_other_errors(self):
        d = CliDriver(["fake"])
        with mock.patch.object(d, "run_code", side_effect=CliError("dialog blocks page")):
            with self.assertRaises(CliError):
                d.current_url()

    def test_is_open_uses_current_url(self):
        d = CliDriver(["fake"])
        with mock.patch.object(d, "current_url", return_value="http://x"):
            self.assertTrue(d.is_open())
        with mock.patch.object(d, "current_url", return_value=None):
            self.assertFalse(d.is_open())

    def test_navigate_reuses_open_session_with_goto(self):
        d = CliDriver(["fake"])
        calls = []
        with mock.patch.object(d, "is_open", return_value=True), \
             mock.patch.object(d, "_run", side_effect=lambda *a, **k: calls.append(a) or ""):
            self.assertFalse(d.navigate("http://x/next", headed=True))
        self.assertEqual(calls, [("goto", "http://x/next"), ("dialog-dismiss",)],
                         "已开会话不许再 open（会丢 sessionStorage）；goto 成功后 dismiss 一次")

    def test_navigate_opens_when_session_closed(self):
        d = CliDriver(["fake"])
        calls = []
        with mock.patch.object(d, "is_open", return_value=False), \
             mock.patch.object(d, "_run", side_effect=lambda *a, **k: calls.append(a) or ""):
            self.assertTrue(d.navigate("http://x/login", headed=True))
        self.assertEqual(calls[0], ("open", "http://x/login", "--headed"))
        self.assertEqual(calls[-1], ("dialog-dismiss",), "open 仍自动 dismiss 一次（v0.8.0 回归）")

    def test_dialog_maps_modes_and_does_not_swallow(self):
        d = CliDriver(["fake"])
        with mock.patch.object(d, "_run", return_value="") as run:
            d.dialog("dismiss")
            d.dialog("accept")
        self.assertEqual([c[0][0] for c in run.call_args_list], ["dialog-dismiss", "dialog-accept"])
        with mock.patch.object(d, "_run", side_effect=CliError("no dialog")):
            with self.assertRaises(CliError):
                d.dialog("accept")
        with self.assertRaises(ValueError):
            d.dialog("approve")

    def test_run_code_accepts_timeout(self):
        d = CliDriver(["fake"])
        with mock.patch.object(d, "_run", return_value=json.dumps(json.dumps("ok")) + "\n") as run:
            self.assertEqual(d.run_code("async page => 1", timeout=7), "ok")
        self.assertEqual(run.call_args.kwargs.get("timeout"), 7)

    def test_apply_storage_state_reuses_open_session(self):
        import json as _json
        import tempfile
        state = {"cookies": [{"name": "sid", "value": "x"}], "origins": []}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth-state.json"
            p.write_text(_json.dumps(state), encoding="utf-8")
            drv = CliDriver(["fake"])
            calls = []
            with mock.patch.object(drv, "is_open", return_value=True), \
                 mock.patch.object(drv, "_run", side_effect=lambda *a, **k: calls.append(a) or ""), \
                 mock.patch.object(drv, "run_code", side_effect=lambda js, **k: calls.append(("js", js)) or None):
                drv.apply_storage_state(p, "http://h/page")
            self.assertFalse([c for c in calls if c and c[0] == "open"],
                             "会话已开时不要重新 open")
            self.assertIn("goto", " ".join(str(c) for c in calls))

    def test_apply_storage_state_opens_when_closed(self):
        import json as _json
        import tempfile
        state = {"cookies": [], "origins": []}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth-state.json"
            p.write_text(_json.dumps(state), encoding="utf-8")
            drv = CliDriver(["fake"])
            calls = []
            with mock.patch.object(drv, "is_open", return_value=False), \
                 mock.patch.object(drv, "_run", side_effect=lambda *a, **k: calls.append(a) or ""), \
                 mock.patch.object(drv, "run_code", side_effect=lambda js, **k: calls.append(("js", js)) or None):
                drv.apply_storage_state(p, "http://h/page")
            self.assertEqual(calls[0], ("open", "http://h/page"))
            self.assertEqual(calls[1], ("dialog-dismiss",), "open() 自带 open 后 dismiss")
            self.assertIn("goto", " ".join(str(c) for c in calls))


class DialogBlockedTest(unittest.TestCase):
    """F1（#163）+ #215 3a：被弹窗挡的 run-code → dismiss + 有限次重试（opt-in，不改 `do` 语义）。"""

    def test_dialog_blocked_detection(self):
        from aatpy.core.clidriver import dialog_blocked
        self.assertTrue(dialog_blocked(CliError(ALERT_BLOCKED)))
        self.assertTrue(dialog_blocked(RuntimeError(ALERT_BLOCKED)))
        for text in ("Error: boom", "", "Error: run-code failed while evaluating code",
                     "Error: dialog not found", "Error: no dialog is open"):
            self.assertFalse(dialog_blocked(CliError(text)), text)

    def test_run_code_dialog_retry_dismisses_once_and_retries(self):
        d = CliDriver(["fake"])
        calls = []
        runs = {"n": 0}

        def fake(*args, **kw):
            calls.append(args)
            if args[0] == "dialog-dismiss":
                return ""
            runs["n"] += 1
            if runs["n"] == 1:
                raise CliError(ALERT_BLOCKED)
            return json.dumps(json.dumps({"ok": 1})) + "\n"

        with mock.patch.object(d, "_run", side_effect=fake):
            self.assertEqual(d.run_code("async page => 1", dialog_retry=True), {"ok": 1})
        self.assertEqual([c[0] for c in calls], ["run-code", "dialog-dismiss", "run-code"])
        self.assertEqual(runs["n"], 2)

    def test_run_code_dialog_retry_succeeds_after_two_blocked_attempts(self):
        """#215 3a：第一次 dismiss 后页面再次弹 alert，第二次 dismiss 后第三次调用成功。"""
        d = CliDriver(["fake"])
        calls = []
        runs = {"n": 0}

        def fake(*args, **kw):
            calls.append(args)
            if args[0] == "dialog-dismiss":
                return ""
            runs["n"] += 1
            if runs["n"] < 3:
                raise CliError(ALERT_BLOCKED)
            return json.dumps(json.dumps({"ok": 3})) + "\n"

        with mock.patch.object(d, "_run", side_effect=fake), \
             mock.patch("aatpy.core.clidriver.time.sleep", return_value=None):
            self.assertEqual(d.run_code("async page => 1", dialog_retry=True), {"ok": 3})
        self.assertEqual(runs["n"], 3)
        self.assertEqual([c[0] for c in calls],
                         ["run-code", "dialog-dismiss", "run-code", "dialog-dismiss", "run-code"])

    def test_run_code_dialog_retry_gives_up_after_three_retries(self):
        d = CliDriver(["fake"])
        calls = []

        def fake(*args, **kw):
            calls.append(args)
            if args[0] == "dialog-dismiss":
                return ""
            raise CliError(ALERT_BLOCKED)

        with mock.patch.object(d, "_run", side_effect=fake), \
             mock.patch("aatpy.core.clidriver.time.sleep", return_value=None):
            with self.assertRaises(CliError) as caught:
                d.run_code("async page => 1", dialog_retry=True)
        self.assertIn("blocked by an open", str(caught.exception))
        self.assertEqual([c[0] for c in calls],
                         ["run-code", "dialog-dismiss"] * 3 + ["run-code"],
                         "有限次重试（3 次）后上抛最终错误，不无限循环")

    def test_run_code_dialog_retry_not_used_for_other_errors(self):
        d = CliDriver(["fake"])
        calls = []

        def fake(*args, **kw):
            calls.append(args)
            raise CliError("Error: boom")

        with mock.patch.object(d, "_run", side_effect=fake):
            with self.assertRaises(CliError) as caught:
                d.run_code("async page => 1", dialog_retry=True)
        self.assertEqual(str(caught.exception), "Error: boom")
        self.assertEqual([c[0] for c in calls], ["run-code"], "非 dialog 错误不 dismiss、不重试")

    def test_run_code_default_does_not_auto_dismiss(self):
        d = CliDriver(["fake"])
        calls = []

        def fake(*args, **kw):
            calls.append(args)
            raise CliError(ALERT_BLOCKED)

        with mock.patch.object(d, "_run", side_effect=fake):
            with self.assertRaises(CliError) as caught:
                d.run_code("async page => 1")   # 默认 dialog_retry=False：do click/fill 语义不变
        self.assertEqual(str(caught.exception), ALERT_BLOCKED)
        self.assertEqual([c[0] for c in calls], ["run-code"], "默认不得 dismiss / 重试")

    def test_current_url_dismisses_blocking_dialog_and_retries(self):
        d = CliDriver(["fake"])
        calls = []
        runs = {"n": 0}

        def fake(*args, **kw):
            calls.append(args)
            if args[0] == "dialog-dismiss":
                return ""
            runs["n"] += 1
            if runs["n"] == 1:
                raise CliError(ALERT_BLOCKED)
            return json.dumps(json.dumps("http://x/home")) + "\n"

        with mock.patch.object(d, "_run", side_effect=fake):
            self.assertEqual(d.current_url(), "http://x/home")
        self.assertEqual([c[0] for c in calls], ["run-code", "dialog-dismiss", "run-code"])

    def test_is_open_dismisses_blocking_dialog_then_true(self):
        d = CliDriver(["fake"])
        calls = []
        runs = {"n": 0}

        def fake(*args, **kw):
            calls.append(args)
            if args[0] == "dialog-dismiss":
                return ""
            runs["n"] += 1
            if runs["n"] == 1:
                raise CliError(ALERT_BLOCKED)
            return json.dumps(json.dumps("http://x/home")) + "\n"

        with mock.patch.object(d, "_run", side_effect=fake):
            self.assertTrue(d.is_open())
        self.assertEqual([c[0] for c in calls], ["run-code", "dialog-dismiss", "run-code"])

    def test_apply_storage_state_opens_via_open_and_dismisses(self):
        state = {"cookies": [], "origins": []}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth-state.json"
            p.write_text(json.dumps(state), encoding="utf-8")
            drv = CliDriver(["fake"])
            calls = []

            def fake(*args, **kw):
                calls.append(args)
                return ""

            with mock.patch.object(drv, "is_open", return_value=False), \
                 mock.patch.object(drv, "_run", side_effect=fake):
                drv.apply_storage_state(p, "http://h/page")
        self.assertEqual(calls[0], ("open", "http://h/page"))
        self.assertEqual(calls[1], ("dialog-dismiss",), "open() 自带 open 后 dismiss")
        self.assertEqual([c[0] for c in calls],
                         ["open", "dialog-dismiss", "goto", "dialog-dismiss", "run-code", "dialog-dismiss"],
                         "goto 后显式 reload 让 addInitScript 生效，再 dismiss")

    def test_apply_storage_state_reloads_after_goto(self):
        """#215 3b：同 URL goto 可能不重新加载文档 → 必须显式 page.reload() 让 initScript 执行。"""
        state = {"cookies": [], "origins": [{"origin": "http://h", "localStorage": [],
                                              "sessionStorage": [{"name": "token",
                                                                  "value": "SECRET_SS"}]}]}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth-state.json"
            p.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            drv = CliDriver(["fake"])
            calls = []

            def fake(*a, **k):
                calls.append(run_code_js(a))
                return ""

            with mock.patch.object(drv, "is_open", return_value=True), \
                 mock.patch.object(drv, "_run", side_effect=fake):
                drv.apply_storage_state(p, "http://h/page")
        names = [c[0] for c in calls]
        self.assertEqual(names, ["run-code", "goto", "dialog-dismiss", "run-code", "dialog-dismiss"])
        reload_call = calls[3]
        self.assertEqual(reload_call[0], "run-code")
        self.assertIn("page.reload()", reload_call[1])
        self.assertNotIn("SECRET_SS", reload_call[1], "reload 的 JS 不带 auth-state 值")

    def test_apply_storage_state_reload_retries_after_dialog(self):
        state = {"cookies": [], "origins": []}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth-state.json"
            p.write_text(json.dumps(state), encoding="utf-8")
            drv = CliDriver(["fake"])
            calls = []
            blocked = {"done": False}

            def fake(*args, **kw):
                args = run_code_js(args)
                calls.append(args)
                if (args[0] == "run-code" and "page.reload()" in args[1]
                        and not blocked["done"]):
                    blocked["done"] = True
                    raise CliError(ALERT_BLOCKED)
                return ""

            with mock.patch.object(drv, "is_open", return_value=True), \
                 mock.patch.object(drv, "_run", side_effect=fake), \
                 mock.patch("aatpy.core.clidriver.time.sleep", return_value=None):
                drv.apply_storage_state(p, "http://h/page")
        self.assertEqual([c[0] for c in calls],
                         ["goto", "dialog-dismiss", "run-code", "dialog-dismiss",
                          "run-code", "dialog-dismiss"])

    def test_apply_storage_state_retries_init_script_after_dialog(self):
        state = {"cookies": [], "origins": [{"origin": "http://h", "localStorage": [],
                                              "sessionStorage": [{"name": "token", "value": "SECRET_SS"}]}]}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth-state.json"
            p.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            drv = CliDriver(["fake"])
            calls = []
            blocked = {"done": False}

            def fake(*args, **kw):
                args = run_code_js(args)
                calls.append(args)
                if args[0] == "run-code" and "addInitScript" in args[1] and not blocked["done"]:
                    blocked["done"] = True
                    raise CliError(ALERT_BLOCKED)
                return ""

            with mock.patch.object(drv, "is_open", return_value=True), \
                 mock.patch.object(drv, "_run", side_effect=fake):
                drv.apply_storage_state(p, "http://h/page")
        self.assertFalse([c for c in calls if c[0] == "open"], "已开会话不重新 open")
        self.assertEqual([c[0] for c in calls],
                         ["run-code", "dialog-dismiss", "run-code", "goto", "dialog-dismiss",
                          "run-code", "dialog-dismiss"])
        self.assertTrue(any("addInitScript" in c[1] for c in calls if c[0] == "run-code"))

    def test_apply_storage_state_goto_blocked_dismisses_and_retries(self):
        state = {"cookies": [], "origins": []}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth-state.json"
            p.write_text(json.dumps(state), encoding="utf-8")
            drv = CliDriver(["fake"])
            calls = []
            blocked = {"done": False}

            def fake(*args, **kw):
                calls.append(args)
                if args[0] == "goto" and not blocked["done"]:
                    blocked["done"] = True
                    raise CliError(ALERT_BLOCKED)
                return ""

            with mock.patch.object(drv, "is_open", return_value=True), \
                 mock.patch.object(drv, "_run", side_effect=fake):
                drv.apply_storage_state(p, "http://h/page")
        self.assertEqual([c[0] for c in calls],
                         ["goto", "dialog-dismiss", "goto", "dialog-dismiss",
                          "run-code", "dialog-dismiss"])

    def test_apply_storage_state_dialog_persisting_keeps_fixed_summary(self):
        """弹窗持续挡 addInitScript：有限次重试后仍按固定 step 摘要报错（不回显 JS/凭据）。"""
        state = {"cookies": [], "origins": [{"origin": "http://h", "localStorage": [],
                                              "sessionStorage": [{"name": "token", "value": "SECRET_SS"}]}]}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth-state.json"
            p.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            drv = CliDriver(["fake"])
            calls = []

            def fake(*args, **kw):
                calls.append(args)
                if args[0] == "dialog-dismiss":
                    return ""
                raise CliError(ALERT_BLOCKED + " " + args[1])

            with mock.patch.object(drv, "is_open", return_value=True), \
                 mock.patch.object(drv, "_run", side_effect=fake), \
                 mock.patch("aatpy.core.clidriver.time.sleep", return_value=None):
                with self.assertRaises(CliError) as caught:
                    drv.apply_storage_state(p, "http://h/page")
        self.assertIn("auth-state 注入失败（addInitScript 步骤）", str(caught.exception))
        self.assertIn("原文已隐去", str(caught.exception))
        self.assertNotIn("SECRET_SS", str(caught.exception))
        self.assertEqual([c[0] for c in calls],
                         ["run-code", "dialog-dismiss"] * 3 + ["run-code"],
                         "重试 3 次后上抛最终错误")

    def test_navigate_goto_blocked_dismisses_and_retries(self):
        d = CliDriver(["fake"])
        calls = []
        blocked = {"done": False}

        def fake(*args, **kw):
            calls.append(args)
            if args[0] == "goto" and not blocked["done"]:
                blocked["done"] = True
                raise CliError(ALERT_BLOCKED)
            return ""

        with mock.patch.object(d, "is_open", return_value=True), \
             mock.patch.object(d, "_run", side_effect=fake):
            self.assertFalse(d.navigate("http://x/next"))
        self.assertEqual([c[0] for c in calls],
                         ["goto", "dialog-dismiss", "goto", "dialog-dismiss"])


class StorageStateTest(unittest.TestCase):
    """登录态注入：不依赖 CLI 的 state-load（那条会挂）。"""

    def test_apply_storage_state_injects_cookies_and_localstorage(self):
        import json
        import tempfile
        from aatpy.core.clidriver import CliDriver
        state = {"cookies": [{"name": "sid", "value": "x", "domain": "h", "path": "/"}],
                 "origins": [{"origin": "http://h", "localStorage": [{"name": "token", "value": "t"}]}]}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth-state.json"
            p.write_text(json.dumps(state), encoding="utf-8")
            drv = CliDriver(["fake"])
            calls = []
            with mock.patch.object(drv, "_run", side_effect=lambda *a, **k: calls.append(a) or ""), \
                 mock.patch.object(drv, "run_code", side_effect=lambda js, **k: calls.append(("js", js)) or None):
                drv.apply_storage_state(p, "http://h/page")
            joined = " ".join(str(c) for c in calls)
            self.assertIn("open", joined)
            self.assertIn("addCookies", joined)
            self.assertIn("localStorage.setItem", joined)
            self.assertIn("goto", joined)


class SessionStorageTest(unittest.TestCase):
    """Playwright 的 storageState 不含 sessionStorage——这正是"登录态复用过不去"的常见原因。"""

    def _save_state_dump_js(self):
        """跑一次 save_state（state-save 走桩），返回喂给 run_code 的 dump JS。"""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth.json"
            drv = CliDriver(["fake"])
            seen = {}

            def fake_run(*args, **kw):
                if args and args[0] == "state-save":
                    Path(args[1]).write_text(json.dumps({"cookies": [], "origins": []}),
                                             encoding="utf-8")
                return ""

            def fake_run_code(js, **kw):
                seen["js"] = js
                return {"origin": "http://h", "session": [{"name": "token", "value": "t"}]}

            with mock.patch.object(drv, "_run", side_effect=fake_run), \
                 mock.patch.object(drv, "run_code", side_effect=fake_run_code):
                drv.save_state(p)
            return seen["js"]

    def test_save_state_merges_session_storage(self):
        import json
        import tempfile
        from aatpy.core.clidriver import CliDriver
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth.json"
            drv = CliDriver(["fake"])
            state = {"cookies": [], "origins": [{"origin": "http://h", "localStorage": [
                {"name": "userInfo", "value": "{}"}]}]}

            def fake_run(*args, **kw):
                if args and args[0] == "state-save":
                    Path(args[1]).write_text(json.dumps(state), encoding="utf-8")
                return ""
            with mock.patch.object(drv, "_run", side_effect=fake_run), \
                 mock.patch.object(drv, "run_code", return_value={"origin": "http://h",
                                                                  "session": [{"name": "token", "value": "t"}]}):
                drv.save_state(p)
            saved = json.loads(p.read_text(encoding="utf-8"))
            self.assertEqual(saved["origins"][0]["sessionStorage"], [{"name": "token", "value": "t"}])
            self.assertEqual(saved["origins"][0]["localStorage"][0]["name"], "userInfo")

    def test_save_state_dump_reads_session_storage_in_page_context(self):
        """回归：dump JS 必须在 page.evaluate 的页面上下文里读 location/sessionStorage。

        run-code 的 JS 跑在 CLI 的 Node vm 里，只暴露 `page`；旧写法直接引用
        location/sessionStorage，ReferenceError 被自己的 catch 吞掉 → 永远返回 "{}"。
        原用例用 mock 的 canned 返回值，抓不到这个 bug；这里直接检查喂给 CLI 的 JS。
        """
        js = self._save_state_dump_js()
        self.assertIn("page.evaluate(", js, "必须在页面上下文读 storage")
        node_ctx, _, page_ctx = js.partition("page.evaluate(")
        self.assertNotIn("location", node_ctx, "Node 上下文没有 location，不得直接引用")
        self.assertNotIn("sessionStorage", node_ctx, "Node 上下文没有 sessionStorage，不得直接引用")
        self.assertIn("location.origin", page_ctx)
        self.assertIn("Object.entries(sessionStorage)", page_ctx)

    @unittest.skipUnless(shutil.which("node"), "需要 node 才能做 run-code 的 vm 语义验证")
    def test_save_state_dump_js_works_in_node_vm_context(self):
        """在只暴露 `page` 的 Node vm 里真跑 dump JS（复刻 run-code 语义）。

        page.evaluate 像真实浏览器一样把回调序列化后在“页面上下文”执行；旧 JS 在
        Node 上下文引用 location/sessionStorage → ReferenceError → "{}"。这里断言
        真读到 origin + session，旧实现必挂。
        """
        js = self._save_state_dump_js()
        harness = "\n".join([
            'const vm = require("node:vm");',
            'const fs = require("node:fs");',
            'const dump = fs.readFileSync(0, "utf8");',
            'const page = {',
            '  evaluate: async (fn) => {',
            '    const pageCtx = vm.createContext({',
            '      location: { origin: "http://h" },',
            '      sessionStorage: { token: "t", role: "admin" },',
            '    });',
            '    const pageFn = vm.runInContext("(" + fn.toString() + ")", pageCtx);',
            '    return await pageFn();',
            '  },',
            '};',
            '(async () => {',
            '  const runner = vm.runInContext("(" + dump + ")", vm.createContext({ page }));',
            '  process.stdout.write(JSON.stringify(await runner(page)));',
            '})().catch((e) => { console.error(String(e)); process.exit(1); });',
        ])
        proc = subprocess.run(["node", "-e", harness], input=js, capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        extra = json.loads(proc.stdout)
        self.assertIsInstance(extra, dict, "dump JS 要返回对象，不能是字符串")
        self.assertEqual(extra.get("origin"), "http://h")
        self.assertEqual(extra.get("session"), [{"name": "token", "value": "t"},
                                                 {"name": "role", "value": "admin"}])

        # 负对照：旧写法（Node 上下文直接读）在同一 harness 里确实只得到 "{}"，
        # 证明这个语义测试能抓住这次回归。
        old = ("async page => { const out = {};"
               " try { out.origin = location.origin;"
               " out.session = Object.entries(sessionStorage).map(([name, value]) => ({name, value})); }"
               " catch { } return JSON.stringify(out); }")
        old_proc = subprocess.run(["node", "-e", harness], input=old, capture_output=True,
                                  text=True, timeout=30)
        self.assertEqual(old_proc.returncode, 0, old_proc.stderr)
        self.assertEqual(json.loads(old_proc.stdout), "{}")

    def test_apply_uses_init_script_for_session_storage(self):
        import json
        import tempfile
        from aatpy.core.clidriver import CliDriver
        state = {"cookies": [], "origins": [{"origin": "http://h", "localStorage": [],
                                             "sessionStorage": [{"name": "token", "value": "t"}]}]}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "auth.json"
            p.write_text(json.dumps(state), encoding="utf-8")
            drv = CliDriver(["fake"])
            calls = []
            with mock.patch.object(drv, "_run", side_effect=lambda *a, **k: calls.append(a) or ""), \
                 mock.patch.object(drv, "run_code", side_effect=lambda js, **k: calls.append(("js", js))):
                drv.apply_storage_state(p, "http://h/page")
            js = " ".join(str(c) for c in calls)
            self.assertIn("addInitScript", js)          # 在页面脚本之前恢复
            self.assertIn("sessionStorage.setItem", js)
            self.assertIn("goto", str(calls))


class DialogIdempotentTest(unittest.TestCase):
    """v0.9.18 / #184：无弹窗 → dialog() 返回 False（不抛）；其它 CliError 照抛；成功 True。"""

    def test_no_dialog_returns_false(self):
        d = CliDriver(["fake"])
        for text in ("requires an open dialog", "Error: no dialog is open",
                     "\x1b[2mNO DIALOG IS OPEN\x1b[22m"):
            with self.subTest(text=text):
                with mock.patch.object(d, "_run", side_effect=CliError(text)):
                    self.assertFalse(d.dialog("dismiss"))
                    self.assertFalse(d.dialog("accept"))

    def test_other_errors_still_raise(self):
        d = CliDriver(["fake"])
        with mock.patch.object(d, "_run", side_effect=CliError("Error: injected dialog failure")):
            with self.assertRaises(CliError):
                d.dialog("dismiss")

    def test_success_returns_true(self):
        d = CliDriver(["fake"])
        with mock.patch.object(d, "_run", return_value="") as run:
            self.assertTrue(d.dialog("dismiss"))
            self.assertTrue(d.dialog("accept"))
        self.assertEqual([c[0][0] for c in run.call_args_list],
                         ["dialog-dismiss", "dialog-accept"])
