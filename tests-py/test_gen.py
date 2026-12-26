"""gen / verify（标准库 unittest）。"""
import copy
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from aatpy.cli.commands import gen as gen_cmd
from aatpy.cli.commands import verify as verify_cmd
from aatpy.cli.main import main
from aatpy.core.errors import AatError
from aatpy.core.gen import UnsupportedAssert, write_files, sha256, plan_hash

FACTS = [{
    "page": "index", "url": "http://x/index.html",
    "anchors": [
        {"id": "anchor-1", "locator": "getByRole('button', { name: '登录' })", "role": "button", "name": "登录", "stability": "high"},
        {"id": "anchor-2", "locator": "getByLabel('用户名')", "stability": "high"},
        {"id": "anchor-3", "locator": "locator('#submit')", "stability": "high"},
    ],
}]

PLAN = {
    "schemaVersion": 1, "feature": "登录与任务列表",
    "notCovered": [{"what": "x", "reason": "y"}],
    "cases": [{
        "id": "CASE-01", "title": "登录页可用", "priority": "P0", "page": "index",
        "steps": [{"action": "click", "anchorId": "anchor-1"}],
        "assert": {"type": "text", "anchorId": "anchor-2", "expected": "用户名"},
    }],
}


def make_project(root: Path, plan: dict, facts=FACTS) -> None:
    """造一个已 lock 的最小工程（gen 只认 plan + facts + plan.lock.json）。"""
    (root / ".aat" / "facts").mkdir(parents=True, exist_ok=True)
    (root / ".aat" / "facts" / "index.json").write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    (root / ".aat" / "plan.lock.json").write_text(
        json.dumps({"schemaVersion": 1, "hash": plan_hash(plan)}, ensure_ascii=False), encoding="utf-8")


def gen_ctx(root):
    return {"root": Path(root), "flags": {}, "sub": None, "positional": ["gen"], "command": "gen"}












class DryRunTest(unittest.TestCase):
    """P1-3：--dry-run 只算清单与 hash，不写生成物、不动 manifest。"""

    def snapshot(self, root: Path) -> list[str]:
        return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, PLAN)
            before = self.snapshot(root)
            ctx = gen_ctx(root)
            ctx["flags"] = {"dry-run": True}
            result = gen_cmd.run(ctx)

            self.assertEqual(self.snapshot(root), before, "dry-run 之后目录文件列表必须一模一样")
            self.assertTrue(result["data"]["dryRun"])
            self.assertEqual([w["path"] for w in result["data"]["written"]],
                             ["tests/登录与任务列表.spec.ts", "support/evidence.ts", "playwright.config.ts"])
            self.assertTrue(all(w["sha256"].startswith("sha256:") for w in result["data"]["written"]),
                            "dry-run 也要给出每个文件的 hash")
            self.assertFalse((root / "tests").exists())
            self.assertFalse((root / "support").exists())
            self.assertFalse((root / ".aat" / "gen.json").exists())

    def test_dry_run_keeps_manifest_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, PLAN)
            manifest = root / ".aat" / "gen.json"
            sentinel = '{"schemaVersion": 1, "files": [], "note": "dry-run 不许动我"}\n'
            manifest.write_text(sentinel, encoding="utf-8")
            before = self.snapshot(root)

            ctx = gen_ctx(root)
            ctx["flags"] = {"dry-run": True}
            gen_cmd.run(ctx)

            self.assertEqual(manifest.read_text(encoding="utf-8"), sentinel)
            self.assertEqual(self.snapshot(root), before)

    def test_real_run_still_writes_files_and_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, PLAN)
            result = gen_cmd.run(gen_ctx(root))

            self.assertFalse(result["data"]["dryRun"])
            self.assertTrue((root / "tests" / "登录与任务列表.spec.ts").exists())
            manifest = json.loads((root / ".aat" / "gen.json").read_text(encoding="utf-8"))
            self.assertEqual([f["path"] for f in manifest["files"]],
                             ["tests/登录与任务列表.spec.ts", "support/evidence.ts", "playwright.config.ts"])

            again = gen_cmd.run(gen_ctx(root))
            self.assertEqual(again["data"]["written"], [], "第二次生成应全部跳过（幂等）")
            self.assertEqual({s["reason"] for s in again["data"]["skipped"]}, {"已存在且内容一致"})


