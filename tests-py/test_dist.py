"""离线包与当前命令注册表的一致性（P1-9-2）。"""
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from check_dist import REQUIRED, REQUIRED_WHEELS, expected_commands, find_zip, verify  # noqa: E402


WHEELS = (
    "playwright-1.66.0-py3-none-win_amd64.whl", "greenlet-3.5.6-cp312-cp312-win_amd64.whl",
    "pytest-8.4.2-py3-none-any.whl", "pytest_playwright-0.10.0-py3-none-any.whl",
    "python_slugify-9.2.1-py3-none-any.whl", "text_unidecode-1.3-py2.py3-none-any.whl",
    "pytest_json_report-1.5.0-py3-none-any.whl", "pytest_metadata-3.1.1-py3-none-any.whl",
    "iniconfig-2.3.1-py3-none-any.whl", "packaging-26.4-py3-none-any.whl",
    "pluggy-1.7.0-py3-none-any.whl", "pygments-2.21.0-py3-none-any.whl",
    "colorama-0.4.6-py2.py3-none-any.whl",
)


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

    def test_required_wheels_closure_13(self):
        """R3b：13 包闭包（含显式 colorama）；缺任一包都报错。"""
        self.assertEqual(len(REQUIRED_WHEELS), 13)
        self.assertEqual(set(REQUIRED_WHEELS), {
            "playwright", "greenlet", "pytest", "pytest-playwright", "python-slugify",
            "text-unidecode", "pytest-json-report", "pytest-metadata", "iniconfig",
            "packaging", "pluggy", "pygments", "colorama"})
        for pkg in REQUIRED_WHEELS:
            with self.subTest(pkg=pkg):
                norm = pkg.replace("_", "-").lower()
                wheels = tuple(w for w in WHEELS
                               if not w.replace("_", "-").lower().startswith(norm + "-"))
                with tempfile.TemporaryDirectory() as d:
                    path = build_zip(Path(d) / "missingwheel.zip", expected_commands(), wheels=wheels)
                    problems = "\n".join(verify(path))
                    self.assertIn(f"wheels/ 缺依赖：{pkg}", problems)
                    self.assertNotEqual(verify(path), [])

    def test_missing_colorama_reported(self):
        """colorama 是 win32 条件依赖；缺失时必报（v0.3.2 教训）。"""
        wheels = tuple(w for w in WHEELS if not w.startswith("colorama-"))
        with tempfile.TemporaryDirectory() as d:
            path = build_zip(Path(d) / "nowheel.zip", expected_commands(), wheels=wheels)
            self.assertIn("wheels/ 缺依赖：colorama", "\n".join(verify(path)))

    def test_missing_install_python_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            path = build_zip(Path(d) / "noinstallpython.zip", expected_commands(),
                             extra=tuple(n for n in REQUIRED if n != "install-python.cmd"))
            self.assertIn("zip 缺文件：install-python.cmd", "\n".join(verify(path)))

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
        self.assertEqual(len(REQUIRED), 10)
        self.assertEqual(set(REQUIRED), set(check_install.REQUIRED))
        self.assertEqual(set(REQUIRED), {
            "requirements.txt", "requirements-pytest.txt", "USAGE.md", "DATA-MODEL.md",
            "CLI-CONTRACT.md", "aatpy.cmd", "SKILL.md", "install.cmd", "install-python.cmd",
            "IT-WHITELIST.md",
        })
        self.assertEqual(set(REQUIRED_WHEELS), set(check_install.REQUIRED_WHEELS))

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
        calls = []

        def fake_run(cmd, **kw):
            calls.append([str(c) for c in cmd])
            # 不联网：按 -d 目标伪造 13 个 wheel（含 colorama），供 verify_bundle 通过
            if "-d" in cmd:
                wdir = Path(cmd[cmd.index("-d") + 1])
                wdir.mkdir(parents=True, exist_ok=True)
                for name in WHEELS:
                    (wdir / name).write_bytes(b"fake-wheel")

        with tempfile.TemporaryDirectory() as d:
            mod.DIST = Path(d) / "dist"
            mod.DIST.mkdir(parents=True)
            mod.run = fake_run
            with contextlib.redirect_stdout(io.StringIO()):
                out = mod.build("3.12", "win_amd64", mod.DIST / "bundle.zip", skip_node=True)
            with zipfile.ZipFile(out) as z:
                names = set(z.namelist())
                wl = z.read("IT-WHITELIST.md").decode("utf-8")
                readme = z.read("README-offline.md").decode("utf-8")
                skill = z.read("SKILL.md").decode("utf-8")
        self.assertIn("requirements-pytest.txt", names)
        self.assertIn("install-python.cmd", names)
        self.assertIn("DATA-MODEL.md", names)
        self.assertIn("CLI-CONTRACT.md", names)
        self.assertIn("IT-WHITELIST.md", names)
        self.assertEqual(len([n for n in names if n.startswith("wheels/") and n.endswith(".whl")]), 13)
        self.assertIn("requirements-pytest.txt", readme)
        self.assertIn("install-python.cmd", readme)
        self.assertIn("13 个 win_amd64 wheels", readme)
        self.assertIn("T14", readme)
        self.assertIn("Node.js", readme)
        self.assertIn("Node 栈", wl)
        self.assertIn("install-python.cmd", wl)
        self.assertIn("greenlet", wl)
        self.assertNotIn("**无法绕开**", wl)
        self.assertNotIn("本包不含", wl)
        self.assertIn("Node 栈", skill)
        self.assertIn("requirements-pytest.txt", skill)
        # 空 requirements.txt：不调用 pip -r requirements.txt；必须下载 requirements-pytest 与 colorama
        flat = [" ".join(c) for c in calls]
        self.assertFalse(any("-r " in c and "requirements.txt" in c and "requirements-pytest" not in c for c in flat),
                         f"空 requirements.txt 不应调用 pip download：{flat}")
        self.assertTrue(any("-r " in c and "requirements-pytest.txt" in c for c in flat), flat)
        self.assertTrue(any("colorama" in c and "--no-deps" in c for c in flat), flat)
        self.assertTrue(all("--platform" in c and "win_amd64" in c and "--only-binary=:all:" in c
                            for c in flat if "pip" in c), flat)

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


