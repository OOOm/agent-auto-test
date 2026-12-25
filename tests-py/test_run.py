"""run 命令：pytest 退出码与 0 收集必须映射成失败（标准库 unittest）。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aatpy.cli.commands import gen as gen_cmd
from aatpy.cli.commands import run as run_cmd
from aatpy.core.errors import AatError
from aatpy.core.plan import plan_hash


class _Proc:
    def __init__(self, rc, stderr=""):
        self.returncode = rc
        self.stdout = ""
        self.stderr = stderr


def _ctx(root, **flags):
    """这些用例测的是 pytest 执行器，所以显式写配置——默认执行器已经是 Node 了。"""
    aat = Path(root) / ".aat"
    aat.mkdir(parents=True, exist_ok=True)
    cfg = aat / "config.json"
    if not cfg.exists():
        cfg.write_text(json.dumps({"runner": {"kind": "pytest"}, "browser": {"driver": "pytest"}}),
                       encoding="utf-8")
    return {"root": Path(root), "flags": flags, "sub": None, "positional": [], "command": "run"}


def _fake_pytest(report_tests, rc, stderr=""):
    """伪造 subprocess.run：写出 pytest-json-report 并返回指定退出码。"""
    def fake(cmd, **kwargs):
        arg = next(a for a in cmd if a.startswith("--json-report-file="))
        Path(arg.split("=", 1)[1]).write_text(json.dumps({"tests": report_tests}), encoding="utf-8")
        return _Proc(rc, stderr)
    return fake


def _results(root):
    return json.loads(next((Path(root) / ".aat" / "runs").glob("*/results.json")).read_text(encoding="utf-8"))


class PytestExitCodeTest(unittest.TestCase):
    def test_rc5_no_tests_is_failure_with_collect_error(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest([], 5, "no tests ran")):
                with self.assertRaises(AatError) as caught:
                    run_cmd.run(_ctx(d))
            self.assertEqual(caught.exception.code, "content.run-failed")
            self.assertEqual(caught.exception.exit_code, 1)
            doc = _results(d)
            self.assertEqual(doc["summary"]["total"], 0)
            self.assertEqual(doc["collectError"]["exitCode"], 5)
            self.assertIn("没有收集到用例", doc["collectError"]["message"])

    def test_zero_collected_with_rc0_is_still_failure(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest([], 0)):
                with self.assertRaises(AatError) as caught:
                    run_cmd.run(_ctx(d))
            self.assertEqual(caught.exception.code, "content.run-failed")
            doc = _results(d)
            self.assertEqual(doc["summary"]["total"], 0)
            self.assertIn("0 条用例", doc["collectError"]["message"])

    def test_smoke_zero_match_mentions_marker(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest([], 5, "no tests ran")):
                with self.assertRaises(AatError):
                    run_cmd.run(_ctx(d, smoke=True))
            message = _results(d)["collectError"]["message"]
            self.assertIn("@smoke", message)

    def test_passing_run_has_no_collect_error(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            tests = [{"nodeid": "tests/test_x.py::test_case_01_ok", "outcome": "passed", "duration": 0.1}]
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 0)):
                result = run_cmd.run(_ctx(d))
            self.assertEqual(result["exitCode"], 0)
            doc = _results(d)
            self.assertNotIn("collectError", doc)
            self.assertEqual(doc["summary"]["total"], 1)


class EvidenceAttachTest(unittest.TestCase):
    """P1-6：gen 生成的 test_case_01 也要把 events 挂回 CASE-01。"""

    RUN_ID = "20261214-000000-evt"

    def _run(self, d, event_name):
        root = Path(d)
        (root / "tests").mkdir()
        events = root / ".aat" / "runs" / self.RUN_ID / "events"
        events.mkdir(parents=True)
        (events / event_name).write_text('{"kind": "console", "text": "hi"}\n', encoding="utf-8")
        tests = [{"nodeid": "tests/test_演示.py::test_case_01", "outcome": "passed", "duration": 0.1}]
        with patch.object(run_cmd, "_run_id", return_value=self.RUN_ID), \
                patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 0)):
            result = run_cmd.run(_ctx(root))
        doc = json.loads((root / ".aat" / "runs" / self.RUN_ID / "results.json").read_text(encoding="utf-8"))
        return result, doc

    def test_events_named_case_attach(self):
        with tempfile.TemporaryDirectory() as d:
            result, doc = self._run(d, "CASE-01.jsonl")
            self.assertEqual(result["exitCode"], 0)
            case = doc["cases"][0]
            self.assertEqual(case["id"], "CASE-01")
            self.assertEqual(case["artifacts"]["events"], f".aat/runs/{self.RUN_ID}/events/CASE-01.jsonl")
            self.assertTrue(doc["evidence"]["enabled"])

    def test_legacy_event_name_attaches_too(self):
        """老项目里 events 可能叫 test_case_01.jsonl：归一后仍然挂得上，且记真实文件名。"""
        with tempfile.TemporaryDirectory() as d:
            _, doc = self._run(d, "test_case_01.jsonl")
            case = doc["cases"][0]
            self.assertEqual(case["id"], "CASE-01")
            self.assertEqual(case["artifacts"]["events"],
                             f".aat/runs/{self.RUN_ID}/events/test_case_01.jsonl")
            self.assertTrue(doc["evidence"]["enabled"])


class RunDriverOverrideTest(unittest.TestCase):
    """G2：--driver 显式覆盖 runner.kind（两个方向），非法值在副作用前 usage.bad-value。"""

    def _cfg(self, root, kind):
        aat = Path(root) / ".aat"
        aat.mkdir(parents=True, exist_ok=True)
        (aat / "config.json").write_text(json.dumps({"runner": {"kind": kind}}), encoding="utf-8")

    def test_driver_pytest_overrides_playwright_node_config(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            self._cfg(root, "playwright-node")
            tests = [{"nodeid": "tests/test_x.py::test_case_01_ok", "outcome": "passed", "duration": 0.1}]
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 0)) as sub, \
                    patch("aatpy.core.node_runner.run_node", side_effect=AssertionError("不该走 Node 执行器")):
                result = run_cmd.run(_ctx(root, driver="pytest"))
            self.assertEqual(result["exitCode"], 0)
            sub.assert_called_once()
            self.assertIn("pytest", " ".join(sub.call_args[0][0]))
            run_id = result["data"]["runId"]
            self.assertTrue((root / ".aat" / "runs" / run_id / "raw" / "report.json").is_file(),
                            "--driver pytest 应走 pytest 路径并解析 json-report")
            doc = _results(root)
            self.assertEqual(doc["summary"]["total"], 1)

    def test_driver_node_overrides_pytest_config(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            self._cfg(root, "pytest")
            fake = {
                "schemaVersion": 1, "runId": "R-NODE", "startedAt": "2026-12-14T10:00:00+08:00",
                "durationMs": 1, "command": {"kind": "playwright-node", "argv": []},
                "fingerprint": {"runner": "playwright-node"},
                "evidence": {"enabled": True, "source": "runner"},
                "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
                "cases": [],
            }
            with patch("aatpy.core.node_runner.run_node", return_value=(dict(fake), 0)) as node, \
                    patch.object(run_cmd.subprocess, "run", side_effect=AssertionError("不该走 pytest 执行器")):
                result = run_cmd.run(_ctx(root, driver="node"))
            self.assertEqual(result["exitCode"], 0)
            self.assertEqual(result["data"]["runner"], "playwright-node")
            node.assert_called_once()
            self.assertEqual(_results(root)["summary"]["total"], 1)

    def test_invalid_driver_is_usage_error_before_side_effects(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            self._cfg(root, "playwright-node")
            for bad in ("edge", True, ""):
                with self.subTest(bad=bad):
                    with self.assertRaises(AatError) as caught:
                        run_cmd.run(_ctx(root, driver=bad))
                    self.assertEqual((caught.exception.code, caught.exception.exit_code),
                                     ("usage.bad-value", 2))
                    self.assertIn("--driver", caught.exception.message)
                    self.assertIn("node", caught.exception.fix)
                    self.assertIn("pytest", caught.exception.fix)
            self.assertFalse((root / ".aat" / "runs").exists(), "用法错误不应先建 run 目录")


class RunUrlSecretScrubTest(unittest.TestCase):
    """R7 扫尾：site-unreachable / collectError.stderr / case error / results.json 不含 URL 凭据。"""

    DIRTY = "https://alice:secret@fake.example/x?token=TOK&phone=13800138000"

    def test_real_invalid_url_userinfo_not_in_site_unreachable(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / ".aat").mkdir()
            (root / ".aat" / "config.json").write_text(json.dumps({
                "baseUrl": "https://alice:secret@fake.example/?token=TOK&phone=13800138000",
                "runner": {"kind": "pytest"},
            }), encoding="utf-8")
            with patch.object(run_cmd.subprocess, "run", side_effect=AssertionError("不应跑 pytest")):
                with self.assertRaises(AatError) as caught:
                    run_cmd.run({"root": root, "flags": {}, "sub": None,
                                 "positional": [], "command": "run"})
            e = caught.exception
            self.assertEqual((e.code, e.exit_code), ("env.site-unreachable", 3))
            for bad in ("alice", "secret", "TOK", "secret@fake.example"):
                self.assertNotIn(bad, e.message)
            self.assertIn("https://fake.example/?token=***&phone=13800138000", e.message)

    def test_pytest_collect_error_stderr_scrubbed(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            with patch.object(run_cmd.subprocess, "run",
                              side_effect=_fake_pytest([], 5, "fatal at " + self.DIRTY)):
                with self.assertRaises(AatError):
                    run_cmd.run(_ctx(d))
            text = json.dumps(_results(d)["collectError"], ensure_ascii=False)
        for bad in ("alice", "secret", "TOK"):
            self.assertNotIn(bad, text)
        self.assertIn("token=***", text)
        self.assertIn("phone=13800138000", text)

    def test_pytest_case_error_longrepr_scrubbed(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            tests = [{"nodeid": "tests/test_x.py::test_case_01_fail", "outcome": "failed",
                      "duration": 0.1, "call": {"longrepr": "assert failed at " + self.DIRTY}}]
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 1)):
                result = run_cmd.run(_ctx(d))
            self.assertEqual(result["exitCode"], 1)
            err = _results(d)["cases"][0]["error"]
            text = json.dumps(err, ensure_ascii=False)
        for bad in ("alice", "secret", "TOK"):
            self.assertNotIn(bad, text)
        self.assertIn("token=***", text)
        self.assertIn("phone=13800138000", text)

    def test_missing_report_detail_stderr_scrubbed(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            proc = _Proc(1, "No module named pytest at " + self.DIRTY)
            with patch.object(run_cmd.subprocess, "run", return_value=proc):
                with self.assertRaises(AatError) as caught:
                    run_cmd.run(_ctx(d))
        e = caught.exception
        self.assertEqual(e.code, "env.run-report-missing")
        text = json.dumps(e.detail, ensure_ascii=False)
        for bad in ("alice", "secret", "TOK"):
            self.assertNotIn(bad, text)
        self.assertIn("token=***", text)

    def test_node_case_error_and_title_scrubbed_in_results(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / ".aat").mkdir()
            (root / ".aat" / "config.json").write_text(json.dumps({
                "runner": {"kind": "playwright-node"}}), encoding="utf-8")
            fake = {
                "schemaVersion": 1, "runId": "R-URL", "startedAt": "2026-12-14T10:00:00+08:00",
                "durationMs": 1, "command": {"kind": "playwright-node", "argv": []},
                "fingerprint": {"runner": "playwright-node"},
                "evidence": {"enabled": True, "source": "runner"},
                "summary": {"total": 1, "passed": 0, "failed": 1, "skipped": 0, "flaky": 0},
                "cases": [{"id": "CASE-01", "title": "打开 " + self.DIRTY, "status": "failed",
                           "durationMs": 1, "retries": 0,
                           "error": "boom at " + self.DIRTY}],
            }
            with patch("aatpy.core.node_runner.run_node", return_value=(fake, 1)):
                result = run_cmd.run({"root": root, "flags": {}, "sub": None,
                                      "positional": [], "command": "run"})
            self.assertEqual(result["exitCode"], 1)
            text = json.dumps(_results(root), ensure_ascii=False)
        for bad in ("alice", "secret", "TOK"):
            self.assertNotIn(bad, text)
        self.assertIn("token=***", text)
        self.assertIn("phone=13800138000", text)


class ShotWaitEnvTest(unittest.TestCase):
    def test_pytest_child_gets_shot_wait_ms(self):
        """evidence.shotWaitMs → AAT_SHOT_WAIT_MS 透传给 pytest 子进程（截图等待预算）。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            aat = root / ".aat"
            aat.mkdir()
            (aat / "config.json").write_text(json.dumps({
                "runner": {"kind": "pytest"}, "browser": {"driver": "pytest"},
                "evidence": {"shotWaitMs": 1200}}), encoding="utf-8")
            seen = {}

            def fake(cmd, **kwargs):
                seen["env"] = kwargs.get("env") or {}
                arg = next(a for a in cmd if a.startswith("--json-report-file="))
                Path(arg.split("=", 1)[1]).write_text(json.dumps({"tests": [
                    {"nodeid": "tests/test_x.py::test_case_01_ok", "outcome": "passed",
                     "duration": 0.1}]}), encoding="utf-8")
                return _Proc(0)

            with patch.object(run_cmd.subprocess, "run", side_effect=fake):
                run_cmd.run(_ctx(d))
            self.assertEqual(seen["env"].get("AAT_SHOT_WAIT_MS"), "1200")
            self.assertEqual(seen["env"].get("AAT_SHOT_STABILIZE"), "load+frames")
            self.assertEqual(seen["env"].get("AAT_SHOT_FULL_PAGE"), "true")


