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
import gen_status  # noqa: E402
from aatpy.cli.commands.install import SKILL_MD  # noqa: E402


def copy_docs(dst: Path) -> Path:
    shutil.copy2(ROOT / "README.md", dst / "README.md")
    shutil.copytree(ROOT / "docs", dst / "docs")
    return dst


def errors_for(dst: Path, skill_md: str | None = None, *,
               install_contract=None, driver_contract=None) -> list[dict]:
    _, errors = check_drift.check(dst, skill_md=skill_md,
                                  install_contract=install_contract,
                                  driver_contract=driver_contract)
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
        self.assertEqual(counts["commands"], 22)
        self.assertEqual(counts["asserts"], 12)
        self.assertEqual(counts["actions"], 9)
        self.assertEqual(counts["events"], 6)
        self.assertGreater(counts["flags"], 40)

    def test_check_docs_integration_includes_drift(self):
        errors, checked, drift = check_docs.run_checks(ROOT, run_tests=False)
        self.assertEqual(errors, [], messages(errors))
        self.assertEqual(checked["files"], 7)
        self.assertIn("drift", checked)
        self.assertEqual(drift["commands"], 22)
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
        errors = self.mutate("docs/archive/04-AUDIT-LOG.md",
                             lambda t: drop_line_starting(t, "| `browser.action`"))
        self.assert_caught(errors, "docs/archive/04-AUDIT-LOG.md", "事件表缺少：browser.action")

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
        errors = self.mutate("README.md", lambda t: t.replace("22 个命令", "17 个命令", 1))
        self.assert_caught(errors, "README.md", "命令数应为 22")

    def test_8_footer_version(self):
        from aatpy import __version__ as current
        errors = self.mutate("docs/01-WORKFLOW.md",
                             lambda t: t.replace(f"最后核对：v{current}", "最后核对：v0.0.0", 1))
        self.assert_caught(errors, "docs/01-WORKFLOW.md", f"与 aatpy.__version__ {current} 不一致")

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


class DocNumberingTest(unittest.TestCase):
    """受控 docs 编号：从 00 起严格递增、不重复；archive 搬走中间号后允许缺号。"""

    def _numbering_errors(self, names: list[str]) -> list[str]:
        with tempfile.TemporaryDirectory() as d:
            docs = Path(d) / "docs"
            docs.mkdir()
            for name in names:
                (docs / name).write_text(f"# {name[:2]} · 测试\n", encoding="utf-8")
            errors, _, _ = check_docs.run_checks(Path(d), run_tests=False)
        return [e["msg"] for e in errors if "编号" in e["msg"]]

    def test_controlled_docs_allow_gaps(self):
        self.assertEqual(self._numbering_errors(
            ["00-ARCHITECTURE.md", "02-CLI-CONTRACT.md", "07-LONG-GAP.md"]), [])
        errors, _, _ = check_docs.run_checks(ROOT, run_tests=False)
        self.assertEqual([e for e in errors if "编号" in e["msg"]], [])

    def test_numbering_must_start_at_zero(self):
        msgs = self._numbering_errors(["01-WORKFLOW.md"])
        self.assertTrue(any("编号必须从 00 开始" in m for m in msgs), msgs)

    def test_numbering_duplicate_caught(self):
        msgs = self._numbering_errors(["00-ARCHITECTURE.md", "00-WORKFLOW.md"])
        self.assertTrue(any("编号重复：00" in m for m in msgs), msgs)


