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
                          env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PATH": "/usr/bin:/bin:/usr/local/bin"})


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
                          "aatpy.cmd", "aatpy.sh", "requirements-pytest.txt", "requirements.txt",
                          "source-explore/SKILL.md"])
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

    def test_install_copies_source_explore_skill(self):
        """源码辅助 skill：用户同意源码探索后才读的辅助 SKILL 随包复制。"""
        skills = self.root / "skills"
        r = install_cmd.run(ctx(self.root, flags={"to": str(skills)}))
        dest = skills / "aatpy"
        aux = dest / "source-explore" / "SKILL.md"
        self.assertTrue(aux.is_file())
        self.assertIn("source-explore/SKILL.md", r["data"]["assets"])
        self.assertIn("要不要启用源码辅助探索", install_cmd.SKILL_MD)
        self.assertIn("source-explore/SKILL.md", install_cmd.SKILL_MD)
        self.assertIn("AngularJS", aux.read_text(encoding="utf-8"))

    def test_install_does_not_copy_install_python_or_wheels(self):
        """install-python.cmd / wheels 只留在离线包根，永不进 skill 目录（N6 7/7/10/10/10）。"""
        skills = self.root / "skills"
        r = install_cmd.run(ctx(self.root, flags={"to": str(skills)}))
        dest = skills / "aatpy"
        self.assertFalse((dest / "install-python.cmd").exists())
        self.assertFalse((dest / "wheels").exists())
        self.assertEqual(sorted(r["data"]["assets"]),
                         ["CLI-CONTRACT.md", "DATA-MODEL.md", "USAGE.md", "aatpy-mode.cmd",
                          "aatpy.cmd", "aatpy.sh", "requirements-pytest.txt", "requirements.txt",
                          "source-explore/SKILL.md"])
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




# ================================================================ ATO-2026-009（#146）：assets export/import/verify

import contextlib
import hashlib
import io
import os
import shutil

from aatpy.cli.main import main as cli_main
from aatpy.core.plan import plan_hash


def _asset_invoke(args, cwd):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli_main([*args, "--cwd", str(cwd)])
    return rc, out.getvalue(), err.getvalue()


def asset_plan(case_count=1):
    cases = [{"id": f"CASE-0{i + 1}", "title": "可用", "priority": "P0", "category": "render",
              "steps": [{"action": "goto", "value": "/"}],
              "assert": {"type": "visible", "anchorId": "anchor-home-1"}} for i in range(case_count)]
    return {"schemaVersion": 1, "feature": "演示", "notCovered": [{"what": "x", "reason": "y"}],
            "cases": cases}


def asset_facts(page="home", anchors=None, **extra):
    anchors = anchors if anchors is not None else [
        {"id": "anchor-home-1", "locator": "getByRole('button', { name: '查询', exact: true })",
         "role": "button", "name": "查询"}]
    doc = {"schemaVersion": 1, "page": page, "url": "http://h/", "anchors": anchors,
           "stats": {"nodes": len(anchors), "anchors": len(anchors)}}
    doc.update(extra)
    return doc