class FingerprintWriteTest(unittest.TestCase):
    """D1/D3：真实 run 写 python（不写 node），schemaVersion 保持 1。"""

    def test_run_writes_python_fingerprint_without_node(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            tests = [{"nodeid": "tests/test_x.py::test_case_01_ok", "outcome": "passed", "duration": 0.1}]
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 0)):
                result = run_cmd.run(_ctx(d))
            self.assertEqual(result["exitCode"], 0)
            doc = _results(d)
            self.assertEqual(doc["schemaVersion"], 1, "results.json schemaVersion 保持 1")
            self.assertEqual(doc["fingerprint"]["python"], sys.version.split()[0])
            self.assertNotIn("node", doc["fingerprint"], "新结果不写 node（不双写）")
            self.assertNotIn("fingerprint.node", json.dumps(doc, ensure_ascii=False))




# ================================================================ ATO-2026-009（#146）：provenance → results

from aatpy.core.assets import export_asset, import_asset, compute_provenance
from aatpy.core.plan import plan_hash as _assets_plan_hash


def _prov_facts(page="home", locator="getByRole('button', { name: '查询', exact: true })"):
    return {"schemaVersion": 1, "page": page, "url": "http://h/",
            "anchors": [{"id": f"anchor-{page}-1", "locator": locator, "role": "button", "name": "查询"}],
            "stats": {"nodes": 1, "anchors": 1}}


