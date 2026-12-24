"""#180 R1 ARIA 语义适配层的单元 / 生成 / 离线管线测试。

默认离线；真实 Chromium 矩阵在本机有 node + node_modules/playwright + Chrome 时真跑，
缺环境时 skipTest（CI 可接受）。真实 GWT 站点不在验证范围。
"""
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aatpy.cli.main import main
from aatpy.core import gen, gen_node
from aatpy.core.anchors import COLLECT_JS, anchor_digest, to_anchor
from aatpy.core.aria import ARIA_PRESET_NAMES, aria_init_script
from aatpy.core.config import load_config
from aatpy.core.errors import AatError
from aatpy.core.plan import anchor_snapshot, anchor_stale, plan_hash

ROOT = Path(__file__).resolve().parents[1]
FAKE_CLI = Path(__file__).with_name("fake_cli.py")
ARIA_ON = {"enabled": True, "presets": ["gwt"]}

FACT_ANCHOR = {
    "id": "anchor-index-1",
    "locator": "getByRole('button', { name: '查询', exact: true })",
    "source": "recon", "stability": "high", "semanticSource": "patched",
    "role": "button", "name": "查询", "exact": True, "tag": "div",
    "css": "div",
    "rect": {"x": 1, "y": 2, "w": 3, "h": 4},
}


def project_plan(anchor_id="anchor-index-1"):
    return {
        "schemaVersion": 1, "feature": "GWT 列表", "notCovered": [
            {"what": "search paging boundary validation permission flow 真实老系统回归",
             "reason": "本轮只验证离线 fixture"}
        ],
        "cases": [{
            "id": "CASE-01", "title": "查询按钮可用", "priority": "P0", "category": "render",
            "page": "index",
            "steps": [{"action": "goto", "value": "/"},
                      {"action": "click", "anchorId": anchor_id}],
            "assert": {"type": "visible", "anchorId": anchor_id},
        }],
    }


def run_main(args, cwd):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main([*args, "--cwd", str(cwd)])
    return rc, out.getvalue(), err.getvalue()


def write_project(root: Path, *, runner="pytest", aria=None, anchor=None, locked=True):
    """写一个最小可用工程（facts + plan + config + lock）；返回 (plan, facts)。"""
    root = Path(root)
    (root / ".aat" / "facts").mkdir(parents=True, exist_ok=True)
    a = dict(anchor or FACT_ANCHOR)
    facts = [{"schemaVersion": 1, "page": "index", "url": "http://x/", "anchors": [a]}]
    (root / ".aat" / "facts" / "index.json").write_text(
        json.dumps(facts[0], ensure_ascii=False), encoding="utf-8")
    plan = project_plan(a["id"])
    (root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    browser = {"driver": "cli"}
    if aria is not None:
        browser["aria"] = aria
    (root / ".aat" / "config.json").write_text(
        json.dumps({"browser": browser, "runner": {"kind": runner}}, ensure_ascii=False),
        encoding="utf-8")
    if locked:
        snap = anchor_snapshot(plan, facts)
        (root / ".aat" / "plan.lock.json").write_text(json.dumps({
            "schemaVersion": 1, "hash": plan_hash(plan),
            "lockedAt": "2026-12-17T00:00:00+08:00",
            "anchorDigest": snap["anchorDigest"], "anchorCount": snap["anchorCount"],
            "cases": 1,
        }, ensure_ascii=False), encoding="utf-8")
    return plan, facts


class AriaConfigTest(unittest.TestCase):
    def test_absent_or_null_or_disabled_is_none(self):
        cases = [
            {}, {"browser": {}}, {"browser": {"aria": None}},
            {"browser": {"aria": {"enabled": False}}},
            {"browser": {"aria": {"enabled": False, "presets": ["gwt"]}}},
            {"browser": {"aria": {}}},
        ]
        for cfg in cases:
            with self.subTest(cfg=cfg):
                self.assertIsNone(aria_init_script(cfg))

    def test_valid_gwt_script_preset_before_core_and_dedup(self):
        one = aria_init_script({"browser": {"aria": ARIA_ON}})
        twice = aria_init_script({"browser": {"aria": {"enabled": True,
                                                        "presets": ["gwt", "gwt"]}}})
        self.assertEqual(one, twice)
        self.assertLess(one.index("__aatAriaConfig"), one.index("__aatAriaPatchVersion"))
        for sel in (".gwt-FilterPopupPanel", ".gwt-FilterPopupPanel .gwt-Label",
                    ".gwt-StackPanelItem"):
            self.assertEqual(one.count(f'selector: "{sel}"'), 1, sel)
        self.assertEqual(one.count('role: "listbox"'), 1)
        self.assertEqual(one.count('role: "option"'), 1)
        self.assertEqual(one.count('role: "button"'), 1)
        self.assertIn("data-aat-aria-patched", one)
        self.assertIn("__aatAriaPatchVersion", one)
        self.assertEqual(ARIA_PRESET_NAMES, ("gwt",))

    def test_empty_presets_enables_core_only(self):
        script = aria_init_script({"browser": {"aria": {"enabled": True, "presets": []}}})
        self.assertIsNotNone(script)
        self.assertIn("__aatAriaPatchVersion", script)
        self.assertNotIn(".gwt-FilterPopupPanel", script)
        self.assertNotIn("selector:", script)

    def test_invalid_shapes_raise_content_config_bad(self):
        cases = [
            ({"browser": {"aria": True}}, "browser.aria"),
            ({"browser": {"aria": []}}, "browser.aria"),
            ({"browser": {"aria": "gwt"}}, "browser.aria"),
            ({"browser": {"aria": {"enabled": "true"}}}, "browser.aria.enabled"),
            ({"browser": {"aria": {"enabled": 1}}}, "browser.aria.enabled"),
            ({"browser": {"aria": {"enabled": True, "presets": "gwt"}}}, "browser.aria.presets"),
            ({"browser": {"aria": {"enabled": True, "presets": ["gwt", 1]}}}, "browser.aria.presets"),
            ({"browser": {"aria": {"enabled": True, "presets": ["vue"]}}}, "browser.aria.presets"),
            ({"browser": {"aria": {"enabled": False, "presets": ["vue"]}}}, "browser.aria.presets"),
            ({"browser": {"aria": {"enabled": True, "typo": 1}}}, "browser.aria.typo"),
            ({"browser": {"aria": {"enabled": False, "typo": 1}}}, "browser.aria.typo"),
        ]
        for cfg, field in cases:
            cfg = json.loads(json.dumps(cfg))
            cfg["note"] = "SHOULD_NOT_LEAK"
            with self.subTest(cfg=cfg):
                with self.assertRaises(AatError) as caught:
                    aria_init_script(cfg)
                self.assertEqual(caught.exception.code, "content.config-bad")
                self.assertEqual(caught.exception.exit_code, 1)
                self.assertIn(field, caught.exception.message)
                self.assertNotIn("SHOULD_NOT_LEAK", caught.exception.message)


class AriaCompatTest(unittest.TestCase):
    def test_default_generation_files_unchanged(self):
        for runner in ("pytest", "playwright-node"):
            with self.subTest(runner=runner):
                if runner == "pytest":
                    old = gen.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}])
                    new = gen.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}],
                                         aria_script=None)
                else:
                    old = gen_node.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}], "// ev")
                    new = gen_node.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}], "// ev",
                                              aria_script=None)
                self.assertEqual(old, new)
                paths = [f["path"] for f in new]
                self.assertFalse(any("aria" in p for p in paths), paths)
                joined = "\n".join(f["content"] for f in new)
                self.assertNotIn("support/aria", joined)
                self.assertNotIn("ARIA_SCRIPT", joined)

    def test_to_anchor_without_semantic_has_no_new_key(self):
        anchor = to_anchor({"tag": "div", "role": "button", "text": "查询", "ariaPatched": True},
                           1, "index")
        self.assertNotIn("semanticSource", anchor)
        self.assertEqual(anchor["id"], "anchor-index-1")


