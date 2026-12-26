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
        for rel in ("scope.example.json", "plan.example.json", ".aat/config.json"):
            self.assertTrue((target / rel).is_file(), f"缺模板：{rel}")
        for rel in ("pytest.ini", "conftest.py", "support/evidence.py"):
            self.assertFalse((target / rel).exists(), f"pytest 栈已移除，不应写：{rel}")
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
        scope = target / "scope.example.json"
        scope.write_text("# 我改过：不要覆盖\n", encoding="utf-8")
        # 模板文件也一并按字节留证：拒绝创建时一个字节都不该被重写
        untouched = {rel: (target / rel).read_bytes()
                     for rel in ("scope.example.json", ".aat/config.json")}
        marker = (target / ".aat/session.json").read_bytes()
        with self.assertRaises(Exception) as e:
            new_session(self.root)
        self.assertEqual(e.exception.code, "content.session-exists")
        self.assertEqual(e.exception.exit_code, 1)
        self.assertEqual(scope.read_text(encoding="utf-8"), "# 我改过：不要覆盖\n")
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
        self.assertTrue((target / ".aat/config.json").is_file())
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




# ================================================================ ATO-2026-009（#146）：session new --from-assets

from aatpy.core.assets import export_asset
from aatpy.core.plan import plan_hash as _plan_hash
from aatpy.core.errors import AatError
from aatpy.cli.commands import gen as gen_cmd


