"""离线包与当前命令注册表的一致性（P1-9-2）。"""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from check_dist import REQUIRED, REQUIRED_WHEELS, expected_commands, find_zip, verify  # noqa: E402


WHEELS = ("pytest-8.4.2-py3-none-any.whl", "pytest_playwright-0.10.0-py3-none-any.whl",
          "playwright-1.66.0-py3-none-win_amd64.whl", "colorama-0.4.6-py2.py3-none-any.whl")


def build_zip(path: Path, commands, extra=REQUIRED, wheels=WHEELS) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("aatpy/cli/commands/__init__.py", "")
        for name in commands:
            z.writestr(f"aatpy/cli/commands/{name}.py", "")
        for name in extra:
            z.writestr(name, "")
        for whl in wheels:
            z.writestr(f"wheels/{whl}", "")
    return path


class CheckDistTest(unittest.TestCase):
    def test_exact_commands_pass(self):
        with tempfile.TemporaryDirectory() as d:
            path = build_zip(Path(d) / "ok.zip", expected_commands())
            self.assertEqual(verify(path), [])

    def test_missing_windows_wheel_is_reported(self):
        """有 wheels 时仍然查 win32 依赖（核心零依赖后 wheels 可以为空）。"""
        if not REQUIRED_WHEELS:
            self.skipTest("核心已零依赖：离线包不再带 wheels")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "nowheel.zip"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("aatpy/cli/commands/__init__.py", "")
                for name in expected_commands():
                    z.writestr(f"aatpy/cli/commands/{name}.py", "")
                for name in REQUIRED:
                    z.writestr(name, "")
                z.writestr("wheels/pytest-8.4.2-py3-none-any.whl", "")
                z.writestr("wheels/pytest_playwright-0.10.0-py3-none-any.whl", "")
                z.writestr("wheels/playwright-1.66.0-py3-none-win_amd64.whl", "")
            problems = "\n".join(verify(path))
            self.assertIn("wheels/ 缺依赖：colorama", problems)

    def test_missing_skill_md_is_reported(self):
        """v0.3.1 的教训：包缺 SKILL.md，客户端就认不出这是技能。"""
        with tempfile.TemporaryDirectory() as d:
            path = build_zip(Path(d) / "noskill.zip", expected_commands(),
                             extra=tuple(n for n in REQUIRED if n != "SKILL.md"))
            self.assertIn("zip 缺文件：SKILL.md", "\n".join(verify(path)))

    def test_missing_pytest_requirements_is_reported(self):
        """R3：requirements-pytest.txt 是契约（SKILL/doctor fix 引用），zip 里必须有。"""
        self.assertIn("requirements-pytest.txt", REQUIRED)
        with tempfile.TemporaryDirectory() as d:
            path = build_zip(Path(d) / "noreqpytest.zip", expected_commands(),
                             extra=tuple(n for n in REQUIRED if n != "requirements-pytest.txt"))
            self.assertIn("zip 缺文件：requirements-pytest.txt", "\n".join(verify(path)))

    def test_missing_new_required_assets_are_reported(self):
        """N6：DATA-MODEL.md / CLI-CONTRACT.md / IT-WHITELIST.md 已补齐为离线包必检项。"""
        for name in ("DATA-MODEL.md", "CLI-CONTRACT.md", "IT-WHITELIST.md"):
            with self.subTest(name=name):
                self.assertIn(name, REQUIRED)
                with tempfile.TemporaryDirectory() as d:
                    path = build_zip(Path(d) / "missing.zip", expected_commands(),
                                     extra=tuple(n for n in REQUIRED if n != name))
                    self.assertIn(f"zip 缺文件：{name}", "\n".join(verify(path)))

    def test_required_lists_align_between_check_dist_and_check_install(self):
        import check_install
        self.assertEqual(len(REQUIRED), 9)
        self.assertEqual(set(REQUIRED), set(check_install.REQUIRED))
        self.assertEqual(set(REQUIRED), {
            "requirements.txt", "requirements-pytest.txt", "USAGE.md", "DATA-MODEL.md",
            "CLI-CONTRACT.md", "aatpy.cmd", "SKILL.md", "install.cmd", "IT-WHITELIST.md",
        })

    def test_bundle_builder_ships_pytest_requirements_and_node_guidance(self):
        """R3/G4：打包脚本复制 requirements-pytest.txt，生成文案对齐 Node 栈（不再说 greenlet 无法绕开）。"""
        import importlib.util
        script = ROOT / "tools" / "build-offline-bundle.py"
        src = script.read_text(encoding="utf-8")
        self.assertIn("requirements-pytest.txt", src)
        spec = importlib.util.spec_from_file_location("build_offline_bundle", script)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertIn("requirements-pytest.txt", mod.INSTALL_CMD)
        self.assertIn("Node 栈", mod.INSTALL_CMD)
        self.assertNotIn("无法绕开", mod.INSTALL_CMD, "默认 Node 栈不需要 greenlet，不能再说无法绕开")
        with tempfile.TemporaryDirectory() as d:
            wl = mod.whitelist_text(Path(d))
        self.assertIn("Node 栈", wl)
        self.assertIn("requirements-pytest.txt", wl)
        self.assertNotIn("**无法绕开**", wl, "greenlet 只影响 Python 栈，Node 栈可绕开")
        readme = mod.readme_text()
        self.assertIn("requirements-pytest.txt", readme)
        self.assertIn("@playwright/test", readme)
        self.assertIn("Node.js", readme)
        self.assertIn("npm i -D @playwright/test", readme)

    def test_bundle_build_offline_includes_pytest_requirements_and_node_guidance(self):
        """R3/G4：真跑一遍 build()（只 stub 掉联网的 pip/npm），zip 必须带 requirements-pytest.txt 且文案对齐 Node 栈。"""
        import importlib.util
        spec = importlib.util.spec_from_file_location("build_offline_bundle2",
                                                      ROOT / "tools" / "build-offline-bundle.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as d:
            mod.DIST = Path(d) / "dist"
            mod.DIST.mkdir(parents=True)
            mod.run = lambda *a, **k: None          # 不联网：跳过 pip download / npm
            with contextlib.redirect_stdout(io.StringIO()):
                out = mod.build("3.12", "win_amd64", mod.DIST / "bundle.zip", skip_node=True)
            with zipfile.ZipFile(out) as z:
                names = set(z.namelist())
                wl = z.read("IT-WHITELIST.md").decode("utf-8")
                readme = z.read("README-offline.md").decode("utf-8")
                skill = z.read("SKILL.md").decode("utf-8")
        self.assertIn("requirements-pytest.txt", names)
        self.assertIn("DATA-MODEL.md", names)
        self.assertIn("CLI-CONTRACT.md", names)
        self.assertIn("IT-WHITELIST.md", names)
        self.assertIn("requirements-pytest.txt", readme)
        self.assertIn("Node.js", readme)
        self.assertIn("Node 栈", wl)
        self.assertNotIn("**无法绕开**", wl)
        self.assertIn("Node 栈", skill)
        self.assertIn("requirements-pytest.txt", skill)

    def test_install_selfcheck_requires_pytest_requirements(self):
        import check_install
        self.assertIn("requirements-pytest.txt", check_install.REQUIRED)
        text = Path(check_install.__file__).read_text(encoding="utf-8")
        self.assertIn("requirements-pytest.txt", text)
        self.assertIn("requirements-pytest.txt", text.split("check_skill_install")[1])

    def test_missing_command_is_reported(self):
        missing = next(c for c in expected_commands() if c == "pipeline")
        with tempfile.TemporaryDirectory() as d:
            path = build_zip(Path(d) / "old.zip", [c for c in expected_commands() if c != missing])
            problems = "\n".join(verify(path))
            self.assertIn("pipeline", problems)
            self.assertIn("命令数不一致", problems)

    def test_extra_command_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            path = build_zip(Path(d) / "new.zip", expected_commands() + ["nope"])
            self.assertIn("nope", "\n".join(verify(path)))

    def test_missing_runtime_file_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            path = build_zip(Path(d) / "bare.zip", expected_commands(), extra=())
            self.assertIn("USAGE.md", "\n".join(verify(path)))


class RealDistTest(unittest.TestCase):
    def test_dist_zip_matches_current_commands(self):
        """解包后命令数/名单 == 当前 `aatpy version`；README 的命令清单也必须同步。"""
        path = find_zip()
        if path is None:
            self.skipTest("dist/ 下没有离线包；本机先跑 build-offline-bundle.py")
        problems = verify(path)
        self.assertEqual(problems, [], "\n".join(problems))
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            readme = z.read("README-offline.md").decode("utf-8")
        self.assertIn("USAGE.md", names)
        for name in expected_commands():
            self.assertIn(f"`{name}`", readme, f"README-offline.md 没列 {name}：命令清单又写死了")


if __name__ == "__main__":
    unittest.main()