class AriaSourceTest(unittest.TestCase):
    def test_gwt_preset_three_rules_and_core_no_site_class(self):
        gwt = (ROOT / "aatpy" / "templates" / "aria" / "presets" / "gwt.js").read_text(encoding="utf-8")
        core = (ROOT / "aatpy" / "templates" / "aria" / "core.js").read_text(encoding="utf-8")
        self.assertEqual(gwt.count("selector:"), 3)
        self.assertEqual(gwt.count("role:"), 3)
        for sel, role in ((".gwt-FilterPopupPanel", "listbox"),
                          (".gwt-FilterPopupPanel .gwt-Label", "option"),
                          (".gwt-StackPanelItem", "button")):
            self.assertIn(f'selector: "{sel}", role: "{role}"', gwt)
        self.assertIn("window.__aatAriaConfig", gwt)
        self.assertNotIn("document", gwt)
        self.assertNotIn("querySelector", gwt)
        for token in ("gwt", "el-", "ant-", "v-"):
            self.assertNotIn(token, core, f"core.js 出现站点类名 token：{token}")

    def test_provenance_note_in_docs14_and_js_headers(self):
        core = (ROOT / "aatpy" / "templates" / "aria" / "core.js").read_text(encoding="utf-8")
        gwt = (ROOT / "aatpy" / "templates" / "aria" / "presets" / "gwt.js").read_text(encoding="utf-8")
        for text in (core, gwt):
            self.assertIn("MIT", text)
            self.assertIn("runtime-aria-patch 2.0.0", text)
            self.assertIn("LICENSE", text)
            self.assertIn("未复制", text)
        docs14 = (ROOT / "docs" / "archive" / "14-ARIA-PATCH-BENCHMARK.md").read_text(encoding="utf-8")
        self.assertIn("clean-room", docs14)
        self.assertIn("aatpy MIT", docs14)
        self.assertIn("没有 LICENSE", docs14)
        self.assertIn("GWT selector", docs14)


