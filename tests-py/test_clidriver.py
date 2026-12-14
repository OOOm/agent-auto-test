"""CLI 驱动（@playwright/cli）：不依赖 greenlet 的那条路。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aatpy.core.clidriver import CliDriver, CliError  # noqa: E402


def fake_run(stdout="", returncode=0, stderr=""):
    return mock.Mock(returncode=returncode, stdout=stdout, stderr=stderr)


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
    def test_recon_via_cli_writes_same_facts(self):
        from aatpy.cli.commands import recon
        import tempfile

        nodes = [{"tag": "button", "role": "button", "text": "查询", "visible": True,
                  "rect": {"x": 1, "y": 2, "w": 3, "h": 4}}]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            (root / ".aat" / "config.json").write_text(
                json.dumps({"browser": {"driver": "cli", "cli": "fake-cli"}}), encoding="utf-8")

            class FakeDriver:
                def __init__(self, *a, **k):
                    pass
                def open(self, url, headed=False):
                    pass
                def run_code(self, js):
                    if "COLLECT" in js or "querySelectorAll" in js:
                        return nodes
                    return "标题"
                def screenshot(self, path):
                    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n")
                def close(self):
                    pass

            with mock.patch("aatpy.core.clidriver.CliDriver", FakeDriver):
                r = recon.run({"root": root, "flags": {"url": "http://x/", "driver": "cli"}, "sub": None})
            facts = json.loads((root / ".aat" / "facts" / "x.json").read_text(encoding="utf-8"))
            self.assertEqual(facts["driver"], "cli")
            self.assertEqual(facts["title"], "标题")
            self.assertEqual(len(facts["anchors"]), 1)
            self.assertEqual(facts["anchors"][0]["rect"], {"x": 1, "y": 2, "w": 3, "h": 4})
            self.assertTrue((root / ".aat" / "facts" / "x.png").is_file())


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
                 mock.patch.object(drv, "run_code", side_effect=lambda js: calls.append(("js", js)) or None):
                drv.apply_storage_state(p, "http://h/page")
            joined = " ".join(str(c) for c in calls)
            self.assertIn("open", joined)
            self.assertIn("addCookies", joined)
            self.assertIn("localStorage.setItem", joined)
            self.assertIn("goto", joined)


class SessionStorageTest(unittest.TestCase):
    """Playwright 的 storageState 不含 sessionStorage——这正是"登录态复用过不去"的常见原因。"""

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
                 mock.patch.object(drv, "run_code", side_effect=lambda js: calls.append(("js", js))):
                drv.apply_storage_state(p, "http://h/page")
            js = " ".join(str(c) for c in calls)
            self.assertIn("addInitScript", js)          # 在页面脚本之前恢复
            self.assertIn("sessionStorage.setItem", js)
            self.assertIn("goto", str(calls))
