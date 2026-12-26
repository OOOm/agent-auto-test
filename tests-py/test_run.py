"""run 命令：Node 执行器的结果归一、脱敏、证据与新鲜度（标准库 unittest）。"""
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


def _ctx(root, **flags):
    return {"root": Path(root), "flags": flags, "sub": None, "positional": [], "command": "run"}


def _fake_node_result(passed=1, failed=0):
    """伪造 node_runner.run_node 的归一结果；只给 run 命令写 results 所需字段。"""
    return {"schemaVersion": 1, "runId": "NODE-FAKE", "startedAt": "2026-12-16T20:00:00+08:00",
            "durationMs": 1, "command": {"kind": "playwright-node", "argv": []},
            "fingerprint": {"runner": "playwright-node"},
            "evidence": {"enabled": False, "source": "runner"},
            "summary": {"total": passed + failed, "passed": passed, "failed": failed,
                        "skipped": 0, "flaky": 0},
            "cases": ([{"id": "CASE-01", "title": "t", "status": "passed", "durationMs": 1,
                        "retries": 0}] if passed else [])}


def _results(root):
    return json.loads(next((Path(root) / ".aat" / "runs").glob("*/results.json")).read_text(encoding="utf-8"))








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
            }), encoding="utf-8")
            with self.assertRaises(AatError) as caught:
                run_cmd.run({"root": root, "flags": {}, "sub": None,
                             "positional": [], "command": "run"})
            e = caught.exception
            self.assertEqual((e.code, e.exit_code), ("env.site-unreachable", 3))
            for bad in ("alice", "secret", "TOK", "secret@fake.example"):
                self.assertNotIn(bad, e.message)
            self.assertIn("https://fake.example/?token=***&phone=13800138000", e.message)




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

    def _write_project(self, root):
        root = Path(root)
        (root / "tests").mkdir(exist_ok=True)
        aat = root / ".aat"
        aat.mkdir(parents=True, exist_ok=True)
        (aat / "config.json").write_text(json.dumps({
            "runner": {"kind": "playwright-node"},
            "browser": {"driver": "cli"},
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

    def _run_fake_node(self, root, **flags):
        with patch("aatpy.core.node_runner.run_node", return_value=(_fake_node_result(), 0)):
            return run_cmd.run(_ctx(root, **flags))

    def test_lock_hash_mismatch_blocks_node_and_smoke(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._write_project(d)
            self._gen(root)
            old_spec = next((root / "tests").glob("*.spec.ts"))
            self.assertTrue(old_spec.is_file())
            changed = json.loads(json.dumps(FRESH_PLAN))
            changed["cases"][0]["title"] = "plan 改了没重新 lock"
            (root / "plan.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
            for flags in ({"smoke": True}, {"smoke": True}):
                with patch("aatpy.core.node_runner.run_node", side_effect=AssertionError("不该执行")):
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
            spec.write_text(original + "\n// 手改\n", encoding="utf-8")
            with patch("aatpy.core.node_runner.run_node", side_effect=AssertionError("不该执行")):
                with self.assertRaises(AatError) as caught:
                    run_cmd.run(_ctx(root, smoke=True))
            self.assertEqual(caught.exception.code, "content.not-generated")
            self.assertEqual(caught.exception.fix, "重跑 aatpy gen")
            self.assertIn(spec_rel, caught.exception.message)
            self.assertFalse((root / ".aat" / "runs").exists())

            spec.unlink()
            with patch("aatpy.core.node_runner.run_node", side_effect=AssertionError("不该执行")):
                with self.assertRaises(AatError) as caught2:
                    run_cmd.run(_ctx(root))
            self.assertEqual(caught2.exception.code, "content.not-generated")
            self.assertEqual(caught2.exception.fix, "重跑 aatpy gen")
            self.assertIn("缺失", caught2.exception.message)
            self.assertFalse((root / ".aat" / "runs").exists())

            self._gen(root)
            r = self._run_fake_node(root)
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
            with patch("aatpy.core.node_runner.run_node", side_effect=AssertionError("不该执行")):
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
            r = self._run_fake_node(root)
            self.assertEqual(r["exitCode"], 0)

    def test_missing_lock_keeps_legacy_behavior(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._write_project(d)
            self._gen(root)
            (root / ".aat" / "plan.lock.json").unlink()
            r = self._run_fake_node(root)
            self.assertEqual(r["exitCode"], 0, "lock 缺失保持旧行为（gen.json 仍校验）")

    def test_no_lock_or_manifest_still_runs_legacy_fixture(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            r = self._run_fake_node(d)
            self.assertEqual(r["exitCode"], 0)

    def test_stale_hand_edited_old_file_blocks_run(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._write_project(d)
            self._gen(root)
            old_spec = next((root / "tests").glob("*.spec.ts"))
            old_spec.write_text(old_spec.read_text(encoding="utf-8") + "\n// 手改旧 spec\n",
                                encoding="utf-8")
            plan_b = json.loads(json.dumps(FRESH_PLAN))
            plan_b["feature"] = "另一版"
            (root / "plan.json").write_text(json.dumps(plan_b, ensure_ascii=False), encoding="utf-8")
            self._write_lock(root, plan_b)
            self._gen(root)
            self.assertTrue(old_spec.is_file())
            with patch("aatpy.core.node_runner.run_node", side_effect=AssertionError("不该执行")):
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
            with patch("aatpy.core.node_runner.run_node", side_effect=AssertionError("不该执行")):
                with self.assertRaises(AatError) as caught:
                    run_cmd.run(_ctx(root))
            self.assertEqual(caught.exception.code, "content.plan-changed")
            self.assertIn("plan.json", caught.exception.message)
            self.assertFalse((root / ".aat" / "runs").exists())

            (root / ".aat" / "plan.lock.json").unlink()
            with patch("aatpy.core.node_runner.run_node", side_effect=AssertionError("不该执行")):
                with self.assertRaises(AatError) as caught2:
                    run_cmd.run(_ctx(root, smoke=True))
            self.assertEqual(caught2.exception.code, "content.not-generated")
            self.assertIn("planHash", caught2.exception.message)
            self.assertFalse((root / ".aat" / "runs").exists())