class AriaAnchorsTest(unittest.TestCase):
    def test_collect_js_returns_aria_patched_flag(self):
        self.assertIn("ariaPatched: el.hasAttribute('data-aat-aria-patched')", COLLECT_JS)
        self.assertIn("'a[href], button, input, select, textarea, [role], [data-testid], "
                      "h1, h2, h3, table, img[alt]'", COLLECT_JS)
        self.assertNotIn("data-aat-aria-patched']", COLLECT_JS.replace(
            "el.hasAttribute('data-aat-aria-patched')", ""))

    def test_semantic_source_native_patched_only_when_enabled(self):
        patched = to_anchor({"tag": "div", "role": "button", "text": "查询",
                             "ariaPatched": True}, 1, "p", semantic_source=True)
        native = to_anchor({"tag": "button", "role": "button", "text": "保存",
                            "ariaPatched": False}, 2, "p", semantic_source=True)
        self.assertEqual(patched["semanticSource"], "patched")
        self.assertEqual(native["semanticSource"], "native")
        self.assertEqual(list(patched)[:5], ["id", "locator", "source", "stability", "semanticSource"])
        self.assertEqual(patched["locator"], "getByRole('button', { name: '查询', exact: true })")
        bare = to_anchor({"tag": "div", "role": "button", "text": "查询",
                          "ariaPatched": True}, 1, "p")
        self.assertNotIn("semanticSource", bare)
        self.assertEqual(to_anchor({"tag": "div", "role": "button", "text": "查询"}, 1, "p",
                                   semantic_source=True)["semanticSource"], "native")

    def test_anchor_id_and_digest_only_id_locator(self):
        patched = to_anchor({"tag": "div", "role": "button", "text": "查询",
                             "ariaPatched": True}, 1, "p", semantic_source=True)
        bare = to_anchor({"tag": "div", "role": "button", "text": "查询",
                          "ariaPatched": True}, 1, "p")
        self.assertEqual(patched["id"], "anchor-p-1")
        self.assertEqual(anchor_digest([patched]), anchor_digest([bare]))
        changed = dict(patched)
        changed["locator"] = "getByRole('button', { name: '其他', exact: true })"
        self.assertNotEqual(anchor_digest([patched]), anchor_digest([changed]))

    def test_semantic_source_does_not_change_digest_but_locator_does(self):
        patched = to_anchor({"tag": "div", "role": "button", "text": "查询",
                             "ariaPatched": True}, 1, "p", semantic_source=True)
        native = dict(patched, semanticSource="native")
        self.assertEqual(anchor_digest([patched]), anchor_digest([native]))
        moved = dict(patched, locator="getByRole('button', { name: '新名字', exact: true })")
        self.assertNotEqual(anchor_digest([patched]), anchor_digest([moved]))

    def test_anchor_stale_still_detects_patched_locator_change(self):
        plan = project_plan()
        old = dict(FACT_ANCHOR)
        facts = [{"page": "index", "anchors": [old]}]
        snap = anchor_snapshot(plan, facts)
        lock = {"hash": plan_hash(plan), "anchorDigest": snap["anchorDigest"],
                "anchorCount": snap["anchorCount"]}
        self.assertIsNone(anchor_stale(plan, facts, lock))
        self.assertIsNone(anchor_stale(plan, facts, {"hash": plan_hash(plan)}),
                          "旧 lock 缺 anchor 字段应跳过")
        changed = dict(old, locator="getByRole('button', { name: '新查询', exact: true })")
        stale = anchor_stale(plan, facts=[{"page": "index", "anchors": [changed]}], lock=lock)
        self.assertEqual(set(stale), {"lockedDigest", "lockedCount", "anchorDigest", "anchorCount"})
        self.assertEqual(stale["lockedCount"], 1)
        self.assertNotEqual(stale["lockedDigest"], stale["anchorDigest"])


class AriaGenTest(unittest.TestCase):
    SCRIPT = 'var x = "y";\n// 中文注释\n'

    def test_node_aria_ts_and_spec_import_enabled(self):
        files = gen_node.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}], "// ev",
                                    aria_script=self.SCRIPT)
        by_path = {f["path"]: f for f in files}
        self.assertIn("support/aria.ts", by_path)
        self.assertTrue(by_path["support/aria.ts"].get("generated"))
        spec = by_path["tests/gwt-列表.spec.ts"]["content"] if "tests/gwt-列表.spec.ts" in by_path \
            else next(f["content"] for f in files if f["path"].endswith(".spec.ts"))
        self.assertIn("import { test, expect, shot } from '../support/aria';", spec)
        self.assertNotIn("../support/evidence", spec)
        aria = by_path["support/aria.ts"]["content"]
        m = re.search(r"const ARIA_SCRIPT = (.*);\n", aria)
        self.assertIsNotNone(m, aria)
        self.assertEqual(json.loads(m.group(1)), self.SCRIPT)
        self.assertIn("page.addInitScript({ content: ARIA_SCRIPT })", aria)
        self.assertIn("auto: true", aria)
        self.assertIn("export const test = base.extend<{ ariaPatch: void }>", aria)
        self.assertIn("from './evidence'", aria)

    def test_node_aria_composes_with_auth_state(self):
        files = gen_node.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}], "// ev",
                                    auth_state=True, aria_script=self.SCRIPT)
        by_path = {f["path"]: f for f in files}
        self.assertIn("support/auth.ts", by_path)
        self.assertEqual(by_path["support/auth.ts"]["content"], gen_node.AUTH_TS)
        spec = next(f["content"] for f in files if f["path"].endswith(".spec.ts"))
        self.assertIn("from '../support/aria'", spec)
        aria = by_path["support/aria.ts"]["content"]
        self.assertIn("from './auth'", aria)
        self.assertNotIn("from './evidence'", aria)

    def test_node_no_aria_files_unchanged(self):
        for auth_state in (False, True):
            with self.subTest(auth_state=auth_state):
                old = gen_node.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}], "// ev",
                                          auth_state=auth_state)
                new = gen_node.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}], "// ev",
                                          auth_state=auth_state, aria_script=None)
                self.assertEqual(old, new)
                self.assertFalse(any(f["path"] == "support/aria.ts" for f in new))
                self.assertNotIn("support/aria", "\n".join(f["content"] for f in new))

    def test_python_aria_py_and_fixture_import_enabled(self):
        files = gen.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}],
                               aria_script=self.SCRIPT)
        by_path = {f["path"]: f for f in files}
        self.assertIn("support/aria.py", by_path)
        self.assertTrue(by_path["support/aria.py"].get("generated"))
        spec = next(f["content"] for f in files if f["path"].startswith("tests/"))
        self.assertIn("from support.aria import aat_aria_patch  # noqa: F401", spec)
        self.assertLess(spec.index("from support.evidence import shot"),
                        spec.index("from support.aria import aat_aria_patch"))
        self.assertLess(spec.index("from support.aria import aat_aria_patch"),
                        spec.index("FEATURE = "))
        self.assertIn("from support.evidence import shot", spec)
        aria = by_path["support/aria.py"]["content"]
        self.assertIn("@pytest.fixture(autouse=True)", aria)
        self.assertIn("def aat_aria_patch(page):", aria)
        self.assertIn("page.add_init_script(script=ARIA_SCRIPT)", aria)
        m = re.search(r"ARIA_SCRIPT = (.*)\n", aria)
        self.assertIsNotNone(m, aria)
        self.assertEqual(json.loads(m.group(1)), self.SCRIPT)
        for f in files:
            if f["path"].endswith(".py"):
                compile(f["content"], f["path"], "exec")

    def test_python_no_aria_files_unchanged(self):
        old = gen.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}])
        new = gen.plan_files(project_plan(), [{"anchors": [FACT_ANCHOR]}], aria_script=None)
        self.assertEqual(old, new)
        self.assertFalse(any(f["path"] == "support/aria.py" for f in new))
        self.assertNotIn("support.aria", "\n".join(f["content"] for f in new))