def make_asset_project(root, *, plan=None, config=None, scope=None, facts=None,
                       sources=True, auth=False, artifacts=False, page="home"):
    root = Path(root)
    for d in (".aat/decisions", ".aat/facts", ".aat/sources"):
        (root / d).mkdir(parents=True, exist_ok=True)
    plan = plan if plan is not None else asset_plan()
    (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lock = {"schemaVersion": 1, "hash": plan_hash(plan), "cases": len(plan["cases"]),
            "lockedAt": "2026-12-16T20:00:00+08:00"}
    (root / ".aat" / "plan.lock.json").write_text(json.dumps(lock) + "\n", encoding="utf-8")
    scope = scope if scope is not None else {"kind": "scope", "decisionId": "scope-x",
                                             "payload": {"url": "http://h/", "env": "测试",
                                                         "account": "张三", "acceptance": "通过"},
                                             "rationale": "测试"}
    (root / ".aat" / "decisions" / "scope-x.json").write_text(json.dumps(scope, ensure_ascii=False) + "\n", encoding="utf-8")
    cfg = {"baseUrl": "http://h/", "browser": {"driver": "cli", "authState": "auth-state.json"},
           "unknownTop": 1, "runner": {"options": {"unknownOpt": 2}}}
    if config is not None:
        cfg = config
    (root / ".aat" / "config.json").write_text(json.dumps(cfg, ensure_ascii=False) + "\n", encoding="utf-8")
    facts = facts if facts is not None else [asset_facts(page)]
    for f in facts:
        (root / ".aat" / "facts" / f"{f['page']}.json").write_text(
            json.dumps(f, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if sources:
        (root / ".aat" / "sources" / "index.json").write_text(json.dumps({
            "schemaVersion": 1, "inputs": [
                {"path": "cases/订单.xlsx", "bytes": 3, "sha256": "abc123", "kind": "cases"}]}) + "\n", encoding="utf-8")
        (root / ".aat" / "sources" / "cases.json").write_text(json.dumps({"schemaVersion": 1, "cases": []}) + "\n", encoding="utf-8")
    if auth:
        (root / "auth-state.json").write_text(json.dumps({"cookies": [], "origins": []}), encoding="utf-8")
        (root / ".aat" / "login").mkdir(parents=True, exist_ok=True)
        (root / ".aat" / "login" / "state.json").write_text("{}", encoding="utf-8")
    if artifacts:
        (root / ".aat" / "runs" / "R1").mkdir(parents=True, exist_ok=True)
        (root / ".aat" / "runs" / "R1" / "results.json").write_text("{}", encoding="utf-8")
        (root / "tests").mkdir(exist_ok=True)
        (root / "test-report").mkdir(exist_ok=True)
        (root / "node_modules").mkdir(exist_ok=True)
    return root


def asset_tree(root):
    root = Path(root)
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


class AssetsCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_asset_project(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_usage_missing_unknown_subcommand_and_bad_flags(self):
        cases = [
            ([], 2, "usage.missing-arg"),
            (["bogus"], 2, "usage.unknown-subcommand"),
            (["export"], 2, "usage.missing-arg"),
            (["export", "--to"], 2, "usage.bad-value"),
            (["export", "--to", ""], 2, "usage.bad-value"),
            (["export", "--from", "x"], 2, "usage.bad-value"),
            (["import"], 2, "usage.missing-arg"),
            (["import", "--from"], 2, "usage.bad-value"),
            (["import", "--from", "x", "--to", "y"], 2, "usage.bad-value"),
            (["verify"], 2, "usage.missing-arg"),
            (["verify", "--from", "x", "--into", "y"], 2, "usage.bad-value"),
            (["export", "--to", "x", "extra"], 2, "usage.bad-value"),
            (["export", "--to", "x", "--force"], 2, "usage.unknown-flag"),
        ]
        for args, want_rc, want_code in cases:
            with self.subTest(args=args):
                rc, out, err = _asset_invoke(["assets", *args, "--json", "--no-log"], self.root)
                self.assertEqual(rc, want_rc, err)
                self.assertEqual(json.loads(out)["error"]["code"], want_code)

    def test_export_json_shape_full_whitelist_and_warnings(self):
        make_asset_project(self.root, auth=True, artifacts=True)
        # 非白名单产物：PNG、explore、questions、evidence、plan.draft、未知文件
        (self.root / ".aat" / "facts" / "home.png").write_bytes(b"PNG")
        for d in (".aat/explore", ".aat/questions", ".aat/evidence", "evidence"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
            (self.root / d / "x.json").write_text("{}", encoding="utf-8")
        (self.root / "plan.draft.json").write_text("{}", encoding="utf-8")
        (self.root / "scope.example.json").write_text("{}", encoding="utf-8")
        rc, out, err = _asset_invoke(["assets", "export", "--to", "out.assets", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        asset = self.root / "out.assets"
        tree = asset_tree(asset)
        for rel in ("README.md", "_meta.json", "plan.json", ".aat/config.json",
                    ".aat/plan.lock.json", ".aat/decisions/scope-x.json",
                    ".aat/sources/cases.json", ".aat/sources/index.json", ".aat/facts/home.json"):
            self.assertIn(rel, tree)
        self.assertNotIn(".aat/facts/home.png", tree)
        self.assertNotIn("auth-state.json", tree)
        self.assertFalse(any("login" in t or "runs" in t or "explore" in t or "test-report" in t for t in tree))
        self.assertEqual(data["assetDir"], "out.assets")
        self.assertEqual(data["digestAlgorithm"], "sha256-manifest-v1")
        self.assertRegex(data["assetDigest"], r"^sha256:[0-9a-f]{64}$")
        self.assertEqual(data["pages"], [{"page": "home", "file": ".aat/facts/home.json",
                                          "anchors": 1, "anchorDigest": data["pages"][0]["anchorDigest"]}])
        self.assertRegex(data["pages"][0]["anchorDigest"], r"^sha256:[0-9a-f]{64}$")
        self.assertEqual(data["sources"], [{"path": "cases/订单.xlsx", "sha256": "abc123",
                                            "bytes": 3, "kind": "cases"}])
        self.assertEqual(data["lock"]["lockedAt"], "2026-12-16T20:00:00+08:00")
        self.assertEqual(data["lock"]["cases"], 1)
        self.assertEqual(data["files"], sorted(data["files"]))
        for w in ("browser-authState-stripped", "config-unknown-key-stripped",
                  "login-or-run-artifacts-skipped", "facts-non-json-skipped"):
            self.assertIn(w, data["warnings"])
        meta = json.loads((asset / "_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["assetDigest"], data["assetDigest"])
        self.assertEqual(meta["digestAlgorithm"], "sha256-manifest-v1")
        self.assertEqual(meta["files"], [{"path": p, "bytes": (asset / p).stat().st_size,
                                          "sha256": "sha256:" + hashlib.sha256((asset / p).read_bytes()).hexdigest()}
                                         for p in data["files"]])
        readme = (asset / "README.md").read_text(encoding="utf-8")
        self.assertIn(data["assetDigest"], readme)
        self.assertIn("cases/订单.xlsx", readme)
        self.assertIn("abc123", readme)
        self.assertIn("内部信息", readme)
        self.assertNotIn(str(self.root), readme)

    def test_export_config_canonical_whitelist_and_authstate_strip(self):
        rc, out, err = _asset_invoke(["assets", "export", "--to", "out.assets", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        cfg_text = (self.root / "out.assets" / ".aat" / "config.json").read_text(encoding="utf-8")
        cfg = json.loads(cfg_text)
        self.assertEqual(cfg_text, json.dumps(cfg, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
        self.assertNotIn("authState", cfg["browser"])
        self.assertNotIn("unknownTop", cfg)
        self.assertNotIn("unknownOpt", cfg["runner"].get("options", {}))
        self.assertEqual(cfg["browser"]["driver"], "cli")
        self.assertEqual(cfg["runner"]["kind"], "playwright-node")
        self.assertEqual(cfg["baseUrl"], "http://h/")
        self.assertEqual(json.loads(out)["warnings"].count("config-unknown-key-stripped"), 1)

    def test_export_determinism_and_content_changes(self):
        rc, out, _ = _asset_invoke(["assets", "export", "--to", "a.assets", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0)
        rc, out2, _ = _asset_invoke(["assets", "export", "--to", "b.assets", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["assetDigest"], json.loads(out2)["assetDigest"], "同内容同 digest")
        self.assertEqual((self.root / "a.assets" / "plan.json").read_bytes(),
                         (self.root / "b.assets" / "plan.json").read_bytes())
        # 只改 README/meta 时间不影响 digest；改 facts 则变
        before = json.loads(out)["assetDigest"]
        facts = asset_facts()
        facts["title"] = "改标题（非 anchor 字段，不改 anchor digest）"
        (self.root / ".aat" / "facts" / "home.json").write_text(json.dumps(facts, ensure_ascii=False) + "\n")
        rc, out3, _ = _asset_invoke(["assets", "export", "--to", "c.assets", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0)
        self.assertNotEqual(json.loads(out3)["assetDigest"], before)

    def test_export_targets_invalid_nonempty_and_no_partial(self):
        (self.root / "nonempty").mkdir()
        (self.root / "nonempty" / "x.txt").write_text("x")
        (self.root / "afile").write_text("x")
        os.symlink(self.root / "nonempty", self.root / "linkdir")
        cases = [
            (["--to", "nonempty"], "content.asset-target-not-empty"),
            (["--to", "afile"], "content.asset-target-invalid"),
            (["--to", "linkdir"], "content.asset-target-invalid"),
            (["--to", "."], "content.asset-target-invalid"),
            (["--to", ".aat/sub"], "content.asset-target-invalid"),
            (["--to", "test-report/sub"], "content.asset-target-invalid"),
        ]
        (self.root / "test-report").mkdir(exist_ok=True)
        for args, want in cases:
            with self.subTest(args=args):
                rc, out, err = _asset_invoke(["assets", "export", *args, "--json", "--no-log"], self.root)
                self.assertEqual(rc, 1, err)
                self.assertEqual(json.loads(out)["error"]["code"], want)
        # 空目录允许；内容失败不产生半成品目标
        (self.root / "empty").mkdir()
        rc, out, err = _asset_invoke(["assets", "export", "--to", "empty", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        bad = make_asset_project(Path(self.tmp.name) / "badproj")
        bad.joinpath(".aat/decisions/scope-x.json").write_text(json.dumps(
            {"kind": "scope", "payload": {"token": "CANARY_EXPORT_009"}}), encoding="utf-8")
        rc, out, err = _asset_invoke(["assets", "export", "--to", "should-not-exist", "--json", "--no-log"], bad)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["error"]["code"], "content.asset-credential")
        self.assertFalse((bad / "should-not-exist").exists(), "失败不留半成品目标")
        self.assertNotIn("CANARY_EXPORT_009", out + err)

    def test_export_lock_scope_plan_source_errors(self):
        # 无 plan / 坏 plan
        (self.root / "plan.json").unlink()
        rc, out, _ = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], self.root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.plan-missing"))
        (self.root / "plan.json").write_text("{bad", encoding="utf-8")
        rc, out, _ = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], self.root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.plan-bad-json"))
        # 恢复并测 lock 缺失/失配、scope 缺失
        make_asset_project(self.root)
        (self.root / ".aat" / "plan.lock.json").unlink()
        rc, out, _ = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], self.root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-lock-mismatch"))
        make_asset_project(self.root)
        plan = asset_plan()
        plan["feature"] = "改了没重新 lock"
        (self.root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        rc, out, _ = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], self.root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-lock-mismatch"))
        make_asset_project(self.root)
        for f in (self.root / ".aat" / "decisions").glob("*.json"):
            f.unlink()
        rc, out, _ = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], self.root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.scope-missing"))

    def test_export_canary_matrix_and_no_values_leak(self):
        canaries = []
        cases = [
            ("url-userinfo", lambda r: r.joinpath(".aat/decisions/scope-x.json").write_text(json.dumps(
                {"kind": "scope", "payload": {"url": "https://alice:CANARY_PASS_009@h/x"}}), encoding="utf-8"),
             "content.asset-credential"),
            ("url-query", lambda r: r.joinpath(".aat/decisions/scope-x.json").write_text(json.dumps(
                {"kind": "scope", "payload": {"url": "https://h/x?token=CANARY_TOK_009"}}), encoding="utf-8"),
             "content.asset-credential"),
            ("nested-key", lambda r: r.joinpath(".aat/decisions/scope-x.json").write_text(json.dumps(
                {"kind": "scope", "payload": {"nested": {"password": "CANARY_PW_009"}}}), encoding="utf-8"),
             "content.asset-credential"),
            ("authstate-struct", lambda r: r.joinpath(".aat/decisions/scope-x.json").write_text(json.dumps(
                {"kind": "scope", "payload": {"cookies": [], "origins": []}}), encoding="utf-8"),
             "content.asset-credential"),
            ("cred-filename", lambda r: r.joinpath(".aat/facts/auth-state.json").write_text("{}", encoding="utf-8"),
             "content.asset-credential"),
            ("cookie-filename", lambda r: r.joinpath(".aat/facts/cookie.json").write_text(
                json.dumps(asset_facts("cookie")), encoding="utf-8"), "content.asset-credential"),
            ("config-cred-key", lambda r: r.joinpath(".aat/config.json").write_text(json.dumps(
                {"browser": {"token": "CANARY_CFG_009"}}), encoding="utf-8"), "content.asset-credential"),
            ("config-url-cred", lambda r: r.joinpath(".aat/config.json").write_text(json.dumps(
                {"baseUrl": "https://u:CANARY_BASE_009@h/x"}), encoding="utf-8"), "content.asset-credential"),
        ]
        for name, mutate, want in cases:
            with self.subTest(name=name):
                root = make_asset_project(Path(self.tmp.name) / f"p-{name}")
                mutate(root)
                rc, out, err = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], root)
                self.assertEqual(rc, 1, err)
                self.assertEqual(json.loads(out)["error"]["code"], want)
                self.assertFalse((root / "x.assets").exists())
                for bad in ("alice", "CANARY_PASS_009", "CANARY_TOK_009", "CANARY_PW_009",
                            "CANARY_CFG_009", "CANARY_BASE_009"):
                    self.assertNotIn(bad, out + err)
        # symlink 白名单目录 → asset-invalid
        root = make_asset_project(Path(self.tmp.name) / "p-symlink")
        (root / ".aat/facts/link.json").symlink_to(root / ".aat/facts/home.json")
        rc, out, err = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-invalid"))

    def test_export_false_positive_negatives_allowed(self):
        root = make_asset_project(Path(self.tmp.name) / "neg", config={
            "baseUrl": "http://h/", "browser": {"driver": "cli"}})
        scope = {"kind": "scope", "decisionId": "scope-neg",
                 "payload": {"account": "张三", "url": "https://***@h/x?token=***&phone=13800000000",
                             "acceptance": "密码错误 不出现；passwordPolicy 允许；tokenCount=2"},
                 "rationale": "custom 变量与业务文本合法"}
        (root / ".aat/decisions/scope-x.json").write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")
        facts = asset_facts(title="密码错误", hint="https://h/x?phone=13800000000")
        (root / ".aat/facts/home.json").write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
        rc, out, err = _asset_invoke(["assets", "export", "--to", "neg.assets", "--json", "--no-log"], root)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertNotIn("browser-authState-stripped", data["warnings"])
        cfg = json.loads((root / "neg.assets" / ".aat" / "config.json").read_text(encoding="utf-8"))
        self.assertNotIn("authState", cfg.get("browser", {}))

    def test_export_no_sources_no_facts_empty_plan_and_login_only_skip(self):
        root = make_asset_project(Path(self.tmp.name) / "emptyish", facts=[], sources=False,
                                  plan={**asset_plan(), "cases": []})
        # make_asset_project already wrote home facts; remove them
        for f in (root / ".aat/facts").glob("*.json"):
            f.unlink()
        (root / "auth-state.json").write_text('{"secret":"CANARY_NOT_COPIED"}', encoding="utf-8")
        rc, out, err = _asset_invoke(["assets", "export", "--to", "e.assets", "--json", "--no-log"], root)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        for w in ("no-facts", "no-sources", "empty-plan", "login-or-run-artifacts-skipped"):
            self.assertIn(w, data["warnings"])
        self.assertEqual(data["pages"], [])
        self.assertEqual(data["sources"], [])
        self.assertNotIn("CANARY_NOT_COPIED", (root / "e.assets" / "README.md").read_text(encoding="utf-8"))
        self.assertNotIn("CANARY_NOT_COPIED", (root / "e.assets" / "_meta.json").read_text(encoding="utf-8"))

    def test_export_audit_only_command_events_and_path_argv_masked(self):
        rc, out, err = _asset_invoke(["assets", "export", "--to", "aud.assets", "--json"], self.root)
        self.assertEqual(rc, 0, err)
        logs = list((self.root / ".aat" / "logs").glob("*.jsonl"))
        self.assertEqual(len(logs), 1)
        events = [json.loads(l) for l in logs[0].read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual([e["event"] for e in events], ["command.start", "command.end"])
        start = events[0]
        argv = start["argv"]
        idx = argv.index("--to")
        self.assertEqual(argv[idx + 1], "***", "资产路径 argv 打码，日志不落资产目录/绝对路径")
        self.assertNotIn("aud.assets", json.dumps(start, ensure_ascii=False))
        self.assertNotIn(str(self.root / "aud.assets"), json.dumps(events, ensure_ascii=False))

    # ---------------------------------------------------------- F2（#163）：source path 允许相对 ..

    def _set_source_path(self, root, value):
        idx = Path(root) / ".aat" / "sources" / "index.json"
        doc = json.loads(idx.read_text(encoding="utf-8"))
        doc["inputs"][0]["path"] = value
        idx.write_text(json.dumps(doc, ensure_ascii=False) + "\n", encoding="utf-8")
        return idx

    def test_f2_dotdot_source_path_export_verify_import_round_trip(self):
        dotdot = "../../辅助人管理查询冒烟-测试用例-13条.xlsx"
        idx_path = self._set_source_path(self.root, dotdot)
        rc, out, err = _asset_invoke(["assets", "export", "--to", "dotdot.assets", "--json", "--no-log"],
                                     self.root)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["sources"][0]["path"], dotdot)
        asset = self.root / "dotdot.assets"
        meta = json.loads((asset / "_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["sources"][0]["path"], dotdot)
        self.assertEqual(meta["sources"], data["sources"], "meta.sources 与 index.inputs 绑定不变")
        readme = (asset / "README.md").read_text(encoding="utf-8")
        self.assertIn(dotdot, readme, "README 原样列出来源相对路径")
        self.assertIn("abc123", readme)
        self.assertNotIn(str(self.root), readme)
        # verify：digest 与 export 一致；不改资产
        before = {p.relative_to(asset).as_posix(): p.read_bytes()
                  for p in asset.rglob("*") if p.is_file()}
        rc, out, err = _asset_invoke(["assets", "verify", "--from", "dotdot.assets", "--json", "--no-log"],
                                     self.root)
        self.assertEqual(rc, 0, err)
        vdata = json.loads(out)
        self.assertTrue(vdata["ok"])
        self.assertEqual(vdata["assetDigest"], data["assetDigest"])
        self.assertEqual(vdata["sources"][0]["path"], dotdot)
        after = {p.relative_to(asset).as_posix(): p.read_bytes()
                 for p in asset.rglob("*") if p.is_file()}
        self.assertEqual(before, after, "verify 只读")
        # import：导入后 index 字节原样（含 ../../）
        rc, out, err = _asset_invoke(["assets", "import", "--from", "dotdot.assets", "--into", "imported",
                                      "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        imported_idx = self.root / "imported" / ".aat" / "sources" / "index.json"
        self.assertEqual(imported_idx.read_bytes(), idx_path.read_bytes())
        self.assertEqual(json.loads(imported_idx.read_text(encoding="utf-8"))["inputs"][0]["path"], dotdot)
        # session new --from-assets：index 原样
        rc, out, err = _asset_invoke(["session", "new", "--from-assets", "dotdot.assets",
                                      "--name", "dotdot", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        sess = Path(json.loads(out)["path"])
        self.assertEqual((sess / ".aat/sources/index.json").read_bytes(), idx_path.read_bytes())
        self.assertEqual(json.loads((sess / ".aat/sources/index.json").read_text(encoding="utf-8"))
                         ["inputs"][0]["path"], dotdot)

    def test_f2_dotdot_source_path_variants_allowed(self):
        variants = ["../x.xlsx", "../../x.xlsx", "a/../b.xlsx", "..\\..\\x.xlsx"]
        for i, variant in enumerate(variants):
            with self.subTest(variant=variant):
                root = make_asset_project(Path(self.tmp.name) / f"var-{i}")
                self._set_source_path(root, variant)
                target = f"var-{i}.assets"
                rc, out, err = _asset_invoke(["assets", "export", "--to", target, "--json", "--no-log"],
                                             root)
                self.assertEqual(rc, 0, err)
                self.assertEqual(json.loads(out)["sources"][0]["path"], variant)
                rc, out, err = _asset_invoke(["assets", "verify", "--from", target, "--json", "--no-log"],
                                             root)
                self.assertEqual(rc, 0, err)

    def test_f2_absolute_source_paths_still_rejected(self):
        bad_paths = ["/etc/x.xlsx", "C:\\x.xlsx", "C:/x.xlsx", "\\\\server\\share\\x.xlsx"]
        for i, bad in enumerate(bad_paths):
            with self.subTest(path=bad):
                root = make_asset_project(Path(self.tmp.name) / f"abs-{i}")
                self._set_source_path(root, bad)
                rc, out, err = _asset_invoke(["assets", "export", "--to", "out.assets", "--json", "--no-log"],
                                             root)
                self.assertEqual(rc, 1, err)
                payload = json.loads(out)
                self.assertEqual(payload["error"]["code"], "content.asset-invalid")
                self.assertFalse((root / "out.assets").exists(), "拒绝不产生资产目录")
                text = out + err
                self.assertIn("inputs[0].path", text)
                self.assertIn("相对路径", text)
                for leaked in ("/etc", "C:", "server"):
                    self.assertNotIn(leaked, text, f"错误文本不得回显绝对路径值：{bad!r}")

    def test_f2_source_path_rule_shared_in_meta_and_index_verify(self):
        from aatpy.core.assets import _compute_manifest, _source_path_allowed, _validate_meta
        for ok in ("../../x.xlsx", "../x.xlsx", "a/../b.xlsx", "..\\..\\x.xlsx", "cases/订单.xlsx"):
            self.assertTrue(_source_path_allowed(ok), ok)
        for bad in ("/etc/x.xlsx", "C:\\x.xlsx", "C:/x.xlsx", "\\\\server\\share\\x.xlsx", "\\x.xlsx"):
            self.assertFalse(_source_path_allowed(bad), bad)
        rc, out, err = _asset_invoke(["assets", "export", "--to", "base.assets", "--json", "--no-log"],
                                     self.root)
        self.assertEqual(rc, 0, err)
        asset = self.root / "base.assets"
        meta = json.loads((asset / "_meta.json").read_text(encoding="utf-8"))
        m_ok = json.loads(json.dumps(meta))
        m_ok["sources"][0]["path"] = "../../x.xlsx"
        self.assertEqual(_validate_meta(m_ok)["sources"][0]["path"], "../../x.xlsx")
        for bad in ("/abs/x.xlsx", "C:/x.xlsx"):
            m_bad = json.loads(json.dumps(meta))
            m_bad["sources"][0]["path"] = bad
            with self.assertRaises(Exception) as caught:
                _validate_meta(m_bad)
            self.assertEqual(caught.exception.code, "content.asset-invalid")
        # verify 路径（inspect_asset 的 index.inputs[].path 校验）用同一 helper：
        # 把 index 改成绝对路径并重算 digest/meta，仍然要拒（否则 export 过但 verify 挂）
        idx_path = asset / ".aat" / "sources" / "index.json"
        doc = json.loads(idx_path.read_text(encoding="utf-8"))
        doc["inputs"][0]["path"] = "/abs/x.xlsx"
        idx_path.write_text(json.dumps(doc, ensure_ascii=False) + "\n", encoding="utf-8")
        meta_path = asset / "_meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        content = {e["path"]: (asset / e["path"]).read_bytes() for e in meta["files"]}
        entries, digest = _compute_manifest(content)
        old = meta["assetDigest"]
        meta["files"], meta["assetDigest"] = entries, digest
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        readme = (asset / "README.md").read_text(encoding="utf-8").replace(old, digest)
        (asset / "README.md").write_text(readme, encoding="utf-8")
        rc, out, err = _asset_invoke(["assets", "verify", "--from", "base.assets", "--json", "--no-log"],
                                     self.root)
        self.assertEqual(rc, 1, err)
        payload = json.loads(out)
        self.assertEqual(payload["error"]["code"], "content.asset-invalid")
        self.assertIn("inputs[0].path", payload["error"]["message"])
        self.assertIn("相对路径", payload["error"]["message"])
        self.assertNotIn("/abs", out + err)




class AssetsVerifyImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_asset_project(self.tmp.name, auth=True)
        rc, out, err = _asset_invoke(["assets", "export", "--to", "base.assets", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        self.asset = self.root / "base.assets"
        self.export_data = json.loads(out)

    def tearDown(self):
        self.tmp.cleanup()

    def _copy_asset(self):
        dst = Path(self.tmp.name) / f"copy-{os.urandom(3).hex()}"
        shutil.copytree(self.asset, dst)
        return dst

    def _verify(self, asset_dir):
        return _asset_invoke(["assets", "verify", "--from", str(asset_dir), "--json", "--no-log"], self.root)

    def test_verify_ok_and_read_only(self):
        before = {p.relative_to(self.asset).as_posix(): p.read_bytes()
                  for p in self.asset.rglob("*") if p.is_file()}
        rc, out, err = _asset_invoke(["assets", "verify", "--from", "base.assets", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertTrue(data["ok"])
        self.assertEqual(data["assetDigest"], self.export_data["assetDigest"])
        self.assertEqual(data["pages"], self.export_data["pages"])
        self.assertEqual(data["lock"], self.export_data["lock"])
        self.assertEqual(data["assetDir"], "base.assets")
        after = {p.relative_to(self.asset).as_posix(): p.read_bytes()
                 for p in self.asset.rglob("*") if p.is_file()}
        self.assertEqual(before, after, "verify 只读")
        # 文本 render
        rc, text, err = _asset_invoke(["assets", "verify", "--from", "base.assets", "--no-log"], self.root)
        self.assertEqual(rc, 0)
        self.assertIn("资产校验通过：base.assets", text)
        self.assertIn("digest sha256:", text)
        self.assertIn("文件 / 1 页 / 1 来源", text)

    # ---- #168 E：verify 只做自洽校验；freshness: not-checked ----

    def test_verify_reports_freshness_not_checked_and_self_check_text(self):
        rc, out, err = self._verify("base.assets")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["freshness"], "not-checked")
        for key in ("ok", "assetDir", "assetDigest", "digestAlgorithm", "files", "pages",
                    "sources", "lock", "warnings"):
            self.assertIn(key, data, f"既有键 {key} 不能丢")
        self.assertTrue(data["ok"])
        self.assertEqual(data["assetDigest"], self.export_data["assetDigest"])
        self.assertEqual(data["pages"], self.export_data["pages"])
        self.assertEqual(data["lock"], self.export_data["lock"])
        rc, text, err = _asset_invoke(["assets", "verify", "--from", "base.assets", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        for token in ("资产校验通过：base.assets", "digest sha256:", "文件 / 1 页 / 1 来源",
                      "仅自洽校验", "不对比线上页面", "不检测过期"):
            self.assertIn(token, text)
        self.assertIn("freshness: not-checked", text)
        readme = (self.asset / "README.md").read_text(encoding="utf-8")
        self.assertIn("自洽校验", readme)
        self.assertIn("不检测", readme)
        self.assertIn("不读取源 Excel", readme)
        self.assertIn("不访问线上页面", readme)
        # export / import 的 JSON 不加 freshness
        self.assertNotIn("freshness", self.export_data)
        rc, out, err = _asset_invoke(
            ["assets", "import", "--from", "base.assets", "--into", "imp", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        self.assertNotIn("freshness", json.loads(out))

    def test_verify_does_not_compare_project_index_or_source_excel(self):
        def snapshot():
            return {p.relative_to(self.asset).as_posix(): p.read_bytes()
                    for p in self.asset.rglob("*") if p.is_file()}
        before = snapshot()
        idx_path = self.root / ".aat" / "sources" / "index.json"
        idx = json.loads(idx_path.read_text(encoding="utf-8"))
        idx["inputs"][0]["sha256"] = "changed-sha-not-in-asset"
        idx_path.write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
        rc, out, err = self._verify("base.assets")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertTrue(data["ok"], "verify 不比较调用方项目 index")
        self.assertEqual(data["freshness"], "not-checked")
        self.assertEqual(snapshot(), before, "verify 仍只读")
        idx_path.unlink()
        rc, out, err = self._verify("base.assets")
        self.assertEqual(rc, 0, err)
        self.assertTrue(json.loads(out)["ok"], "项目 index 删掉也不影响 self-check")
        self.assertEqual(snapshot(), before)
        # 源 Excel 删掉/改也不影响（verify 不读源文件）
        xlsx = self.root / "cases" / "订单.xlsx"
        xlsx.parent.mkdir(parents=True, exist_ok=True)
        xlsx.write_bytes(b"changed excel")
        rc, out, err = self._verify("base.assets")
        self.assertEqual(rc, 0, err)
        self.assertTrue(json.loads(out)["ok"])
        self.assertEqual(snapshot(), before)

    def test_verify_tamper_matrix(self):
        def run_case(name, mutate, want):
            dst = self._copy_asset()
            mutate(dst)
            rc, out, err = self._verify(dst)
            self.assertEqual(rc, 1, f"{name}: {err}")
            self.assertEqual(json.loads(out)["error"]["code"], want, f"{name}: {out}")

        run_case("config-space", lambda d: (d / ".aat/config.json").write_bytes((d / ".aat/config.json").read_bytes() + b" "),
                 "content.asset-digest-mismatch")
        run_case("facts-title", lambda d: (d / ".aat/facts/home.json").write_text(json.dumps(
            asset_facts(title="改标题"), ensure_ascii=False) + "\n", encoding="utf-8"),
            "content.asset-digest-mismatch")
        run_case("anchor-locator", lambda d: (d / ".aat/facts/home.json").write_text(json.dumps(
            asset_facts(anchors=[{"id": "anchor-home-1", "locator": "getByRole('button', { name: '新增', exact: true })"}]
                        ), ensure_ascii=False) + "\n", encoding="utf-8"),
            "content.asset-anchor-mismatch")
        run_case("facts-extra", lambda d: (d / ".aat/facts/extra.json").write_text(json.dumps(
            asset_facts("extra")) + "\n", encoding="utf-8"), "content.asset-anchor-mismatch")
        run_case("facts-missing", lambda d: (d / ".aat/facts/home.json").unlink(), "content.asset-anchor-mismatch")
        run_case("plan-changed", lambda d: (d / "plan.json").write_text(json.dumps(
            {**asset_plan(), "feature": "改 plan"}), encoding="utf-8"), "content.asset-lock-mismatch")
        run_case("lock-changed", lambda d: (d / ".aat/plan.lock.json").write_text(json.dumps(
            {**json.loads((d / ".aat/plan.lock.json").read_text()), "lockedAt": "2026-12-17T00:00:00+08:00"}),
            encoding="utf-8"), "content.asset-lock-mismatch")
        run_case("scope-missing", lambda d: (d / ".aat/decisions/scope-x.json").unlink(), "content.asset-lock-mismatch")
        run_case("config-unknown", lambda d: (d / ".aat/config.json").write_text(json.dumps(
            {"schemaVersion": 1, "baseUrl": "http://h/", "evil": 1}), encoding="utf-8"), "content.asset-invalid")
        run_case("config-authstate", lambda d: (d / ".aat/config.json").write_text(json.dumps(
            {"schemaVersion": 1, "browser": {"authState": "a.json"}}), encoding="utf-8"), "content.asset-credential")
        run_case("meta-missing", lambda d: (d / "_meta.json").unlink(), "content.asset-missing")
        run_case("readme-missing", lambda d: (d / "README.md").unlink(), "content.asset-invalid")
        run_case("digest-field", lambda d: (d / "_meta.json").write_text(
            (d / "_meta.json").read_text().replace(json.loads((d / "_meta.json").read_text())["assetDigest"],
                                                   "sha256:" + "0" * 64), encoding="utf-8"),
            "content.asset-digest-mismatch")
        run_case("files-list", lambda d: (d / "_meta.json").write_text(
            (d / "_meta.json").read_text().replace('"plan.json"', '"plan-x.json"', 1), encoding="utf-8"),
            "content.asset-invalid")
        run_case("sources-index", lambda d: (d / ".aat/sources/index.json").write_text(json.dumps(
            {"schemaVersion": 1, "inputs": [{"path": "cases/other.xlsx", "bytes": 1, "sha256": "zz", "kind": "cases"}]}),
            encoding="utf-8"), "content.asset-digest-mismatch")
        run_case("meta-sources", lambda d: (d / "_meta.json").write_text(json.dumps(
            {**json.loads((d / "_meta.json").read_text()), "sources": [
                {"path": "cases/订单.xlsx", "sha256": "tampered", "bytes": 3, "kind": "cases"}]}), encoding="utf-8"),
            "content.asset-invalid")
        run_case("plan-missing", lambda d: (d / "plan.json").unlink(), "content.asset-digest-mismatch")
        run_case("config-missing", lambda d: (d / ".aat/config.json").unlink(), "content.asset-digest-mismatch")
        run_case("index-missing", lambda d: (d / ".aat/sources/index.json").unlink(), "content.asset-digest-mismatch")
        run_case("lock-missing", lambda d: (d / ".aat/plan.lock.json").unlink(), "content.asset-lock-mismatch")
        run_case("readme-tamper", lambda d: (d / "README.md").write_text("# tampered\n", encoding="utf-8"),
                 "content.asset-invalid")
        run_case("totally-invalid-json", lambda d: (d / "plan.json").write_text("{bad", encoding="utf-8"),
                 "content.asset-invalid")

    def test_verify_unknown_credential_symlink_and_canary(self):
        dst = self._copy_asset()
        (dst / "evil.txt").write_text("x")
        rc, out, _ = self._verify(dst)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-invalid"))
        dst = self._copy_asset()
        (dst / "cookie.json").write_text("{}")
        rc, out, _ = self._verify(dst)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-credential"))
        dst = self._copy_asset()
        (dst / "sub").mkdir()
        (dst / "sub" / "x").write_text("x")
        rc, out, _ = self._verify(dst)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-invalid"))
        dst = self._copy_asset()
        os.symlink(dst / "plan.json", dst / ".aat" / "facts" / "link.json")
        rc, out, _ = self._verify(dst)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-invalid"))
        # canary：改 scope 塞凭据 URL → credential，错误不含值
        dst = self._copy_asset()
        (dst / ".aat/decisions/scope-x.json").write_text(json.dumps(
            {"kind": "scope", "payload": {"url": "https://alice:CANARY_VERIFY_009@h/x"}}), encoding="utf-8")
        rc, out, err = self._verify(dst)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-credential"))
        for bad in ("alice", "CANARY_VERIFY_009"):
            self.assertNotIn(bad, out + err)
        # 目录不存在/文件 → asset-missing
        rc, out, _ = self._verify(self.root / "nope.assets")
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-missing"))
        rc, out, _ = _asset_invoke(["assets", "verify", "--from", "plan.json", "--json", "--no-log"], self.root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-missing"))

    def test_new_lock_with_anchor_fields_round_trips_assets(self):
        """v0.9.15 新 lock（anchorDigest/anchorCount）→ export → verify → import → session --from-assets → gen 全通。"""
        from aatpy.core.anchors import anchor_digest
        with tempfile.TemporaryDirectory() as d:
            root = make_asset_project(d, auth=True)
            lock_path = root / ".aat" / "plan.lock.json"
            lock = json.loads(lock_path.read_text(encoding="utf-8"))
            anchors = json.loads((root / ".aat" / "facts" / "home.json").read_text(encoding="utf-8"))["anchors"]
            lock["anchorDigest"] = anchor_digest(anchors)
            lock["anchorCount"] = 1
            lock_path.write_text(json.dumps(lock, ensure_ascii=False), encoding="utf-8")
            rc, out, err = _asset_invoke(
                ["assets", "export", "--to", "new.assets", "--json", "--no-log"], root)
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(data["lock"], {"hash": lock["hash"], "lockedAt": lock["lockedAt"],
                                            "cases": lock["cases"]}, "_meta.lock 仍只有三键")
            self.assertEqual((root / "new.assets" / ".aat" / "plan.lock.json").read_bytes(),
                             lock_path.read_bytes(), "新 lock 原样带入（含两个新字段）")
            rc, out, err = _asset_invoke(
                ["assets", "verify", "--from", "new.assets", "--json", "--no-log"], root)
            self.assertEqual(rc, 0, err)
            self.assertTrue(json.loads(out)["ok"], "verify 只认既有 lock 字段，不要求新字段形状")
            rc, out, err = _asset_invoke(
                ["assets", "import", "--from", "new.assets", "--into", "imported", "--json", "--no-log"], root)
            self.assertEqual(rc, 0, err)
            self.assertEqual((root / "imported" / ".aat" / "plan.lock.json").read_bytes(),
                             lock_path.read_bytes())
            rc, out, err = _asset_invoke(
                ["session", "new", "--from-assets", "new.assets", "--name", "freshlock",
                 "--json", "--no-log"], root)
            self.assertEqual(rc, 0, err)
            sess = Path(json.loads(out)["path"])
            rc, out, err = _asset_invoke(["gen", "--json"], sess)
            self.assertEqual(rc, 0, err)
            self.assertTrue((sess / "tests").is_dir(), "新 lock 绑定页摘要与 facts 一致 → gen 通过")
            rc, out, err = _asset_invoke(["plan", "lint", "--json"], sess)
            rules = {v["rule"] for v in json.loads(out)["violations"]}
            self.assertNotIn("anchor.stale", rules)
            self.assertNotIn("anchor.unknown", rules)

    def test_import_empty_nonexistent_and_metadata(self):
        rc, out, err = _asset_invoke(["assets", "import", "--from", "base.assets", "--into", "out", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        outd = self.root / "out"
        self.assertEqual(data["into"], "out")
        self.assertEqual(data["assetDigest"], self.export_data["assetDigest"])
        tree = asset_tree(outd)
        for rel in ("README.md", "plan.json", ".aat/config.json", ".aat/plan.lock.json",
                    ".aat/decisions/scope-x.json", ".aat/facts/home.json", ".aat/assets-meta.json"):
            self.assertIn(rel, tree)
        self.assertNotIn("_meta.json", tree)
        self.assertNotIn(".aat/session.json", tree)
        self.assertFalse((outd / "tests").exists(), "assets import 不写 scaffold/tests")
        self.assertFalse((outd / "auth-state.json").exists())
        am = json.loads((outd / ".aat" / "assets-meta.json").read_text(encoding="utf-8"))
        self.assertEqual(am["assetDigest"], data["assetDigest"])
        self.assertEqual(am["assetDir"], "base.assets")
        self.assertEqual(am["importedAt"], data["importedAt"])
        self.assertEqual((outd / "plan.json").read_bytes(), (self.asset / "plan.json").read_bytes())
        self.assertEqual((outd / ".aat/plan.lock.json").read_bytes(), (self.asset / ".aat/plan.lock.json").read_bytes())
        self.assertEqual(json.loads((outd / ".aat/plan.lock.json").read_text())["lockedAt"], "2026-12-16T20:00:00+08:00")
        # 已有空目录也可；重复导入拒绝
        (self.root / "empty").mkdir()
        rc, out, err = _asset_invoke(["assets", "import", "--from", "base.assets", "--into", "empty", "--json", "--no-log"], self.root)
        self.assertEqual(rc, 0, err)
        rc, out, err = _asset_invoke(["assets", "import", "--from", "base.assets", "--into", "out", "--json", "--no-log"], self.root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-target-not-empty"))

    def test_import_root_special_only_logs_and_nonempty_rejections(self):
        root = Path(self.tmp.name) / "rootimport"
        (root / ".aat" / "logs").mkdir(parents=True)
        (root / ".aat" / "logs" / "old.jsonl").write_text('{"old":1}\n', encoding="utf-8")
        rc, out, err = _asset_invoke(["assets", "import", "--from", str(self.asset), "--json", "--no-log"], root)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["into"], ".")
        self.assertTrue((root / "plan.json").is_file())
        self.assertTrue((root / ".aat" / "assets-meta.json").is_file())
        self.assertEqual((root / ".aat" / "logs" / "old.jsonl").read_text(encoding="utf-8"), '{"old":1}\n',
                         "root 仅 .aat/logs 时保留 logs")
        self.assertFalse((root / "sessions").exists())
        # root 有其他内容 → 拒绝且不写
        root2 = Path(self.tmp.name) / "rootimport2"
        root2.mkdir()
        (root2 / "README.md").write_text("keep")
        rc, out, err = _asset_invoke(["assets", "import", "--from", str(self.asset), "--json", "--no-log"], root2)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-target-not-empty"))
        self.assertFalse((root2 / "plan.json").exists())
        self.assertEqual((root2 / "README.md").read_text(), "keep")
        # --into 文件/符号链接/重叠 → target-*；坏资产不留目标文件
        (root2 / "afile").write_text("x")
        os.symlink(root2 / "afile", root2 / "ln")
        cases = [
            (["--into", "afile"], "content.asset-target-invalid"),
            (["--into", "ln"], "content.asset-target-invalid"),
            (["--into", str(self.asset)], "content.asset-target-invalid"),
        ]
        for args, want in cases:
            with self.subTest(args=args):
                rc, out, err = _asset_invoke(["assets", "import", "--from", str(self.asset), *args, "--json", "--no-log"], root2)
                self.assertEqual(rc, 1, err)
                self.assertEqual(json.loads(out)["error"]["code"], want)
        bad = self._copy_asset()
        (bad / "README.md").unlink()
        target = root2 / "badout"
        rc, out, err = _asset_invoke(["assets", "import", "--from", str(bad), "--into", "badout", "--json", "--no-log"], root2)
        self.assertEqual(rc, 1)
        self.assertFalse(target.exists(), "坏资产不创建目标")




class AssetsReviewFixTest(unittest.TestCase):
    """CODE-REVIEW-001 B1/O1/O5 回归。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_b1_sources_columns_subtree_end_to_end(self):
        """B1：sources.columns.* 子树合法 → export 不误报、verify/import/from-assets/gen 全通。"""
        root = make_asset_project(Path(self.tmp.name) / "cols", config={
            "baseUrl": "http://h/", "browser": {"driver": "cli"},
            "runner": {"kind": "pytest"},
            "sources": {"columns": {"expected": ["实际结果"], "steps": ["复现步骤"]}}})
        rc, out, err = _asset_invoke(["assets", "export", "--to", "cols.assets", "--json", "--no-log"], root)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertNotIn("config-unknown-key-stripped", data["warnings"], "sources.columns 不应误报未知键")
        cfg = json.loads((root / "cols.assets/.aat/config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["sources"], {"columns": {"expected": ["实际结果"], "steps": ["复现步骤"]}})
        rc, out, err = _asset_invoke(["assets", "verify", "--from", "cols.assets", "--json", "--no-log"], root)
        self.assertEqual(rc, 0, err)
        rc, out, err = _asset_invoke(["assets", "import", "--from", "cols.assets", "--into", "imp", "--json", "--no-log"], root)
        self.assertEqual(rc, 0, err)
        # import 后 gen（pytest 栈）
        rc, out, err = _asset_invoke(["gen", "--json", "--no-log"], root / "imp")
        self.assertEqual(rc, 0, err)
        # session new --from-assets → gen；资产未被改动
        rc, out, err = _asset_invoke(["session", "new", "--from-assets", "cols.assets", "--name", "cols",
                                      "--json", "--no-log"], root)
        self.assertEqual(rc, 0, err)
        sess = Path(json.loads(out)["path"])
        rc, out, err = _asset_invoke(["gen", "--json", "--no-log"], sess)
        self.assertEqual(rc, 0, err)
        rc, out, err = _asset_invoke(["assets", "verify", "--from", "cols.assets", "--json", "--no-log"], root)
        self.assertEqual(rc, 0, err)

    def test_o1_source_root_symlinks_rejected(self):
        """O1：源项目 plan/config/lock/.aat 为 symlink → content.asset-invalid，不跟随。"""
        cases = [("plan", "plan.json"), ("config", ".aat/config.json"), ("lock", ".aat/plan.lock.json")]
        for name, rel in cases:
            with self.subTest(name=name):
                root = make_asset_project(Path(self.tmp.name) / f"sym-{name}")
                real = root / (Path(rel).name + ".real")
                (root / rel).rename(real)
                os.symlink(real, root / rel)
                rc, out, err = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], root)
                self.assertEqual(rc, 1, err)
                self.assertEqual(json.loads(out)["error"]["code"], "content.asset-invalid")
                self.assertFalse((root / "x.assets").exists())
        # .aat 根为 symlink
        root = make_asset_project(Path(self.tmp.name) / "sym-dir")
        real_aat = root / ".aat.real"
        (root / ".aat").rename(real_aat)
        os.symlink(real_aat, root / ".aat")
        rc, out, err = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-invalid"))
        self.assertFalse((root / "x.assets").exists())

    def test_o5_extra_decisions_file_denied_even_if_digest_consistent(self):
        """O5：资产 .aat/decisions/ 只允许 _meta.scopeDecision 一个文件；多出即便重算 digest 也拒。"""
        from aatpy.core.assets import _compute_manifest
        root = make_asset_project(Path(self.tmp.name) / "extra")
        rc, out, err = _asset_invoke(["assets", "export", "--to", "base.assets", "--json", "--no-log"], root)
        self.assertEqual(rc, 0, err)
        asset = root / "base.assets"
        (asset / ".aat/decisions/extra-scope.json").write_text(json.dumps({
            "kind": "scope", "decisionId": "extra", "payload": {"url": "http://h/"}}), encoding="utf-8")
        meta_p = asset / "_meta.json"
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        content = {rel: (asset / rel).read_bytes() for rel in meta["files"] for rel in [rel["path"]]}
        content[".aat/decisions/extra-scope.json"] = (asset / ".aat/decisions/extra-scope.json").read_bytes()
        entries, digest = _compute_manifest(content)
        old_digest = meta["assetDigest"]
        meta["files"], meta["assetDigest"] = entries, digest
        meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        readme = (asset / "README.md").read_text(encoding="utf-8").replace(old_digest, digest)
        (asset / "README.md").write_text(readme, encoding="utf-8")
        rc, out, err = _asset_invoke(["assets", "verify", "--from", "base.assets", "--json", "--no-log"], root)
        self.assertEqual(rc, 1, err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.asset-invalid")
        self.assertIn("decisions", json.loads(out)["error"]["message"])

    def test_o5_credential_filename_key_boundary_and_negatives(self):
        """O5：凭据文件名/键按设计拒绝（page=token、cases key=password）；业务值 Token/Password 放行。"""
        # 正例：page 名 token（文件名含 token）→ credential（边界：改 page 名）
        root = make_asset_project(Path(self.tmp.name) / "page-token", page="token")
        rc, out, err = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-credential"))
        self.assertFalse((root / "x.assets").exists())
        # 正例：sources/cases.json 含凭据键 password → credential
        root = make_asset_project(Path(self.tmp.name) / "col-key")
        (root / ".aat/sources/cases.json").write_text(json.dumps(
            {"schemaVersion": 1, "columns": {"password": "密码列"}}), encoding="utf-8")
        rc, out, err = _asset_invoke(["assets", "export", "--to", "x.assets", "--json", "--no-log"], root)
        self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.asset-credential"))
        # 负例：业务文本/列名值 Token/Password（不是键/URL/文件名）放行；sources.columns 值允许
        root = make_asset_project(Path(self.tmp.name) / "neg-boundary", config={
            "baseUrl": "http://h/", "browser": {"driver": "cli"},
            "sources": {"columns": {"expected": ["Token", "Password"], "steps": ["复现步骤"]}}})
        facts = asset_facts(title="Token / Password 页面", hint="密码错误 不出现")
        (root / ".aat/facts/home.json").write_text(json.dumps(facts, ensure_ascii=False) + "\n", encoding="utf-8")
        scope = json.loads((root / ".aat/decisions/scope-x.json").read_text(encoding="utf-8"))
        scope["payload"]["account"] = "Password"
        (root / ".aat/decisions/scope-x.json").write_text(json.dumps(scope, ensure_ascii=False) + "\n", encoding="utf-8")
        rc, out, err = _asset_invoke(["assets", "export", "--to", "neg.assets", "--json", "--no-log"], root)
        self.assertEqual(rc, 0, err)
        self.assertNotIn("config-unknown-key-stripped", json.loads(out)["warnings"])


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


class ProfileCliTest(unittest.TestCase):
    """F3（#163）：--profile CLI 层（session new / init）与参数白名单。"""

    def test_cli_profile_valid_and_invalid(self):
        from aatpy.cli import args
        self.assertIn("profile", args.COMMAND_FLAGS["init"])
        self.assertIn("profile", args.COMMAND_FLAGS["session"])
        self.assertNotIn("profile", args.BOOL)
        self.assertIn("profile", args.allowed_flags("init"))
        self.assertIn("profile", args.allowed_flags("session"))
        with tempfile.TemporaryDirectory() as d:
            r = run_cli(["session", "new", "--name", "x", "--profile", "batch-smoke"], d)
            self.assertEqual(r.returncode, 0, r.stderr)
            sessions = list((Path(d) / "sessions").iterdir())
            self.assertEqual(len(sessions), 1)
            cfg = json.loads((sessions[0] / ".aat/config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["runner"]["options"], {"tracing": "off", "workers": 1})
            r = run_cli(["init", "--dir", "x", "--profile", "batch-smoke"], d)
            self.assertEqual(r.returncode, 0, r.stderr)
            cfg2 = json.loads((Path(d) / "x/.aat/config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg2["runner"]["options"], {"tracing": "off", "workers": 1})
        # 非法值 / 缺值：exit 2 + usage.bad-value，不落盘
        for argv in (["session", "new", "--name", "x", "--profile", "nope"],
                     ["session", "new", "--name", "x", "--profile"],
                     ["init", "--dir", "x", "--profile", "nope"]):
            with self.subTest(argv=argv):
                with tempfile.TemporaryDirectory() as d:
                    r = run_cli(argv + ["--json"], d)
                    self.assertEqual(r.returncode, 2, r.stderr)
                    self.assertIn("usage.bad-value", r.stderr)
                    self.assertFalse((Path(d) / "sessions").exists(), "非法 profile 不得建目录")
                    self.assertFalse((Path(d) / "x").exists(), "非法 profile 不得建目标目录")
        # 冲突：--from-assets + --profile → usage.bad-value，不读资产、不建目录
        with tempfile.TemporaryDirectory() as d:
            r = run_cli(["session", "new", "--from-assets", "x.assets", "--profile", "batch-smoke",
                         "--json"], d)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn("usage.bad-value", r.stderr)
            self.assertFalse((Path(d) / "sessions").exists())


# ================================================================ ATO-2026-017（#168）：C2 from-assets 端到端

FIXTURE_XLSX = ROOT / "test" / "fixtures" / "svn-repo" / "cases" / "采购订单-测试用例.xlsx"


class FromAssetsFreshnessTest(unittest.TestCase):
    """#168 C2/V13：资产会话改 Excel 并 ingest → gen 仍成功但提示 sources-stale。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.src = self.base / "src"
        plan = asset_plan()
        plan["notCovered"] = [{"what": "search paging boundary validation permission flow",
                               "reason": "本轮不测"}]
        make_asset_project(self.src, plan=plan, sources=False,
                           config={"baseUrl": "http://h/", "browser": {"driver": "pytest"},
                                   "runner": {"kind": "pytest"}})
        (self.src / "cases").mkdir()
        shutil.copy(FIXTURE_XLSX, self.src / "cases" / "订单.xlsx")
        self.xlsx_rel = "cases/订单.xlsx"
        rc, out, err = _asset_invoke(["ingest", "--source", "cases", "--json", "--no-log"], self.src)
        self.assertEqual(rc, 0, err)
        rc, out, err = _asset_invoke(
            ["assets", "export", "--to", "base.assets", "--json", "--no-log"], self.src)
        self.assertEqual(rc, 0, err)
        self.asset_dir = self.src / "base.assets"
        self.work = self.base / "work"
        rc, out, err = _asset_invoke(
            ["assets", "import", "--from", str(self.asset_dir), "--into", str(self.work),
             "--json", "--no-log"], self.base)
        self.assertEqual(rc, 0, err)

    def tearDown(self):
        self.tmp.cleanup()

    def _bump(self, path, token="v2"):
        import zipfile
        with zipfile.ZipFile(path) as zf:
            entries = {name: zf.read(name) for name in zf.namelist()}
        entries[f"xl/aat-changed-{token}.txt"] = token.encode("utf-8")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, data in entries.items():
                zf.writestr(name, data)
        Path(path).write_bytes(buf.getvalue())

    def test_from_assets_reingest_then_gen_warns_stale_sources(self):
        # 未改 Excel：gen 无 warning
        rc, out, err = _asset_invoke(["gen", "--json"], self.work)
        self.assertEqual(rc, 0, err)
        payload = json.loads(out)
        self.assertNotIn("warnings", payload)
        self.assertNotIn("资产/plan 可能过期", err)
        self.assertTrue((self.work / "tests").is_dir())
        # 源 Excel 放入工作目录（资产不携带源文件）→ 与 index 一致 → 无提示
        (self.work / "cases").mkdir()
        shutil.copy(self.src / "cases" / "订单.xlsx", self.work / "cases" / "订单.xlsx")
        rc, out, err = _asset_invoke(["ingest", "--source", "cases", "--json", "--no-log"], self.work)
        self.assertEqual(rc, 0, err)
        self.assertNotIn("Excel 已变更", err)
        self.assertNotIn("staleInputs", json.loads(out))
        # 改 Excel 再 ingest：ingest 提示 Excel 已变更（旧 index vs 当前文件），并刷新 index
        self._bump(self.work / "cases" / "订单.xlsx", token="e2e")
        rc, out, err = _asset_invoke(["ingest", "--source", "cases", "--json", "--no-log"], self.work)
        self.assertEqual(rc, 0, err)
        self.assertIn("Excel 已变更", err)
        self.assertEqual(json.loads(out)["staleInputs"], [self.xlsx_rel])
        # gen：仍成功（rc0）但 index 与 assets-meta.sources 不一致 → sources-stale 警告
        rc, out, err = _asset_invoke(["gen", "--json"], self.work)
        self.assertEqual(rc, 0, err)
        payload = json.loads(out)
        warnings = payload["warnings"]
        self.assertEqual(warnings[0]["code"], "sources-stale")
        self.assertEqual(warnings[0]["paths"], [self.xlsx_rel])
        self.assertIn("资产/plan 可能过期", err)
        self.assertIn("重新导出资产", err)
        text = _asset_invoke(["gen"], self.work)[1]
        self.assertIn("警告：", text)
        self.assertIn(self.xlsx_rel, text)
        # plan lint 不因来源 sha 变化报错（来源只提示）
        rc, out, err = _asset_invoke(["plan", "lint", "--json"], self.work)
        self.assertEqual(rc, 0, out + err)


class ConfigTimeoutGenTest(unittest.TestCase):
    """v0.9.18 / #184 P0-2：runner.options.* 秒 → playwright.config.ts 毫秒；非法 → content.config-bad 不写。"""

    PLAN = {"schemaVersion": 1, "feature": "f", "cases": [{
        "id": "CASE-01", "title": "t", "priority": "P0",
        "steps": [{"action": "goto", "value": "/"}],
        "assert": {"type": "url", "pattern": "/"}}]}

    def _project(self, root: Path, options):
        from aatpy.core.gen import plan_hash
        (root / ".aat").mkdir(parents=True, exist_ok=True)
        (root / ".aat" / "config.json").write_text(json.dumps({
            "runner": {"kind": "playwright-node", "options": options}}), encoding="utf-8")
        (root / "plan.json").write_text(json.dumps(self.PLAN), encoding="utf-8")
        (root / ".aat" / "plan.lock.json").write_text(json.dumps({
            "schemaVersion": 1, "hash": plan_hash(self.PLAN)}), encoding="utf-8")

    def test_gen_writes_timeout_config(self):
        from aatpy.cli.commands import gen as gen_cmd
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._project(root, {"timeout": 120, "actionTimeout": 15, "navigationTimeout": 60})
            gen_cmd.run(ctx(root, command="gen"))
            conf = (root / "playwright.config.ts").read_text(encoding="utf-8")
            self.assertIn("  timeout: 120000,\n", conf)
            self.assertIn("    actionTimeout: 15000,\n", conf)
            self.assertIn("    navigationTimeout: 60000,\n", conf)

    def test_invalid_config_is_content_error_and_writes_nothing(self):
        from aatpy.cli.commands import gen as gen_cmd
        from aatpy.core.errors import AatError
        for bad in (True, "10", 0, -1, 86401):
            with self.subTest(bad=bad):
                with tempfile.TemporaryDirectory() as d:
                    root = Path(d)
                    self._project(root, {"timeout": bad})
                    with self.assertRaises(AatError) as caught:
                        gen_cmd.run(ctx(root, command="gen"))
                    self.assertEqual(caught.exception.code, "content.config-bad")
                    self.assertEqual(caught.exception.exit_code, 1)
                    self.assertIn("runner.options.timeout", caught.exception.message)
                    self.assertFalse((root / "tests").exists())
                    self.assertFalse((root / "playwright.config.ts").exists())


class AssetsRunnerOptionsWhitelistTest(unittest.TestCase):
    def test_whitelist_keeps_three_timeout_keys(self):
        from aatpy.core.assets import CFG_RUNNER_OPTIONS, _config_allowed_path, _filter_config
        keys = ("timeout", "actionTimeout", "navigationTimeout")
        for key in keys:
            self.assertIn(key, CFG_RUNNER_OPTIONS)
            self.assertTrue(_config_allowed_path(f"runner.options.{key}"))
        config = {"runner": {"kind": "playwright-node", "options": {
            "timeout": 120, "actionTimeout": 15, "navigationTimeout": 60}}}
        warnings = set()
        out = _filter_config(config, config, warnings)
        self.assertEqual(out["runner"]["options"],
                         {"timeout": 120, "actionTimeout": 15, "navigationTimeout": 60})
        self.assertNotIn("config-unknown-key-stripped", warnings)


class SkillCustomCapabilityTest(unittest.TestCase):
    """v0.9.19 / #189 R2：SKILL_MD 写清 custom（Node）可用能力 + 深链 warm-up 边界。"""

    def test_skill_documents_custom_capabilities(self):
        from aatpy.cli.commands.install import SKILL_MD
        for token in ("require('fs')", "page.request", "test.setTimeout", "force:true",
                      "shot(page", "102", "99/100/101", "steps[].nth", "cases[].timeoutMs",
                      "inputValueContains", "timeoutMs", "深链上下文",
                      "preSteps", "storage", "AAT_TRANSFER_DATA"):
            with self.subTest(token=token):
                self.assertIn(token, SKILL_MD)
        self.assertIn("新工程默认已是安全档", SKILL_MD)
        self.assertIn("--profile batch-smoke` 兼容保留", SKILL_MD)


class SkillP1HotfixGuidanceTest(unittest.TestCase):
    """0.10.1 / #215 P1：SKILL 写明 captcha 兜底、scope headed、actionTimeout 与 notCovered 占位。"""

    def test_skill_documents_p1_guidance(self):
        from aatpy.cli.commands.install import SKILL_MD
        for token in ("do shot loginpage", "captcha-selector", "actionTimeout", "15000 秒",
                      "notCovered", "探查", "payload.headed", "--no-ask", "WinError 448",
                      "placeholder", "PYTHONPATH", "custom"):
            with self.subTest(token=token):
                self.assertIn(token, SKILL_MD)
