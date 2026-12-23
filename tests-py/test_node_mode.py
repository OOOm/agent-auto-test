"""Node 执行器：TS 渲染 + Playwright JSON 报告归一（不依赖 Node 也能测）。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aatpy.core import gen_node  # noqa: E402
from aatpy.core.node_runner import _cases_from_report, _shot_index  # noqa: E402

ANCHORS = {"a1": {"id": "a1", "locator": "getByRole('button', { name: '登录' })"},
           "a2": {"id": "a2", "locator": "getByLabel('用户名')"}}


class GenNodeTest(unittest.TestCase):
    def _plan(self, case):
        return {"feature": "登录页", "cases": [case]}

    def test_renders_goto_and_visible(self):
        files = gen_node.plan_files(self._plan({
            "id": "CASE-01", "title": "可见", "steps": [{"action": "goto", "value": "/index.html"}],
            "assert": {"type": "visible", "anchorId": "a1"}}), [{"anchors": list(ANCHORS.values())}], "// ev")
        spec = files[0]["content"]
        self.assertIn("test(\"CASE-01 可见\"", spec)
        self.assertIn('await page.goto("/index.html")', spec)
        self.assertIn("await expect(page.getByRole('button', { name: '登录' })).toBeVisible()", spec)
        self.assertIn("await shot(page, \"CASE-01\", 1", spec)

    def test_fill_and_text(self):
        files = gen_node.plan_files(self._plan({
            "id": "CASE-02", "title": "填", "steps": [{"action": "fill", "anchorId": "a2", "value": "tester"}],
            "assert": {"type": "text", "anchorId": "a1", "expected": "欢迎"}}), [{"anchors": list(ANCHORS.values())}], "")
        spec = files[0]["content"]
        self.assertIn('.fill("tester")', spec)
        self.assertIn(".toHaveText(\"欢迎\")", spec)

    def test_smoke_tag(self):
        files = gen_node.plan_files(self._plan({
            "id": "CASE-03", "title": "冒烟", "tags": ["@smoke"], "steps": [{"action": "goto", "value": "/"}],
            "assert": {"type": "visible", "anchorId": "a1"}}), [{"anchors": list(ANCHORS.values())}], "")
        self.assertIn("@smoke", files[0]["content"])

    def test_exact_anchor_locator_kept(self):
        """recon 标了 exact: true 的锚点，Node 生成物要原样保留（否则 strict mode 命中多个）。"""
        files = gen_node.plan_files(self._plan({
            "id": "CASE-04", "title": "查询", "steps": [{"action": "click", "anchorId": "a1"}],
            "assert": {"type": "visible", "anchorId": "a1"}}),
            [{"anchors": [{"id": "a1",
                           "locator": "getByRole('button', { name: '查询', exact: true })"}]}], "")
        self.assertIn("getByRole('button', { name: '查询', exact: true })", files[0]["content"])

    def test_unknown_assert_raises(self):
        with self.assertRaises(Exception):
            gen_node.plan_files(self._plan({
                "id": "CASE-04", "title": "x", "steps": [], "assert": {"type": "api"}}),
                [{"anchors": list(ANCHORS.values())}], "")

    def test_missing_anchor_raises(self):
        with self.assertRaises(Exception):
            gen_node.plan_files(self._plan({
                "id": "CASE-05", "title": "x", "steps": [],
                "assert": {"type": "visible", "anchorId": "nope"}}), [{"anchors": []}], "")

    def test_contains_and_array_render(self):
        files = gen_node.plan_files(self._plan({
            "id": "CASE-06", "title": "数组", "steps": [{"action": "goto", "value": "/list"}],
            "assert": [
                {"type": "contains", "expected": "订单列表"},
                {"type": "notContains", "expected": "无权限"},
                {"type": "visible", "anchorId": "a1"},
            ]}), [{"anchors": list(ANCHORS.values())}], "")
        spec = files[0]["content"]
        self.assertIn("await expect(page.locator('body')).toContainText(\"订单列表\");", spec)
        self.assertIn("await expect(page.locator('body')).not.toContainText(\"无权限\");", spec)
        self.assertIn("断言前：contains+notContains+visible", spec)
        self.assertEqual(spec.count('await shot(page, "CASE-06", 99'), 1)

    def test_failure_path_takes_screenshot_before_throw(self):
        """v0.9.9 T2：Node 生成物异常时先 shot(..., 100, "失败") 再 throw（try/catch，不是 .catch(）。"""
        files = gen_node.plan_files(self._plan({
            "id": "CASE-01", "title": "可见", "steps": [{"action": "goto", "value": "/index.html"}],
            "assert": {"type": "visible", "anchorId": "a1"}}), [{"anchors": list(ANCHORS.values())}], "")
        spec = files[0]["content"]
        self.assertIn("  try {", spec)
        self.assertIn("  } catch (e) {", spec)
        self.assertIn('await shot(page, "CASE-01", 100, "失败");', spec)
        self.assertIn("    throw e;", spec)
        self.assertNotIn(".catch(", spec, "verify 禁用词")
        self.assertLess(spec.index("toBeVisible()"), spec.index('await shot(page, "CASE-01", 100, "失败")'))
        self.assertLess(spec.index('await shot(page, "CASE-01", 100, "失败")'), spec.index("throw e;"))

    def test_js_custom_rendered_with_two_space_indent(self):
        files = gen_node.plan_files(self._plan({
            "id": "CASE-07", "title": "js custom", "steps": [],
            "assert": {"type": "custom", "language": "js",
                       "snippet": "const t = await page.title();\nawait expect(page.locator('#ok')).toHaveText('ok');"},
            "needsHumanReview": True}), [{"anchors": []}], "")
        spec = files[0]["content"]
        self.assertIn("  // custom 断言（needsHumanReview）：原样来自 plan.assert.snippet", spec)
        self.assertIn("  const t = await page.title();", spec)
        self.assertIn("  await expect(page.locator('#ok')).toHaveText('ok');", spec)

    def test_python_custom_refused_by_node(self):
        for assertion in ({"type": "custom", "snippet": "assert True"},
                          {"type": "custom", "language": "python", "snippet": "assert True"}):
            with self.assertRaises(gen_node.GenError) as caught:
                gen_node.plan_files(self._plan({
                    "id": "CASE-08", "title": "py custom", "steps": [],
                    "assert": assertion, "needsHumanReview": True}), [{"anchors": []}], "")
            self.assertIn("Python 代码，Node 执行器不支持", str(caught.exception))
            self.assertIn('language: "js"', caught.exception.fix)

    # ---- v0.9.16（#176 A）：全部断言通过后补 step=101「断言后」截图 ----
    AFTER = 'await shot(page, "CASE-01", 101, "断言后：全部断言通过");'

    def _spec(self, plan=None):
        plan = plan or self._plan({
            "id": "CASE-01", "title": "可见", "steps": [{"action": "goto", "value": "/index.html"}],
            "assert": {"type": "visible", "anchorId": "a1"}})
        files = gen_node.plan_files(plan, [{"anchors": list(ANCHORS.values())}], "")
        return next(f["content"] for f in files if f["path"].endswith(".spec.ts"))

    def test_passing_case_gets_after_shot_after_all_asserts(self):
        spec = self._spec()
        self.assertEqual(spec.count(self.AFTER), 1, "每条通过用例恰好一次 101 断言后截图")
        last_expect = spec.rindex("await expect(")
        self.assertLess(spec.index('await shot(page, "CASE-01", 99'), last_expect)
        self.assertLess(last_expect, spec.index(self.AFTER))
        self.assertLess(spec.index(self.AFTER), spec.index("} catch (e) {"))
        self.assertIn("  try {", spec)
        self.assertNotIn(".catch(", spec)
        self.assertNotIn("waitForTimeout", spec)
        self.assertNotIn("networkidle", spec)

    def test_after_shot_inside_try_before_catch(self):
        spec = self._spec()
        try_at = spec.index("  try {")
        after_at = spec.index(self.AFTER)
        catch_at = spec.index("  } catch (e) {")
        self.assertLess(try_at, after_at)
        self.assertLess(after_at, catch_at)
        catch = spec[catch_at:]
        self.assertNotIn("101", catch, "101 不能在 catch 块里")
        self.assertIn('await shot(page, "CASE-01", 100, "失败");', catch)
        self.assertLess(catch.index('await shot(page, "CASE-01", 100, "失败");'), catch.index("throw e;"))
        self.assertEqual(spec.count(self.AFTER), 1)

    def test_every_case_gets_after_shot(self):
        plan = {"feature": "登录页", "cases": [
            {"id": "CASE-01", "title": "冒烟", "tags": ["@smoke"], "steps": [{"action": "goto", "value": "/"}],
             "assert": {"type": "visible", "anchorId": "a1"}},
            {"id": "CASE-02", "title": "第二条", "steps": [{"action": "goto", "value": "/list"}],
             "assert": [{"type": "url", "pattern": "**/list"}, {"type": "contains", "expected": "列表"}]},
        ]}
        spec = self._spec(plan)
        self.assertEqual(spec.count('await shot(page, "CASE-01", 101, "断言后：全部断言通过");'), 1)
        self.assertEqual(spec.count('await shot(page, "CASE-02", 101, "断言后：全部断言通过");'), 1)
        self.assertEqual(spec.count('"断言后：全部断言通过"'), 2)
        self.assertEqual(spec.count("@smoke"), 1)
        self.assertLess(spec.index('await shot(page, "CASE-02", 99'),
                        spec.index('await shot(page, "CASE-02", 101'))

    def test_failure_path_keeps_100_without_101(self):
        spec = self._spec()
        catch_at = spec.index("  } catch (e) {")
        catch = spec[catch_at:]
        self.assertEqual(spec.count('await shot(page, "CASE-01", 100, "失败");'), 1)
        self.assertIn('await shot(page, "CASE-01", 100, "失败");', catch)
        self.assertLess(catch.index('await shot(page, "CASE-01", 100, "失败");'), catch.index("throw e;"))
        self.assertNotIn("101", catch)
        self.assertEqual(spec.count("101"), 1, "101 只出现一次（try 内）")


class NodeTraceConfigTest(unittest.TestCase):
    """0.9.6 实测：手改 playwright.config.ts 的 trace → 下次 gen 被覆盖；改成 config 里的 runner.options.tracing。"""

    def test_config_ts_default_override_and_invalid(self):
        self.assertIn('trace: "retain-on-failure"', gen_node.config_ts("http://x"))
        self.assertIn('trace: "off"', gen_node.config_ts("http://x", None, "off"))
        self.assertIn('trace: "on"', gen_node.config_ts("http://x", None, "on"))
        self.assertIn('trace: "retain-on-failure"',
                      gen_node.config_ts("http://x", None, "bogus"), "非法值回退默认")

    def test_gen_writes_trace_from_runner_options(self):
        import json
        import tempfile
        from aatpy.cli.commands import gen as gen_cmd
        from aatpy.core.gen import plan_hash

        facts = {"schemaVersion": 1, "page": "index", "url": "http://x/", "anchors": [
            {"id": "a1", "locator": "getByRole('button', { name: '登录' })", "role": "button",
             "name": "登录", "stability": "high"}]}
        plan = {"schemaVersion": 1, "feature": "登录页", "cases": [{
            "id": "CASE-01", "title": "可见", "steps": [{"action": "goto", "value": "/"}],
            "assert": {"type": "visible", "anchorId": "a1"}}]}
        for tracing, workers, want, want_w in (
                ("off", 1, 'trace: "off"', "workers: 1,"),
                (None, None, 'trace: "retain-on-failure"', None)):
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                (root / ".aat" / "facts").mkdir(parents=True)
                (root / ".aat" / "facts" / "index.json").write_text(json.dumps(facts), encoding="utf-8")
                (root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
                (root / ".aat" / "plan.lock.json").write_text(
                    json.dumps({"schemaVersion": 1, "hash": plan_hash(plan)}), encoding="utf-8")
                cfg = {"runner": {"kind": "playwright-node"},
                       "browser": {"driver": "cli", "channel": "chrome"}}
                options = {}
                if tracing:
                    options["tracing"] = tracing
                if workers:
                    options["workers"] = workers
                if options:
                    cfg["runner"]["options"] = options
                (root / ".aat" / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
                gen_cmd.run({"root": root, "flags": {}, "sub": None, "positional": [], "command": "gen"})
                conf = (root / "playwright.config.ts").read_text(encoding="utf-8")
                self.assertIn(want, conf, tracing)
                if want_w:
                    self.assertIn(want_w, conf)
                else:
                    self.assertNotIn("workers:", conf)

    def test_config_ts_workers_invalid_ignored(self):
        for bad in (0, -1, True, "4"):
            with self.subTest(bad=bad):
                conf = gen_node.config_ts("http://x", None, "off", bad)
                self.assertNotIn("workers:", conf)


class NodeWorkersTraceTest(unittest.TestCase):
    """1.1（0.9.6 反馈）：run --workers / --trace 要落到 `playwright test` 命令行。"""

    def _run(self, **kw):
        import json
        import tempfile
        from unittest import mock
        from aatpy.core import node_runner
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            seen = {}
            report = {"suites": [{"specs": [{"title": "CASE-01 查询", "tests": [
                {"results": [{"status": "passed", "duration": 10}]}]}]}]}

            def fake(cmd, **k):
                seen["cmd"] = cmd
                return mock.Mock(returncode=0, stdout=json.dumps(report), stderr="")

            with mock.patch.object(node_runner.subprocess, "run", side_effect=fake):
                node_runner.run_node(root, root / ".aat" / "runs" / "R", {}, **kw)
            return seen["cmd"]

    def test_workers_and_trace_reach_playwright_cli(self):
        cmd = self._run(workers=1, trace="off")
        self.assertIn("--workers=1", cmd)
        self.assertIn("--trace=off", cmd)
        cmd2 = self._run()
        joined = " ".join(cmd2)
        self.assertNotIn("--workers=", joined)
        self.assertNotIn("--trace=", joined)


class NodeFingerprintEnvTest(unittest.TestCase):
    """v0.9.3 实测：报告头 ``环境：- · chrome · playwright-node · Python -`` → Node fingerprint 补 os/baseUrl + 透传截图等待。"""

    def test_node_runner_fingerprint_and_shot_wait_env(self):
        import tempfile
        from unittest import mock
        from aatpy.core import node_runner
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            seen = {}
            report = {"suites": [{"specs": [{"title": "CASE-01 查询", "tests": [
                {"results": [{"status": "passed", "duration": 10}]}]}]}]}

            def fake(cmd, **kw):
                seen["env"] = kw.get("env") or {}
                return mock.Mock(returncode=0, stdout=__import__("json").dumps(report), stderr="")

            with mock.patch.object(node_runner.subprocess, "run", side_effect=fake):
                res, code = node_runner.run_node(root, root / ".aat" / "runs" / "R-N",
                                                 {"baseUrl": "http://test-vclmop-www.dev.veh",
                                                  "evidence": {"shotWaitMs": 1200}})
            self.assertEqual(code, 0)
            fp = res["fingerprint"]
            self.assertEqual(fp.get("baseUrl"), "http://test-vclmop-www.dev.veh")
            self.assertIn("os", fp)
            self.assertNotIn("python", fp, "Node 结果不写 python")
            self.assertEqual(seen["env"].get("AAT_SHOT_WAIT_MS"), "1200")
            self.assertEqual(seen["env"].get("AAT_SHOT_STABILIZE"), "load+frames")
            self.assertEqual(seen["env"].get("AAT_SHOT_FULL_PAGE"), "true")


class NodeTraceArtifactsTest(unittest.TestCase):
    """Node 执行器的 trace.zip 要挂回 cases[].artifacts.trace（报告 trace 列 + 闸门证据）。"""

    def test_failed_node_case_gets_trace_artifact(self):
        import json
        import tempfile
        from unittest import mock
        from aatpy.core import node_runner
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            run_dir = root / ".aat" / "runs" / "R-TRACE"
            report = {"suites": [{"specs": [{
                "title": "CASE-01 查询", "tests": [{"results": [
                    {"status": "failed", "duration": 10, "error": {"message": "boom"}}]}]}]}]}

            def fake(cmd, **kw):
                t = run_dir / "test-results" / "spec-CASE-01-query" / "trace.zip"
                t.parent.mkdir(parents=True, exist_ok=True)
                t.write_bytes(b"zip")
                return mock.Mock(returncode=1, stdout=json.dumps(report), stderr="")

            with mock.patch.object(node_runner.subprocess, "run", side_effect=fake):
                res, code = node_runner.run_node(root, run_dir, {})
            self.assertEqual(code, 1)
            trace = res["cases"][0]["artifacts"]["trace"]
            self.assertFalse(Path(trace).is_absolute(), trace)
            self.assertTrue(trace.endswith("spec-CASE-01-query/trace.zip"), trace)


class ReportMapTest(unittest.TestCase):
    REPORT = {"suites": [{"specs": [
        {"title": "CASE-01 登录页", "tests": [{"results": [{"status": "passed", "duration": 120}]}]},
        {"title": "CASE-02 错误密码", "tests": [{"results": [
            {"status": "failed", "duration": 80, "error": {"message": "boom\nstack"}}]}]},
        {"title": "未命名的用例", "tests": [{"results": [{"status": "skipped"}]}]},
    ]}]}

    def test_maps_status_and_ids(self):
        cases = _cases_from_report(self.REPORT)
        self.assertEqual([c["id"] for c in cases], ["CASE-01", "CASE-02", "未命名的用例"])
        self.assertEqual(cases[0]["status"], "passed")
        self.assertEqual(cases[1]["status"], "failed")
        # docs/03：cases[].error 是 {message, stackFirstLine, signature}（不是裸字符串）
        self.assertEqual(cases[1]["error"], {"message": "boom", "stackFirstLine": "boom",
                                             "signature": "boom"})
        self.assertEqual(cases[2]["status"], "skipped")

    def test_error_strips_ansi_and_normalizes_signature(self):
        """Node 的 error.message 带 ANSI 颜色码；不洗掉 triage 的断言规则匹配不上。"""
        raw = "\x1b[2mexpect(\x1b[22mpage\x1b[2m).\x1b[22mtoHaveURL failed\n  Expected pattern: /x/"
        err = _cases_from_report({"suites": [{"specs": [{"title": "CASE-03 查询", "tests": [
            {"results": [{"status": "failed", "error": {"message": raw}}]}]}]}]})[0]["error"]
        self.assertEqual(err["message"], "expect(page).toHaveURL failed")
        self.assertEqual(err["stackFirstLine"], "expect(page).toHaveURL failed")
        self.assertEqual(err["signature"], "expect(page).toHaveURL failed")
        import re as _re
        numbered = _cases_from_report({"suites": [{"specs": [{"title": "CASE-04 等待", "tests": [
            {"results": [{"status": "failed", "error": {"message": "Timeout 5000ms exceeded"}}]}]}]}]})[0]["error"]
        self.assertEqual(numbered["signature"], _re.sub(r"\d+", "N", "Timeout 5000ms exceeded"))

    def test_empty_report(self):
        self.assertEqual(_cases_from_report({}), [])

    def test_shot_index_groups_by_case(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "index.jsonl"
            p.write_text("\n".join([
                json.dumps({"caseId": "CASE-01", "step": 1, "label": "a", "file": "CASE-01-01-001.png"}),
                json.dumps({"caseId": "CASE-01", "step": 99, "label": "b", "file": "CASE-01-99-002.png"}),
            ]) + "\n", encoding="utf-8")
            idx = _shot_index(Path(d))
            self.assertEqual(len(idx["CASE-01"]), 2)
            self.assertEqual(idx["CASE-01"][1]["step"], 99)


    def test_error_doc_detail_and_call_log(self):
        from aatpy.core.node_runner import _error_doc
        raw = ("TimeoutError: locator.click: Timeout 8000ms exceeded.\n"
               "Call log:\n"
               "  - waiting for locator('.top-bar-icon.upload:visible').first()\n"
               "    - locator resolved to <div class=\"upload\">…</div>\n"
               "  - attempting click action\n"
               "      - <div class=\"sweet-overlay\"></div> intercepts pointer events\n"
               "\n"
               "# Page snapshot\n"
               "- button 查询")
        err = _error_doc(raw)
        self.assertEqual(err["message"], "TimeoutError: locator.click: Timeout 8000ms exceeded.")
        self.assertEqual(err["stackFirstLine"], err["message"])
        self.assertEqual(err["signature"], "TimeoutError: locator.click: Timeout Nms exceeded.")
        self.assertEqual(err["detail"], raw.strip()[:2000])
        self.assertIsInstance(err["callLog"], list)
        self.assertIn("  - waiting for locator('.top-bar-icon.upload:visible').first()", err["callLog"])
        self.assertTrue(any("intercepts pointer events" in x for x in err["callLog"]))
        self.assertNotIn("# Page snapshot", "\n".join(err["callLog"]))

    def test_error_doc_without_call_log_unchanged(self):
        from aatpy.core.node_runner import _error_doc
        self.assertEqual(_error_doc("boom\nstack"),
                         {"message": "boom", "stackFirstLine": "boom", "signature": "boom"})
        self.assertEqual(set(_error_doc("boom\nstack")), {"message", "stackFirstLine", "signature"})

    def test_error_doc_caps_detail_and_call_log(self):
        from aatpy.core.node_runner import _error_doc
        body = "\n".join("    - line %02d " % i + "x" * 100 for i in range(60))
        err = _error_doc("head\nCall log:\n" + body)
        self.assertLessEqual(len(err["detail"]), 2000)
        self.assertLessEqual(len(err["callLog"]), 30)
        self.assertLessEqual(len("\n".join(err["callLog"])), 1500)
        # 无 Call log 的超长文本只保留旧 3 键
        self.assertEqual(set(_error_doc("head\n" + "y" * 5000)),
                         {"message", "stackFirstLine", "signature"})


if __name__ == "__main__":
    unittest.main()


class AuthFixtureTest(unittest.TestCase):
    """Node 执行器要能把 sessionStorage 注入，否则登录态恢复不了（8 条全红的根因）。"""

    def test_auth_fixture_generated_and_imported(self):
        from aatpy.core import gen_node
        files = gen_node.plan_files(
            {"feature": "p", "cases": [{"id": "CASE-01", "title": "t",
                                        "steps": [{"action": "goto", "value": "/"}],
                                        "assert": {"type": "url", "pattern": "/"}}]},
            [], "// ev", auth_state=True)
        paths = [f["path"] for f in files]
        self.assertIn("support/auth.ts", paths)
        spec = next(f["content"] for f in files if f["path"].endswith(".spec.ts"))
        self.assertIn("from '../support/auth'", spec)
        auth = next(f["content"] for f in files if f["path"] == "support/auth.ts")
        self.assertIn("addInitScript", auth)
        self.assertIn("sessionStorage.setItem", auth)

    def test_no_auth_state_keeps_plain_import(self):
        from aatpy.core import gen_node
        files = gen_node.plan_files(
            {"feature": "p", "cases": [{"id": "CASE-01", "title": "t",
                                        "steps": [{"action": "goto", "value": "/"}],
                                        "assert": {"type": "url", "pattern": "/"}}]},
            [], "// ev", auth_state=False)
        spec = next(f["content"] for f in files if f["path"].endswith(".spec.ts"))
        self.assertIn("from '../support/evidence'", spec)


# ---------------- v0.9.18 / #184：AUTH_TS 接回 evidence auto fixture ----------------

class AuthFixtureEvidenceBaseTest(unittest.TestCase):
    """P0-1：auth_state=True 的 support/auth.ts 顶部从 ./evidence 取 test（auto fixture 祖先链）。"""

    PLAN = {"feature": "p", "cases": [{"id": "CASE-01", "title": "t",
                                       "steps": [{"action": "goto", "value": "/"}],
                                       "assert": {"type": "url", "pattern": "/"}}]}

    def _files(self, **kw):
        from aatpy.core import gen_node
        return gen_node.plan_files(self.PLAN, [], "// ev", **kw)

    def test_auth_ts_imports_test_from_evidence(self):
        auth = next(f["content"] for f in self._files(auth_state=True)
                    if f["path"] == "support/auth.ts")
        self.assertIn("import { test as base, expect, shot } from './evidence';", auth)
        self.assertIn("export { expect, shot };", auth)

    def test_auth_ts_drops_playwright_test_import(self):
        auth = next(f["content"] for f in self._files(auth_state=True)
                    if f["path"] == "support/auth.ts")
        self.assertNotIn("@playwright/test", auth)
        self.assertNotIn("import { shot } from './evidence'", auth)

    def test_aria_auth_chain_uses_auth_base(self):
        from aatpy.core import gen_node
        aria = gen_node.aria_source("// aria", auth_state=True)
        self.assertIn("import { test as base, expect, shot } from './auth';", aria)
        files = gen_node.plan_files(self.PLAN, [], "// ev", auth_state=True, aria_script="// aria")
        spec = next(f["content"] for f in files if f["path"].endswith(".spec.ts"))
        self.assertIn("from '../support/aria'", spec)


class NodeStepOptionsTest(unittest.TestCase):
    """P0-2：steps[].waitUntil / steps[].timeout 的 Node 渲染（无字段逐字节同旧）。"""

    ANCHORS = [{"anchors": ANCHORS["a1"].values() and list(ANCHORS.values())}]

    def _spec(self, steps, **kw):
        from aatpy.core import gen_node
        plan = {"feature": "p", "cases": [{"id": "CASE-01", "title": "t", "steps": steps,
                                           "assert": {"type": "url", "pattern": "/"}}]}
        files = gen_node.plan_files(plan, self.ANCHORS, "", **kw)
        return next(f["content"] for f in files if f["path"].endswith(".spec.ts"))

    def test_goto_wait_until_and_timeout(self):
        spec = self._spec([{"action": "goto", "value": "/x", "waitUntil": "domcontentloaded",
                            "timeout": 15000}])
        self.assertIn('await page.goto("/x", { waitUntil: "domcontentloaded", timeout: 15000 });', spec)
        spec = self._spec([{"action": "goto", "value": "/x", "timeout": 15000}])
        self.assertIn('await page.goto("/x", { timeout: 15000 });', spec)
        spec = self._spec([{"action": "goto", "value": "/x", "waitUntil": "load"}])
        self.assertIn('await page.goto("/x", { waitUntil: "load" });', spec)

    def test_action_timeout_option(self):
        expect = {
            "click": ".click({ timeout: 15000 });",
            "fill": '.fill("v", { timeout: 15000 });',
            "select": '.selectOption("v", { timeout: 15000 });',
            "check": ".check({ timeout: 15000 });",
            "upload": '.setInputFiles("v", { timeout: 15000 });',
            "hover": ".hover({ timeout: 15000 });",
            "waitForResponse": 'await page.waitForResponse("v", { timeout: 15000 });',
        }
        for action, want in expect.items():
            with self.subTest(action=action):
                spec = self._spec([{"action": action, "anchorId": "a1", "value": "v",
                                    "timeout": 15000}])
                self.assertIn(want, spec)

    def test_goto_default_unchanged(self):
        spec = self._spec([{"action": "goto", "value": "/x"}])
        self.assertIn('await page.goto("/x");', spec)
        self.assertNotIn("timeout", spec)
        self.assertNotIn("waitUntil", spec)

    def test_invalid_step_options_raise(self):
        from aatpy.core import gen_node
        for step in ({"action": "press", "anchorId": "a1", "value": "Enter", "timeout": 10},
                     {"action": "click", "anchorId": "a1", "timeout": 0},
                     {"action": "click", "anchorId": "a1", "timeout": True},
                     {"action": "click", "anchorId": "a1", "waitUntil": "load"},
                     {"action": "goto", "value": "/x", "waitUntil": "bogus"}):
            with self.subTest(step=step):
                with self.assertRaises(gen_node.GenError):
                    self._spec([step])


class NodeTimeoutConfigTest(unittest.TestCase):
    """P0-2：runner.options.{timeout,actionTimeout,navigationTimeout}（秒）→ config_ts 毫秒。"""

    GOLDEN_V0917 = ('// 由 aatpy gen 生成（Node 执行器）—— 改了会被下次 gen 覆盖\n'
                    "import { defineConfig } from '@playwright/test';\n\n"
                    "export default defineConfig({\n  testDir: './tests',\n  use: {\n"
                    '    baseURL: "http://x",\n'
                    "    channel: process.env.AAT_BROWSER_CHANNEL || 'chrome',\n"
                    '    trace: "retain-on-failure",\n  },\n'
                    "  reporter: [['json', { outputFile: 'test-results/report.json' }]],\n});\n")

    def test_config_ts_timeouts_emitted(self):
        conf = gen_node.config_ts("http://x", timeout=120000, action_timeout=15000,
                                  navigation_timeout=60000)
        self.assertIn("  timeout: 120000,\n", conf)
        self.assertIn("    actionTimeout: 15000,\n", conf)
        self.assertIn("    navigationTimeout: 60000,\n", conf)

    def test_config_ts_no_timeouts_unchanged(self):
        self.assertEqual(gen_node.config_ts("http://x"), self.GOLDEN_V0917)
        self.assertEqual(gen_node.config_ts("http://x", None, "retain-on-failure"), self.GOLDEN_V0917)


class NodeTimeoutFlagTest(unittest.TestCase):
    def _run(self, **kw):
        import json
        import tempfile
        from unittest import mock
        from aatpy.core import node_runner
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            seen = {}
            report = {"suites": [{"specs": [{"title": "CASE-01 查询", "tests": [
                {"results": [{"status": "passed", "duration": 10}]}]}]}]}

            def fake(cmd, **k):
                seen["cmd"] = cmd
                return mock.Mock(returncode=0, stdout=json.dumps(report), stderr="")

            with mock.patch.object(node_runner.subprocess, "run", side_effect=fake):
                node_runner.run_node(root, root / ".aat" / "runs" / "R", {}, **kw)
            return seen["cmd"]

    def test_run_node_passes_timeout_flag(self):
        self.assertIn("--timeout=120000", self._run(test_timeout=120000))
        self.assertNotIn("--timeout=", " ".join(self._run()))