class FakeCliProject(unittest.TestCase):
    """最小假 CLI 工程（离线 recon 用）。"""

    NODES = [{
        "tag": "div", "id": "", "testid": "", "role": "button", "type": "",
        "nameAttr": "", "ariaLabel": "", "placeholder": "", "label": "",
        "text": "查询", "visible": True, "ariaPatched": True,
        "rect": {"x": 10, "y": 10, "w": 60, "h": 24},
    }]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state_path = self.root / ".fake-cli-state.json"
        self.ledger = self.root / ".fake-cli-argv.jsonl"
        self.write_json(self.state_path, {
            "open": False, "pwd": 0, "keys": 0, "url": "",
            "nodes": self.NODES, "title": "ARIA 页面",
        })
        self.env = patch.dict(os.environ, {
            "AAT_FAKE_CLI_STATE": str(self.state_path),
            "AAT_FAKE_CLI_ARGV": str(self.ledger),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.wrapper = self._wrapper()

    def _wrapper(self):
        if os.name == "nt":
            p = self.root / "fake-cli.cmd"
            p.write_text(f'@"{sys.executable}" "{FAKE_CLI}" %*\r\n', encoding="utf-8")
        else:
            p = self.root / "fake-cli"
            p.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} "
                         f"{shlex.quote(str(FAKE_CLI))} \"$@\"\n", encoding="utf-8")
            p.chmod(0o755)
        return p

    def write_json(self, path, doc):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def read_json(self, path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def configure(self, *, runner="pytest", aria=None, driver="cli", auth_state=None):
        browser = {"driver": driver, "cli": str(self.wrapper)}
        if aria is not None:
            browser["aria"] = aria
        if auth_state:
            browser["authState"] = auth_state
        self.write_json(self.root / ".aat" / "config.json",
                        {"browser": browser, "runner": {"kind": runner}})

    def state(self):
        return self.read_json(self.state_path)

    def patch_state(self, **over):
        doc = self.state()
        doc.update(over)
        self.write_json(self.state_path, doc)

    def calls(self):
        if not self.ledger.exists():
            return []
        return [json.loads(line)["argv"] for line in
                self.ledger.read_text(encoding="utf-8").splitlines() if line.strip()]

    def rest(self):
        return [(argv[1:] if argv and argv[0].startswith("-s=") else argv) for argv in self.calls()]

    def subcommands(self):
        return [argv[0] for argv in self.rest() if argv]

    def run_code_js(self):
        return [argv[1] for argv in self.rest() if argv and argv[0] == "run-code" and len(argv) > 1]

    def write_scope(self):
        d = self.root / ".aat" / "decisions"
        d.mkdir(parents=True, exist_ok=True)
        (d / "scope-x.json").write_text(json.dumps({
            "kind": "scope", "decisionId": "scope-x",
            "payload": {"url": "http://x/", "env": "测试"},
            "rationale": "这一轮只验证查询按钮与列表首屏，写入类操作留到下一轮。",
        }, ensure_ascii=False), encoding="utf-8")


class AriaCompatReconTest(FakeCliProject):
    def test_disabled_recon_no_aria_injection(self):
        self.configure(aria={"enabled": False, "presets": ["gwt"]})
        rc, out, err = run_main(["recon", "--url", "http://fake/#/home", "--name", "off",
                                 "--json"], self.root)
        self.assertEqual(rc, 0, err)
        self.assertFalse(any("addInitScript" in js for js in self.run_code_js()))
        facts_file = self.root / ".aat" / "facts" / "off.json"
        facts = self.read_json(facts_file)
        self.assertTrue(facts["anchors"])
        self.assertFalse(any("semanticSource" in a for a in facts["anchors"]))


ARIA_CLI_JS_RE = re.compile(
    r"addInitScript\(\{ content: (.*) \}\); return true; \}", re.S)


def aria_payload_from_js(js: str):
    m = ARIA_CLI_JS_RE.search(js)
    if not m:
        return None
    return json.loads(m.group(1))


class AriaOfflinePipelineTest(FakeCliProject):
    def _pipeline(self, runner_kind):
        self.configure(runner=runner_kind, aria=ARIA_ON)
        rc, out, err = run_main(["recon", "--url", "http://fake/#/list", "--name", "gwt-list",
                                 "--json"], self.root)
        self.assertEqual(rc, 0, err)
        facts = self.read_json(self.root / ".aat" / "facts" / "gwt-list.json")
        patched = [a for a in facts["anchors"] if a.get("semanticSource") == "patched"]
        self.assertTrue(patched, facts["anchors"])
        anchor_id = patched[0]["id"]
        plan = {
            "schemaVersion": 1, "feature": "gwt 列表", "notCovered": [
                {"what": "search paging boundary validation permission flow 真实站点",
                 "reason": "离线 fixture"}],
            "cases": [{
                "id": "CASE-01", "title": "查询可用", "priority": "P0", "category": "render",
                "page": "gwt-list",
                "steps": [{"action": "goto", "value": "/list"},
                          {"action": "click", "anchorId": anchor_id}],
                "assert": {"type": "visible", "anchorId": anchor_id},
            }],
        }
        (self.root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False),
                                             encoding="utf-8")
        self.write_scope()
        rc, out, err = run_main(["plan", "lint", "--json"], self.root)
        self.assertEqual(rc, 0, out + err)
        rc, out, err = run_main(["plan", "lock", "--json"], self.root)
        self.assertEqual(rc, 0, out + err)
        lock = self.read_json(self.root / ".aat" / "plan.lock.json")
        self.assertTrue(lock["anchorDigest"].startswith("sha256:"))
        self.assertEqual(lock["anchorCount"], 1)
        rc, out, err = run_main(["gen", "--json"], self.root)
        self.assertEqual(rc, 0, out + err)
        expected = aria_init_script(load_config(self.root))
        self.assertIsNotNone(expected)
        if runner_kind == "playwright-node":
            self.assertTrue((self.root / "support" / "aria.ts").is_file())
            spec = next((self.root / "tests").glob("*.spec.ts")).read_text(encoding="utf-8")
            self.assertIn("from '../support/aria'", spec)
            aria = (self.root / "support" / "aria.ts").read_text(encoding="utf-8")
            self.assertIn("export const test = base.extend<{ ariaPatch: void }>", aria)
            self.assertIn("page.addInitScript({ content: ARIA_SCRIPT })", aria)
            self.assertEqual(json.loads(re.search(r"const ARIA_SCRIPT = (.*);\n", aria).group(1)),
                             expected)
        else:
            self.assertTrue((self.root / "support" / "aria.py").is_file())
            spec = next((self.root / "tests").glob("test_*.py")).read_text(encoding="utf-8")
            self.assertIn("from support.aria import aat_aria_patch  # noqa: F401", spec)
            aria = (self.root / "support" / "aria.py").read_text(encoding="utf-8")
            self.assertIn("page.add_init_script(script=ARIA_SCRIPT)", aria)
            self.assertEqual(json.loads(re.search(r"ARIA_SCRIPT = (.*)\n", aria).group(1)), expected)
            compile(spec, "spec.py", "exec")
            compile(aria, "aria.py", "exec")
        rc, out, err = run_main(["verify", "--json"], self.root)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(json.loads(out)["violations"], [])

        if runner_kind == "playwright-node":
            fake = {
                "schemaVersion": 1, "runId": "R-ARIA", "startedAt": "2026-12-17T00:00:00+08:00",
                "durationMs": 1, "command": {"kind": "playwright-node", "argv": []},
                "fingerprint": {"runner": "playwright-node"},
                "evidence": {"enabled": True, "source": "runner"},
                "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
                "cases": [{"id": "CASE-01", "title": "查询可用", "status": "passed",
                           "durationMs": 1, "retries": 0}],
            }
            with patch("aatpy.core.node_runner.run_node", return_value=(dict(fake), 0)):
                rc, out, err = run_main(["run", "--json"], self.root)
        else:
            def fake_run(cmd, **kwargs):
                arg = next(a for a in cmd if a.startswith("--json-report-file="))
                Path(arg.split("=", 1)[1]).write_text(json.dumps({"tests": [{
                    "nodeid": "tests/test_gwt.py::test_case_01_ok",
                    "outcome": "passed", "duration": 0.1}]}), encoding="utf-8")
                class P:
                    returncode = 0
                    stdout = ""
                    stderr = ""
                return P()
            with patch("aatpy.cli.commands.run.subprocess.run", side_effect=fake_run):
                rc, out, err = run_main(["run", "--json"], self.root)
        self.assertEqual(rc, 0, out + err)
        data = json.loads(out)
        self.assertEqual(data["summary"]["passed"], 1)
        run_doc = self.read_json(self.root / data["results"])
        self.assertEqual(run_doc["summary"]["passed"], 1)

    def test_node_stack_offline_pipeline(self):
        self._pipeline("playwright-node")

    def test_pytest_stack_offline_pipeline(self):
        self._pipeline("pytest")


