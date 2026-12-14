"""doctor 依赖矩阵：按 `runner.kind` × `browser.driver` 探针/阻塞/退出码（完全离线可注入）。"""
import io
import json
import os
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from aatpy.cli.commands import doctor as doctor_cmd
from aatpy.cli.main import main

DEFAULT_NAMES = ["python", "browser", "browser-driver", "node", "playwright-test", "target"]
PYTEST_NAMES = ["python", "browser", "browser-driver", "pytest", "pytest-json-report",
                "pytest-playwright", "target"]
PYTEST_CLI_NAMES = ["python", "browser", "browser-driver", "pytest", "pytest-json-report",
                    "pytest-playwright", "playwright-python", "target"]


def probe(name, ok=True, blocking=True, detail="ok", fix=""):
    return {"name": name, "ok": ok, "blocking": blocking, "detail": detail, "fix": fix}


def green_probes():
    return {
        "python": probe("python", True, True, "3.12.0"),
        "browser": probe("browser", True, True, "chrome: /Applications/Chrome"),
        "browser-driver": probe("browser-driver", True, True, "cli 0.1.26"),
        "node": probe("node", True, True, "v20.11.0"),
        "playwright-test": probe("playwright-test", True, True, "node_modules/@playwright/test/cli.js"),
        "pytest": probe("pytest", True, True, "8.0.0"),
        "pytest-json-report": probe("pytest-json-report", True, True, "1.5.0"),
        "pytest-playwright": probe("pytest-playwright", True, True, "0.5.0"),
        "playwright-python": probe("playwright-python", True, True, "1.66.0"),
        "target": probe("target", True, False, "没配 baseUrl（跳过连通性检查）"),
    }


@contextmanager
def patched(overrides=None):
    """把 doctor 的叶子探针全部打桩（默认全绿）；overrides 按探针名替换。"""
    by = green_probes()
    by.update(overrides or {})
    patches = [
        patch.object(doctor_cmd, "probe_python", side_effect=lambda: by["python"]),
        patch.object(doctor_cmd, "probe_browser", side_effect=lambda: by["browser"]),
        patch.object(doctor_cmd, "probe_cli", side_effect=lambda cfg=None: by["browser-driver"]),
        patch.object(doctor_cmd, "probe_playwright_py",
                     side_effect=lambda cfg=None, name="browser-driver": by[name]),
        patch.object(doctor_cmd, "probe_node", side_effect=lambda: by["node"]),
        patch.object(doctor_cmd, "probe_playwright_test", side_effect=lambda root: by["playwright-test"]),
        patch.object(doctor_cmd, "probe_pytest", side_effect=lambda: by["pytest"]),
        patch.object(doctor_cmd, "probe_pytest_json_report",
                     side_effect=lambda: by["pytest-json-report"]),
        patch.object(doctor_cmd, "probe_pytest_playwright",
                     side_effect=lambda: by["pytest-playwright"]),
        patch.object(doctor_cmd, "probe_target", side_effect=lambda ctx: by["target"]),
    ]
    for p in patches:
        p.start()
    try:
        yield by
    finally:
        for p in reversed(patches):
            p.stop()