class StaleCleanupTest(unittest.TestCase):
    """#215 2a：gen 清理上版清单里已不在本次 files 的 tests/、support/ 生成物。"""

    def lock(self, root, plan):
        (root / ".aat" / "plan.lock.json").write_text(
            json.dumps({"schemaVersion": 1, "hash": plan_hash(plan)}, ensure_ascii=False),
            encoding="utf-8")

    def regen(self, root, plan):
        (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        self.lock(root, plan)
        return gen_cmd.run(gen_ctx(root))

    def test_gen_removes_unmodified_old_files(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, PLAN)
            gen_cmd.run(gen_ctx(root))
            old_spec = root / "tests" / "登录与任务列表.spec.ts"
            self.assertTrue(old_spec.is_file())

            plan_b = copy.deepcopy(PLAN)
            plan_b["feature"] = "订单列表"
            r = self.regen(root, plan_b)

            self.assertEqual(r["data"]["removed"], ["tests/登录与任务列表.spec.ts"])
            self.assertFalse(old_spec.exists())
            self.assertEqual([p.name for p in (root / "tests").iterdir()], ["订单列表.spec.ts"])
            self.assertTrue((root / "tests" / "订单列表.spec.ts").is_file())
            manifest = json.loads((root / ".aat" / "gen.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["planHash"], plan_hash(plan_b))
            self.assertNotIn("stale", manifest)
            self.assertIn("清理 1 个旧生成物", gen_cmd.render(r["data"]))

    def test_hand_edited_old_file_is_kept_warned_and_verify_flags_it(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, PLAN)
            gen_cmd.run(gen_ctx(root))
            old_spec = root / "tests" / "登录与任务列表.spec.ts"
            original_sha = sha256(old_spec.read_text(encoding="utf-8"))
            old_spec.write_text(old_spec.read_text(encoding="utf-8") + "\n# 手改旧 spec\n",
                                encoding="utf-8")

            plan_b = copy.deepcopy(PLAN)
            plan_b["feature"] = "订单列表"
            (root / "plan.json").write_text(json.dumps(plan_b, ensure_ascii=False), encoding="utf-8")
            self.lock(root, plan_b)
            err = io.StringIO()
            with redirect_stderr(err):
                r = gen_cmd.run(gen_ctx(root))

            self.assertTrue(old_spec.is_file(), "手改过的旧生成物不得删除")
            self.assertIn("# 手改旧 spec", old_spec.read_text(encoding="utf-8"))
            self.assertNotIn("tests/登录与任务列表.spec.ts", r["data"]["removed"])
            self.assertIn("旧生成物已不在本次清单里", err.getvalue())
            warn = [w for w in r["data"]["warnings"] if w["code"] == "stale-hand-edited"]
            self.assertEqual(warn[0]["paths"], ["tests/登录与任务列表.spec.ts"])
            manifest = json.loads((root / ".aat" / "gen.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["stale"],
                             [{"path": "tests/登录与任务列表.spec.ts", "sha256": original_sha}])

            v = verify_cmd.run({"root": root, "flags": {}, "sub": None})
            self.assertEqual(v["exitCode"], 1)
            hits = [x for x in v["data"]["violations"] if x["rule"] == "gen.hand-edited"]
            self.assertEqual([x["file"] for x in hits], ["tests/登录与任务列表.spec.ts"])

            # 再 gen 一次也不能把这条 stale 记录静默丢掉
            err2 = io.StringIO()
            with redirect_stderr(err2):
                r2 = gen_cmd.run(gen_ctx(root))
            self.assertTrue(old_spec.is_file())
            self.assertIn("旧生成物已不在本次清单里", err2.getvalue())
            self.assertEqual({w["code"] for w in r2["data"]["warnings"]}, {"stale-hand-edited"})
            manifest2 = json.loads((root / ".aat" / "gen.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest2["stale"],
                             [{"path": "tests/登录与任务列表.spec.ts", "sha256": original_sha}])

    def test_dry_run_predicts_cleanup_without_deleting(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, PLAN)
            gen_cmd.run(gen_ctx(root))
            old_spec = root / "tests" / "登录与任务列表.spec.ts"
            manifest_path = root / ".aat" / "gen.json"
            sentinel = manifest_path.read_text(encoding="utf-8")

            plan_b = copy.deepcopy(PLAN)
            plan_b["feature"] = "订单列表"
            (root / "plan.json").write_text(json.dumps(plan_b, ensure_ascii=False), encoding="utf-8")
            self.lock(root, plan_b)
            ctx = gen_ctx(root)
            ctx["flags"] = {"dry-run": True}
            r = gen_cmd.run(ctx)

            self.assertEqual(r["data"]["removed"], [])
            self.assertEqual(r["data"]["wouldRemove"], ["tests/登录与任务列表.spec.ts"])
            self.assertTrue(old_spec.is_file())
            self.assertEqual(manifest_path.read_text(encoding="utf-8"), sentinel)
            self.assertFalse((root / "tests" / "订单列表.spec.ts").exists())
            self.assertIn("将清理 1 个旧生成物", gen_cmd.render(r["data"]))

            r2 = gen_cmd.run(ctx)
            self.assertEqual(r2["data"]["wouldRemove"], r["data"]["wouldRemove"],
                             "dry-run 的清理预测应可重复")

    def test_cleanup_only_touches_tests_and_support(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, PLAN)
            old_entries = []
            for rel, body in (("tests/old.py", "old-test\n"),
                              ("support/nested/old.py", "old-support\n"),
                              ("playwright.config.ts", "old-config\n"),
                              ("notes/keep.txt", "keep\n")):
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body, encoding="utf-8")
                old_entries.append({"path": rel, "sha256": sha256(body)})
            (root / ".aat" / "gen.json").write_text(
                json.dumps({"schemaVersion": 1, "files": old_entries}), encoding="utf-8")

            r = gen_cmd.run(gen_ctx(root))

            self.assertEqual(r["data"]["removed"], ["support/nested/old.py", "tests/old.py"])
            self.assertFalse((root / "tests" / "old.py").exists())
            self.assertFalse((root / "support" / "nested").exists(), "清理后留下的空子目录应删除")
            self.assertTrue((root / "playwright.config.ts").is_file(), "tests/support 之外不得删除")
            self.assertIn("由 aatpy gen 生成", (root / "playwright.config.ts").read_text(encoding="utf-8"),
                          "生成的 playwright.config.ts 会被刷新，但清理流程不会删除它")
            self.assertTrue((root / "notes" / "keep.txt").is_file())




class AssetMetaGenTest(unittest.TestCase):
    """#146：gen 对 .aat/assets-meta.json 的绑定校验（已有页失配拦、新页 fresh 允许、旧会话不变）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.plan = json.loads(json.dumps(PLAN))
        self.facts = json.loads(json.dumps(FACTS))

    def tearDown(self):
        self.tmp.cleanup()

    def bind(self, root=None, plan=None, facts=None):
        from aatpy.core.assets import export_asset
        import shutil
        root = Path(root or self.root)
        plan = plan if plan is not None else self.plan
        facts = facts if facts is not None else self.facts
        facts = [{**f, "schemaVersion": 1, "page": f.get("page", "index")} for f in facts]
        (root / ".aat" / "decisions").mkdir(parents=True, exist_ok=True)
        (root / ".aat" / "facts").mkdir(parents=True, exist_ok=True)
        (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False) + "\n", encoding="utf-8")
        (root / ".aat" / "plan.lock.json").write_text(json.dumps({
            "schemaVersion": 1, "hash": plan_hash(plan), "cases": len(plan["cases"]),
            "lockedAt": "2026-12-16T20:00:00+08:00"}) + "\n", encoding="utf-8")
        (root / ".aat/decisions/scope-x.json").write_text(json.dumps({
            "kind": "scope", "decisionId": "scope-x", "payload": {"url": "http://x/"}, "rationale": "r"}) + "\n",
            encoding="utf-8")
        for f in facts:
            (root / ".aat/facts" / f"{f['page']}.json").write_text(
                json.dumps(f, ensure_ascii=False) + "\n", encoding="utf-8")
        res = export_asset(root, "bound.assets")
        meta = json.loads((root / "bound.assets" / "_meta.json").read_text(encoding="utf-8"))
        meta["importedAt"] = "2026-12-16T20:00:00+08:00"
        meta["assetDir"] = "bound.assets"
        (root / ".aat" / "assets-meta.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
        shutil.rmtree(root / "bound.assets")
        return res["assetDigest"]

    def test_clean_meta_gen_passes(self):
        self.bind()
        r = gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(r["exitCode"], 0)
        self.assertTrue((self.root / "tests").is_dir())

    def test_changed_existing_page_blocks_before_writes(self):
        self.bind()
        changed = json.loads(json.dumps(self.facts))
        for f in changed:
            f["schemaVersion"] = 1
        changed[0]["anchors"][0]["locator"] = "getByRole('button', { name: '改了' })"
        (self.root / ".aat/facts/index.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(AatError) as caught:
            gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(caught.exception.code, "content.asset-anchor-mismatch")
        self.assertIn("page=index", caught.exception.message)
        self.assertIn("不自动重绑", caught.exception.fix)
        self.assertFalse((self.root / "tests").exists(), "失配不得写生成物")

    def test_missing_existing_page_blocks(self):
        self.bind()
        (self.root / ".aat/facts/index.json").unlink()
        with self.assertRaises(AatError) as caught:
            gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(caught.exception.code, "content.asset-anchor-mismatch")
        self.assertIn("page=index", caught.exception.message)

    def test_new_page_is_allowed_fresh(self):
        self.bind()
        new_facts = {"schemaVersion": 1, "page": "new", "url": "http://x/new",
                     "anchors": [{"id": "anchor-new-1", "locator": "getByLabel('新页')"}]}
        (self.root / ".aat/facts/new.json").write_text(json.dumps(new_facts, ensure_ascii=False), encoding="utf-8")
        r = gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(r["exitCode"], 0, "不在 meta 的新页允许 fresh")

    def test_old_session_without_meta_unchanged(self):
        make_project(self.root, self.plan, self.facts)
        changed = json.loads(json.dumps(self.facts))
        changed[0]["anchors"][0]["locator"] = "getByRole('button', { name: '旧会话改锚点' })"
        (self.root / ".aat/facts/index.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
        r = gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(r["exitCode"], 0, "旧会话无 assets-meta.json 行为不变")

    def test_bad_meta_json_is_content_invalid(self):
        self.bind()
        (self.root / ".aat/assets-meta.json").write_text("{bad", encoding="utf-8")
        with self.assertRaises(AatError) as caught:
            gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(caught.exception.code, "content.asset-invalid")

    def test_filtered_facts_anchor_digest_binds_kept_anchors(self):
        from aatpy.core.assets import export_asset
        self.plan = {"schemaVersion": 1, "feature": "过滤", "notCovered": [{"what": "x", "reason": "y"}],
                     "cases": [{"id": "CASE-01", "title": "可用", "priority": "P0", "category": "render",
                                "steps": [{"action": "goto", "value": "/"}],
                                "assert": {"type": "visible", "anchorId": "anchor-1"}}]}
        self.facts = new_facts = [{"schemaVersion": 1, "page": "index", "url": "http://x/index.html",
                                   "anchors": [{"id": "anchor-1", "locator": "getByRole('button', { name: '登录' })"}]}]
        self.bind()
        r = gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(r["exitCode"], 0)
        # 改被保留锚点 → 拦（meta 按过滤后 facts 计算）
        changed = json.loads(json.dumps(new_facts))
        changed[0]["anchors"][0]["locator"] = "getByRole('button', { name: '注册' })"
        (self.root / ".aat/facts/index.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(AatError) as caught:
            gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(caught.exception.code, "content.asset-anchor-mismatch")

    def test_lock_guard_still_applies_with_meta(self):
        self.bind()
        plan = json.loads(json.dumps(self.plan))
        plan["feature"] = "改了 plan 没 lock"
        (self.root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(AatError) as caught:
            gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(caught.exception.code, "content.plan-changed")

    # ---- #168 C2：index inputs sha 与 .aat/assets-meta.json sources 不一致 → 非阻断 warning ----

    def write_sources_index(self, inputs, raw=None):
        d = self.root / ".aat" / "sources"
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.json").write_text(
            raw if raw is not None else json.dumps({
                "schemaVersion": 1, "generatedAt": "2026-12-17T00:00:00Z",
                "inputs": inputs, "skipped": [], "warnings": []}, ensure_ascii=False) + "\n",
            encoding="utf-8")

    @staticmethod
    def input_entry(path="cases/订单.xlsx", sha="abc123"):
        return {"path": path, "bytes": 3, "sha256": sha, "kind": "cases"}

    def test_gen_warns_sources_stale_against_assets_meta(self):
        self.write_sources_index([self.input_entry()])
        self.bind()
        self.write_sources_index([self.input_entry(sha="def456")])
        err = io.StringIO()
        with redirect_stderr(err):
            r = gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(r["exitCode"], 0, "C2 非阻断：照常生成")
        self.assertTrue((self.root / "tests").is_dir(), "照常写生成物")
        self.assertIn("资产/plan 可能过期", err.getvalue())
        self.assertIn("重新导出资产", err.getvalue())
        self.assertIn("cases/订单.xlsx", err.getvalue())
        warnings = r["data"]["warnings"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["code"], "sources-stale")
        self.assertEqual(warnings[0]["paths"], ["cases/订单.xlsx"])
        self.assertIn("sources/index.json", warnings[0]["message"])
        text = gen_cmd.render(r["data"])
        self.assertIn("警告：", text)
        self.assertIn("cases/订单.xlsx", text)
        # 改 path（增删项）：旧 path + 新 path 都算不一致，升序
        self.write_sources_index([self.input_entry(path="cases/other.xlsx")])
        err2 = io.StringIO()
        with redirect_stderr(err2):
            r2 = gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(r2["exitCode"], 0)
        self.assertIn("资产/plan 可能过期", err2.getvalue())
        self.assertEqual(r2["data"]["warnings"][0]["paths"],
                         ["cases/other.xlsx", "cases/订单.xlsx"])

    def test_gen_no_source_warning_when_unchanged_or_no_meta(self):
        self.write_sources_index([self.input_entry()])
        self.bind()
        err = io.StringIO()
        with redirect_stderr(err):
            r = gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(r["exitCode"], 0)
        self.assertNotIn("warnings", r["data"], "干净会话 JSON 无 warnings 键")
        self.assertNotIn("资产/plan 可能过期", err.getvalue())
        # 无 assets-meta（fresh 会话）→ 不比较、不提示
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, self.plan, self.facts)
            (root / ".aat" / "sources").mkdir(parents=True)
            (root / ".aat" / "sources" / "index.json").write_text(json.dumps({
                "schemaVersion": 1, "inputs": [self.input_entry(sha="changed")]}), encoding="utf-8")
            r = gen_cmd.run(gen_ctx(root))
            self.assertEqual(r["exitCode"], 0)
            self.assertNotIn("warnings", r["data"])

    def test_gen_source_warning_skips_missing_or_bad_index(self):
        self.write_sources_index([self.input_entry()])
        self.bind()
        idx = self.root / ".aat" / "sources" / "index.json"
        idx.unlink()
        err = io.StringIO()
        with redirect_stderr(err):
            r = gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(r["exitCode"], 0, "meta.sources 非空但 index 缺失 → 静默、照常 gen")
        self.assertNotIn("warnings", r["data"])
        self.assertNotIn("资产/plan 可能过期", err.getvalue())
        for raw in ("{bad", json.dumps({"schemaVersion": 1, "inputs": "nope"})):
            with self.subTest(raw=raw):
                idx.write_text(raw, encoding="utf-8")
                err = io.StringIO()
                with redirect_stderr(err):
                    r = gen_cmd.run(gen_ctx(self.root))
                self.assertEqual(r["exitCode"], 0)
                self.assertNotIn("warnings", r["data"])
                self.assertNotIn("资产/plan 可能过期", err.getvalue())

    def test_gen_source_warning_dry_run(self):
        self.write_sources_index([self.input_entry()])
        self.bind()
        self.write_sources_index([self.input_entry(sha="def456")])
        ctx = gen_ctx(self.root)
        ctx["flags"] = {"dry-run": True}
        err = io.StringIO()
        with redirect_stderr(err):
            r = gen_cmd.run(ctx)
        self.assertEqual(r["exitCode"], 0)
        self.assertTrue(r["data"]["dryRun"])
        self.assertEqual(r["data"]["warnings"][0]["code"], "sources-stale")
        self.assertIn("资产/plan 可能过期", err.getvalue())
        self.assertFalse((self.root / "tests").exists(), "dry-run 不写盘")
        self.assertFalse((self.root / ".aat/gen.json").exists())

    def test_gen_source_warning_with_missing_excel_file_is_quiet(self):
        # 源 Excel 不在本机（资产导入/换机器），但 index 与 meta.sources 同值 → 不读文件、不误报
        self.write_sources_index([self.input_entry(path="cases/不存在的源.xlsx")])
        self.assertFalse((self.root / "cases" / "不存在的源.xlsx").exists())
        self.bind()
        err = io.StringIO()
        with redirect_stderr(err):
            r = gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(r["exitCode"], 0)
        self.assertNotIn("warnings", r["data"])
        self.assertNotIn("资产/plan 可能过期", err.getvalue())

    def test_existing_asset_error_takes_precedence_over_source_warning(self):
        self.write_sources_index([self.input_entry()])
        self.bind()
        self.write_sources_index([self.input_entry(sha="def456")])
        facts_path = self.root / ".aat/facts/index.json"
        facts_doc = json.loads(facts_path.read_text(encoding="utf-8"))
        first = facts_doc[0] if isinstance(facts_doc, list) else facts_doc
        first["anchors"][0]["locator"] = "getByRole('button', { name: '改了' })"
        facts_path.write_text(json.dumps(facts_doc, ensure_ascii=False), encoding="utf-8")
        err = io.StringIO()
        with redirect_stderr(err):
            with self.assertRaises(AatError) as caught:
                gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(caught.exception.code, "content.asset-anchor-mismatch")
        self.assertNotIn("资产/plan 可能过期", err.getvalue(), "先抛错时不走到 warning")


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


class GenAnchorStaleTest(unittest.TestCase):
    """#168 A：gen 的 content.anchor-stale（写生成物前拦；--dry-run 同样）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        make_project(self.root, PLAN, FACTS)
        self.write_lock()

    def tearDown(self):
        self.tmp.cleanup()

    def write_lock(self, plan=None, facts=None):
        from aatpy.core.plan import anchor_snapshot
        plan = plan if plan is not None else PLAN
        facts = facts if facts is not None else FACTS
        snap = anchor_snapshot(plan, facts)
        doc = {"schemaVersion": 1, "hash": plan_hash(plan), "cases": len(plan["cases"]),
               "lockedAt": "2026-12-17T12:00:00+08:00"}
        if snap:
            doc.update(snap)
        (self.root / ".aat/plan.lock.json").write_text(json.dumps(doc, ensure_ascii=False),
                                                       encoding="utf-8")

    def change_facts(self, locator="getByRole('button', { name: '改了' })"):
        facts = json.loads(json.dumps(FACTS))
        facts[0]["anchors"][0]["locator"] = locator
        (self.root / ".aat/facts/index.json").write_text(
            json.dumps(facts, ensure_ascii=False), encoding="utf-8")

    def test_gen_anchor_stale_blocks_before_writes(self):
        self.change_facts()
        with self.assertRaises(AatError) as caught:
            gen_cmd.run(gen_ctx(self.root))
        e = caught.exception
        self.assertEqual(e.code, "content.anchor-stale")
        self.assertEqual(e.exit_code, 1)
        self.assertIn("锁定 sha256:", e.message)
        self.assertIn("当前 sha256:", e.message)
        self.assertIn("2 个被引用锚点", e.message)
        self.assertIn("plan lock", e.fix)
        self.assertIn("不写生成物", e.fix)
        self.assertFalse((self.root / "tests").exists(), "stale 不得写生成物")
        self.assertFalse((self.root / ".aat/gen.json").exists(), "stale 不得写 gen.json")

    def test_gen_anchor_stale_dry_run_also_blocks(self):
        self.change_facts()
        ctx = gen_ctx(self.root)
        ctx["flags"] = {"dry-run": True}
        with self.assertRaises(AatError) as caught:
            gen_cmd.run(ctx)
        self.assertEqual(caught.exception.code, "content.anchor-stale")
        self.assertFalse((self.root / "tests").exists())
        self.assertFalse((self.root / ".aat/gen.json").exists())

    def test_gen_plan_changed_takes_precedence_over_anchor_stale(self):
        plan = json.loads(json.dumps(PLAN))
        plan["feature"] = "改了 plan 没 lock"
        (self.root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        self.change_facts()
        with self.assertRaises(AatError) as caught:
            gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(caught.exception.code, "content.plan-changed")

    def test_gen_old_lock_without_anchor_fields_still_generates(self):
        # 用一份 lint 干净的 plan，便于走真正的 plan lock 重新绑定
        clean = json.loads(json.dumps(PLAN))
        clean["notCovered"] = [{"what": "search paging boundary validation permission flow",
                                "reason": "本轮不测"}]
        clean["cases"][0]["category"] = "render"
        (self.root / "plan.json").write_text(json.dumps(clean, ensure_ascii=False), encoding="utf-8")
        # 旧 lock 只有 hash（无 anchorDigest/anchorCount）→ 改 locator 仍是旧行为
        (self.root / ".aat/plan.lock.json").write_text(
            json.dumps({"schemaVersion": 1, "hash": plan_hash(clean)}), encoding="utf-8")
        self.change_facts()
        r = gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(r["exitCode"], 0, "旧 lock 无锚点字段 → 跳过 stale 检查")
        self.assertTrue((self.root / "tests").is_dir())
        # 重新 plan lock（绑定当前 facts）后再改 locator → 才拦
        (self.root / ".aat/decisions").mkdir(parents=True, exist_ok=True)
        (self.root / ".aat/decisions/scope-x.json").write_text(
            json.dumps({"kind": "scope", "decisionId": "scope-x",
                        "payload": {"url": "http://x/"}, "rationale": "r"}), encoding="utf-8")
        from aatpy.cli.commands import plan as plan_cmd
        locked = plan_cmd.run({"root": self.root, "sub": "lock", "flags": {}, "positional": []})
        self.assertTrue(locked["data"].get("locked"), locked)
        doc = json.loads((self.root / ".aat/plan.lock.json").read_text(encoding="utf-8"))
        self.assertIn("anchorDigest", doc)
        self.change_facts("getByRole('button', { name: '又改了' })")
        shutil.rmtree(self.root / "tests")
        with self.assertRaises(AatError) as caught:
            gen_cmd.run(gen_ctx(self.root))
        self.assertEqual(caught.exception.code, "content.anchor-stale")
        self.assertFalse((self.root / "tests").exists())

    def test_gen_anchor_stale_cli_error_json(self):
        self.change_facts()
        rc, out, err = run_main(["gen", "--cwd", str(self.root), "--json"])
        self.assertEqual(rc, 1, err)
        payload = json.loads(out)
        self.assertEqual(payload["error"]["code"], "content.anchor-stale")
        self.assertEqual(payload["exitCode"], 1)
        self.assertIn("content.anchor-stale", err)
        self.assertFalse((self.root / "tests").exists())

    def test_gen_anchor_stale_blocks_in_node_runner_mode(self):
        """可选：Node 执行器模式同样在写生成物前被 content.anchor-stale 拦（命令级共用检查）。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, PLAN, FACTS)          # 默认 runner.kind = playwright-node
            from aatpy.core.plan import anchor_snapshot
            snap = anchor_snapshot(PLAN, FACTS)
            lock = {"schemaVersion": 1, "hash": plan_hash(PLAN), "cases": 1,
                    "lockedAt": "2026-12-17T12:00:00+08:00", **snap}
            (root / ".aat/plan.lock.json").write_text(json.dumps(lock), encoding="utf-8")
            facts = json.loads(json.dumps(FACTS))
            facts[0]["anchors"][0]["locator"] = "getByRole('button', { name: '改了' })"
            (root / ".aat/facts/index.json").write_text(
                json.dumps(facts, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(AatError) as caught:
                gen_cmd.run(gen_ctx(root))
            self.assertEqual(caught.exception.code, "content.anchor-stale")
            self.assertFalse((root / "tests").exists())
            self.assertFalse((root / ".aat/gen.json").exists())

    def test_gen_anchor_stale_lists_locked_and_current_prefix(self):
        from aatpy.core.plan import _short_digest
        old = json.loads((self.root / ".aat/plan.lock.json").read_text(encoding="utf-8"))["anchorDigest"]
        self.change_facts()
        with self.assertRaises(AatError) as caught:
            gen_cmd.run(gen_ctx(self.root))
        msg = caught.exception.message
        self.assertIn("锁定 " + _short_digest(old), msg)
        self.assertRegex(msg, r"当前 sha256:[0-9a-f]{12}…")
        self.assertIn("2 个被引用锚点", msg)


class FactsAnchorDigestExportTest(unittest.TestCase):
    """#168 B：facts.anchorDigest 与 _meta.pages[].anchorDigest 同算法；export 按 anchors 现算、不信任存储值。"""

    def test_recon_facts_anchor_digest_matches_asset_page_digest(self):
        from aatpy.core.anchors import anchor_digest
        from aatpy.core.assets import export_asset
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            facts = [{"schemaVersion": 1, "page": "index", "url": "http://x/index.html",
                      "anchors": json.loads(json.dumps(FACTS[0]["anchors"])),
                      "collectedAt": "2026-12-17T09:30:12+08:00",
                      "anchorDigest": anchor_digest(FACTS[0]["anchors"])}]
            make_project(root, PLAN, facts)
            # export 的 facts 校验要求每页一个对象（make_project 写的是批量 list）
            (root / ".aat/facts/index.json").write_text(
                json.dumps(facts[0], ensure_ascii=False), encoding="utf-8")
            (root / ".aat/decisions").mkdir(parents=True, exist_ok=True)
            (root / ".aat/decisions/scope-x.json").write_text(json.dumps({
                "kind": "scope", "decisionId": "scope-x",
                "payload": {"url": "http://x/"}, "rationale": "r"}), encoding="utf-8")
            (root / ".aat/plan.lock.json").write_text(json.dumps({
                "schemaVersion": 1, "hash": plan_hash(PLAN), "cases": 1,
                "lockedAt": "2026-12-17T12:00:00+08:00"}), encoding="utf-8")
            export_asset(root, "one.assets")
            meta = json.loads((root / "one.assets" / "_meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["pages"][0]["anchorDigest"], facts[0]["anchorDigest"],
                             "_meta.pages[].anchorDigest == facts.anchorDigest")
            # 改 anchors 的 locator 但不更新存储的 anchorDigest → export 按 anchors 现算（不信任存储值）
            facts[0]["anchors"][0]["locator"] = "getByRole('button', { name: '改了' })"
            (root / ".aat/facts/index.json").write_text(
                json.dumps(facts[0], ensure_ascii=False), encoding="utf-8")
            export_asset(root, "two.assets")
            meta2 = json.loads((root / "two.assets" / "_meta.json").read_text(encoding="utf-8"))
            expected = anchor_digest(facts[0]["anchors"])
            self.assertNotEqual(expected, facts[0]["anchorDigest"], "存储值保持旧摘要")
            self.assertEqual(meta2["pages"][0]["anchorDigest"], expected,
                             "export 按 anchors 现算，不读 facts.anchorDigest")
            self.assertNotEqual(meta2["pages"][0]["anchorDigest"], facts[0]["anchorDigest"])





if __name__ == "__main__":
    unittest.main()




# ---------------- v0.9.19 / #189：Python 渲染 nth / cases[].timeoutMs ----------------







class PreStepsAnchorContractTest(unittest.TestCase):
    """#191 / M2：preSteps 锚点与 steps 同语义（facts 预检 + setup_refs + 错误前缀）。"""

    def _plan(self, **case_extra):
        plan = copy.deepcopy(PLAN)
        plan["cases"][0]["steps"] = [{"action": "goto", "value": "/"}]
        plan["cases"][0]["assert"] = {"type": "url", "pattern": "/"}
        plan["cases"][0].update(case_extra)
        return plan

    def test_presteps_anchor_without_facts_is_facts_missing(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, self._plan(preSteps=[{"action": "click", "anchorId": "a1"}]), facts=[])
            with self.assertRaises(AatError) as caught:
                gen_cmd.run(gen_ctx(root))
            self.assertEqual(caught.exception.code, "content.facts-missing")
            self.assertIn("先跑 aat recon", caught.exception.fix)

    def test_setup_refs_collect_presteps_anchors(self):
        from aatpy.core.setup_refs import _plan_anchor_ids
        plan = self._plan(preSteps=[{"action": "click", "anchorId": "a1"}])
        self.assertEqual(_plan_anchor_ids(plan), {"a1"})
        plan["cases"][0]["steps"].append({"action": "click", "anchorId": "a2"})
        plan["cases"][0]["assert"] = {"type": "visible", "anchorId": "a3"}
        self.assertEqual(_plan_anchor_ids(plan), {"a1", "a2", "a3"})

    def test_step_options_and_nth_errors_have_presteps_prefix(self):
        from aatpy.core import gen_node
        facts = [{"anchors": [{"id": "a1", "locator": "getByRole('button')"}]}]
        for bad_step, token in (
            ({"action": "goto", "value": "/", "waitUntil": "bogus"}, "waitUntil"),
            ({"action": "goto", "value": "/", "timeout": 0}, "timeout"),
            ({"action": "goto", "value": "/", "nth": 2}, "nth"),
        ):
            with self.subTest(token=token):
                plan = self._plan(preSteps=[bad_step])
                with self.assertRaises(gen_node.GenError) as caught:
                    gen_node.plan_files(plan, facts, "// ev")
                self.assertIn("preSteps 第 1 步", str(caught.exception))
                self.assertIn(token, str(caught.exception))


class StorageTraceGuardTest(unittest.TestCase):
    """#191 / M4：含 storage 的 plan 强制关闭 trace，避免 env 值落 trace.zip。"""

    def _storage_plan(self):
        plan = copy.deepcopy(PLAN)
        plan["cases"][0]["steps"] = [{"action": "goto", "value": "/"}]
        plan["cases"][0]["assert"] = {"type": "url", "pattern": "/"}
        plan["cases"][0]["storage"] = {"localStorage": {"k": {"env": "AAT_K"}}}
        return plan

    def test_gen_config_forces_trace_off_for_storage_plan(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_project(root, self._storage_plan())
            cfg = json.loads((root / ".aat/config.json").read_text(encoding="utf-8")) if (root / ".aat/config.json").exists() else {}
            cfg.setdefault("baseUrl", "http://127.0.0.1:4173")
            cfg.setdefault("runner", {})["options"] = {"tracing": "retain-on-failure"}
            (root / ".aat/config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                gen_cmd.run(gen_ctx(root))
            spec = (root / "playwright.config.ts").read_text(encoding="utf-8")
            self.assertIn('trace: "off"', spec)
            self.assertIn("storage", buf.getvalue())

    def test_run_trace_helper_forces_off_only_for_storage_plan(self):
        from aatpy.cli.commands.run import _storage_safe_trace
        self.assertEqual(_storage_safe_trace(self._storage_plan(), "on"), "off")
        self.assertEqual(_storage_safe_trace(self._storage_plan(), "retain-on-failure"), "off")
        self.assertEqual(_storage_safe_trace(self._storage_plan(), "off"), "off")
        self.assertEqual(_storage_safe_trace(PLAN, "on"), "on")
        self.assertIsNone(_storage_safe_trace(PLAN, None))