class AriaGenCommandTest(FakeCliProject):
    def test_gen_invalid_aria_rejects_before_writing(self):
        write_project(self.root, runner="pytest", aria={"enabled": "yes"}, locked=True)
        rc, out, err = run_main(["gen", "--json"], self.root)
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.config-bad")
        self.assertIn("browser.aria.enabled", json.loads(out)["error"]["message"])
        self.assertFalse((self.root / "tests").exists())
        self.assertFalse((self.root / ".aat" / "gen.json").exists())

    def test_gen_dry_run_invalid_aria_writes_nothing(self):
        write_project(self.root, runner="playwright-node",
                      aria={"enabled": True, "presets": ["vue"]}, locked=True)
        rc, out, err = run_main(["gen", "--dry-run", "--json"], self.root)
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.config-bad")
        self.assertFalse((self.root / ".aat" / "gen.json").exists())
        self.assertFalse((self.root / "tests").exists())

    def test_gen_anchor_stale_blocks_with_semantic_source(self):
        write_project(self.root, runner="pytest", aria=ARIA_ON, locked=True)
        facts_path = self.root / ".aat" / "facts" / "index.json"
        facts = self.read_json(facts_path)
        facts["anchors"][0]["locator"] = "getByRole('button', { name: '新查询', exact: true })"
        self.write_json(facts_path, facts)
        rc, out, err = run_main(["gen", "--json"], self.root)
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.anchor-stale")
        self.assertFalse((self.root / "tests").exists())
        self.assertFalse((self.root / ".aat" / "gen.json").exists())


