"""log / replay / init / install / recon 的离线测试。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from aatpy.cli.commands import init as init_cmd
from aatpy.cli.commands import install as install_cmd
from aatpy.cli.commands import log as log_cmd
from aatpy.cli.commands import replay as replay_cmd
from aatpy.core.anchors import dedupe, to_anchor

ROOT = Path(__file__).resolve().parents[1]


def run_cli(args, cwd):
    return subprocess.run([sys.executable, "-m", "aatpy", *args], cwd=cwd, capture_output=True, text=True,
                          env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin:/usr/local/bin"})


def ctx(root, **kw):
    base = {"root": Path(root), "flags": {}, "sub": None, "positional": []}
    base.update(kw)
    return base


class LogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".aat/logs").mkdir(parents=True)
        (self.root / ".aat/logs/R1.jsonl").write_text("\n".join(json.dumps(e) for e in [
            {"seq": 1, "event": "command.start", "cmd": "plan lint", "ts": "2026-12-11T10:00:00+08:00"},
            {"seq": 2, "event": "command.end", "exitCode": 0},
        ]) + "\n", encoding="utf-8")
        (self.root / ".aat/decisions").mkdir()
        (self.root / ".aat/decisions/d1.json").write_text(json.dumps(
            {"decisionId": "d1", "kind": "triage", "rationale": "x" * 30}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_list(self):
        r = log_cmd.run(ctx(self.root))
        self.assertEqual(r["data"]["runs"][0]["runId"], "R1")
        self.assertFalse(r["data"]["runs"][0]["incomplete"])

    def test_show(self):
        r = log_cmd.run(ctx(self.root, sub="show", positional=["log", "show", "R1"]))
        self.assertEqual(len(r["data"]["events"]), 2)

    def test_show_includes_results_and_case_errors(self):
        """v0.9.3 实测：失败根因要逐条看 error → log show 附 results 摘要（不用再手扒 JSON）。"""
        rd = self.root / ".aat/runs/R1"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text(json.dumps({
            "runId": "R1",
            "summary": {"total": 2, "passed": 1, "failed": 1, "skipped": 0, "flaky": 0},
            "cases": [
                {"id": "CASE-01", "title": "a", "status": "passed", "durationMs": 10},
                {"id": "CASE-02", "title": "b", "status": "failed", "durationMs": 20,
                 "error": {"message": 'Tearing down "context" exceeded the test timeout of 30000ms.',
                           "stackFirstLine": "x", "signature": "s"}},
            ],
        }), encoding="utf-8")
        r = log_cmd.run(ctx(self.root, sub="show", positional=["log", "show", "R1"]))
        res = r["data"]["results"]
        self.assertEqual(res["summary"]["failed"], 1)
        self.assertIn("Tearing down", res["cases"][1]["error"])
        text = log_cmd.render(r["data"])
        self.assertIn("运行结果：2 条，1 通过 / 1 失败", text)
        self.assertIn("CASE-02", text)
        self.assertIn("Tearing down", text)
        self.assertIn("aatpy replay", text)

    def test_show_without_run_dir_has_no_results_key(self):
        r = log_cmd.run(ctx(self.root, sub="show", positional=["log", "show", "R1"]))
        self.assertNotIn("results", r["data"])

    def test_show_missing_is_content(self):
        with self.assertRaises(Exception) as e:
            log_cmd.run(ctx(self.root, sub="show", positional=["log", "show", "nope"]))
        self.assertEqual(getattr(e.exception, "code", ""), "content.run-not-found")

    def test_decisions(self):
        r = log_cmd.run(ctx(self.root, sub="decisions"))
        self.assertEqual(len(r["data"]["decisions"]), 1)


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        rd = self.root / ".aat/runs/R1"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text(json.dumps({"runId": "R1", "cases": [
            {"id": "CASE-01", "status": "passed", "artifacts": {"trace": ".aat/runs/R1/t/CASE-01/trace.zip"}},
            {"id": "CASE-02", "status": "failed"},
        ]}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_list(self):
        r = replay_cmd.run(ctx(self.root, flags={"list": True}))
        self.assertEqual([t["caseId"] for t in r["data"]["traces"]], ["CASE-01"])

    def test_print_does_not_launch(self):
        r = replay_cmd.run(ctx(self.root, flags={"print": True}))
        self.assertFalse(r["data"]["launched"])
        self.assertIn("show-trace", r["data"]["command"])

    def test_no_trace_is_content(self):
        (self.root / ".aat/runs/R2").mkdir()
        (self.root / ".aat/runs/R2/results.json").write_text(json.dumps({"runId": "R2", "cases": []}), encoding="utf-8")
        with self.assertRaises(Exception) as e:
            replay_cmd.run(ctx(self.root, flags={"run": "R2"}))
        self.assertEqual(getattr(e.exception, "code", ""), "content.no-trace")


class InitInstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_init_writes_python_scaffold(self):
        target = self.root / "proj"
        r = init_cmd.run(ctx(self.root, flags={"dir": str(target)}))
        self.assertTrue((target / "pytest.ini").exists())
        self.assertTrue((target / "conftest.py").exists())
        self.assertTrue((target / "support/evidence.py").exists())
        self.assertTrue((target / ".aat/config.json").exists())
        self.assertTrue((target / "scope.example.json").exists(), "init 要给开工 6 问的模板")
        self.assertIn("pytest.ini", r["data"]["written"])

    def test_init_refuses_existing(self):
        (self.root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        with self.assertRaises(Exception) as e:
            init_cmd.run(ctx(self.root, flags={}))
        self.assertEqual(getattr(e.exception, "code", ""), "content.already-initialized")

    def test_install_requires_target(self):
        with self.assertRaises(Exception) as e:
            install_cmd.run(ctx(self.root, flags={}))
        self.assertEqual(getattr(e.exception, "code", ""), "usage.target-required")

    def test_install_copies_package_and_skill_md(self):
        skills = self.root / "skills"
        r = install_cmd.run(ctx(self.root, flags={"to": str(skills)}))
        dest = skills / "aatpy"            # 默认 name
        self.assertTrue((dest / "aatpy" / "__init__.py").exists(), "包必须在 <skill>/aatpy 下，python -m aatpy 才找得到")
        self.assertTrue((dest / "SKILL.md").exists())
        self.assertIn("name: agent-auto-test", (dest / "SKILL.md").read_text(encoding="utf-8"))
        self.assertGreater(r["data"]["files"], 10)

    def test_install_copies_requirements_and_usage(self):
        """P1-9-1：SKILL.md 让人装 requirements.txt / 看 USAGE.md，这两个必须真在目标目录。"""
        skills = self.root / "skills"
        r = install_cmd.run(ctx(self.root, flags={"to": str(skills)}))
        dest = skills / "aatpy"
        for target, source in (("requirements.txt", ROOT / "requirements.txt"),
                               ("requirements-pytest.txt", ROOT / "requirements-pytest.txt"),
                               ("USAGE.md", ROOT / "docs/09-USAGE.md")):
            got = dest / target
            self.assertTrue(got.is_file(), f"install 没复制 {target}")
            self.assertEqual(got.read_text(encoding="utf-8"), source.read_text(encoding="utf-8"))
        self.assertEqual(sorted(r["data"]["assets"]),
                         ["CLI-CONTRACT.md", "DATA-MODEL.md", "USAGE.md", "aatpy-mode.cmd",
                          "aatpy.cmd", "aatpy.sh", "requirements-pytest.txt", "requirements.txt"])
        # 启动器要能直接跑，不用用户记 python 路径（v0.3.1 在公司机上就卡在这）
        self.assertIn("PYTHONPATH", (dest / "aatpy.sh").read_text(encoding="utf-8"))
        self.assertIn(".venv", (dest / "aatpy.cmd").read_text(encoding="utf-8"))

        skill = (dest / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("requirements.txt", skill, "SKILL.md 要告诉用户怎么装依赖")
        self.assertIn("requirements-pytest.txt", skill, "SKILL.md 声称随包的清单必须真被复制")
        self.assertIn("USAGE.md", skill, "SKILL.md 要指向实际复制进来的说明")
        self.assertNotIn("docs/09-USAGE.md", skill, "目标目录没有 docs/，不能写仓库内的相对路径")
        self.assertNotIn("docs/02-CLI-CONTRACT.md", skill, "docs/ 没有随包复制")

    def test_install_render_explains_node_stack_and_python_stack(self):
        skills = self.root / "skills"
        r = install_cmd.run(ctx(self.root, flags={"to": str(skills)}))
        text = install_cmd.render(r["data"])
        self.assertIn("requirements-pytest.txt", text)
        self.assertIn("Node 栈", text, "install.render 不能再说旧 requirements.txt 提示")
        self.assertIn("install-python.cmd", text)
        self.assertIn("13 个 win_amd64 wheels", text)
        self.assertNotIn("需联网或自备 wheels", text)
        self.assertNotIn("需先 pip install -r requirements.txt", text)

    def test_asset_sources_requires_requirements_pytest(self):
        """R3：缺少 requirements-pytest.txt 时 install 在写盘前报 content.source-missing。"""
        import shutil as _shutil
        src = self.root / "src"
        src.mkdir()
        _shutil.copy(ROOT / "requirements.txt", src / "requirements.txt")
        _shutil.copytree(ROOT / "docs", src / "docs")
        with self.assertRaises(Exception) as e:
            install_cmd._asset_sources(src)
        self.assertEqual(getattr(e.exception, "code", ""), "content.source-missing")
        self.assertIn("requirements-pytest.txt", getattr(e.exception, "fix", ""))
        _shutil.copy(ROOT / "requirements-pytest.txt", src / "requirements-pytest.txt")
        names = [dst for _, dst in install_cmd._asset_sources(src)]
        self.assertIn("requirements-pytest.txt", names)

    def test_install_does_not_copy_install_python_or_wheels(self):
        """install-python.cmd / wheels 只留在离线包根，永不进 skill 目录（N6 7/7/10/10/10）。"""
        skills = self.root / "skills"
        r = install_cmd.run(ctx(self.root, flags={"to": str(skills)}))
        dest = skills / "aatpy"
        self.assertFalse((dest / "install-python.cmd").exists())
        self.assertFalse((dest / "wheels").exists())
        self.assertEqual(sorted(r["data"]["assets"]),
                         ["CLI-CONTRACT.md", "DATA-MODEL.md", "USAGE.md", "aatpy-mode.cmd",
                          "aatpy.cmd", "aatpy.sh", "requirements-pytest.txt", "requirements.txt"])
        self.assertNotIn("install-python.cmd", r["data"]["assets"])

    def test_install_python_script_static_flow(self):
        """install-python.cmd：解释器探测/.venv 优先/.deps 回退/离线 pip/doctor/mode 重写/刷新注册/失败码。"""
        import importlib.util
        script = ROOT / "tools" / "build-offline-bundle.py"
        spec = importlib.util.spec_from_file_location("build_install_python_r3b", script)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        text = mod.INSTALL_PYTHON_CMD
        for token in ("where python", "where py", ".venv\\Scripts\\python.exe", ".deps",
                      "--no-index", "--find-links wheels", "-r requirements-pytest.txt",
                      "--target .deps", ".python-doctor", "doctor --json",
                      "> aatpy-mode.cmd", "AATPY_PY", "AATPY_DEPS", "AATPY_NODE",
                      "aatpy.cmd install --codebuddy", "aatpy.cmd install --dsh",
                      "--force", "--with-venv", "exit /b 1", "exit /b 3"):
            self.assertIn(token, text, token)
        # 失败语义：pip 失败在 doctor/mode 之前退出 1；doctor 失败在写 mode 之前退出 3
        self.assertLess(text.index("exit /b 1"), text.index(".python-doctor"))
        self.assertLess(text.index("exit /b 3"), text.index("> aatpy-mode.cmd"))
        # 不联网、不自动调用 install.cmd
        self.assertNotIn("pip download", text)
        self.assertNotIn("call install.cmd", text)
        # 默认 install.cmd 仍不自动装 Python 栈（只做提示；不调用 install-python.cmd）
        self.assertNotIn("call install-python.cmd", mod.INSTALL_CMD)
        self.assertNotIn("--find-links wheels -r requirements-pytest.txt", mod.INSTALL_CMD)
        self.assertNotIn("--target .deps -r requirements-pytest.txt", mod.INSTALL_CMD)
        for token in ("AATPY_DEPS", "AATPY_NODE", "--codebuddy", "--with-venv"):
            self.assertIn(token, mod.INSTALL_CMD)
        self.assertIn("13 个 win_amd64 wheels", mod.INSTALL_CMD)
        self.assertIn("install-python.cmd", mod.INSTALL_CMD)
        self.assertNotIn("本包不含", mod.INSTALL_CMD)

    def test_skill_has_no_install_python_claim(self):
        from aatpy.cli.commands.install import SKILL_MD
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tools"))
        import check_drift
        claims = check_drift._skill_claim(SKILL_MD)
        self.assertNotIn("install-python.cmd", claims, "SKILL 随包文件声称不得含 install-python.cmd")
        self.assertEqual(claims, check_drift._expected_assets("skill_claim"))
        self.assertIn("install-python.cmd", SKILL_MD, "SKILL 需说明 install-python.cmd 留在离线包根、不进 skill")
        self.assertIn("wheels/", SKILL_MD)  # 说明边界：wheels 不进 skill
        self.assertIn("13 个 win_amd64 wheels", SKILL_MD)

    def test_install_keeps_existing_venv(self):
        dest = self.root / "skills" / "aatpy"
        venv = dest / ".venv" / "bin"
        venv.mkdir(parents=True)
        (venv / "python").write_text("", encoding="utf-8")
        install_cmd.run(ctx(self.root, flags={"to": str(dest)}))
        self.assertTrue((venv / "python").exists(), "重装不该删掉已建好的 .venv")

    def test_install_custom_name(self):
        dest = self.root / "skills"
        install_cmd.run(ctx(self.root, flags={"to": str(dest), "name": "agent-auto-test"}))
        self.assertTrue((dest / "agent-auto-test" / "aatpy" / "__init__.py").exists())


class InitCliTest(unittest.TestCase):
    """P1-10：aatpy init my-e2e 必须 exit 2，不许静默在当前目录初始化。"""

    def test_positional_is_rejected_and_cwd_not_polluted(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_cli(["init", "my-e2e"], d)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn("usage.unexpected-arg", r.stderr)
            self.assertIn("--dir", r.stderr, "fix 要写清正确的用法")
            self.assertFalse((Path(d) / "pytest.ini").exists(), "不许在当前目录初始化")
            self.assertFalse((Path(d) / "my-e2e").exists(), "也不许偷偷建目标目录")

    def test_dir_flag_still_works(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_cli(["init", "--dir", "my-e2e"], d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue((Path(d) / "my-e2e" / "pytest.ini").exists())
            self.assertFalse((Path(d) / "pytest.ini").exists(), "只有 --dir 的目标目录该被初始化")


class AnchorTest(unittest.TestCase):
    def test_role_name_is_high_stability(self):
        a = to_anchor({"tag": "button", "text": "登录"}, 1, "index")
        self.assertEqual(a["role"], "button")
        self.assertEqual(a["stability"], "high")
        self.assertIn("getByRole('button'", a["locator"])

    def test_testid_fallback(self):
        a = to_anchor({"tag": "div", "testid": "row"}, 1, "list")
        self.assertIn("getByTestId('row')", a["locator"])

    def test_anchor_css_hint_from_dom_attrs(self):
        """v0.9.3 实测卡点：锚点只有 getByRole，login 要 CSS → 锚点带一个建议 css。"""
        a = to_anchor({"tag": "input", "id": "user", "placeholder": "请输入用户名"}, 1, "login")
        self.assertEqual(a["css"], "#user")
        b = to_anchor({"tag": "input", "placeholder": "请输入用户名"}, 2, "login")
        self.assertEqual(b["css"], 'input[placeholder="请输入用户名"]')
        c = to_anchor({"tag": "img", "src": "/captcha", "ariaLabel": "验证码"}, 3, "login")
        self.assertEqual(c["css"], 'img[aria-label="验证码"]')
        d = to_anchor({"tag": "button", "text": "登 录"}, 4, "login")
        self.assertEqual(d["css"], "button")
        e = to_anchor({"tag": "input", "nameAttr": "loginName", "id": "x y"}, 5, "login")
        self.assertEqual(e["css"], '[id="x y"]')

    def test_role_name_defaults_to_exact(self):
        """v0.9.10（0.9.6 反馈 2.1）：role+name 默认 exact: true —— 隐藏/未入锚点的同名子串也挡得住。

        「查询」⊂「诉讼查询」（隐藏菜单项，不在锚点里）：0.9.8 只比锚点 name → 漏；现在直接 exact。
        """
        from aatpy.core.gen import anchor_expr, js_locator_to_py
        a = to_anchor({"tag": "button", "text": "查询派工人员信息"}, 1, "p")
        b = to_anchor({"tag": "button", "text": "查询"}, 2, "p")
        self.assertEqual(a["locator"], "getByRole('button', { name: '查询派工人员信息', exact: true })")
        self.assertEqual(b["locator"], "getByRole('button', { name: '查询', exact: true })")
        self.assertTrue(b["exact"])
        self.assertEqual(js_locator_to_py(b["locator"]),
                         'page.get_by_role("button", name="查询", exact=True)')
        self.assertIn("exact=True", anchor_expr(b))

    def test_long_name_keeps_substring_match(self):
        """name 超过 40 字被截断 → 不能 exact（对不上全文），保持子串匹配。"""
        long_text = "这是一个非常非常非常非常非常非常非常非常非常非常非常非常非常长的按钮文案超过四十个字"
        a = to_anchor({"tag": "button", "text": long_text}, 1, "p")
        self.assertNotIn("exact", a)
        self.assertNotIn("exact: true", a["locator"])
        self.assertEqual(a["name"], long_text[:40])
        self.assertIn("getByRole('button'", a["locator"])

    def test_name_whitespace_is_normalized(self):
        """name 空白归一成单空格（Playwright 的 accessible name 也归一）→ exact 才对得上。"""
        a = to_anchor({"tag": "button", "text": "  登  录 \n 按钮 "}, 1, "p")
        self.assertEqual(a["name"], "登 录 按钮")
        self.assertIn("exact: true", a["locator"])

    def test_same_name_anchors_stay_ambiguous_after_dedupe(self):
        """T4 结论（0.9.9，不改）：name 完全相同 → dedupe 只留第一个；exact 也救不了同名重复。"""
        a = to_anchor({"tag": "button", "text": "查询"}, 1, "p")
        b = to_anchor({"tag": "button", "text": "查询"}, 2, "p")
        out = dedupe([a, b])
        self.assertEqual(len(out), 1, "dedupe 只留第一个")
        self.assertEqual(out[0]["locator"], "getByRole('button', { name: '查询', exact: true })")

    def test_dedupe_same_locator(self):
        a = to_anchor({"tag": "button", "text": "登录"}, 1, "index")
        b = to_anchor({"tag": "button", "text": "登录"}, 2, "index")
        self.assertEqual(len(dedupe([a, b])), 1)




class SmokeHeadedPassTest(unittest.TestCase):
    """O5：smoke --headed 透传给 run（pytest 执行器命令带 --headed）。"""

    def test_smoke_passes_headed(self):
        from unittest.mock import patch
        from aatpy.cli.commands import smoke as smoke_cmd
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            (root / "pages.json").write_text(json.dumps([{"title": "P1", "url": "/#/p"}],
                                                        ensure_ascii=False), encoding="utf-8")
            seen = {}

            def fake_run(c, **kw):
                seen["flags"] = dict(c["flags"])
                return {"data": {"summary": {"total": 1, "passed": 1, "failed": 0}, "runId": "R1"},
                        "exitCode": 0}

            with patch.object(smoke_cmd.run_cmd, "run", side_effect=fake_run), \
                 patch.object(smoke_cmd.gen_cmd, "run", return_value={"exitCode": 0}), \
                 patch.object(smoke_cmd.verify_cmd, "run", return_value={"exitCode": 0}), \
                 patch("aatpy.cli.commands.decide.run", return_value={"exitCode": 0}), \
                 patch("aatpy.cli.commands.plan.run", return_value={"exitCode": 0}), \
                 patch("aatpy.cli.commands.report.run",
                       return_value={"data": {"htmlPath": "test-report/report.html"}, "exitCode": 0}):
                smoke_cmd.run(ctx(root, flags={"pages": "pages.json", "headed": True}))
            self.assertEqual(seen["flags"].get("headed"), True, "smoke 必须把 --headed 透传给 run")


if __name__ == "__main__":
    unittest.main()


class LauncherOrderTest(unittest.TestCase):
    """启动器顺序：模式文件决定的解释器优先，.venv 最后（它可能被应用控制拦，4551）。"""

    def test_install_launcher_prefers_mode_over_venv(self):
        from aatpy.cli.commands.install import LAUNCHER_CMD
        deps = LAUNCHER_CMD.index("if defined AATPY_DEPS")
        venv = LAUNCHER_CMD.index(".venv\\Scripts\\python.exe")
        self.assertLess(deps, venv, "AATPY_DEPS 必须在 .venv 之前判断")

    def test_install_launcher_has_utf8_and_mode(self):
        from aatpy.cli.commands.install import LAUNCHER_CMD
        for token in ("chcp 65001", "PYTHONIOENCODING", "aatpy-mode.cmd"):
            self.assertIn(token, LAUNCHER_CMD)

    def test_launcher_does_not_swallow_exit_code_in_block(self):
        """`if (...)` 块里的 %errorlevel% 在解析期就展开（恒 0）→ aatpy.cmd 丢退出码。

        修法：块里用 goto 跳出，块外用 %errorlevel%；两套模板（install 的 aatpy.cmd 与
        离线包的 AATPY_CMD）都要防回退。
        """
        from aatpy.cli.commands.install import LAUNCHER_CMD
        for text, label in ((LAUNCHER_CMD, "LAUNCHER_CMD"),
                            ((ROOT / "tools" / "build-offline-bundle.py").read_text(encoding="utf-8"), "AATPY_CMD")):
            body = [l for l in text.splitlines() if not l.lstrip().startswith("rem")]
            for line in body:
                if "%errorlevel%" in line:
                    self.assertFalse(line.startswith(" "), f"{label} 的 %errorlevel% 还在括号块里：{line!r}")
            self.assertIn("goto aatpy_run_deps", text, label)
            self.assertIn("goto aatpy_run_py", text, label)
            self.assertIn("goto aatpy_run_venv", text, label)
            self.assertEqual(sum(1 for l in body if l.strip() == "exit /b %errorlevel%"), 4, label)
            self.assertIn(":aatpy_run_deps", text, label)
            self.assertIn(":aatpy_run_venv", text, label)

    def test_deps_copied_and_mode_written(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src_deps = ROOT / ".deps"
            made = not src_deps.exists()
            if made:
                src_deps.mkdir()
                (src_deps / "marker.txt").write_text("x", encoding="utf-8")
            try:
                skills = root / "skills"
                r = install_cmd.run(ctx(root, flags={"to": str(skills)}))
                dest = skills / "aatpy"
                if r["data"]["deps"]:
                    self.assertTrue((dest / ".deps").is_dir())
                    self.assertIn("AATPY_DEPS", (dest / "aatpy-mode.cmd").read_text(encoding="utf-8", errors="ignore"))
            finally:
                if made:
                    import shutil
                    shutil.rmtree(src_deps)


class SelfInstallTest(unittest.TestCase):
    """解压到技能目录后原地跑 install.cmd：以前会 rmtree 掉自己的 aatpy/ → No module named aatpy。"""

    def test_in_place_install_keeps_source(self):
        import os, shutil, subprocess, sys
        with tempfile.TemporaryDirectory() as d:
            skill = Path(d) / "agent-auto-test"          # 名称与 --name 一致 = 源也是目标
            skill.mkdir()
            shutil.copytree(ROOT / "aatpy", skill / "aatpy",
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            for name in ("requirements.txt", "requirements-pytest.txt"):
                shutil.copy2(ROOT / name, skill / name)
            for src, dst in (("docs/09-USAGE.md", "USAGE.md"),
                             ("docs/03-DATA-MODEL.md", "DATA-MODEL.md"),
                             ("docs/02-CLI-CONTRACT.md", "CLI-CONTRACT.md")):
                shutil.copy2(ROOT / src, skill / dst)

            env = dict(os.environ, PYTHONPATH=str(skill), PYTHONIOENCODING="utf-8")
            proc = subprocess.run([sys.executable, "-m", "aatpy", "install",
                                   "--to", str(Path(d)), "--name", "agent-auto-test", "--force"],
                                  cwd=str(skill), env=env, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=300)
            self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
            self.assertTrue((skill / "aatpy" / "__init__.py").is_file(),
                            "原地安装不能把源 aatpy/ 删掉")
            check = subprocess.run([sys.executable, "-m", "aatpy", "version"], cwd=str(skill),
                                   env=env, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(check.returncode, 0, check.stderr[-300:])