def _make_asset_import_project(root):
    """空目录导入资产（含 plan/lock/scope/facts/config），加 tests 目录供 run。"""
    root = Path(root)
    src = root / "src"
    (src / ".aat/decisions").mkdir(parents=True)
    (src / ".aat/facts").mkdir()
    plan = {"schemaVersion": 1, "feature": "来源", "notCovered": [{"what": "x", "reason": "y"}],
            "cases": [{"id": "CASE-01", "title": "可用", "priority": "P0", "category": "render",
                       "steps": [{"action": "goto", "value": "/"}],
                       "assert": {"type": "visible", "anchorId": "anchor-home-1"}}]}
    (src / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (src / ".aat/plan.lock.json").write_text(json.dumps({
        "schemaVersion": 1, "hash": _assets_plan_hash(plan), "cases": 1,
        "lockedAt": "2026-12-16T20:00:00+08:00"}) + "\n", encoding="utf-8")
    (src / ".aat/decisions/scope-x.json").write_text(json.dumps({
        "kind": "scope", "decisionId": "scope-x", "payload": {"url": "http://h/"}, "rationale": "r"}) + "\n",
        encoding="utf-8")
    (src / ".aat/config.json").write_text(json.dumps({
        "runner": {"kind": "pytest"}, "browser": {"driver": "pytest"}}) + "\n", encoding="utf-8")
    (src / ".aat/facts/home.json").write_text(json.dumps(_prov_facts(), ensure_ascii=False) + "\n", encoding="utf-8")
    exp = export_asset(src, "bundle.assets", now=None)
    proj = root / "proj"
    proj.mkdir()
    imp = import_asset(proj, src / "bundle.assets", now=None)
    (proj / "tests").mkdir()
    return proj, exp, imp


class ProvenanceRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, root, **flags):
        (Path(root) / "tests").mkdir(exist_ok=True)
        seen = {}

        def capture(cmd, **kwargs):
            seen["cmd"] = cmd
            return _fake_pytest([{"nodeid": "tests/test_x.py::test_case_01_ok", "outcome": "passed",
                                  "duration": 0.1}], 0)(cmd, **kwargs)

        with patch("aatpy.cli.commands.run.subprocess.run", side_effect=capture):
            r = run_cmd.run(_ctx(root, **flags))
        res = _results(root)
        return r, res, seen

    def test_fresh_run_writes_provenance_fresh(self):
        r, res, seen = self._run(self.root)
        self.assertEqual(r["exitCode"], 0)
        self.assertEqual(res["provenance"], {"mode": "fresh", "assetDigest": None,
                                             "importedAt": None, "freshReconPages": []})
        self.assertEqual(res["runId"], r["data"]["runId"])

    def test_from_assets_run_writes_digest_and_imported_at(self):
        proj, exp, imp = _make_asset_import_project(self.root)
        r, res, _ = self._run(proj)
        self.assertEqual(r["exitCode"], 0)
        prov = res["provenance"]
        self.assertEqual(prov["mode"], "from-assets")
        self.assertEqual(prov["assetDigest"], exp["assetDigest"])
        self.assertEqual(prov["importedAt"], imp["importedAt"])
        self.assertEqual(prov["freshReconPages"], [])
        self.assertNotIn("assetDir", prov)

    def test_mixed_run_reports_new_and_changed_pages_sorted(self):
        proj, exp, _ = _make_asset_import_project(self.root)
        # 新页 + 改页（home locator 变化）→ freshReconPages 升序 [home, new]
        (proj / ".aat/facts/home.json").write_text(json.dumps(
            _prov_facts(locator="getByRole('button', { name: '新增', exact: true })"), ensure_ascii=False) + "\n",
            encoding="utf-8")
        (proj / ".aat/facts/new.json").write_text(json.dumps(_prov_facts("new"), ensure_ascii=False) + "\n",
                                                  encoding="utf-8")
        r, res, _ = self._run(proj)
        self.assertEqual(r["exitCode"], 0)
        prov = res["provenance"]
        self.assertEqual(prov["mode"], "mixed")
        self.assertEqual(prov["freshReconPages"], ["home", "new"])
        self.assertEqual(prov["assetDigest"], exp["assetDigest"])

    def test_new_page_only_is_mixed(self):
        proj, _, _ = _make_asset_import_project(self.root)
        (proj / ".aat/facts/new.json").write_text(json.dumps(_prov_facts("new"), ensure_ascii=False) + "\n",
                                                  encoding="utf-8")
        _, res, _ = self._run(proj)
        self.assertEqual(res["provenance"]["mode"], "mixed")
        self.assertEqual(res["provenance"]["freshReconPages"], ["new"])

    def test_smoke_and_no_log_still_write_provenance(self):
        proj, exp, _ = _make_asset_import_project(self.root)
        r, res, seen = self._run(proj, smoke=True, **{"no-log": True})
        self.assertEqual(r["exitCode"], 0)
        self.assertEqual(res["provenance"]["mode"], "from-assets")
        self.assertIn("-m", seen["cmd"])
        self.assertIn("smoke", seen["cmd"])
        self.assertFalse((proj / ".aat/logs").exists(), "--no-log 不写日志")
        self.assertEqual(res["provenance"]["assetDigest"], exp["assetDigest"])

    def test_corrupt_meta_and_digest_mismatch_block_before_run(self):
        proj, exp, _ = _make_asset_import_project(self.root)
        meta_path = proj / ".aat/assets-meta.json"
        good = meta_path.read_text(encoding="utf-8")
        meta_path.write_text("{bad", encoding="utf-8")
        with self.assertRaises(AatError) as caught:
            self._run(proj)
        self.assertEqual(caught.exception.code, "content.asset-invalid")
        self.assertFalse((proj / ".aat/runs").exists(), "provenance 失败不写结果")
        # session 与 meta digest 不一致
        meta_path.write_text(good, encoding="utf-8")
        sj_path = proj / ".aat/session.json"
        sj = json.loads(sj_path.read_text(encoding="utf-8")) if sj_path.exists() else {}
        sj["assetSource"] = {"assetDir": "bundle.assets", "assetDigest": "sha256:" + "0" * 64,
                             "importedAt": "2026-12-16T20:00:00+08:00", "pages": ["home"]}
        sj_path.write_text(json.dumps(sj, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(AatError) as caught:
            self._run(proj)
        self.assertEqual(caught.exception.code, "content.asset-digest-mismatch")

    def test_collect_error_results_carry_provenance(self):
        proj, exp, _ = _make_asset_import_project(self.root)
        def fake(cmd, **kwargs):
            return _Proc(5, "no tests collected")
        with patch("aatpy.cli.commands.run.subprocess.run", side_effect=fake):
            with self.assertRaises(AatError) as caught:
                run_cmd.run(_ctx(proj))
        self.assertEqual(caught.exception.code, "content.run-failed")
        res = _results(proj)
        self.assertEqual(res["provenance"]["mode"], "from-assets")
        self.assertEqual(res["provenance"]["assetDigest"], exp["assetDigest"])
        self.assertIn("collectError", res)

    def test_old_results_without_provenance_untouched_and_not_added(self):
        """旧 results 没有 provenance：不因 run 代码改变；compute_provenance 对无资产为 fresh。"""
        self.assertEqual(compute_provenance(self.root),
                         {"mode": "fresh", "assetDigest": None, "importedAt": None, "freshReconPages": []})
        old = {"schemaVersion": 1, "runId": "OLD", "cases": []}
        p = self.root / ".aat/runs/OLD/results.json"
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps(old), encoding="utf-8")
        self._run(self.root)
        self.assertEqual(json.loads(p.read_text(encoding="utf-8")), old, "旧 results 不被改写")




class NodeProvenanceTest(unittest.TestCase):
    """O2：Node 执行器也写 provenance，且与 pytest 同键序（summary → provenance → cases）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _node_run(self, root):
        (Path(root) / "tests").mkdir(exist_ok=True)
        doc = {"schemaVersion": 1, "runId": "NODE-RUN", "startedAt": "2026-12-16T20:00:00+08:00",
               "durationMs": 5, "fingerprint": {"runner": "playwright-node", "os": "mac"},
               "evidence": {"enabled": False, "source": "runner"},
               "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0},
               "cases": [{"id": "CASE-01", "title": "t", "status": "passed"}]}
        with patch("aatpy.core.node_runner.run_node", return_value=(doc, 0)) as fake:
            r = run_cmd.run({"root": Path(root), "flags": {}, "sub": None,
                             "positional": ["run"], "command": "run"})
        self.assertEqual(fake.call_count, 1)
        return r, _results(root)

    def test_node_fresh_provenance_key_order(self):
        root = self.root / "fresh"
        (root / ".aat").mkdir(parents=True)
        (root / ".aat" / "config.json").write_text(json.dumps({
            "runner": {"kind": "playwright-node"}, "browser": {"driver": "cli"}}), encoding="utf-8")
        r, res = self._node_run(root)
        self.assertEqual(r["data"]["runner"], "playwright-node")
        self.assertEqual(res["provenance"], {"mode": "fresh", "assetDigest": None,
                                             "importedAt": None, "freshReconPages": []})
        keys = list(res)
        self.assertEqual(keys.index("provenance"), keys.index("summary") + 1, "Node provenance 在 summary 后")
        self.assertLess(keys.index("provenance"), keys.index("cases"), "Node provenance 在 cases 前（与 pytest 同键序）")

    def test_node_from_assets_provenance(self):
        proj, exp, imp = _make_asset_import_project(self.root / "node")
        cfg_p = proj / ".aat" / "config.json"
        cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
        cfg["runner"] = {"kind": "playwright-node"}
        cfg["browser"] = {"driver": "cli"}
        cfg_p.write_text(json.dumps(cfg), encoding="utf-8")
        r, res = self._node_run(proj)
        prov = res["provenance"]
        self.assertEqual(prov["mode"], "from-assets")
        self.assertEqual(prov["assetDigest"], exp["assetDigest"])
        self.assertEqual(prov["importedAt"], imp["importedAt"])
        self.assertEqual(prov["freshReconPages"], [])
        keys = list(res)
        self.assertLess(keys.index("summary"), keys.index("provenance"))
        self.assertLess(keys.index("provenance"), keys.index("cases"))


if __name__ == "__main__":
    unittest.main()


# ================================================================ ATO-2026-006：N7-A 新 run 标签写前清洗


class PytestShotLabelScrubTest(unittest.TestCase):
    """pytest 新 run：results.shotIndex[].label 写前清洗；源 shots/index.jsonl 保持 raw。"""

    RUN_ID = "20261214-020000-lab1"

    def test_pytest_results_labels_clean_source_index_raw(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            rd = root / ".aat" / "runs" / self.RUN_ID
            (rd / "shots").mkdir(parents=True)
            dirty = [
                {"schemaVersion": 1, "caseId": "CASE-01", "step": 1,
                 "label": "完成：fill 010400", "file": "CASE-01-01-001.png"},
                {"schemaVersion": 1, "caseId": "CASE-01", "step": 2,
                 "label": "完成：goto https://alice:secret@h/p?token=TOK&phone=13800138000",
                 "file": "CASE-01-02-001.png"},
                {"schemaVersion": 1, "caseId": "CASE-01", "step": 3,
                 "label": "完成：waitForResponse **/api/order?token=RELTOK77",
                 "file": "CASE-01-03-001.png"},
            ]
            src_idx = rd / "shots" / "index.jsonl"
            src_text = "\n".join(json.dumps(x, ensure_ascii=False) for x in dirty) + "\n"
            src_idx.write_text(src_text, encoding="utf-8")
            png = rd / "shots" / "CASE-01-01-001.png"
            png.write_bytes(b"\x89PNG\r\n\x1a\nRAW-PNG")
            tests = [{"nodeid": "tests/test_x.py::test_case_01_ok", "outcome": "passed", "duration": 0.1}]
            with patch.object(run_cmd, "_run_id", return_value=self.RUN_ID), \
                    patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 0)):
                result = run_cmd.run(_ctx(root))
            self.assertEqual(result["exitCode"], 0)
            doc = json.loads((rd / "results.json").read_text(encoding="utf-8"))
            labels = [s["label"] for s in doc["cases"][0]["shotIndex"]]
            self.assertEqual(labels, [
                "完成：fill ***",
                "完成：goto https://h/p?token=***&phone=13800138000",
                "完成：waitForResponse **/api/order?token=***",
            ])
            for bad in ("010400", "alice", "secret@h", "TOK", "RELTOK77"):
                self.assertNotIn(bad, json.dumps(doc, ensure_ascii=False))
            self.assertIn("phone=13800138000", json.dumps(doc, ensure_ascii=False))
            self.assertEqual(src_idx.read_text(encoding="utf-8"), src_text, "源 index 保持 raw")
            self.assertEqual(png.read_bytes(), b"\x89PNG\r\n\x1a\nRAW-PNG")
            self.assertNotIn("完成：", json.dumps(result, ensure_ascii=False))


class NodeShotLabelScrubTest(unittest.TestCase):
    """Node 新 run：走同一 `_scrub_run_doc`；source index/raw 不改。"""

    RUN_ID = "20261214-020000-lab2"

    def test_node_results_labels_clean_source_index_raw(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            aat = root / ".aat"
            aat.mkdir(parents=True, exist_ok=True)
            (aat / "config.json").write_text(json.dumps({
                "runner": {"kind": "playwright-node"}, "browser": {"driver": "cli"}}), encoding="utf-8")
            rd = aat / "runs" / self.RUN_ID
            (rd / "shots").mkdir(parents=True)
            src_idx = rd / "shots" / "index.jsonl"
            src_text = (json.dumps({"schemaVersion": 1, "caseId": "CASE-01", "step": 1,
                                    "label": "完成：fill 010400", "file": "CASE-01-01-001.png"},
                                   ensure_ascii=False) + "\n")
            src_idx.write_text(src_text, encoding="utf-8")
            fake = {
                "schemaVersion": 1, "runId": self.RUN_ID, "startedAt": "2026-12-14T10:00:00+08:00",
                "durationMs": 1, "command": {"kind": "playwright-node", "argv": []},
                "fingerprint": {"runner": "playwright-node", "python": "3.12.14"},
                "evidence": {"enabled": True, "source": "runner"},
                "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
                "cases": [{"id": "CASE-01", "title": "t", "status": "passed", "durationMs": 1,
                           "artifacts": {"shots": [f".aat/runs/{self.RUN_ID}/shots/CASE-01-01-001.png"]},
                           "shotIndex": [
                               {"step": 1, "label": "完成：fill 010400", "file": "CASE-01-01-001.png"},
                               {"step": 2, "label": "完成：goto https://alice:secret@h/p?token=TOK&phone=13800138000",
                                "file": "CASE-01-02-001.png"},
                               {"step": 3, "label": "完成：press S3cr3tKey", "file": "CASE-01-03-001.png"},
                           ]}],
            }
            with patch.object(run_cmd, "_run_id", return_value=self.RUN_ID), \
                    patch("aatpy.core.node_runner.run_node", return_value=(dict(fake), 0)):
                result = run_cmd.run(_ctx(root, driver="node"))
            self.assertEqual(result["exitCode"], 0)
            self.assertEqual(result["data"]["runner"], "playwright-node")
            doc = json.loads((rd / "results.json").read_text(encoding="utf-8"))
            labels = [s["label"] for s in doc["cases"][0]["shotIndex"]]
            self.assertEqual(labels, ["完成：fill ***",
                                      "完成：goto https://h/p?token=***&phone=13800138000",
                                      "完成：press ***"])
            for bad in ("010400", "alice", "secret@h", "TOK", "S3cr3tKey"):
                self.assertNotIn(bad, json.dumps(doc, ensure_ascii=False))
            self.assertEqual(src_idx.read_text(encoding="utf-8"), src_text, "Node 源 index 保持 raw")
            self.assertNotIn("完成：", json.dumps(result, ensure_ascii=False))


class HeadedPytestCommandTest(unittest.TestCase):
    """O5：runner.kind=pytest 下 --headed / runner.options.headed / smoke 透传且非 headed 不变。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".aat").mkdir(parents=True)
        (self.root / ".aat" / "config.json").write_text(json.dumps({
            "runner": {"kind": "pytest", "options": {"headed": True}},
            "browser": {"driver": "pytest"}}), encoding="utf-8")
        (self.root / "tests").mkdir()
        self.report = [{"nodeid": "tests/test_x.py::test_case_01_ok", "outcome": "passed",
                        "duration": 0.1}]

    def tearDown(self):
        self.tmp.cleanup()

    def _capture(self, flags):
        seen = []

        def fake(cmd, **kwargs):
            seen.append(list(cmd))
            arg = next(a for a in cmd if a.startswith("--json-report-file="))
            Path(arg.split("=", 1)[1]).write_text(json.dumps({"tests": self.report}), encoding="utf-8")
            return _Proc(0)

        with patch.object(run_cmd.subprocess, "run", side_effect=fake):
            run_cmd.run({"root": self.root, "flags": flags, "sub": None, "positional": [],
                         "command": "run"})
        return seen[-1]

    def test_headed_flag_and_default_byte_identical_prefix(self):
        cfg = self.root / ".aat" / "config.json"
        cfg.write_text(json.dumps({"runner": {"kind": "pytest"}, "browser": {"driver": "pytest"}}),
                       encoding="utf-8")
        base = self._capture({"no-ask": True, "run": "R-H"})
        headed = self._capture({"headed": True, "run": "R-H"})
        self.assertNotIn("--headed", base)
        self.assertEqual(headed, base + ["--headed"], "headed 只在末尾追加，其余命令逐元素不变")

    def test_runner_options_headed_and_no_ask_precedence(self):
        headed = self._capture({})
        self.assertEqual(headed[-1], "--headed", "runner.options.headed=true 生效")
        no_ask = self._capture({"no-ask": True})
        self.assertNotIn("--headed", no_ask, "--no-ask 优先于 options.headed")

    def _scope(self, name, headed, created):
        d = self.root / ".aat" / "decisions"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(json.dumps({
            "schemaVersion": 1, "decisionId": name[:-5], "kind": "scope",
            "createdAt": created, "payload": {"headed": headed}}), encoding="utf-8")

    def test_scope_decision_headed_reaches_run_and_beats_config_and_no_ask(self):
        """#215 P1：run 传 root 读最新 scope；headed 压过 config/--no-ask；--headed 最高。"""
        cfg_path = self.root / ".aat" / "config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["runner"].setdefault("options", {})["headed"] = False
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        self._scope("scope-a.json", True, "2026-12-25T10:00:00+08:00")
        self.assertEqual(self._capture({"no-ask": True})[-1], "--headed",
                         "scope headed:true 被 run 采用（--no-ask 只跳过询问）")
        self._scope("scope-b.json", False, "2026-12-25T10:01:00+08:00")
        self.assertNotIn("--headed", self._capture({"no-ask": True}))
        self.assertEqual(self._capture({"headed": True})[-1], "--headed",
                         "--headed 显式 flag 覆盖 scope headed:false")

    def test_smoke_headed_and_plain(self):
        plain = self._capture({"smoke": True, "no-ask": True,
                               "headed": False})
        self.assertIn("-m", plain)
        self.assertIn("smoke", plain)
        self.assertNotIn("--headed", plain)
        headed = self._capture({"smoke": True, "headed": True})
        self.assertEqual(headed[-1], "--headed")
        self.assertIn("smoke", headed)

    def test_trace_with_headed_at_end(self):
        cmd = self._capture({"headed": True, "trace": "on"})
        self.assertIn("--tracing=on", cmd)
        self.assertEqual(cmd[-1], "--headed")
        self.assertLess(cmd.index("--tracing=on"), len(cmd) - 1)

    def test_workers_still_pytest_usage_error(self):
        with self.assertRaises(AatError) as caught:
            run_cmd.run({"root": self.root, "flags": {"workers": "2"}, "sub": None,
                         "positional": [], "command": "run"})
        self.assertEqual(caught.exception.code, "usage.bad-value")