class AriaAssetsCompatTest(unittest.TestCase):
    def test_filter_config_keeps_aria_known_keys_only(self):
        from aatpy.core.assets import _filter_config
        effective = {"browser": {"driver": "cli", "aria": {
            "enabled": True, "presets": ["gwt"], "unknown": 1}}, "runner": {"kind": "pytest"}}
        raw = json.loads(json.dumps(effective))
        warnings = set()
        out = _filter_config(effective, raw, warnings)
        self.assertEqual(out["browser"]["aria"], {"enabled": True, "presets": ["gwt"]})
        self.assertIn("config-unknown-key-stripped", warnings)

    def test_config_allowed_path_aria(self):
        from aatpy.core.assets import _config_allowed_path, _validate_asset_config
        self.assertTrue(_config_allowed_path("browser.aria"))
        self.assertTrue(_config_allowed_path("browser.aria.enabled"))
        self.assertTrue(_config_allowed_path("browser.aria.presets"))
        self.assertTrue(_config_allowed_path("browser.aria.presets[0]"))
        self.assertFalse(_config_allowed_path("browser.aria.unknown"))
        _validate_asset_config({"browser": {"aria": {"enabled": True, "presets": ["gwt"]}}})
        with self.assertRaises(AatError):
            _validate_asset_config({"browser": {"aria": {"enabled": True, "unknown": 1}}})


