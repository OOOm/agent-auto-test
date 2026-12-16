"""session new + 非会话目录提示的离线测试（多会话并行，ATO-2026-010）。"""
import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aatpy.cli.commands import doctor as doctor_cmd
from aatpy.cli.commands import init as init_cmd
from aatpy.cli.commands import pipeline as pipeline_cmd
from aatpy.cli.commands import session as session_cmd

NOW = datetime(2026, 12, 14, 10, 15, 30, tzinfo=timezone(timedelta(hours=8)))
SESSION_ID_RX = re.compile(r'^\d{8}-\d{6}-[^<>:"/\\|?*]{1,40}$')


def ctx(root, **kw):
    base = {"root": Path(root), "flags": {}, "sub": "new", "positional": ["session", "new"],
            "now": NOW}
    base.update(kw)
    return base


def new_session(root, name="订单冒烟", **kw):
    flags = {"name": name}
    flags.update(kw)
    return session_cmd.run(ctx(root, flags=flags))


class SessionNewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_creates_dir_template_and_marker(self):
        r = new_session(self.root)
        self.assertEqual(r["exitCode"], 0)
        target = Path(r["data"]["path"])
        self.assertTrue(target.is_dir())
        self.assertEqual(target.name, r["data"]["sessionId"])
        for rel in ("pytest.ini", "conftest.py",
                    "support/evidence.py", "scope.example.json", ".aat/config.json"):
            self.assertTrue((target / rel).is_file(), f"缺模板：{rel}")
        # 会话目录不带占位用例：否则它会混进真实运行的统计（issue #67 N2）
        self.assertFalse((target / "tests/test_example.py").exists(),
                         "session new 不该写示例用例")
        self.assertIn(".aat/session.json", r["data"]["written"])
        self.assertEqual(r["data"]["sessionsRoot"], str((self.root / "sessions").resolve()))

    def test_base_url_flag_written_to_config(self):
        """v0.9.3 实测卡点：session new 建出的 config 默认 127.0.0.1:4173 → --base-url 直接写好。"""
        r = new_session(self.root, **{"base-url": "http://test-vclmop-www.dev.veh/"})
        self.assertEqual(r["exitCode"], 0)
        cfg = json.loads((Path(r["data"]["path"]) / ".aat" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["baseUrl"], "http://test-vclmop-www.dev.veh", "末尾斜杠去掉")
        r2 = new_session(self.root, name="另一个")
        cfg2 = json.loads((Path(r2["data"]["path"]) / ".aat" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg2["baseUrl"], "http://127.0.0.1:4173", "没给 --base-url 仍是模板默认")

    def test_base_url_flag_rejects_non_http(self):
        for bad in ("not-a-url", "ftp://x", ["x"]):
            with self.subTest(bad=bad):
                with self.assertRaises(Exception) as caught:
                    new_session(self.root, **{"base-url": bad})
                self.assertIn("base-url", str(caught.exception))

    def test_session_json_schema(self):
        r = new_session(self.root)
        target = Path(r["data"]["path"])
        doc = json.loads((target / ".aat/session.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["schemaVersion"], 1)
        self.assertEqual(doc["sessionId"], target.name)
        self.assertRegex(target.name, SESSION_ID_RX)
        self.assertTrue(target.name.startswith("20261214-101530-"))
        created = datetime.fromisoformat(doc["createdAt"])
        self.assertIsNotNone(created.tzinfo, "createdAt 必须带时区")
        self.assertIsNotNone(created.utcoffset())
        self.assertEqual(doc["createdAt"], "2026-12-14T10:15:30+08:00")

    def test_reuses_init_scaffold(self):
        r = new_session(self.root)
        session_dir = Path(r["data"]["path"])
        init_target = self.root / "plain-init"
        init_r = init_cmd.run(ctx(self.root, sub=None, flags={"dir": str(init_target)}, positional=["init"]))
        self.assertEqual(r["data"]["written"],
                         [w for w in init_r["data"]["written"] if w != "tests/test_example.py"]
                     + [".aat/session.json"])
        self.assertEqual(set(init_cmd.scaffold_files()) - {"tests/test_example.py"},
                         set(r["data"]["written"]) - {".aat/session.json"})
        for rel in [w for w in init_r["data"]["written"] if w != "tests/test_example.py"]:
            self.assertEqual((session_dir / rel).read_bytes(), (init_target / rel).read_bytes(),
                             f"init 与 session 的模板不一致：{rel}")

    def test_two_names_two_dirs(self):
        a = new_session(self.root, name="订单冒烟")
        b = new_session(self.root, name="订单全量")
        self.assertNotEqual(a["data"]["sessionId"], b["data"]["sessionId"])
        for r in (a, b):
            target = Path(r["data"]["path"])
            doc = json.loads((target / ".aat/session.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["sessionId"], target.name)
        self.assertEqual(len(list((self.root / "sessions").iterdir())), 2)

    def test_sanitize(self):
        self.assertEqual(session_cmd.sanitize('a<b>c:d"e/f\\g|h?i*j'), "a_b_c_d_e_f_g_h_i_j")
        self.assertEqual(session_cmd.sanitize("订单 冒烟"), "订单 冒烟")
        self.assertEqual(session_cmd.sanitize("a__b"), "a_b")
        self.assertEqual(session_cmd.sanitize("  foo. "), "foo")
        self.assertEqual(len(session_cmd.sanitize("长" * 80)), 40)
        self.assertEqual(session_cmd.sanitize("x" * 39 + " y"), "x" * 39, "截断后不能留末尾空格")
        for bad in ("", "   ", ".", "..", "..."):
            self.assertEqual(session_cmd.sanitize(bad), "", f"应规范化成空：{bad!r}")

    def test_name_illegal_chars_are_renamed(self):
        r = new_session(self.root, name='订单<冒烟>:v1')
        self.assertEqual(r["data"]["name"], "订单_冒烟_v1")
        self.assertEqual(r["data"]["renamedFrom"], '订单<冒烟>:v1')
        self.assertIn("任务名已规范化", session_cmd.render(r["data"]))

    def test_missing_name_and_bool_trap(self):
        for flags in ({}, {"json": True}, {"name": True, "json": True}, {"name": True}):
            with self.subTest(flags=flags):
                with self.assertRaises(Exception) as e:
                    session_cmd.run(ctx(self.root, flags=flags))
                self.assertEqual(e.exception.exit_code, 2)
                self.assertEqual(e.exception.code, "usage.name-required")
        with self.assertRaises(Exception) as e:
            session_cmd.run(ctx(self.root, flags={"name": ""}))
        self.assertEqual(e.exception.code, "usage.name-invalid")
        self.assertEqual(e.exception.exit_code, 2)

    def test_same_second_same_name_refused_without_overwrite(self):
        first = new_session(self.root)
        target = Path(first["data"]["path"])
        conftest = target / "conftest.py"
        conftest.write_text("# 我改过：不要覆盖\n", encoding="utf-8")
        # 模板文件也一并按字节留证：拒绝创建时一个字节都不该被重写
        untouched = {rel: (target / rel).read_bytes()
                     for rel in ("conftest.py", ".aat/config.json")}
        marker = (target / ".aat/session.json").read_bytes()
        with self.assertRaises(Exception) as e:
            new_session(self.root)
        self.assertEqual(e.exception.code, "content.session-exists")
        self.assertEqual(e.exception.exit_code, 1)
        self.assertEqual(conftest.read_text(encoding="utf-8"), "# 我改过：不要覆盖\n")
        for rel, raw in untouched.items():
            self.assertEqual((target / rel).read_bytes(), raw, f"被覆盖了：{rel}")
        self.assertEqual((target / ".aat/session.json").read_bytes(), marker)
        self.assertEqual(len(list((self.root / "sessions").iterdir())), 1)

    def test_cross_drive_dir_exits_zero_after_session_written(self):
        # Windows 跨盘符：root 在 C:，--dir 在 D: → os.path.relpath 抛 ValueError。
        # 会话目录这时已经落盘（模板 + session.json 都写了），所以必须仍然 exit 0，
        # 只是 relativePath 退化成绝对路径；否则用户重试会撞上 content.session-exists。
        with mock.patch.object(session_cmd.os.path, "relpath",
                               side_effect=ValueError("path is on mount 'D:', start on mount 'C:'")):
            r = new_session(self.root, dir=str(self.root / "sessions"))
        self.assertEqual(r["exitCode"], 0)
        relative = r["data"]["relativePath"]
        self.assertTrue(os.path.isabs(relative), f"跨盘符时应回退绝对路径：{relative}")
        self.assertNotIn("\\", relative)
        self.assertTrue(relative.endswith(r["data"]["sessionId"]))
        target = Path(r["data"]["path"])
        self.assertTrue((target / ".aat/session.json").is_file(), "会话其实建成了")
        self.assertTrue((target / "conftest.py").is_file())
        self.assertIn(".aat/session.json", r["data"]["written"])

    def test_relative_dir_resolved_against_root_not_process_cwd(self):
        # --dir 是相对路径时按 root（--cwd）解析；按进程 cwd 解析会建到别处
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        cwd = os.getcwd()
        os.chdir(elsewhere.name)
        self.addCleanup(os.chdir, cwd)
        r = new_session(self.root, dir="rel-sessions")
        self.assertEqual(Path(r["data"]["path"]).parent, (self.root / "rel-sessions").resolve())
        self.assertTrue((self.root / "rel-sessions").is_dir())
        self.assertFalse((Path(elsewhere.name) / "rel-sessions").exists(), "--dir 不能按进程 cwd 解析")

    def test_dir_created_or_rejected(self):
        r = new_session(self.root, dir=str(self.root / "deep/nested/sessions"))
        self.assertTrue((self.root / "deep/nested/sessions").is_dir())
        self.assertEqual(Path(r["data"]["path"]).parent, (self.root / "deep/nested/sessions").resolve())
        blocker = self.root / "not-a-dir"
        blocker.write_text("", encoding="utf-8")
        with self.assertRaises(Exception) as e:
            new_session(self.root, dir=str(blocker))
        self.assertEqual(e.exception.code, "usage.dir-not-directory")
        self.assertEqual(e.exception.exit_code, 2)

    def test_subcommand_must_be_new(self):
        for sub in ("clean", None, "rm"):
            with self.subTest(sub=sub):
                with self.assertRaises(Exception) as e:
                    session_cmd.run(ctx(self.root, flags={"name": "订单冒烟"}, sub=sub))
                self.assertEqual(e.exception.code, "usage.session-subcommand")
                self.assertEqual(e.exception.exit_code, 2)


class SessionHintTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_is_session_dir_only_checks_file(self):
        self.assertFalse(session_cmd.is_session_dir(self.root))
        self.assertEqual(session_cmd.session_hint(self.root), session_cmd.SESSION_HINT)
        (self.root / ".aat").mkdir()
        (self.root / ".aat/session.json").write_text("{坏掉的 json", encoding="utf-8")
        self.assertTrue(session_cmd.is_session_dir(self.root), "损坏的 session.json 也算会话目录")
        self.assertIsNone(session_cmd.session_hint(self.root))

    def test_doctor_hint_and_same_exit_code(self):
        plain = self.root / "plain"
        plain.mkdir()
        session_dir = Path(new_session(self.root)["data"]["path"])
        # 两个目录要跑同一个环境（否则新建会话用的是 node 默认配置，退出码自然不同）
        import shutil
        shutil.copy2(session_dir / ".aat" / "config.json", plain / ".aat" / "config.json") \
            if (plain / ".aat").is_dir() else (plain / ".aat").mkdir(parents=True) or shutil.copy2(
                session_dir / ".aat" / "config.json", plain / ".aat" / "config.json")
        # 探针全部打桩为绿：doctor 必须离线可测（不调用本机 npx / 真实依赖）
        from unittest import mock
        probe = lambda name, blocking=True: {"name": name, "ok": True, "blocking": blocking,
                                             "detail": "ok", "fix": ""}
        with mock.patch.object(doctor_cmd, "probe_python", return_value=probe("python")), \
                mock.patch.object(doctor_cmd, "probe_browser", return_value=probe("browser")), \
                mock.patch.object(doctor_cmd, "probe_cli", return_value=probe("browser-driver")), \
                mock.patch.object(doctor_cmd, "probe_node", return_value=probe("node")), \
                mock.patch.object(doctor_cmd, "probe_playwright_test", return_value=probe("playwright-test")), \
                mock.patch.object(doctor_cmd, "probe_target", return_value=probe("target", False)):
            before = doctor_cmd.run(ctx(plain, sub=None))
            after = doctor_cmd.run(ctx(session_dir, sub=None))
        self.assertEqual(before["exitCode"], after["exitCode"], "提示不能改退出码")
        self.assertEqual(len(before["data"]["probes"]), 6, "默认矩阵 6 探针；不能把提示做成 probe")
        self.assertEqual(len(after["data"]["probes"]), 6)
        self.assertFalse(before["data"]["session"]["ok"])
        self.assertEqual(before["data"]["session"]["hint"], session_cmd.SESSION_HINT)
        self.assertTrue(after["data"]["session"]["ok"])
        self.assertIsNone(after["data"]["session"]["hint"])
        plain_render = doctor_cmd.render(before["data"])
        self.assertEqual(plain_render.count("不是会话目录"), 1)
        self.assertTrue(plain_render.rstrip().endswith(session_cmd.SESSION_HINT))
        self.assertNotIn("不是会话目录", doctor_cmd.render(after["data"]))

    def test_pipeline_hint_on_stop_and_success(self):
        plain = self.root / "plain"
        plain.mkdir()
        with mock.patch.object(pipeline_cmd.gen_cmd, "run",
                               return_value={"data": {}, "exitCode": 1}):
            stop = pipeline_cmd.run(ctx(plain, sub=None, flags={}))
        self.assertEqual(stop["data"]["stoppedAt"], "gen")
        self.assertEqual(stop["data"]["sessionHint"], session_cmd.SESSION_HINT)
        self.assertIn(session_cmd.SESSION_HINT, pipeline_cmd.render(stop["data"]))

        session_dir = Path(new_session(self.root)["data"]["path"])
        fake_gen = {"data": {}, "exitCode": 0}
        fake_verify = {"data": {}, "exitCode": 0}
        fake_run = {"data": {"runId": "R1", "summary": {"passed": 1, "failed": 0, "total": 1}},
                    "exitCode": 0}
        fake_report = {"data": {"path": "test-report/report.md", "htmlPath": "test-report/report.html",
                                "problems": []}, "exitCode": 0}
        with mock.patch.object(pipeline_cmd.gen_cmd, "run", return_value=fake_gen), \
                mock.patch.object(pipeline_cmd.verify_cmd, "run", return_value=fake_verify), \
                mock.patch.object(pipeline_cmd.run_cmd, "run", return_value=fake_run), \
                mock.patch.object(pipeline_cmd.report_cmd, "run", return_value=fake_report):
            ok = pipeline_cmd.run(ctx(session_dir, sub=None, flags={}))
        self.assertTrue(ok["data"]["ok"])
        self.assertIn("sessionHint", ok["data"])
        self.assertIsNone(ok["data"]["sessionHint"])
        self.assertNotIn("不是会话目录", pipeline_cmd.render(ok["data"]))


if __name__ == "__main__":
    unittest.main()


class SessionAdoptTest(unittest.TestCase):
    """把 AI 自己 mkdir 的目录规整成会话目录（<时间戳>-<任务名>，进 sessions/）。"""

    def _project(self):
        import tempfile
        from pathlib import Path
        d = tempfile.TemporaryDirectory()
        root = Path(d.name) / "vclmop-smoke-20261214"
        (root / ".aat").mkdir(parents=True)
        (root / ".aat" / "config.json").write_text("{}", encoding="utf-8")
        (root / "plan.json").write_text("{}", encoding="utf-8")
        return d, root

    def test_adopt_moves_and_marks(self):
        d, root = self._project()
        r = session_cmd.run({"root": root, "flags": {"name": "查询冒烟"}, "sub": "adopt", "positional": []})
        self.assertEqual(r["exitCode"], 0)
        target = Path(r["data"]["path"])
        self.assertTrue(r["data"]["adopted"])
        self.assertRegex(target.name, r"^\d{8}-\d{6}-查询冒烟$")
        self.assertEqual(target.parent.name, "sessions")
        self.assertTrue((target / ".aat" / "session.json").is_file())
        self.assertTrue((target / "plan.json").is_file())
        d.cleanup()

    def test_adopt_needs_name(self):
        d, root = self._project()
        from aatpy.core.errors import AatError
        with self.assertRaises(AatError) as e:
            session_cmd.run({"root": root, "flags": {}, "sub": "adopt", "positional": []})
        self.assertEqual(e.exception.code, "usage.name-required")
        d.cleanup()

    def test_init_warns_on_nonstandard_dir(self):
        import tempfile
        from pathlib import Path
        from aatpy.cli.commands import init as init_cmd
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "my-own-dir"
            r = init_cmd.run({"root": Path(d), "flags": {"dir": str(target)}, "sub": None, "positional": []})
            self.assertIn("session new", r["data"]["nameHint"])