def run_doctor(cfg=None, overrides=None, extra=()):
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / ".aat").mkdir()
        if cfg is not None:
            (root / ".aat" / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with patched(overrides):
            with redirect_stdout(out), redirect_stderr(err):
                rc = main(["doctor", "--cwd", d, "--no-log", *extra])
        return rc, out.getvalue(), err.getvalue()


class MatrixCompositionTest(unittest.TestCase):
    def test_playwright_node_x_cli_default(self):
        rc, out, err = run_doctor({}, extra=("--json",))
        self.assertEqual(rc, 0, out + err)
        data = json.loads(out)
        self.assertEqual([p["name"] for p in data["probes"]], DEFAULT_NAMES)
        self.assertTrue(data["ok"])
        self.assertEqual(data["blocking"], [])

    def test_default_config_without_file(self):
        rc, out, err = run_doctor(None, extra=("--json",))
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([p["name"] for p in json.loads(out)["probes"]], DEFAULT_NAMES)

    def test_playwright_node_x_pytest_driver(self):
        rc, out, err = run_doctor({"browser": {"driver": "pytest"}}, extra=("--json",))
        self.assertEqual(rc, 0, out + err)
        names = [p["name"] for p in json.loads(out)["probes"]]
        self.assertEqual(names, DEFAULT_NAMES, "pytest 驱动仍需要 Node 执行器依赖，不再探测 Playwright Python")

    def test_pytest_x_pytest(self):
        cfg = {"runner": {"kind": "pytest"}, "browser": {"driver": "pytest"}}
        rc, out, err = run_doctor(cfg, extra=("--json",))
        self.assertEqual(rc, 0, out + err)
        names = [p["name"] for p in json.loads(out)["probes"]]
        self.assertEqual(names, PYTEST_NAMES, "driver=pytest 时由 browser-driver 覆盖 Playwright Python，不重复")
        self.assertNotIn("playwright-python", names)

    def test_pytest_x_cli(self):
        cfg = {"runner": {"kind": "pytest"}, "browser": {"driver": "cli"}}
        rc, out, err = run_doctor(cfg, extra=("--json",))
        self.assertEqual(rc, 0, out + err)
        names = [p["name"] for p in json.loads(out)["probes"]]
        self.assertEqual(names, PYTEST_CLI_NAMES, "cli 驱动 + pytest 执行器还要探测 playwright-python")

    def test_session_hint_does_not_change_exit_or_probe_count(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            plain = root / "plain"
            (plain / ".aat").mkdir(parents=True)
            session = root / "sessions" / "20261214-200000-任务"
            (session / ".aat").mkdir(parents=True)
            (session / ".aat" / "session.json").write_text("{}", encoding="utf-8")
            with patched():
                before = doctor_cmd.run({"root": plain, "flags": {}, "sub": None})
                after = doctor_cmd.run({"root": session, "flags": {}, "sub": None})
            self.assertEqual(before["exitCode"], after["exitCode"])
            self.assertEqual(len(before["data"]["probes"]), len(DEFAULT_NAMES))
            self.assertEqual(len(after["data"]["probes"]), len(DEFAULT_NAMES))
            self.assertEqual([p["name"] for p in before["data"]["probes"]],
                             [p["name"] for p in after["data"]["probes"]])
            self.assertFalse(before["data"]["session"]["ok"])
            self.assertTrue(after["data"]["session"]["ok"])


class MissingDependencyTest(unittest.TestCase):
    def test_missing_node_blocks(self):
        rc, out, err = run_doctor({}, {"node": probe("node", False, True, "没找到 node（不在 PATH）",
                                                     "装 Node.js")})
        self.assertEqual(rc, 3, out + err)
        self.assertIn("环境自检：有问题", out)
        self.assertIn("[阻塞] node", out)
        self.assertIn("修复：装 Node.js", out)

    def test_missing_playwright_test_blocks(self):
        fix = "npm i -D @playwright/test（或用离线包随包 node/node_modules）"
        rc, out, err = run_doctor({}, {"playwright-test": probe(
            "playwright-test", False, True, "没找到 @playwright/test", fix)})
        self.assertEqual(rc, 3, out + err)
        self.assertIn("[阻塞] playwright-test", out)
        self.assertIn("修复：npm i -D @playwright/test", out)

    def test_missing_pytest_stack_blocks_with_executable_fix(self):
        cfg = {"runner": {"kind": "pytest"}, "browser": {"driver": "pytest"}}
        for name, fix in [
            ("pytest", "pip install -r requirements-pytest.txt"),
            ("pytest-json-report", "pip install -r requirements-pytest.txt（run 需要 pytest-json-report"),
            ("pytest-playwright", "pip install -r requirements-pytest.txt（用例的 page fixture"),
        ]:
            with self.subTest(name=name):
                rc, out, err = run_doctor(cfg, {name: probe(name, False, True, "未安装", fix)})
                self.assertEqual(rc, 3, out + err)
                self.assertIn(f"[阻塞] {name}", out)
                self.assertIn("pip install -r requirements-pytest.txt", out)

    def test_missing_playwright_python_blocks_when_pytest_runner_with_cli_driver(self):
        cfg = {"runner": {"kind": "pytest"}, "browser": {"driver": "cli"}}
        rc, out, err = run_doctor(cfg, {"playwright-python": probe(
            "playwright-python", False, True, "导入失败：ModuleNotFoundError",
            "pip install -r requirements-pytest.txt")}, extra=("--json",))
        self.assertEqual(rc, 3, out + err)
        self.assertEqual(json.loads(out)["blocking"], ["playwright-python"])

    def test_missing_browser_driver_blocks_both_drivers(self):
        for cfg in ({}, {"runner": {"kind": "pytest"}, "browser": {"driver": "pytest"}}):
            with self.subTest(cfg=cfg):
                rc, out, err = run_doctor(cfg, {"browser-driver": probe(
                    "browser-driver", False, True, "CLI 不可用：boom", "手动跑一次 ... --version")})
                self.assertEqual(rc, 3, out + err)
                self.assertIn("[阻塞] browser-driver", out)
                self.assertIn("修复：手动跑一次", out)

    def test_unknown_runner_kind_blocks(self):
        rc, out, err = run_doctor({"runner": {"kind": "mystery"}}, extra=("--json",))
        self.assertEqual(rc, 3, out + err)
        data = json.loads(out)
        self.assertEqual([p["name"] for p in data["probes"]],
                         ["python", "browser", "browser-driver", "runner", "target"])
        self.assertEqual(data["blocking"], ["runner"])
        runner = data["probes"][3]
        self.assertIn("mystery", runner["detail"])
        self.assertIn("playwright-node", runner["fix"])
        self.assertIn("pytest", runner["fix"])

    def test_unknown_browser_driver_blocks(self):
        rc, out, err = run_doctor({"browser": {"driver": "selenium"}}, extra=("--json",))
        self.assertEqual(rc, 3, out + err)
        data = json.loads(out)
        self.assertEqual(data["blocking"], ["browser-driver"])
        driver_probe = next(p for p in data["probes"] if p["name"] == "browser-driver")
        self.assertIn("selenium", driver_probe["detail"])
        self.assertIn("cli", driver_probe["fix"])
        self.assertIn("pytest", driver_probe["fix"])

    def test_target_is_non_blocking(self):
        rc, out, err = run_doctor({}, {"target": probe("target", False, False, "站点连不上", "检查服务")},
                                  extra=("--json",))
        self.assertEqual(rc, 0, out + err)
        data = json.loads(out)
        self.assertTrue(data["ok"])
        self.assertEqual(data["blocking"], [])
        rc, out, err = run_doctor({}, {"target": probe("target", False, False, "站点连不上", "检查服务")})
        self.assertEqual(rc, 0, out + err)
        self.assertIn("[警告] target", out)
        self.assertIn("修复：检查服务", out)


class RealProbeTest(unittest.TestCase):
    """真实探针函数本身的离线行为（不依赖本机环境）。"""

    def test_probe_target_redacts_url_credentials(self):
        """G8/R7：baseUrl 里的 userinfo / 凭据 query 不进 doctor 的 detail；why 里的无 scheme 片段也清洗。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            (root / ".aat" / "config.json").write_text(json.dumps({
                "baseUrl": "https://alice:secret@fake.example/?token=TOK&phone=13800138000"
            }), encoding="utf-8")
            with patch("aatpy.core.net.reachable",
                       return_value=(False, "InvalidURL: nonnumeric port: 'secret@fake.example'")):
                p = doctor_cmd.probe_target({"root": root})
        self.assertFalse(p["ok"])
        for bad in ("alice", "secret", "TOK", "secret@fake.example"):
            self.assertNotIn(bad, p["detail"])
        self.assertIn("https://fake.example/?token=***&phone=13800138000", p["detail"])
        self.assertIn("InvalidURL", p["detail"])

    def test_probe_target_real_reachable_invalid_url_scrubs_scheme_less_fragment(self):
        """R7：不 mock reachable，使用真实 urllib InvalidURL（非数字端口 'secret@fake.example'）。"""
        base = "https://alice:secret@fake.example/?token=TOK&phone=13800138000"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            (root / ".aat" / "config.json").write_text(json.dumps({"baseUrl": base}), encoding="utf-8")
            p = doctor_cmd.probe_target({"root": root})     # 不 mock！
        self.assertFalse(p["ok"])
        for bad in ("alice", "secret", "TOK", "secret@fake.example"):
            self.assertNotIn(bad, p["detail"])
        self.assertIn("https://fake.example/?token=***&phone=13800138000", p["detail"])
        self.assertIn("InvalidURL", p["detail"])
        self.assertIn("phone=13800138000", p["detail"])

    def test_doctor_cli_real_target_scrubs_scheme_less_fragment(self):
        """R7：doctor --json / 文本输出（真实 probe_target + 其他探针打桩）不含 baseUrl 凭据片段。"""
        base = "https://alice:secret@fake.example/?token=TOK&phone=13800138000"
        orig_target = doctor_cmd.probe_target
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            (root / ".aat" / "config.json").write_text(json.dumps({
                "baseUrl": base, "browser": {"driver": "cli"},
                "runner": {"kind": "playwright-node"},
            }), encoding="utf-8")
            with patched(), patch.object(doctor_cmd, "probe_target", side_effect=orig_target):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    rc = main(["doctor", "--cwd", str(root), "--json", "--no-log"])
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        data = json.loads(out.getvalue())
        target = next(p for p in data["probes"] if p["name"] == "target")
        text = out.getvalue() + err.getvalue() + json.dumps(target, ensure_ascii=False)
        for bad in ("alice", "secret", "TOK", "secret@fake.example"):
            self.assertNotIn(bad, text)
        self.assertIn("https://fake.example/?token=***&phone=13800138000", target["detail"])
        self.assertIn("phone=13800138000", target["detail"])

    def test_probe_node_runs_version_with_utf8_and_detects_missing(self):
        with patch.object(doctor_cmd.shutil, "which", return_value="/usr/bin/node"), \
             patch.object(doctor_cmd.subprocess, "run") as run:
            run.return_value = Mock(returncode=0, stdout="v20.11.0\n", stderr="")
            p = doctor_cmd.probe_node()
        self.assertEqual((p["name"], p["ok"], p["blocking"]), ("node", True, True))
        self.assertEqual(p["detail"], "v20.11.0")
        cmd = run.call_args[0][0]
        self.assertEqual(cmd, ["/usr/bin/node", "--version"])
        kwargs = run.call_args.kwargs
        self.assertTrue(kwargs.get("text"))
        self.assertEqual(kwargs.get("encoding"), "utf-8")
        self.assertEqual(kwargs.get("errors"), "replace")

        with patch.object(doctor_cmd.shutil, "which", return_value=None):
            p = doctor_cmd.probe_node()
        self.assertFalse(p["ok"])
        self.assertTrue(p["blocking"])
        self.assertIn("Node", p["fix"])
        self.assertIn("runner.kind", p["fix"])

        with patch.object(doctor_cmd.shutil, "which", return_value="/usr/bin/node"), \
             patch.object(doctor_cmd.subprocess, "run",
                          return_value=Mock(returncode=1, stdout="", stderr="bad node")):
            p = doctor_cmd.probe_node()
        self.assertFalse(p["ok"])
        self.assertIn("bad node", p["detail"])

    def test_probe_playwright_test_checks_project_and_vendored(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch.dict(os.environ, {"AATPY_NODE": ""}):
                p = doctor_cmd.probe_playwright_test(root)
                self.assertFalse(p["ok"])
                self.assertTrue(p["blocking"])
                self.assertIn("@playwright/test", p["fix"])
                self.assertIn("npm i -D @playwright/test", p["fix"])
                self.assertIn("离线包随包 node", p["fix"])

                cli = root / "node_modules" / "@playwright" / "test" / "cli.js"
                cli.parent.mkdir(parents=True)
                cli.write_text("", encoding="utf-8")
                p = doctor_cmd.probe_playwright_test(root)
                self.assertTrue(p["ok"])
                self.assertEqual(p["detail"], str(cli))

            with tempfile.TemporaryDirectory() as other_root, \
                    tempfile.TemporaryDirectory() as node_root:
                vendored = Path(node_root) / "@playwright" / "test" / "cli.js"
                vendored.parent.mkdir(parents=True)
                vendored.write_text("", encoding="utf-8")
                with patch.dict(os.environ, {"AATPY_NODE": node_root}):
                    p = doctor_cmd.probe_playwright_test(Path(other_root))
                self.assertTrue(p["ok"])
                self.assertEqual(p["detail"], str(vendored))

    def test_probe_pytest_stack_reports_versions_and_missing(self):
        for fn, pkg, name in [
            (doctor_cmd.probe_pytest, "pytest", "pytest"),
            (doctor_cmd.probe_pytest_json_report, "pytest-json-report", "pytest-json-report"),
            (doctor_cmd.probe_pytest_playwright, "pytest-playwright", "pytest-playwright"),
        ]:
            with self.subTest(name=name):
                with patch.object(doctor_cmd.importlib.metadata, "version", return_value="9.9"):
                    p = fn()
                    self.assertEqual((p["name"], p["ok"], p["blocking"], p["detail"]),
                                     (name, True, True, "9.9"))
                with patch.object(doctor_cmd.importlib.metadata, "version",
                                  side_effect=doctor_cmd.importlib.metadata.PackageNotFoundError(name)):
                    p = fn()
                    self.assertEqual((p["name"], p["ok"], p["blocking"]), (name, False, True))
                    self.assertIn("requirements-pytest.txt", p["fix"])
                    self.assertIn("离线包默认 Node 栈", p["fix"],
                                  "R3：fix 不能暗示离线包装了 Python 栈依赖")

    def test_probe_playwright_py_missing_is_blocking(self):
        with patch.dict("sys.modules", {"playwright": None, "playwright.sync_api": None}):
            p = doctor_cmd.probe_playwright_py(name="playwright-python")
        self.assertEqual((p["name"], p["ok"], p["blocking"]), ("playwright-python", False, True))
        self.assertIn("导入失败", p["detail"])
        self.assertIn("requirements-pytest.txt", p["fix"])
        self.assertIn("离线包默认 Node 栈", p["fix"])
        self.assertIn("browser.driver=cli", p["fix"])

    def test_probe_playwright_py_greenlet_device_guard_hint(self):
        import builtins
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name.startswith("playwright"):
                raise RuntimeError("DLL load failed: greenlet (Device Guard 4551)")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=fake_import):
            p = doctor_cmd.probe_playwright_py()
        self.assertEqual((p["name"], p["ok"], p["blocking"]), ("browser-driver", False, True))
        self.assertIn("应用控制", p["detail"])
        self.assertIn("IT-WHITELIST.md", p["fix"])
        self.assertIn("greenlet", p["fix"])

    def test_probe_cli_names_and_maps_errors(self):
        with patch.object(doctor_cmd.subprocess, "run",
                          return_value=Mock(returncode=0, stdout="0.1.26\n", stderr="")):
            p = doctor_cmd.probe_cli({})
        self.assertEqual((p["name"], p["ok"], p["blocking"]), ("browser-driver", True, True))
        self.assertIn("0.1.26", p["detail"])

        with patch.object(doctor_cmd.subprocess, "run",
                          return_value=Mock(returncode=1, stdout="", stderr="boom")):
            p = doctor_cmd.probe_cli({})
        self.assertFalse(p["ok"])
        self.assertIn("boom", p["detail"])
        self.assertIn("--version", p["fix"])

        with patch.object(doctor_cmd.subprocess, "run", side_effect=FileNotFoundError):
            p = doctor_cmd.probe_cli({})
        self.assertFalse(p["ok"])
        self.assertIn("browser.cli", p["fix"])

    def test_probe_browser_driver_dispatches_by_driver(self):
        with patch.object(doctor_cmd, "probe_cli", return_value=probe("browser-driver")) as cli:
            p = doctor_cmd.probe_browser_driver({"browser": {"driver": "cli"}})
            self.assertTrue(p["ok"])
            cli.assert_called_once()
        with patch.object(doctor_cmd, "probe_playwright_py",
                          return_value=probe("browser-driver")) as py:
            p = doctor_cmd.probe_browser_driver({"browser": {"driver": "pytest"}})
            self.assertTrue(p["ok"])
            py.assert_called_once()
            self.assertEqual(py.call_args.kwargs.get("name"), "browser-driver")


if __name__ == "__main__":
    unittest.main()