ARIA_NODE_MATRIX = r"""
import { createRequire } from 'node:module';
const require = createRequire(process.cwd() + '/package.json');
const { chromium } = require('playwright');
const SCRIPT = __ARIA_SCRIPT__;
let browser = null;
let skip = '';
try {
  browser = await chromium.launch({ headless: true, channel: 'chrome' });
} catch (e1) {
  try { browser = await chromium.launch({ headless: true }); }
  catch (e2) { skip = '浏览器无法启动（' + String((e2 && e2.message) || e2).split('\n')[0] + '）'; }
}
if (skip) {
  console.log('SKIP: ' + skip);
} else {
  const out = {};
  try {
    const page = await browser.newPage();
    await page.addInitScript({ content: SCRIPT });
    const html = [
      '<!doctype html><html><head><style>.gone{display:none}</style></head><body>',
      '<div class="gwt-Button" id="gwtButton">GWT按钮</div>',
      '<div onclick="void 0" id="onclickDiv">点击我</div>',
      '<div style="cursor:pointer" id="cursorDiv">指针项</div>',
      '<span class="btn" id="btnSpan">操作</span>',
      '<div class="btn" id="emptyName"></div>',
      '<div role="button" id="existingRole">已有点击</div>',
      '<div role="" class="btn" id="emptyRole">空 role 按钮</div>',
      '<button id="nativeButton">原生按钮</button>',
      '<input id="nativeInput" value="x">',
      '<a href="#x" id="nativeLink">链接</a>',
      '<div class="btn" id="containerWithButton"><span>容器</span><button id="innerBtn">内按钮</button></div>',
      '<div class="btn" id="containerWithRole"><span>容器2</span><span role="button">内语义</span></div>',
      '<div class="btn" id="hiddenAria" aria-hidden="true">隐藏</div>',
      '<div class="btn" id="invisible" style="display:none">不见</div>',
      '<table><tr><td><span style="cursor:pointer" id="cursorInTable">表格内</span></td></tr></table>',
      '<table><tr><td><div class="btn" id="strongInTable">表格按钮</div></td></tr></table>',
      '<div class="gwt-StackPanelItem" id="stackItem">栈项</div>',
      '<div class="gwt-FilterPopupPanel" id="filterPanel"><div class="gwt-Label" id="labelIn">选项一</div></div>',
      '<div class="gwt-Label" id="labelOut">外面的标签</div>',
      '<div class="btn" id="ariaLabelBtn" aria-label="aria名字">文字</div>',
      '<span style="cursor:pointer" id="cursorSpan">光标按钮</span>',
      '<div class="mybuttonx" id="notToken">非按钮</div>',
      '<ul><li class="btn" id="liBtn">列表按钮</li></ul>',
      '<div class="btn" aria-label="  " id="blankAria">   </div>',
      '<div id="dynamicHost"></div>',
      '</body></html>'
    ].join('');
    await page.goto('data:text/html;charset=utf-8,' + encodeURIComponent(html),
                    { waitUntil: 'domcontentloaded' });
    const ids = ['gwtButton', 'onclickDiv', 'cursorDiv', 'btnSpan', 'emptyName', 'existingRole',
      'emptyRole', 'nativeButton', 'nativeInput', 'nativeLink', 'containerWithButton',
      'containerWithRole', 'hiddenAria', 'invisible', 'cursorInTable', 'strongInTable',
      'stackItem', 'filterPanel', 'labelIn', 'labelOut', 'ariaLabelBtn', 'cursorSpan',
      'notToken', 'liBtn', 'blankAria'];
    out.attrs = await page.evaluate((ids) => {
      const o = {};
      for (const id of ids) {
        const el = document.getElementById(id);
        o[id] = el ? { role: el.getAttribute('role'),
                       marker: el.getAttribute('data-aat-aria-patched'),
                       ariaLabel: el.getAttribute('aria-label') } : null;
      }
      return o;
    }, ids);
    out.version = await page.evaluate(() => window.__aatAriaPatchVersion);
    out.roles = {
      gwt: await page.getByRole('button', { name: 'GWT按钮', exact: true }).count(),
      onclick: await page.getByRole('button', { name: '点击我', exact: true }).count(),
      pointer: await page.getByRole('button', { name: '指针项', exact: true }).count(),
      span: await page.getByRole('button', { name: '操作', exact: true }).count(),
      stack: await page.getByRole('button', { name: '栈项', exact: true }).count(),
      ariaLabel: await page.getByRole('button', { name: 'aria名字', exact: true }).count(),
      listbox: await page.getByRole('listbox').count(),
      option: await page.getByRole('option', { name: '选项一', exact: true }).count(),
      outsideOption: await page.getByRole('option', { name: '外面的标签', exact: true }).count(),
    };
    await page.evaluate(() => {
      const d = document.createElement('div');
      d.className = 'btn'; d.id = 'dynamicBtn'; d.textContent = '动态按钮';
      document.getElementById('dynamicHost').appendChild(d);
    });
    await page.waitForFunction(() => {
      const el = document.getElementById('dynamicBtn');
      return !!el && el.getAttribute('role') === 'button'
        && el.getAttribute('data-aat-aria-patched') === '1';
    }, null, { timeout: 5000 });
    out.dynamic = await page.evaluate(() => {
      const el = document.getElementById('dynamicBtn');
      return { role: el.getAttribute('role'), marker: el.getAttribute('data-aat-aria-patched') };
    });
    const snap = () => page.evaluate(() => [...document.querySelectorAll('[data-aat-aria-patched="1"]')]
      .map((e) => e.id + ':' + e.getAttribute('role')).sort());
    const before = await snap();
    await page.evaluate(SCRIPT);
    const after = await snap();
    out.idempotent = JSON.stringify(before) === JSON.stringify(after);
    out.markerCount = before.length;
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
}
"""