class CheckInstallR3bTest(unittest.TestCase):
    """R3b：check_install 复用 check_dist 的 13 包闭包，校验 install-python 与 skill 边界。"""

    def _full_zip(self, path: Path, wheels=WHEELS, install_python=True, node=True):
        import check_install
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("aatpy/cli/commands/__init__.py", "")
            for name in expected_commands():
                z.writestr(f"aatpy/cli/commands/{name}.py", "")
            cur = re.search(r'__version__ = "([^"]+)"',
                            (ROOT / "aatpy" / "__init__.py").read_text(encoding="utf-8")).group(1)
            z.writestr("aatpy/__init__.py", '__version__ = "%s"\n' % cur)
            for name in REQUIRED:
                if name in ("SKILL.md", "install.cmd", "install-python.cmd"):
                    continue
                z.writestr(name, "")
            z.writestr("SKILL.md", "---\nname: x\ndescription: y\n---\n")
            z.writestr("install.cmd", "\n".join(check_install.INSTALL_CMD_MUST))
            if install_python:
                z.writestr("install-python.cmd", "\n".join(check_install.INSTALL_PYTHON_CMD_MUST))
            for whl in wheels:
                z.writestr(f"wheels/{whl}", "")
            if node:
                for rel in check_install.NODE_REQUIRED:
                    z.writestr(rel, "")
        return path

    def test_reuses_check_dist_wheels_and_required(self):
        import check_dist
        import check_install
        self.assertEqual(set(check_install.REQUIRED), set(check_dist.REQUIRED))
        self.assertEqual(len(check_install.REQUIRED), 10)
        self.assertEqual(set(check_install.REQUIRED_WHEELS), set(check_dist.REQUIRED_WHEELS))
        self.assertEqual(len(check_install.REQUIRED_WHEELS), 13)
        for token in ("--no-index", "--find-links wheels", "requirements-pytest.txt",
                      "--target .deps", "AATPY_DEPS", "AATPY_PY", "aatpy-mode.cmd",
                      "AATPY_NODE", "doctor", "--with-venv", "aatpy.cmd install",
                      "--codebuddy", "--dsh", "--force"):
            self.assertIn(token, check_install.INSTALL_PYTHON_CMD_MUST)
        self.assertEqual(set(check_install.NODE_REQUIRED), {
            "node/node_modules/@playwright/test/cli.js",
            "node/node_modules/@playwright/cli/playwright-cli.js"})

    def test_full_zip_passes_and_missing_python_stack_reported(self):
        import check_install
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            work = Path(d) / "work"
            work.mkdir()
            path = self._full_zip(Path(d) / "full.zip")
            self.assertEqual(check_install.check_zip(path, work), [])
        # 缺 wheel（greenlet / colorama）→ 报错
        for pkg in ("greenlet", "colorama"):
            norm = pkg.replace("_", "-")
            wheels = tuple(w for w in WHEELS if not w.replace("_", "-").lower().startswith(norm + "-"))
            with tempfile.TemporaryDirectory() as d:
                work = Path(d) / "work"
                work.mkdir()
                path = self._full_zip(Path(d) / "missing.zip", wheels=wheels)
                problems = "\n".join(check_install.check_zip(path, work))
                self.assertIn(f"wheels/ 缺依赖：{pkg}", problems)
        # 缺 install-python.cmd / 关键 token → 报错
        with tempfile.TemporaryDirectory() as d:
            work = Path(d) / "work"
            work.mkdir()
            path = self._full_zip(Path(d) / "noip.zip", install_python=False)
            self.assertIn("缺文件：install-python.cmd", "\n".join(check_install.check_zip(path, work)))
        with tempfile.TemporaryDirectory() as d:
            work = Path(d) / "work"
            work.mkdir()
            path = self._full_zip(Path(d) / "badtoken.zip")
            with zipfile.ZipFile(path, "a") as z:
                z.writestr("install-python.cmd", "echo bare")
            self.assertIn("install-python.cmd 缺关键步骤", "\n".join(check_install.check_zip(path, work)))

    def test_no_node_zip_fails_check_install(self):
        """--no-node 只能过 check_dist；check_install 仍要求 NODE_REQUIRED（不当通过）。"""
        import check_install
        with tempfile.TemporaryDirectory() as d:
            work = Path(d) / "work"
            work.mkdir()
            path = self._full_zip(Path(d) / "nonode.zip", node=False)
            problems = "\n".join(check_install.check_zip(path, work))
            self.assertIn("缺 Node 依赖", problems)

    def test_skill_boundary_helper(self):
        import check_install
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            dest = root / "dest"
            dest.mkdir()
            self.assertEqual(check_install.skill_boundary_problems(dest, root), [])
            (dest / "install-python.cmd").write_text("x", encoding="utf-8")
            (dest / "wheels").mkdir()
            problems = "\n".join(check_install.skill_boundary_problems(dest, root))
            self.assertIn("install-python.cmd", problems)
            self.assertIn("wheels", problems)
            # 源有 .deps 而 dest 没有 → 报错；复制后通过
            src_deps = root / ".deps"
            src_deps.mkdir()
            (src_deps / "x.py").write_text("x", encoding="utf-8")
            self.assertIn(".deps", "\n".join(check_install.skill_boundary_problems(dest, root)))
            (dest / ".deps").mkdir()
            problems2 = "\n".join(check_install.skill_boundary_problems(dest, root))
            self.assertNotIn(".deps", problems2)

    def test_install_python_cmd_static_flow_tokens(self):
        """install-python.cmd：离线 pip、venv 优先/.deps 回退、doctor 临时项目、整文件 mode、刷新注册、失败码。"""
        import importlib.util
        spec = importlib.util.spec_from_file_location("build_r3b",
                                                      ROOT / "tools" / "build-offline-bundle.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        text = mod.INSTALL_PYTHON_CMD
        for token in ("--no-index", "--find-links wheels", "-r requirements-pytest.txt",
                      "--target .deps", ".python-doctor", "doctor --json",
                      "> aatpy-mode.cmd", "exit /b 1", "exit /b 3",
                      "aatpy.cmd install --codebuddy", "aatpy.cmd install --dsh",
                      "--force", "--with-venv", "AATPY_PY", "AATPY_DEPS", "AATPY_NODE"):
            self.assertIn(token, text, token)
        # 不联网 / 不自动调用默认 Node 安装器 / 失败码 1、3 存在且不改 mode
        self.assertNotIn("pip download", text)
        self.assertNotIn("call install.cmd", text)
        self.assertNotIn("npm ", text)
        self.assertLess(text.index("exit /b 3"), text.index("> aatpy-mode.cmd"),
                        "doctor 失败必须在写 mode 之前退出（exit 3）")
        self.assertLess(text.index("exit /b 1"), text.index(".python-doctor"),
                        "pip 失败必须在 doctor/mode 之前退出（exit 1）")
        self.assertIn("`install.cmd` 默认只装 Node", mod.whitelist_text(Path(tempfile.gettempdir())))