class InstallAssetContractTest(unittest.TestCase):
    """N6：安装资产单一映射（install 7 / skill 7 / zip=dist=bundle 10；R3b +install-python）与变异。"""

    def test_asset_map_counts_and_sources(self):
        counts = {k: len(check_drift._expected_assets(k))
                  for k in ("install", "skill_claim", "zip", "dist", "bundle")}
        self.assertEqual(counts, {"install": 7, "skill_claim": 7, "zip": 10, "dist": 10, "bundle": 10})
        self.assertEqual(check_drift.INSTALL_ASSET_MAP["install-python.cmd"], {"zip", "dist", "bundle"})
        contract = check_drift._install_contract()
        for kind in ("install", "zip", "dist", "bundle"):
            self.assertEqual(contract[kind], check_drift._expected_assets(kind), kind)
        self.assertEqual(check_drift._skill_claim(SKILL_MD), check_drift._expected_assets("skill_claim"))
        from aatpy.cli.commands import install as install_mod
        self.assertEqual(set(install_mod.LAUNCHER_NAMES), {"aatpy.sh", "aatpy.cmd"})
        from check_dist import REQUIRED as DIST_REQUIRED
        from check_install import REQUIRED as ZIP_REQUIRED
        self.assertEqual(set(DIST_REQUIRED), check_drift._expected_assets("dist"))
        self.assertEqual(set(ZIP_REQUIRED), check_drift._expected_assets("zip"))
        import ast
        literals = {n.value for n in ast.walk(ast.parse(
            (ROOT / "tools" / "build-offline-bundle.py").read_text(encoding="utf-8")))
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        self.assertTrue(check_drift._expected_assets("bundle") <= literals)

    def test_skill_claim_drift_mutations(self):
        with tempfile.TemporaryDirectory() as d:
            dst = copy_docs(Path(d))
            # 改错一个随包文件声称
            errors = errors_for(dst, skill_md=SKILL_MD.replace("`requirements-pytest.txt`", "`requirements-old.txt`"))
            text = messages(errors)
            self.assertIn("SKILL_MD", text)
            self.assertIn("随包文件声称", text)
            self.assertIn("requirements-pytest.txt", text)
            # 新增未知声称
            errors = errors_for(dst, skill_md=SKILL_MD.replace("本目录随包文件：", "本目录随包文件：`JUNK.md`、", 1))
            text = messages(errors)
            self.assertIn("SKILL_MD", text)
            self.assertIn("多出", text)
            self.assertIn("JUNK.md", text)
            # 删除 DATA-MODEL.md 声称
            errors = errors_for(dst, skill_md=SKILL_MD.replace("`DATA-MODEL.md`", ""))
            text = messages(errors)
            self.assertIn("SKILL_MD", text)
            self.assertIn("DATA-MODEL.md", text)

    def test_install_contract_source_mutations(self):
        base = check_drift._install_contract()
        cases = [
            ("install", "requirements-pytest.txt", "aatpy/cli/commands/install.py"),
            ("zip", "USAGE.md", "tools/check_install.py"),
            ("dist", "IT-WHITELIST.md", "tools/check_dist.py"),
            ("bundle", "DATA-MODEL.md", "tools/build-offline-bundle.py"),
            ("zip", "install-python.cmd", "tools/check_install.py"),
            ("dist", "install-python.cmd", "tools/check_dist.py"),
            ("bundle", "install-python.cmd", "tools/build-offline-bundle.py"),
        ]
        with tempfile.TemporaryDirectory() as d:
            dst = copy_docs(Path(d))
            for kind, target, file_hint in cases:
                with self.subTest(kind=kind, target=target):
                    bad = {k: set(v) for k, v in base.items()}
                    bad[kind].discard(target)
                    errors = errors_for(dst, install_contract=bad)
                    text = messages(errors)
                    self.assertIn(file_hint, text)
                    self.assertIn(target, text)
                    self.assertIn("N6" if False else "缺少", text)

    def test_install_python_not_in_install_or_skill_claim(self):
        """R3b：install-python.cmd 只在 zip/dist/bundle；install/skill 多出必须报错。"""
        base = check_drift._install_contract()
        with tempfile.TemporaryDirectory() as d:
            dst = copy_docs(Path(d))
            bad = {k: set(v) for k, v in base.items()}
            bad["install"].add("install-python.cmd")
            text = messages(errors_for(dst, install_contract=bad))
            self.assertIn("aatpy/cli/commands/install.py", text)
            self.assertIn("install-python.cmd", text)
            self.assertIn("多出", text)
        self.assertNotIn("install-python.cmd", check_drift._expected_assets("skill_claim"))
        self.assertNotIn("install-python.cmd", check_drift._expected_assets("install"))

    def test_n10_old_skill_text_and_missing_tokens(self):
        with tempfile.TemporaryDirectory() as d:
            dst = copy_docs(Path(d))
            old = SKILL_MD.replace("不会自动改 `browser.cli`", "离线时改成随包/本机路径", 1)
            errors = errors_for(dst, skill_md=old)
            text = messages(errors)
            self.assertIn("SKILL_MD", text)
            self.assertIn("N10", text)
            self.assertIn("旧文案回退", text)
            for tok in ("AATPY_NODE", "vendored_cli()", "不会自动改"):
                with self.subTest(tok=tok):
                    errors = errors_for(dst, skill_md=SKILL_MD.replace(tok, "X"))
                    self.assertIn("N10", messages(errors))
                    self.assertIn("SKILL_MD", messages(errors))


class DriverContractTest(unittest.TestCase):
    """N6：--driver 文档/代码静态契约（run 完整语义；recon 合法值；非法值边界不变）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dst = self._fresh()

    def tearDown(self):
        self.tmp.cleanup()

    def _fresh(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return copy_docs(Path(tmp.name))

    def _mutated(self, rel: str, old: str, new: str, *, all_=False, **kwargs) -> list[dict]:
        p = self.dst / rel
        text = p.read_text(encoding="utf-8")
        self.assertIn(old, text, f"变异基准不存在：{rel} / {old[:50]}")
        p.write_text(text.replace(old, new) if all_ else text.replace(old, new, 1), encoding="utf-8")
        return errors_for(self.dst, **kwargs)

    def test_driver_contract_positive(self):
        code = check_drift._driver_contract()
        self.assertEqual(code["run"]["values"], {"node", "pytest"})
        self.assertEqual(code["recon"]["values"], {"cli", "pytest"})
        self.assertTrue(code["recon"]["default_cli"])
        self.assertTrue(code["recon"]["branches"])
        self.assertEqual(set(check_drift.DRIVER_CONTRACT["run"]["values"]), {"node", "pytest"})
        self.assertEqual(set(check_drift.DRIVER_CONTRACT["recon"]["values"]), {"cli", "pytest"})

    def test_run_doc_value_mutation(self):
        errors = self._mutated("docs/02-CLI-CONTRACT.md", "--driver <node|pytest>", "--driver <node|cli>")
        text = messages(errors)
        self.assertIn("docs/02-CLI-CONTRACT.md", text)
        self.assertIn("run --driver", text)
        self.assertIn("--driver", text)

    def test_run_doc_tokens_mutations(self):
        cases = [
            ("docs/02-CLI-CONTRACT.md", "不重新生成用例", "", "docs/02-CLI-CONTRACT.md", "--driver"),
            ("docs/01-WORKFLOW.md", "只选执行器、不重新生成用例", "不重新生成用例", "docs/01-WORKFLOW.md", "--driver"),
            ("docs/archive/05-ADAPTERS.md", "run --driver node|pytest", "run --driver node", "docs/archive/05-ADAPTERS.md", "run --driver node|pytest"),
            ("README.md", "不重新生成用例", "", "README.md", "不重新生成用例"),
            ("SKILL_MD", None, None, "SKILL_MD", "--driver node"),
        ]
        for rel, old, new, file_hint, msg_hint in cases:
            with self.subTest(rel=rel, msg_hint=msg_hint):
                if rel == "SKILL_MD":
                    errors = errors_for(self.dst, skill_md=SKILL_MD.replace("--driver node", "--driver x"))
                else:
                    errors = self._mutated(rel, old, new)
                self.assertIn(file_hint, messages(errors))
                self.assertIn(msg_hint, messages(errors))

    def test_usage_bad_value_row_mutations(self):
        errors = self._mutated("docs/02-CLI-CONTRACT.md", "`run --driver` / `run --run` 无值或非法",
                               "`run --run` 无值或非法")
        self.assertIn("docs/02-CLI-CONTRACT.md", messages(errors))
        self.assertIn("run --driver", messages(errors))
        # 防假承诺：usage.bad-value 行不得新增 recon --driver
        self.dst = self._fresh()
        errors = self._mutated("docs/02-CLI-CONTRACT.md", "`run --driver` / `run --run` 无值或非法",
                               "`run --driver` / `run --run` / `recon --driver` 无值或非法")
        text = messages(errors)
        self.assertIn("docs/02-CLI-CONTRACT.md", text)
        self.assertIn("recon --driver", text)

    def test_recon_doc_mutations(self):
        errors = self._mutated("docs/02-CLI-CONTRACT.md", "--driver <cli|pytest>", "--driver <cli|node>")
        text = messages(errors)
        self.assertIn("docs/02-CLI-CONTRACT.md", text)
        self.assertIn("recon --driver", text)
        self.dst = self._fresh()
        errors = self._mutated("docs/02-CLI-CONTRACT.md", "`browser.driver=pytest`", "`browser.driver=other`")
        self.assertIn("docs/02-CLI-CONTRACT.md", messages(errors))
        self.assertIn("browser.driver=pytest", messages(errors))
        self.dst = self._fresh()
        errors = self._mutated("docs/archive/05-ADAPTERS.md", "`browser.driver=pytest`", "`browser.driver=other`", all_=True)
        self.assertIn("docs/archive/05-ADAPTERS.md", messages(errors))
        self.assertIn("browser.driver=pytest", messages(errors))

    def test_readme_recon_row_mutation(self):
        p = self.dst / "README.md"
        lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
        for i, line in enumerate(lines):
            if line.startswith("| `recon`"):
                lines[i] = line.replace("`--driver` ", "")
                break
        p.write_text("".join(lines), encoding="utf-8")
        errors = errors_for(self.dst)
        self.assertIn("README.md", messages(errors))
        self.assertIn("recon 命令行缺少 --driver", messages(errors))

    def test_driver_contract_override_mutations(self):
        errors = errors_for(self.dst, driver_contract={"run": {"values": ["node", "pytest", "cli"]},
                                                       "recon": {"values": ["cli"]}})
        text = messages(errors)
        self.assertIn("aatpy/cli/commands/run.py", text)
        self.assertIn("aatpy/cli/commands/recon.py", text)
        self.assertIn("docs/02-CLI-CONTRACT.md", text)
        self.assertIn("--driver", text)
        self.assertIn("cli", text)


class AriaContractTest(unittest.TestCase):
    """#180 R1：browser.aria 配置契约的 drift 变异必须被拦截。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dst = copy_docs(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_aria_contract_clean(self):
        self.assertEqual(errors_for(self.dst), [], messages(errors_for(self.dst)))

    def test_aria_doc_tokens_missing(self):
        p = self.dst / "docs" / "02-CLI-CONTRACT.md"
        original = p.read_text(encoding="utf-8")
        for token in ("browser.aria", "browser.aria.enabled", "browser.aria.presets",
                      "semanticSource"):
            with self.subTest(token=token):
                p.write_text(original.replace(token, "X-ARIA-TOKEN"), encoding="utf-8")
                errors = errors_for(self.dst)
                text = messages(errors)
                self.assertIn("docs/02-CLI-CONTRACT.md", text)
                self.assertIn(f"缺少 ARIA 配置契约说明：{token}", text)

    def test_aria_readme_and_skill_missing(self):
        p = self.dst / "README.md"
        p.write_text(p.read_text(encoding="utf-8").replace("browser.aria", "browserXaria"),
                     encoding="utf-8")
        errors = errors_for(self.dst, skill_md=SKILL_MD.replace("browser.aria", "browserXaria"))
        text = messages(errors)
        self.assertIn("README.md", text)
        self.assertIn("SKILL_MD", text)
        self.assertIn("缺少 ARIA 配置契约说明：browser.aria", text)


if __name__ == "__main__":
    unittest.main()


class FeedbackFlagsDriftTest(unittest.TestCase):
    """v0.9.18 / #184：flags 83 → 87 且新 token 进 docs/02 / SKILL。"""

    def test_flags_87_and_new_tokens(self):
        counts, errors = check_drift.check(ROOT)
        self.assertEqual(errors, [], messages(errors))
        self.assertEqual(counts["flags"], 87)
        self.assertEqual(counts["commands"], 22)
        self.assertEqual(counts["asserts"], 12)
        self.assertEqual(counts["actions"], 9)
        self.assertEqual(counts["events"], 6)
        from aatpy.cli.commands.install import SKILL_MD
        for token in ("--selector", "--nth", "--timeout", "scope.example.json", "rationale"):
            self.assertIn(token, SKILL_MD)


class GeneratedStatusTest(unittest.TestCase):
    """阶段 0：README status 块由代码生成；旧文档里的历史计数不再全局对账。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dst = Path(self.tmp.name)
        shutil.copy2(ROOT / "README.md", self.dst / "README.md")
        shutil.copy2(ROOT / "CHANGELOG.md", self.dst / "CHANGELOG.md")
        shutil.copytree(ROOT / "docs", self.dst / "docs")
        (self.dst / "tests-py").mkdir()
        for p in (ROOT / "tests-py").glob("test_*.py"):
            (self.dst / "tests-py" / p.name).write_text("", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _test_count() -> int:
        return gen_status.discover_test_count(ROOT)

    def test_repo_status_block_matches_code(self):
        import aatpy
        data, errors = gen_status.check(ROOT, tests=self._test_count())
        self.assertEqual(errors, [], messages(errors))
        self.assertEqual(data["version"], aatpy.__version__)
        self.assertEqual(data["commands"], 22)
        self.assertEqual(data["asserts"], 12)
        self.assertEqual(data["actions"], 9)
        self.assertEqual(data["events"], 6)
        self.assertEqual(data["test_files"], 31)
        self.assertEqual(data["docs"], len(list((ROOT / "docs").glob("*.md"))))
        # 生成的 README 块必须带「别手改」提示。
        self.assertIn("由 tools/gen_status.py 生成，别手改", (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_gen_status_check_positive_negative_and_write(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        n = self._test_count()
        readme = self.dst / "README.md"
        with mock.patch.object(check_docs, "count_tests", lambda root, enabled=True: n):
            self.assertEqual(gen_status.main(["--check", "--root", str(self.dst)]), 0)
            good = readme.read_text(encoding="utf-8")
            bad = good.replace(f"| 测试 | {n} |", f"| 测试 | {n + 1} |", 1)
            self.assertNotEqual(bad, good)
            readme.write_text(bad, encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = gen_status.main(["--check", "--root", str(self.dst)])
            out = buf.getvalue()
            self.assertEqual(rc, 1)
            self.assertIn("actual=", out)
            self.assertIn("expected=", out)
            self.assertIn(f"actual={n + 1}", out)
            self.assertIn(f"expected={n}", out)
            # 无参数写回后通过；再写一次幂等。
            self.assertEqual(gen_status.main(["--root", str(self.dst)]), 0)
            self.assertEqual(readme.read_text(encoding="utf-8"), good)
            self.assertEqual(gen_status.main(["--root", str(self.dst)]), 0)
            self.assertEqual(readme.read_text(encoding="utf-8"), good)
            self.assertEqual(gen_status.main(["--check", "--root", str(self.dst)]), 0)

    def test_simulated_version_bump_only_regenerates_generated_block(self):
        """模拟 version bump：只改生成的 status 块，status 校验就通过（不手改历史数字）。"""
        import aatpy
        from unittest import mock
        n = self._test_count()
        before = (ROOT / "README.md").read_text(encoding="utf-8")
        current = aatpy.__version__
        fake = "9.9.9"
        with mock.patch.object(aatpy, "__version__", fake):
            data = gen_status.collect(ROOT, tests=n)
            self.assertEqual(data["version"], fake)
            bumped = gen_status.apply_to_text(before, data)
            self.assertNotEqual(bumped, before)
            strip_block = lambda text: gen_status._BLOCK_RE.sub("", text)
            self.assertEqual(strip_block(bumped), strip_block(before))
            self.assertEqual(gen_status.block_errors(bumped, data), [])
        old = gen_status.collect(ROOT, tests=n)
        errs = gen_status.block_errors(bumped, old)
        self.assertTrue(errs)
        self.assertIn(f"actual=v{fake} expected=v{current}", messages(errs))

    def test_check_docs_ignores_historical_test_counts(self):
        p = self.dst / "docs" / "06-ROADMAP.md"
        p.write_text(p.read_text(encoding="utf-8") +
                     "\n历史：990 项测试、27 个测试文件（当时的值，保留作历史）。\n",
                     encoding="utf-8")
        errors, checked, drift = check_docs.run_checks(self.dst, run_tests=False)
        self.assertEqual(errors, [], messages(errors))

    def test_check_docs_validates_generated_status_block(self):
        p = self.dst / "README.md"
        p.write_text(p.read_text(encoding="utf-8").replace("| 命令 | 22 |", "| 命令 | 21 |", 1),
                     encoding="utf-8")
        errors, checked, drift = check_docs.run_checks(self.dst, run_tests=False)
        text = messages(errors)
        self.assertIn("status 块", text)
        self.assertIn("actual=21", text)
        self.assertIn("expected=22", text)