def _node_run(script, timeout=180):
    if not shutil.which("node"):
        raise unittest.SkipTest("没有 node，跳过真实浏览器 ARIA 矩阵（CI 可接受）")
    if not (ROOT / "node_modules" / "playwright").exists():
        raise unittest.SkipTest("没有 node_modules/playwright，跳过真实浏览器 ARIA 矩阵（CI 可接受）")
    try:
        proc = subprocess.run(["node", "--input-type=module", "-e", script], cwd=str(ROOT),
                              capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise unittest.SkipTest(f"node 浏览器矩阵跑不起来（{e}），跳过")
    if proc.returncode != 0:
        raise AssertionError("node 浏览器矩阵脚本失败：\n" + (proc.stderr or "")[-3000:])
    out = (proc.stdout or "").strip()
    if out.startswith("SKIP:"):
        raise unittest.SkipTest(out[5:].strip() or "浏览器不可启动")
    return json.loads(out)


class AriaBrowserMatrixTest(unittest.TestCase):
    """V3：真实 Chromium 里跑组合脚本（真实 DOM 矩阵）。缺环境 → skipTest。"""

    _cache = None

    @classmethod
    def matrix(cls):
        if cls._cache is not None:
            return cls._cache
        script = aria_init_script({"browser": {"aria": ARIA_ON}})
        cls._cache = _node_run(ARIA_NODE_MATRIX.replace("__ARIA_SCRIPT__", json.dumps(script)))
        return cls._cache

    def test_core_and_gwt_rules_have_expected_roles(self):
        m = self.matrix()
        self.assertEqual(m["version"], 1)
        positive = {
            "gwtButton": "button", "onclickDiv": "button", "cursorDiv": "button",
            "btnSpan": "button", "emptyRole": "button", "strongInTable": "button",
            "stackItem": "button", "filterPanel": "listbox", "labelIn": "option",
            "ariaLabelBtn": "button", "cursorSpan": "button", "liBtn": "button",
        }
        for key, role in positive.items():
            with self.subTest(key=key):
                self.assertEqual(m["attrs"][key]["role"], role)
                self.assertEqual(m["attrs"][key]["marker"], "1")

    def test_guards_skip_without_role_or_marker(self):
        m = self.matrix()
        skipped = ["emptyName", "existingRole", "nativeButton", "nativeInput", "nativeLink",
                   "containerWithButton", "containerWithRole", "hiddenAria", "invisible",
                   "cursorInTable", "labelOut", "notToken", "blankAria"]
        for key in skipped:
            with self.subTest(key=key):
                self.assertIsNone(m["attrs"][key]["marker"], m["attrs"][key])
        for key in ("emptyName", "nativeButton", "nativeInput", "nativeLink",
                    "containerWithButton", "containerWithRole", "hiddenAria", "invisible",
                    "cursorInTable", "labelOut", "notToken", "blankAria"):
            self.assertIsNone(m["attrs"][key]["role"], key)
        self.assertEqual(m["attrs"]["existingRole"]["role"], "button")
        self.assertEqual(m["attrs"]["ariaLabelBtn"]["ariaLabel"], "aria名字")
        self.assertIsNone(m["attrs"]["gwtButton"]["ariaLabel"], "不得新写 aria-label")

    def test_getbyrole_names_and_dynamic_observer_and_idempotent(self):
        m = self.matrix()
        self.assertEqual(m["roles"]["gwt"], 1)
        self.assertEqual(m["roles"]["onclick"], 1)
        self.assertEqual(m["roles"]["pointer"], 1)
        self.assertEqual(m["roles"]["span"], 1)
        self.assertEqual(m["roles"]["stack"], 1)
        self.assertEqual(m["roles"]["ariaLabel"], 1)
        self.assertEqual(m["roles"]["listbox"], 1)
        self.assertEqual(m["roles"]["option"], 1)
        self.assertEqual(m["roles"]["outsideOption"], 0)
        self.assertEqual(m["dynamic"], {"role": "button", "marker": "1"})
        self.assertTrue(m["idempotent"])


ARIA_FRAME_SCRIPT = r"""
import { createRequire } from 'node:module';
const require = createRequire(process.cwd() + '/package.json');
const { chromium } = require('playwright');
const SCRIPT = __ARIA_SCRIPT__;
let browser = null;
let skip = '';
try { browser = await chromium.launch({ headless: true, channel: 'chrome' }); }
catch (e1) { try { browser = await chromium.launch({ headless: true }); }
catch (e2) { skip = '浏览器无法启动（' + String((e2 && e2.message) || e2).split('\n')[0] + '）'; } }
if (skip) { console.log('SKIP: ' + skip); } else {
  const out = {};
  try {
    const page = await browser.newPage();
    await page.addInitScript({ content: SCRIPT });
    const frameHtml = '<div class="btn" id="frameBtn">框内按钮</div>'
      + '<div class="gwt-FilterPopupPanel" id="framePanel"><div class="gwt-Label" id="frameOpt">框内选项</div></div>';
    const html = '<!doctype html><html><body><div class="btn" id="mainBtn">主按钮</div>'
      + '<iframe id="fr" srcdoc="' + frameHtml.replace(/"/g, '&quot;') + '"></iframe></body></html>';
    await page.goto('data:text/html;charset=utf-8,' + encodeURIComponent(html),
                    { waitUntil: 'domcontentloaded' });
    let frame = null;
    for (let i = 0; i < 100 && !frame; i++) {
      frame = page.frames().find((f) => f !== page.mainFrame());
      if (!frame) await new Promise((resolve) => setTimeout(resolve, 50));
    }
    if (!frame) throw new Error('没有子 frame');
    await frame.waitForSelector('#frameBtn', { timeout: 5000 });
    out.mainRole = await page.evaluate(() => {
      const el = document.getElementById('mainBtn');
      return { role: el.getAttribute('role'), marker: el.getAttribute('data-aat-aria-patched') };
    });
    out.mainByRole = await page.getByRole('button', { name: '主按钮', exact: true }).count();
    out.frameRole = await frame.evaluate(() => {
      const el = document.getElementById('frameBtn');
      return { role: el.getAttribute('role'), marker: el.getAttribute('data-aat-aria-patched') };
    });
    out.frameOption = await frame.evaluate(() => {
      const el = document.getElementById('frameOpt');
      return { role: el.getAttribute('role'), marker: el.getAttribute('data-aat-aria-patched') };
    });
    out.frameByRole = await frame.getByRole('button', { name: '框内按钮', exact: true }).count();
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
}
"""


class AriaRealBrowserE2ETest(unittest.TestCase):
    """V14（可选）：真实 Chromium 新文档 + iframe/srcdoc 的全帧注入。缺环境 → skipTest。"""

    def test_init_script_patches_main_and_srcdoc_frame(self):
        script = aria_init_script({"browser": {"aria": ARIA_ON}})
        out = _node_run(ARIA_FRAME_SCRIPT.replace("__ARIA_SCRIPT__", json.dumps(script)))
        self.assertEqual(out["mainRole"], {"role": "button", "marker": "1"})
        self.assertEqual(out["mainByRole"], 1)
        self.assertEqual(out["frameRole"], {"role": "button", "marker": "1"})
        self.assertEqual(out["frameOption"], {"role": "option", "marker": "1"})
        self.assertEqual(out["frameByRole"], 1)


if __name__ == "__main__":
    unittest.main()
