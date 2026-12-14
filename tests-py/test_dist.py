"""离线包与当前命令注册表的一致性（P1-9-2）。"""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from check_dist import REQUIRED_WHEELS, expected_commands, find_zip, verify  # noqa: E402


WHEELS = ("pytest-8.4.2-py3-none-any.whl", "pytest_playwright-0.10.0-py3-none-any.whl",
          "playwright-1.66.0-py3-none-win_amd64.whl", "colorama-0.4.6-py2.py3-none-any.whl")


def build_zip(path: Path, commands, extra=("requirements.txt", "install.cmd", "aatpy.cmd", "USAGE.md", "SKILL.md"),
              wheels=WHEELS) -> Path:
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
                for name in ("requirements.txt", "install.cmd", "aatpy.cmd", "USAGE.md", "SKILL.md"):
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
                             extra=("requirements.txt", "install.cmd", "aatpy.cmd", "USAGE.md"))
            self.assertIn("zip 缺文件：SKILL.md", "\n".join(verify(path)))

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