class ShotMetaPassThroughTest(unittest.TestCase):
    """v0.9.18 / #184 R2-2：run._evidence 透传新 shot 字段；旧行不变。"""

    def test_evidence_passes_new_shot_fields(self):
        with tempfile.TemporaryDirectory() as d:
            run_dir = Path(d) / ".aat" / "runs" / "R"
            (run_dir / "shots").mkdir(parents=True)
            rows = [
                {"schemaVersion": 2, "caseId": "CASE-01", "step": 1, "label": "a",
                 "file": "CASE-01-01-001.png", "ts": "t", "url": "http://x",
                 "title": "t", "textLength": 0, "visibleElements": 0,
                 "blank": True, "warnings": ["shot-blank"]},
                {"schemaVersion": 1, "caseId": "CASE-01", "step": 2, "label": "b",
                 "file": "CASE-01-02-002.png", "ts": "t"},
            ]
            (run_dir / "shots" / "index.jsonl").write_text(
                "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            ev = run_cmd._evidence(run_dir)
            shots = ev["byCase"]["CASE-01"]["shots"]
            for key in ("url", "title", "textLength", "visibleElements", "blank", "warnings"):
                self.assertEqual(shots[0][key], rows[0][key])
            self.assertEqual(set(shots[1]), {"step", "label", "file", "schemaVersion"})


class ScratchNewFieldsTest(unittest.TestCase):
    def test_scrub_error_detail_calllog_and_shot_url_title(self):
        doc = {"cases": [{
            "error": {"message": "boom", "detail": "detail TOPSECRET x",
                      "callLog": ["  - wait TOPSECRET", "plain"]},
            "shotIndex": [{"label": "l", "url": "http://x?token=TOPSECRET",
                           "title": "TOPSECRET title", "blank": True}],
        }]}
        out = run_cmd._scrub_run_doc(doc, ["TOPSECRET"])
        err = out["cases"][0]["error"]
        self.assertNotIn("TOPSECRET", err["detail"])
        self.assertTrue(all("TOPSECRET" not in line for line in err["callLog"]))
        self.assertEqual(err["callLog"][1], "plain")
        shot = out["cases"][0]["shotIndex"][0]
        self.assertNotIn("TOPSECRET", shot["url"])
        self.assertNotIn("TOPSECRET", shot["title"])
        self.assertIs(shot["blank"], True)


class SafeDeleteHintTest(unittest.TestCase):
    """v0.9.19 / #189 P0-1：run 命中 safe-delete/teardown 失败 → hints + data.hints + render 提示。"""

    def _doc(self):
        cases = []
        for i in range(1, 5):
            cases.append({"id": f"CASE-{i:02d}", "title": "t", "status": "failed",
                          "error": {"message": "SAFE_DELETE_BULK_CONFIRM_REQUIRED 批量删除被拦",
                                    "stackFirstLine": "", "signature": ""}})
        for i in range(5, 8):
            cases.append({"id": f"CASE-{i:02d}", "title": "t", "status": "failed",
                          "error": {"message": 'Tearing down "context" exceeded the test timeout',
                                    "stackFirstLine": "", "signature": ""}})
        for i in range(8, 14):
            cases.append({"id": f"CASE-{i:02d}", "title": "t", "status": "failed",
                          "error": {"message": "expect(locator).toHaveText() failed " + str(i),
                                    "stackFirstLine": "", "signature": ""}})
        return {"cases": cases}

    def test_hint_for_bulk_confirm_and_teardown(self):
        from aatpy.core.triage import safe_delete_hint
        hint = safe_delete_hint(self._doc())
        self.assertEqual(hint["code"], "safe-delete-fix")
        self.assertEqual(hint["cases"], [f"CASE-{i:02d}" for i in range(1, 8)])
        for token in ("runner.options", "tracing", "off", "workers", "1", "gen", "run"):
            self.assertIn(token, hint["message"])

    def test_hint_only_for_matching_cases(self):
        from aatpy.core.triage import safe_delete_hint
        self.assertIsNone(safe_delete_hint(self._doc() | {"cases": [
            {"id": "CASE-01", "status": "failed",
             "error": {"message": "expect(locator).toHaveText() failed"}}]}))
        passed = {"id": "CASE-02", "status": "passed",
                  "error": {"message": "SAFE_DELETE_BULK_CONFIRM_REQUIRED"}}
        self.assertIsNone(safe_delete_hint({"cases": [passed]}))
        detail = {"cases": [{"id": "CASE-03", "status": "failed",
                             "error": {"message": "boom", "detail": 'Tearing down "context" exceeded'}}]}
        self.assertEqual(safe_delete_hint(detail)["cases"], ["CASE-03"])

    def test_run_render_and_data_hint_only_on_hit(self):
        from aatpy.core.triage import safe_delete_hint  # noqa: F401（同包可导入）
        tests = [
            {"nodeid": "tests/test_x.py::test_case_05_fail", "outcome": "failed", "duration": 0.1,
             "call": {"longrepr": "Error: SAFE_DELETE_BULK_CONFIRM_REQUIRED 批量删除被拦"}},
            {"nodeid": "tests/test_x.py::test_case_09_fail", "outcome": "failed", "duration": 0.1,
             "call": {"longrepr": 'Tearing down "context" exceeded the test timeout of 30000ms.'}},
        ]
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 1)):
                r = run_cmd.run(_ctx(d, run="R-hit"))
            doc = json.loads((Path(d) / ".aat/runs/R-hit/results.json").read_text(encoding="utf-8"))
            self.assertEqual(r["exitCode"], 1)
            self.assertEqual(doc["hints"][0]["cases"], ["CASE-05", "CASE-09"])
            self.assertEqual(r["data"]["hints"], doc["hints"])
            text = run_cmd.render(r["data"])
            self.assertIn("提示：", text)
            self.assertIn("tracing", text)
            self.assertIn("aatpy gen", text)

        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            old_dir = Path(d) / ".aat/runs/R-old"
            old_dir.mkdir(parents=True)
            old_text = '{"schemaVersion":1,"cases":[{"id":"CASE-01","status":"failed"}]}'
            (old_dir / "results.json").write_text(old_text, encoding="utf-8")
            tests = [{"nodeid": "tests/test_x.py::test_case_01_fail", "outcome": "failed",
                      "duration": 0.1, "call": {"longrepr": "assert 1 == 2"}}]
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 1)):
                r2 = run_cmd.run(_ctx(d, run="R-nohit"))
            doc2 = json.loads((Path(d) / ".aat/runs/R-nohit/results.json").read_text(encoding="utf-8"))
            self.assertNotIn("hints", doc2)
            self.assertNotIn("hints", r2["data"])
            self.assertNotIn("提示：", run_cmd.render(r2["data"]))
            self.assertEqual(run_cmd.render(r2["data"]),
                             "跑完 1 条：0 通过 / 1 失败 / 0 跳过\n"
                             "结果：.aat/runs/R-nohit/results.json\n"
                             "下一步：aatpy triage（或先看 results.json 的 error）")
            self.assertEqual((old_dir / "results.json").read_text(encoding="utf-8"), old_text,
                             "旧 results 不迁移")


