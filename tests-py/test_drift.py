"""漂移检查（W6）：真实仓库 0 错误；9 类文档变异都必须被拦截并定位到文件。"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import check_docs  # noqa: E402
import check_drift  # noqa: E402
from aatpy.cli.commands.install import SKILL_MD  # noqa: E402


def copy_docs(dst: Path) -> Path:
    shutil.copy2(ROOT / "README.md", dst / "README.md")
    shutil.copytree(ROOT / "docs", dst / "docs")
    return dst


def errors_for(dst: Path, skill_md: str | None = None) -> list[dict]:
    _, errors = check_drift.check(dst, skill_md=skill_md)
    return errors


def messages(errors: list[dict]) -> str:
    return "\n".join(f"{e['file']}: {e['msg']}" for e in errors)


def drop_row(text: str, heading_prefix: str, cell_token: str) -> str:
    """删掉某个标题下第一个「首列含 cell_token」的表格行。"""
    lines = text.splitlines(keepends=True)
    idx = next(i for i, line in enumerate(lines) if line.startswith(heading_prefix))
    for j in range(idx + 1, len(lines)):
        if lines[j].startswith("## "):
            break
        if lines[j].startswith("|") and cell_token in lines[j]:
            del lines[j]
            break
    return "".join(lines)


def drop_lines_in_section(text: str, heading: str, needle: str) -> str:
    lines = text.splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if line.strip() == heading)
    out, inside = [], False
    for i, line in enumerate(lines):
        if i == start:
            out.append(line)
            inside = True
            continue
        if inside and line.startswith("## "):
            inside = False
        if inside and needle in line:
            continue
        out.append(line)
    return "".join(out)


def drop_section(text: str, heading: str) -> str:
    lines = text.splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if line.strip() == heading)
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("## "):
            end = j
            break
    return "".join(lines[:start] + lines[end:])


def drop_line_starting(text: str, prefix: str) -> str:
    return "".join(line for line in text.splitlines(keepends=True) if not line.strip().startswith(prefix))


class DriftCleanTest(unittest.TestCase):
    def test_repo_has_no_drift(self):
        counts, errors = check_drift.check(ROOT)
        self.assertEqual(errors, [], messages(errors))
        self.assertEqual(counts["commands"], 21)
        self.assertEqual(counts["asserts"], 10)
        self.assertEqual(counts["actions"], 9)
        self.assertEqual(counts["events"], 6)
        self.assertGreater(counts["flags"], 40)

    def test_check_docs_integration_includes_drift(self):
        errors, checked, drift = check_docs.run_checks(ROOT, run_tests=False)
        self.assertEqual(errors, [], messages(errors))
        self.assertGreater(checked["files"], 10)
        self.assertIn("drift", checked)
        self.assertEqual(drift["commands"], 21)
        self.assertEqual(checked["drift"], drift)
        self.assertIn("check_drift", Path(check_docs.__file__).read_text(encoding="utf-8"))

    def test_mutation_demo_cli_exits_1(self):
        """真实副本命令演示：删 docs/02 白名单里的 --password-env → exit 1 且定位到文件。"""
        with tempfile.TemporaryDirectory() as d:
            dst = copy_docs(Path(d))
            p = dst / "docs" / "02-CLI-CONTRACT.md"
            lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
            for i, line in enumerate(lines):
                if line.startswith("|") and "`login`" in line and "--password-env" in line:
                    lines[i] = line.replace("`--password-env`", "")
                    break
            p.write_text("".join(lines), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(TOOLS / "check_drift.py"), "--root", str(dst)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("02-CLI-CONTRACT.md", proc.stdout)
            self.assertIn("--password-env", proc.stdout)


class DriftMutationTest(unittest.TestCase):
    """§3.11.3 的 9 类变异：每一类都必须报错，并定位到出问题的文件。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dst = copy_docs(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def mutate(self, rel: str, fn) -> list[dict]:
        p = self.dst / rel
        p.write_text(fn(p.read_text(encoding="utf-8")), encoding="utf-8")
        return errors_for(self.dst)

    def assert_caught(self, errors: list[dict], file_hint: str, msg_hint: str) -> None:
        self.assertTrue(errors, "变异必须被漂移检查拦截")
        text = messages(errors)
        self.assertIn(file_hint, text)
        self.assertIn(msg_hint, text, text)

    def test_1_delete_do_command_row(self):
        errors = self.mutate("docs/02-CLI-CONTRACT.md",
                             lambda t: drop_row(t, "## 命令清单", "`do`"))
        self.assert_caught(errors, "docs/02-CLI-CONTRACT.md", "命令清单表缺少：do")

    def test_2_delete_login_password_env_flag(self):
        def mutate(text):
            lines = text.splitlines(keepends=True)
            for i, line in enumerate(lines):
                if line.startswith("|") and "`login`" in line and "--password-env" in line:
                    lines[i] = line.replace("`--password-env`", "")
                    break
            return "".join(lines)

        errors = self.mutate("docs/02-CLI-CONTRACT.md", mutate)
        self.assert_caught(errors, "docs/02-CLI-CONTRACT.md", "参数白名单 login 缺少：--password-env")

    def test_3_delete_dialog_from_do_section(self):
        errors = self.mutate("docs/02-CLI-CONTRACT.md",
                             lambda t: drop_lines_in_section(t, "## do", "dialog"))
        text = messages(errors)
        self.assertIn("docs/02-CLI-CONTRACT.md", text)
        self.assertIn("`## do` 章节缺少关键说明：dialog", text)

    def test_4_delete_contains_assert_row(self):
        errors = self.mutate("docs/03-DATA-MODEL.md",
                             lambda t: drop_line_starting(t, "| `contains`"))
        self.assert_caught(errors, "docs/03-DATA-MODEL.md", "断言表缺少：contains")

    def test_5_delete_browser_action_event_row(self):
        errors = self.mutate("docs/04-AUDIT-LOG.md",
                             lambda t: drop_line_starting(t, "| `browser.action`"))
        self.assert_caught(errors, "docs/04-AUDIT-LOG.md", "事件表缺少：browser.action")

    def test_6_skill_commands_and_tokens(self):
        # 6a：删 COMMANDS 块里的 login
        start, end = SKILL_MD.find("<!-- AATPY:COMMANDS -->"), SKILL_MD.find("<!-- /AATPY:COMMANDS -->")
        block = SKILL_MD[start:end]
        mutated = SKILL_MD[:start] + block.replace("`login`", "", 1) + SKILL_MD[end:]
        errors = errors_for(self.dst, skill_md=mutated)
        self.assert_caught(errors, "SKILL_MD", "命令块缺少：login")

        # 6b：删全部 --password-env
        errors = errors_for(self.dst, skill_md=SKILL_MD.replace("--password-env", "--pw"))
        self.assert_caught(errors, "SKILL_MD", "--password-env")

        # 6c：删断言块里的 notContains（全部出现）
        errors = errors_for(self.dst, skill_md=SKILL_MD.replace("notContains", "not_contains"))
        self.assert_caught(errors, "SKILL_MD", "notContains")

    def test_7_readme_command_count(self):
        errors = self.mutate("README.md", lambda t: t.replace("21 个命令", "17 个命令", 1))
        self.assert_caught(errors, "README.md", "命令数应为 21")

    def test_8_footer_version(self):
        errors = self.mutate("docs/01-WORKFLOW.md",
                             lambda t: t.replace("最后核对：v0.9.0", "最后核对：v0.8.0", 1))
        self.assert_caught(errors, "docs/01-WORKFLOW.md", "与 aatpy.__version__ 0.9.0 不一致")

    def test_9_delete_status_section(self):
        errors = self.mutate("docs/02-CLI-CONTRACT.md", lambda t: drop_section(t, "## status"))
        self.assert_caught(errors, "docs/02-CLI-CONTRACT.md", "缺少 `## status` 章节")

    def test_extra_readme_command_table_row(self):
        errors = self.mutate("README.md", lambda t: drop_row(t, "## 命令一览", "`login`"))
        self.assert_caught(errors, "README.md", "命令一览表缺少：login")

    def test_extra_whitelist_missing_flags_removed(self):
        errors = self.mutate("docs/02-CLI-CONTRACT.md",
                             lambda t: t.replace("`--password-stdin` `--save-only`", "", 1))
        text = messages(errors)
        self.assertIn("docs/02-CLI-CONTRACT.md", text)
        self.assertIn("--password-stdin", text)

    def test_extra_bool_set_drift(self):
        def mutate(text):
            lines = text.splitlines(keepends=True)
            for i, line in enumerate(lines):
                if "布尔 flag 集合" in line:
                    lines[i] = line.replace("`save-only`", "", 1)
                    break
            return "".join(lines)

        errors = self.mutate("docs/02-CLI-CONTRACT.md", mutate)
        text = messages(errors)
        self.assertIn("布尔 flag 集合", text)
        self.assertIn("save-only", text)


if __name__ == "__main__":
    unittest.main()