def _asset_session_project(root):
    root = Path(root)
    (root / ".aat/decisions").mkdir(parents=True, exist_ok=True)
    (root / ".aat/facts").mkdir(exist_ok=True)
    plan = {"schemaVersion": 1, "feature": "资产会话", "notCovered": [{"what": "x", "reason": "y"}],
            "cases": [{"id": "CASE-01", "title": "可用", "priority": "P0", "category": "render",
                       "steps": [{"action": "goto", "value": "/"}],
                       "assert": {"type": "visible", "anchorId": "anchor-home-1"}}]}
    (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (root / ".aat/plan.lock.json").write_text(json.dumps({
        "schemaVersion": 1, "hash": _plan_hash(plan), "cases": 1,
        "lockedAt": "2026-12-16T20:00:00+08:00"}) + "\n", encoding="utf-8")
    (root / ".aat/decisions/scope-x.json").write_text(json.dumps({
        "kind": "scope", "decisionId": "scope-x",
        "payload": {"url": "http://h/", "env": "测试", "account": "张三"}, "rationale": "r"},
        ensure_ascii=False) + "\n", encoding="utf-8")
    (root / ".aat/config.json").write_text(json.dumps({
        "baseUrl": "http://h/", "browser": {"driver": "cli", "authState": "auth-state.json"},
        "runner": {"kind": "playwright-node"}, "extraKey": "drop"}) + "\n", encoding="utf-8")
    (root / ".aat/facts/home.json").write_text(json.dumps({
        "schemaVersion": 1, "page": "home", "url": "http://h/",
        "anchors": [{"id": "anchor-home-1", "locator": "getByRole('button', { name: '查询', exact: true })",
                     "role": "button", "name": "查询"}]}, ensure_ascii=False) + "\n", encoding="utf-8")
    (root / "auth-state.json").write_text('{"cookies":[{"value":"CANARY_SESSION_009"}]}', encoding="utf-8")
    (root / ".aat/login").mkdir(exist_ok=True)
    (root / ".aat/login/state.json").write_text('{"cookies":[]}', encoding="utf-8")
    return root


class SessionFromAssetsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = _asset_session_project(Path(self.tmp.name) / "proj")
        self.asset_dir = self.root / "order.assets"
        r = export_asset(self.root, "order.assets", now=NOW)
        self.asset_digest = r["assetDigest"]
        self.asset_info = r

    def tearDown(self):
        self.tmp.cleanup()

    def _new(self, **flags):
        return session_cmd.run(ctx(self.root, flags=flags))

    def test_from_assets_overlay_asset_source_and_no_forbidden(self):
        r = self._new(**{"from-assets": "order.assets"})
        self.assertEqual(r["exitCode"], 0)
        data = r["data"]
        target = Path(data["path"])
        self.assertEqual(data["name"], "order")
        for rel in ("plan.json", ".aat/config.json", ".aat/plan.lock.json",
                    ".aat/decisions/scope-x.json", ".aat/facts/home.json",
                    "README.md", ".aat/assets-meta.json", ".aat/session.json"):
            self.assertTrue((target / rel).is_file(), f"缺 {rel}")
        self.assertFalse((target / "pytest.ini").exists(), "pytest 栈已移除，不再写 pytest.ini")
        self.assertFalse((target / "auth-state.json").exists())
        self.assertFalse((target / ".aat/login").exists())
        self.assertFalse((target / "tests/test_example.py").exists())
        sj = json.loads((target / ".aat/session.json").read_text(encoding="utf-8"))
        self.assertEqual(sj["assetSource"], {"assetDir": "order.assets", "assetDigest": self.asset_digest,
                                             "importedAt": sj["assetSource"]["importedAt"], "pages": ["home"]})
        self.assertNotIn(str(self.root), sj["assetSource"]["assetDir"])
        cfg = json.loads((target / ".aat/config.json").read_text(encoding="utf-8"))
        self.assertNotIn("authState", cfg["browser"])
        self.assertNotIn("extraKey", cfg)
        self.assertEqual(cfg["baseUrl"], "http://h/")
        am = json.loads((target / ".aat/assets-meta.json").read_text(encoding="utf-8"))
        self.assertEqual(am["assetDigest"], self.asset_digest)
        self.assertEqual(am["importedAt"], sj["assetSource"]["importedAt"])
        self.assertEqual(am["assetDir"], "order.assets")
        self.assertEqual(data["assetInfo"]["assetDigest"], self.asset_digest)
        self.assertEqual(data["assetInfo"]["pages"], ["home"])
        # 资产里的 login 文件未带入、无 canary
        for p in target.rglob("*"):
            if p.is_file():
                self.assertNotIn("CANARY_SESSION_009", p.read_text(encoding="utf-8", errors="ignore"))
        # session 建好后 gen 可跑（lock 守卫/资产 meta 校验通过）
        g = gen_cmd.run({"root": target, "flags": {}, "sub": None, "positional": ["gen"], "command": "gen"})
        self.assertEqual(g["exitCode"], 0)
        self.assertTrue((target / "tests").is_dir())

    def test_from_assets_name_default_dir_and_target_exists(self):
        r = self._new(**{"from-assets": "order.assets", "name": "自定义任务"})
        self.assertEqual(r["data"]["name"], "自定义任务")
        r2 = self._new(**{"from-assets": "order.assets", "name": "另一个", "dir": "custom"})
        self.assertEqual(Path(r2["data"]["sessionsRoot"]), (self.root / "custom").resolve())
        # 目标已存在（同一秒同名）→ content.session-exists
        with self.assertRaises(AatError) as caught:
            self._new(**{"from-assets": "order.assets", "name": "自定义任务"})
        self.assertEqual(caught.exception.code, "content.session-exists")

    def test_from_assets_base_url_conflict_and_bad_asset_no_dir(self):
        with self.assertRaises(AatError) as caught:
            self._new(**{"from-assets": "order.assets", "base-url": "http://x"})
        self.assertEqual((caught.exception.code, caught.exception.exit_code), ("usage.bad-value", 2))
        self.assertFalse((self.root / "sessions").exists(), "冲突不得建目录")
        bad = Path(self.tmp.name) / "bad.assets"
        bad.mkdir()
        with self.assertRaises(AatError) as caught:
            self._new(**{"from-assets": str(bad)})
        self.assertEqual(caught.exception.code, "content.asset-invalid")
        self.assertFalse((self.root / "sessions").exists())
        with self.assertRaises(AatError) as caught:
            self._new(**{"from-assets": "missing.assets"})
        self.assertEqual(caught.exception.code, "content.asset-missing")

    def test_from_assets_three_times_hash_equal(self):
        r1 = self._new(**{"from-assets": "order.assets", "name": "a"})
        r2 = self._new(**{"from-assets": "order.assets", "name": "b"})
        r3 = self._new(**{"from-assets": "order.assets", "name": "c"})
        datas = [Path(x["data"]["path"]) for x in (r1, r2, r3)]
        digests = []
        for t in datas:
            sj = json.loads((t / ".aat/session.json").read_text(encoding="utf-8"))
            digests.append(sj["assetSource"]["assetDigest"])
            self.assertEqual((t / "plan.json").read_bytes(), (self.asset_dir / "plan.json").read_bytes())
            self.assertEqual((t / ".aat/plan.lock.json").read_bytes(),
                             (self.asset_dir / ".aat/plan.lock.json").read_bytes())
            lock = json.loads((t / ".aat/plan.lock.json").read_text(encoding="utf-8"))
            self.assertEqual(lock["lockedAt"], "2026-12-16T20:00:00+08:00")
        self.assertEqual(len(set(digests)), 1)
        # 正常登录资产可用：scaffold + 资产都已就位；不需要 auth-state
        self.assertTrue((datas[0] / "scope.example.json").is_file())
        self.assertTrue((datas[0] / ".aat/config.json").is_file())

    def test_from_assets_no_name_sanitizes_asset_dir(self):
        weird = self.root / "订单.assets"
        export_asset(self.root, "订单.assets", now=NOW)
        r = self._new(**{"from-assets": "订单.assets"})
        self.assertEqual(r["data"]["name"], "订单")
        dot = self.root / ".assets"
        export_asset(self.root, ".assets", now=NOW)
        r2 = self._new(**{"from-assets": ".assets"})
        self.assertEqual(r2["data"]["name"], "from-assets")

    def test_without_from_assets_unchanged(self):
        with self.assertRaises(AatError) as caught:
            self._new()
        self.assertEqual(caught.exception.code, "usage.name-required")
        r = new_session(self.root, name="普通会话")
        self.assertEqual(r["exitCode"], 0)
        self.assertNotIn("assetInfo", r["data"])
        sj = json.loads((Path(r["data"]["path"]) / ".aat/session.json").read_text(encoding="utf-8"))
        self.assertNotIn("assetSource", sj)
        with self.assertRaises(AatError) as caught:
            self._new(**{"from-assets": "", "name": "x"})
        self.assertEqual(caught.exception.code, "usage.bad-value")




class SessionFromAssetsReviewFixTest(unittest.TestCase):
    """CODE-REVIEW-001 B2/B3/O5 回归。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = _asset_session_project(Path(self.tmp.name) / "proj")
        self.asset_dir = self.root / "order.assets"
        r = export_asset(self.root, "order.assets", now=NOW)
        self.asset_digest = r["assetDigest"]

    def tearDown(self):
        self.tmp.cleanup()

    def _new(self, **flags):
        return session_cmd.run(ctx(self.root, flags=flags))

    def _snapshot(self, base):
        return {p.relative_to(base).as_posix(): p.read_bytes() for p in Path(base).rglob("*") if p.is_file()}

    def test_b2_overlap_dir_rejected_before_mkdir(self):
        before = self._snapshot(self.asset_dir)
        for bad_dir in ("order.assets", "order.assets/sessions", str(self.asset_dir), str(self.asset_dir / "sessions")):
            with self.subTest(bad_dir=bad_dir):
                with self.assertRaises(AatError) as caught:
                    self._new(**{"from-assets": "order.assets", "dir": bad_dir, "name": "inside"})
                self.assertEqual((caught.exception.code, caught.exception.exit_code),
                                 ("content.asset-target-invalid", 1))
                self.assertNotIn(str(self.root), caught.exception.message, "错误不回显绝对 home")
                self.assertIn("资产目录", caught.exception.fix)
        self.assertEqual(self._snapshot(self.asset_dir), before, "资产不得被新增会话目录/文件")
        self.assertFalse((self.asset_dir / "sessions").exists(), "拒绝前不得创建 sessions 子目录")
        self.assertFalse((self.root / "sessions").exists(), "拒绝前不得创建任何会话目录")
        # 资产仍可 verify
        from aatpy.core.assets import verify_asset
        self.assertTrue(verify_asset(self.root, "order.assets")["ok"])

    def test_b3_relative_errors_no_absolute_home(self):
        # 同秒同名 → content.session-exists；错误只显示相对路径
        self._new(**{"from-assets": "order.assets", "name": "dup"})
        with self.assertRaises(AatError) as caught:
            self._new(**{"from-assets": "order.assets", "name": "dup"})
        self.assertEqual(caught.exception.code, "content.session-exists")
        msg = caught.exception.message
        self.assertNotIn(str(self.root), msg, "from-assets 错误不得回显绝对 home")
        self.assertIn("sessions/", msg)
        self.assertIn("-dup", msg)
        # --dir 指向文件 → usage.dir-not-directory；错误相对路径
        (self.root / "afile").write_text("x", encoding="utf-8")
        with self.assertRaises(AatError) as caught:
            self._new(**{"from-assets": "order.assets", "dir": "afile", "name": "x"})
        self.assertEqual((caught.exception.code, caught.exception.exit_code), ("usage.dir-not-directory", 2))
        self.assertNotIn(str(self.root), caught.exception.message)
        self.assertIn("afile", caught.exception.message)

    def test_b3_success_json_path_exception_asset_fields_relative(self):
        r = self._new(**{"from-assets": "order.assets", "name": "jsonok"})
        data = r["data"]
        # 既有 session 兼容字段 path/sessionsRoot 允许绝对（docs/02 例外），资产/相对字段不含绝对 home
        self.assertTrue(str(Path(data["path"])).startswith(str(self.root.resolve())))
        self.assertTrue(str(Path(data["sessionsRoot"])).startswith(str(self.root.resolve())))
        self.assertFalse(Path(data["relativePath"]).is_absolute())
        self.assertNotIn(str(self.root), json.dumps(data["assetInfo"], ensure_ascii=False))
        sj = json.loads((Path(data["path"]) / ".aat/session.json").read_text(encoding="utf-8"))
        self.assertNotIn(str(self.root), json.dumps(sj["assetSource"], ensure_ascii=False))
        self.assertEqual(sj["assetSource"]["assetDir"], "order.assets")
        for rel in data["assetInfo"]["files"]:
            self.assertFalse(Path(rel).is_absolute())
        # 错误也不得回显绝对 home（重复）
        with self.assertRaises(AatError) as caught:
            self._new(**{"from-assets": "order.assets", "name": "jsonok"})
        self.assertNotIn(str(self.root), caught.exception.message)

    def test_o5_adopt_with_from_assets_rejected(self):
        with self.assertRaises(AatError) as caught:
            session_cmd.run(ctx(self.root, sub="adopt", flags={"from-assets": "order.assets", "name": "x"},
                                positional=["session", "adopt"]))
        self.assertEqual((caught.exception.code, caught.exception.exit_code), ("usage.bad-value", 2))
        self.assertIn("adopt", caught.exception.message)
        self.assertFalse((self.root / "sessions").exists())

    def test_b3_audit_masks_dir_and_from_assets(self):
        import contextlib
        import io
        from aatpy.cli.main import main as cli_main
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli_main(["session", "new", "--from-assets", "order.assets", "--dir", "sessions2",
                           "--name", "auditx", "--json", "--cwd", str(self.root)])
        self.assertEqual(rc, 0, err.getvalue())
        logs = list((self.root / ".aat" / "logs").glob("*.jsonl"))
        self.assertEqual(len(logs), 1)
        events = [json.loads(l) for l in logs[0].read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual([e["event"] for e in events], ["command.start", "command.end"])
        argv = events[0]["argv"]
        self.assertEqual(argv[argv.index("--from-assets") + 1], "***")
        self.assertEqual(argv[argv.index("--dir") + 1], "***", "--dir 绝对/目录路径在 argv 打码")
        self.assertNotIn("order.assets", argv)
        self.assertNotIn("sessions2", argv)
        # --cwd 为既有全局参数（audit cwd/argv 记录既有行为，002 明文 residual）；除 --cwd 外 argv 不含绝对 home/资产目录
        argv_no_cwd = [v for i, v in enumerate(argv) if not (i > 0 and argv[i - 1] == "--cwd")]
        self.assertNotIn(str(self.root), argv_no_cwd)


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


class SessionProfileTest(unittest.TestCase):
    """F3（#163）：--profile batch-smoke → runner.options.tracing=off + workers=1（显式 opt-in）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _config(self, session_dir):
        return json.loads((Path(session_dir) / ".aat" / "config.json").read_text(encoding="utf-8"))

    def test_session_new_profile_writes_tracing_off_and_workers_1(self):
        r = new_session(self.root, profile="batch-smoke")
        self.assertEqual(r["exitCode"], 0)
        target = Path(r["data"]["path"])
        cfg = self._config(target)
        self.assertEqual(cfg["runner"]["options"], {"tracing": "off", "workers": 1})
        self.assertEqual(cfg["runner"]["kind"], "playwright-node")
        self.assertEqual(cfg["runner"]["testDir"], "tests")
        base = json.loads(init_cmd.CONFIG)
        for key in ("schemaVersion", "baseUrl", "browser", "report", "guards"):
            self.assertEqual(cfg[key], base[key], f"profile 只 merge runner.options，其它键不变：{key}")
        self.assertEqual(r["data"]["profile"], "batch-smoke")
        text = session_cmd.render(r["data"])
        self.assertIn("batch-smoke", text)
        self.assertIn("tracing=off", text)
        self.assertFalse((target / "tests/test_example.py").exists())

    def test_init_profile_writes_tracing_off_and_workers_1(self):
        target = self.root / "prof-init"
        r = init_cmd.run(ctx(self.root, sub=None, flags={"dir": str(target), "profile": "batch-smoke"},
                             positional=["init"]))
        self.assertEqual(r["exitCode"], 0)
        cfg = self._config(target)
        self.assertEqual(cfg["runner"]["options"], {"tracing": "off", "workers": 1})
        self.assertEqual(r["data"]["profile"], "batch-smoke")
        self.assertFalse((target / "tests/test_example.py").exists(), "pytest 示例用例已移除")
        self.assertFalse((target / "pytest.ini").exists())
        text = init_cmd.render(r["data"])
        self.assertIn("batch-smoke", text)
        self.assertIn("tracing=off", text)

    def test_profile_combines_with_base_url(self):
        r = new_session(self.root, **{"base-url": "http://h/", "profile": "batch-smoke"})
        cfg = self._config(r["data"]["path"])
        self.assertEqual(cfg["baseUrl"], "http://h")
        self.assertEqual(cfg["runner"]["options"], {"tracing": "off", "workers": 1})

    def test_no_profile_keeps_config_bytes_and_no_profile_field(self):
        r = new_session(self.root, name="plain")
        target = Path(r["data"]["path"])
        config_text = (target / ".aat/config.json").read_text(encoding="utf-8")
        self.assertEqual(config_text, init_cmd.CONFIG, "不给 --profile：config 就是新模板（默认安全档）")
        cfg = json.loads(config_text)
        self.assertEqual(cfg["runner"]["options"], {"tracing": "off", "workers": 1},
                         "v0.9.19 / #189：新工程默认安全档")
        self.assertNotIn("profile", r["data"])
        self.assertNotIn("profile", session_cmd.render(r["data"]))
        init_target = self.root / "plain-init"
        ir = init_cmd.run(ctx(self.root, sub=None, flags={"dir": str(init_target)}, positional=["init"]))
        self.assertEqual((init_target / ".aat/config.json").read_text(encoding="utf-8"), init_cmd.CONFIG)
        self.assertNotIn("profile", ir["data"])
        self.assertNotIn("profile", init_cmd.render(ir["data"]))

    def test_invalid_profile_rejected_before_mkdir(self):
        bads = (True, "", "  ", "full", "batch_smoke", "BATCH-SMOKE", "batch-smoke,x")
        for i, bad in enumerate(bads):
            with self.subTest(profile=bad):
                with self.assertRaises(AatError) as caught:
                    new_session(self.root, name=f"bad-{i}", profile=bad)
                self.assertEqual((caught.exception.code, caught.exception.exit_code),
                                 ("usage.bad-value", 2))
                self.assertFalse((self.root / "sessions").exists(), "非法 profile 不得建目录")
                target = self.root / f"init-bad-{i}"
                with self.assertRaises(AatError) as caught:
                    init_cmd.run(ctx(self.root, sub=None,
                                     flags={"dir": str(target), "profile": bad}, positional=["init"]))
                self.assertEqual((caught.exception.code, caught.exception.exit_code),
                                 ("usage.bad-value", 2))
                self.assertFalse(target.exists(), "非法 profile 不得建目标目录")
        with self.assertRaises(AatError) as caught:
            new_session(self.root, profile="full")
        self.assertIn("只支持：batch-smoke", caught.exception.message)
        # init 已有工程（无 --force）：usage 先于 content.already-initialized，不写文件
        existing = self.root / "existing"
        existing.mkdir()
        (existing / ".aat").mkdir()
        (existing / ".aat" / "config.json").write_text("{}\n", encoding="utf-8")
        with self.assertRaises(AatError) as caught:
            init_cmd.run(ctx(self.root, sub=None,
                             flags={"dir": str(existing), "profile": "nope"}, positional=["init"]))
        self.assertEqual(caught.exception.code, "usage.bad-value")
        self.assertEqual((existing / ".aat" / "config.json").read_text(encoding="utf-8"), "{}\n")

    def test_profile_rejected_with_from_assets_and_adopt(self):
        proj = _asset_session_project(Path(self.tmp.name) / "assetproj")
        export_asset(proj, "order.assets", now=NOW)
        with self.assertRaises(AatError) as caught:
            session_cmd.run(ctx(proj, flags={"from-assets": "order.assets", "profile": "batch-smoke"}))
        self.assertEqual((caught.exception.code, caught.exception.exit_code), ("usage.bad-value", 2))
        self.assertIn("--from-assets", caught.exception.message)
        self.assertFalse((proj / "sessions").exists(), "冲突不得建目录")
        # 冲突判定先于资产校验：缺失资产也先报 profile 冲突（不读/不改资产）
        with self.assertRaises(AatError) as caught:
            session_cmd.run(ctx(proj, flags={"from-assets": "missing.assets", "profile": "batch-smoke"}))
        self.assertEqual(caught.exception.code, "usage.bad-value")
        # adopt 不支持 --profile：不移动/不改写任何文件
        adopt_root = Path(self.tmp.name) / "loose-dir"
        (adopt_root / ".aat").mkdir(parents=True)
        (adopt_root / ".aat" / "config.json").write_text("{}", encoding="utf-8")
        (adopt_root / "plan.json").write_text("{}", encoding="utf-8")
        before = sorted(p.relative_to(adopt_root).as_posix() for p in adopt_root.rglob("*"))
        with self.assertRaises(AatError) as caught:
            session_cmd.run(ctx(adopt_root, sub="adopt", flags={"name": "x", "profile": "batch-smoke"},
                                positional=["session", "adopt"]))
        self.assertEqual((caught.exception.code, caught.exception.exit_code), ("usage.bad-value", 2))
        self.assertIn("adopt", caught.exception.message)
        self.assertEqual(sorted(p.relative_to(adopt_root).as_posix() for p in adopt_root.rglob("*")),
                         before, "adopt 拒绝不得移动/改写任何文件")
        self.assertFalse((adopt_root.parent / "sessions").exists(), "adopt 拒绝不得创建 sessions/")

    def test_profile_config_flows_into_gen_playwright_config(self):
        """profile 真进生成物：gen 写出的 playwright.config.ts 含 trace: "off" 与 workers: 1。"""
        r = new_session(self.root, name="gen-profile", profile="batch-smoke")
        target = Path(r["data"]["path"])
        facts = {"schemaVersion": 1, "page": "index", "url": "http://x/", "anchors": [
            {"id": "a1", "locator": "getByRole('button', { name: '登录' })", "role": "button",
             "name": "登录", "stability": "high"}]}
        plan = {"schemaVersion": 1, "feature": "登录页", "cases": [{
            "id": "CASE-01", "title": "可见", "steps": [{"action": "goto", "value": "/"}],
            "assert": {"type": "visible", "anchorId": "a1"}}]}
        (target / ".aat/facts").mkdir(parents=True, exist_ok=True)
        (target / ".aat/facts/index.json").write_text(json.dumps(facts, ensure_ascii=False),
                                                      encoding="utf-8")
        (target / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        (target / ".aat/plan.lock.json").write_text(json.dumps({
            "schemaVersion": 1, "hash": _plan_hash(plan), "cases": 1,
            "lockedAt": "2026-12-17T10:00:00+08:00"}) + "\n", encoding="utf-8")
        g = gen_cmd.run({"root": target, "flags": {}, "sub": None, "positional": [], "command": "gen"})
        self.assertEqual(g["exitCode"], 0)
        conf = (target / "playwright.config.ts").read_text(encoding="utf-8")
        self.assertIn('trace: "off"', conf)
        self.assertIn("workers: 1,", conf)


class SafeDeleteDefaultsTest(unittest.TestCase):
    """v0.9.19 / #189 P0-1：新工程默认安全档（tracing off + workers 1）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _config(self, target):
        return json.loads((Path(target) / ".aat" / "config.json").read_text(encoding="utf-8"))

    def test_session_new_default_is_safe(self):
        r = new_session(self.root, name="safe-default")
        self.assertEqual(r["exitCode"], 0)
        cfg = self._config(r["data"]["path"])
        self.assertEqual(cfg["runner"]["options"], {"tracing": "off", "workers": 1})
        self.assertNotIn("profile", r["data"])
        self.assertNotIn("profile", session_cmd.render(r["data"]))

    def test_init_default_is_safe(self):
        target = self.root / "safe-init"
        r = init_cmd.run(ctx(self.root, sub=None, flags={"dir": str(target)},
                             positional=["init"]))
        self.assertEqual(r["exitCode"], 0)
        self.assertEqual(self._config(target)["runner"]["options"],
                         {"tracing": "off", "workers": 1})
        self.assertNotIn("profile", r["data"])
        self.assertNotIn("profile", init_cmd.render(r["data"]))

    def test_default_equals_batch_smoke_profile(self):
        a = new_session(self.root, name="plain-default")
        b = new_session(self.root, name="profile-smoke", profile="batch-smoke")
        ca, cb = self._config(a["data"]["path"]), self._config(b["data"]["path"])
        self.assertEqual(ca["runner"]["options"], cb["runner"]["options"])
        self.assertEqual(cb["runner"]["options"], {"tracing": "off", "workers": 1})
        self.assertEqual(b["data"]["profile"], "batch-smoke")
        self.assertNotIn("profile", a["data"])


class AssetStorageContextAllowlistTest(unittest.TestCase):
    """#191 / M1：合法 cases[].storage 子树放行，字面值/畸形结构仍硬拒。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = _asset_session_project(Path(self.tmp.name) / "proj")
        plan = json.loads((self.root / "plan.json").read_text(encoding="utf-8"))
        plan["cases"][0]["preSteps"] = [{"action": "goto", "value": "/boot"}]
        plan["cases"][0]["storage"] = {
            "origin": "http://127.0.0.1:4173",
            "localStorage": {"aatTransferData": {"env": "AAT_TRANSFER_DATA"},
                             "token": {"env": "AAT_API_TOKEN"}},
            "sessionStorage": {"secret": {"env": "AAT_SESSION_SECRET"}},
        }
        (self.root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        lock = json.loads((self.root / ".aat/plan.lock.json").read_text(encoding="utf-8"))
        lock["hash"] = _plan_hash(plan)
        (self.root / ".aat/plan.lock.json").write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n",
                                                       encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_export_verify_import_and_from_assets_roundtrip(self):
        from aatpy.core.assets import export_asset, import_asset, verify_asset
        r = export_asset(self.root, "deep.assets", now=NOW)
        self.assertTrue(r["files"] and "plan.json" in r["files"])
        self.assertTrue(verify_asset(self.root, "deep.assets")["ok"])
        (self.root / "imported").mkdir()
        imported = import_asset(self.root, "deep.assets", into_raw="imported", now=NOW)
        self.assertIn("plan.json", imported["files"])
        created = session_cmd.run(ctx(self.root, flags={"from-assets": "deep.assets", "name": "from-deep"}))
        self.assertEqual(created["exitCode"], 0, created.get("data"))

    def test_literal_and_malformed_storage_still_rejected(self):
        from aatpy.core.assets import export_asset, verify_asset
        for storage in (
            {"localStorage": {"token": "LITERAL_SECRET"}},
            {"origin": "http://127.0.0.1:4173"},
            {"localStorage": {"k": {"env": "AAT_X"}, "extra": "1"}},
            {"cookies": {"k": {"env": "AAT_X"}}},
            {"origin": "https://user:secret@host:8443", "localStorage": {"k": {"env": "AAT_X"}}},
        ):
            with self.subTest(storage=storage):
                plan = json.loads((self.root / "plan.json").read_text(encoding="utf-8"))
                plan["cases"][0]["storage"] = storage
                (self.root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
                lock = json.loads((self.root / ".aat/plan.lock.json").read_text(encoding="utf-8"))
                lock["hash"] = _plan_hash(plan)
                (self.root / ".aat/plan.lock.json").write_text(json.dumps(lock, ensure_ascii=False), encoding="utf-8")
                import shutil
                shutil.rmtree(self.root / "bad.assets", ignore_errors=True)
                export_asset(self.root, "bad.assets", now=NOW)
                with self.assertRaises(AatError) as caught:
                    verify_asset(self.root, "bad.assets")
                self.assertEqual(caught.exception.code, "content.asset-credential")
                self.assertNotIn("LITERAL_SECRET", caught.exception.message)