FRESH_PLAN = {
    "schemaVersion": 1, "feature": "新鲜度",
    "notCovered": [{"what": "x", "reason": "y"}],
    "cases": [{
        "id": "CASE-01", "title": "首页可用", "priority": "P0", "category": "render",
        "steps": [{"action": "goto", "value": "/"}],
        "assert": {"type": "url", "pattern": "**/"},
    }],
}


class RunFreshnessTest(unittest.TestCase):
    """#215 2b：run 开跑前校验 lock 与 .aat/gen.json；失败不建 run 目录、不启动执行器。"""

    def _write_project(self, root, runner="pytest"):
        root = Path(root)
        (root / "tests").mkdir(exist_ok=True)
        aat = root / ".aat"
        aat.mkdir(parents=True, exist_ok=True)
        (aat / "config.json").write_text(json.dumps({
            "runner": {"kind": runner},
            "browser": {"driver": "pytest" if runner == "pytest" else "cli"},
        }), encoding="utf-8")
        (root / "plan.json").write_text(json.dumps(FRESH_PLAN, ensure_ascii=False), encoding="utf-8")
        self._write_lock(root, FRESH_PLAN)
        return root

    def _write_lock(self, root, plan):
        (Path(root) / ".aat" / "plan.lock.json").write_text(
            json.dumps({"schemaVersion": 1, "hash": plan_hash(plan)}, ensure_ascii=False),
            encoding="utf-8")

    def _gen(self, root):
        return gen_cmd.run({"root": Path(root), "flags": {}, "sub": None})

    def test_lock_hash_mismatch_blocks_pytest_node_and_smoke(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._write_project(d)
            self._gen(root)
            old_spec = next((root / "tests").glob("test_*.py"))
            self.assertTrue(old_spec.is_file())
            changed = json.loads(json.dumps(FRESH_PLAN))
            changed["cases"][0]["title"] = "plan 改了没重新 lock"
            (root / "plan.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
            for flags in ({"smoke": True}, {"smoke": True, "driver": "node"}):
                with patch.object(run_cmd.subprocess, "run", side_effect=AssertionError("不该执行")), \
                        patch("aatpy.core.node_runner.run_node", side_effect=AssertionError("不该执行")):
                    with self.assertRaises(AatError) as caught:
                        run_cmd.run(_ctx(root, **flags))
                self.assertEqual(caught.exception.code, "content.plan-changed")
                self.assertEqual(caught.exception.exit_code, 1)
                self.assertIn("重新 aatpy plan lock", caught.exception.fix)
                self.assertIn("aatpy gen", caught.exception.fix)
                self.assertTrue(old_spec.is_file())
                self.assertFalse((root / ".aat" / "runs").exists(),
                                 "lock 失配不得建 run 目录 / 写 results")

    def test_manifest_hand_edit_or_missing_blocks_then_gen_restores_run(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._write_project(d)
            self._gen(root)
            manifest = json.loads((root / ".aat" / "gen.json").read_text(encoding="utf-8"))
            spec_rel = next(f["path"] for f in manifest["files"] if f["path"].startswith("tests/"))
            spec = root / spec_rel
            original = spec.read_text(encoding="utf-8")
            spec.write_text(original + "\n# 手改\n", encoding="utf-8")
            with patch.object(run_cmd.subprocess, "run", side_effect=AssertionError("不该执行")):
                with self.assertRaises(AatError) as caught:
                    run_cmd.run(_ctx(root, smoke=True))
            self.assertEqual(caught.exception.code, "content.not-generated")
            self.assertEqual(caught.exception.fix, "重跑 aatpy gen")
            self.assertIn(spec_rel, caught.exception.message)
            self.assertFalse((root / ".aat" / "runs").exists())

            spec.unlink()
            with patch.object(run_cmd.subprocess, "run", side_effect=AssertionError("不该执行")):
                with self.assertRaises(AatError) as caught2:
                    run_cmd.run(_ctx(root))
            self.assertEqual(caught2.exception.code, "content.not-generated")
            self.assertEqual(caught2.exception.fix, "重跑 aatpy gen")
            self.assertIn("缺失", caught2.exception.message)
            self.assertFalse((root / ".aat" / "runs").exists())

            self._gen(root)
            tests = [{"nodeid": "tests/test_新鲜度.py::test_case_01_首页可用",
                      "outcome": "passed", "duration": 0.1}]
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 0)):
                r = run_cmd.run(_ctx(root))
            self.assertEqual(r["exitCode"], 0)
            self.assertEqual(_results(root)["summary"]["passed"], 1)

    def test_plan_relocked_without_regen_is_not_generated(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._write_project(d)
            self._gen(root)
            changed = json.loads(json.dumps(FRESH_PLAN))
            changed["cases"][0]["title"] = "改了 plan 只重新 lock"
            (root / "plan.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
            self._write_lock(root, changed)
            with patch.object(run_cmd.subprocess, "run", side_effect=AssertionError("不该执行")):
                with self.assertRaises(AatError) as caught:
                    run_cmd.run(_ctx(root, smoke=True))
            self.assertEqual(caught.exception.code, "content.not-generated")
            self.assertEqual(caught.exception.fix, "重跑 aatpy gen")
            self.assertIn("gen.planHash", caught.exception.message)
            self.assertFalse((root / ".aat" / "runs").exists())

    def test_old_manifest_without_plan_hash_still_runs(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._write_project(d)
            self._gen(root)
            manifest_path = root / ".aat" / "gen.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest.pop("planHash", None)
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            changed = json.loads(json.dumps(FRESH_PLAN))
            changed["cases"][0]["title"] = "旧清单没有 planHash，不因 plan 变拒跑"
            (root / "plan.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
            self._write_lock(root, changed)
            tests = [{"nodeid": "tests/test_新鲜度.py::test_case_01_首页可用",
                      "outcome": "passed", "duration": 0.1}]
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 0)):
                r = run_cmd.run(_ctx(root))
            self.assertEqual(r["exitCode"], 0)

    def test_missing_lock_keeps_legacy_behavior(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._write_project(d)
            self._gen(root)
            (root / ".aat" / "plan.lock.json").unlink()
            tests = [{"nodeid": "tests/test_新鲜度.py::test_case_01_首页可用",
                      "outcome": "passed", "duration": 0.1}]
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 0)):
                r = run_cmd.run(_ctx(root))
            self.assertEqual(r["exitCode"], 0, "lock 缺失保持旧行为（gen.json 仍校验）")

    def test_no_lock_or_manifest_still_runs_legacy_fixture(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            tests = [{"nodeid": "tests/test_x.py::test_case_01_ok",
                      "outcome": "passed", "duration": 0.1}]
            with patch.object(run_cmd.subprocess, "run", side_effect=_fake_pytest(tests, 0)):
                r = run_cmd.run(_ctx(d))
            self.assertEqual(r["exitCode"], 0)

    def test_stale_hand_edited_old_file_blocks_run(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._write_project(d)
            self._gen(root)
            old_spec = next((root / "tests").glob("test_*.py"))
            old_spec.write_text(old_spec.read_text(encoding="utf-8") + "\n# 手改旧 spec\n",
                                encoding="utf-8")
            plan_b = json.loads(json.dumps(FRESH_PLAN))
            plan_b["feature"] = "另一版"
            (root / "plan.json").write_text(json.dumps(plan_b, ensure_ascii=False), encoding="utf-8")
            self._write_lock(root, plan_b)
            self._gen(root)
            self.assertTrue(old_spec.is_file())
            with patch.object(run_cmd.subprocess, "run", side_effect=AssertionError("不该执行")):
                with self.assertRaises(AatError) as caught:
                    run_cmd.run(_ctx(root, smoke=True))
            self.assertEqual(caught.exception.code, "content.not-generated")
            self.assertIn("旧生成物", caught.exception.message)
            self.assertIn("aatpy gen", caught.exception.fix)
            self.assertFalse((root / ".aat" / "runs").exists())

    def test_plan_json_unreadable_fails_closed_when_lock_or_manifest_exists(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._write_project(d)
            self._gen(root)
            (root / "plan.json").write_text("{bad", encoding="utf-8")
            with patch.object(run_cmd.subprocess, "run", side_effect=AssertionError("不该执行")):
                with self.assertRaises(AatError) as caught:
                    run_cmd.run(_ctx(root))
            self.assertEqual(caught.exception.code, "content.plan-changed")
            self.assertIn("plan.json", caught.exception.message)
            self.assertFalse((root / ".aat" / "runs").exists())

            (root / ".aat" / "plan.lock.json").unlink()
            with patch.object(run_cmd.subprocess, "run", side_effect=AssertionError("不该执行")):
                with self.assertRaises(AatError) as caught2:
                    run_cmd.run(_ctx(root, smoke=True))
            self.assertEqual(caught2.exception.code, "content.not-generated")
            self.assertIn("planHash", caught2.exception.message)
            self.assertFalse((root / ".aat" / "runs").exists())
