"""report：闸门规则与 HTML 渲染（标准库 unittest）。"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from aatpy.core import runner as core_runner
from aatpy.core.report import check, env_summary, python_version, render_markdown
from aatpy.core.report_html import render as render_html

ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "20261211-100000-abcd"

RUN = {
    "schemaVersion": 1, "runId": RUN_ID, "startedAt": "2026-12-11T10:00:00+08:00", "durationMs": 1200,
    "fingerprint": {"os": "windows-amd64", "browser": "chrome", "runner": "pytest-playwright/1.66", "python": "3.12.14"},
    "evidence": {"enabled": True, "source": "runner"},
    "summary": {"total": 2, "passed": 1, "failed": 1, "skipped": 0, "flaky": 0},
    "cases": [
        {"id": "CASE-01", "title": "可用", "status": "passed", "durationMs": 10,
         "shotIndex": [{"step": 1, "label": "完成：goto", "file": "CASE-01-01-001.png"}],
         "artifacts": {"shots": [f".aat/runs/{RUN_ID}/shots/CASE-01-01-001.png"]}},
        {"id": "CASE-02", "title": "挂了", "status": "failed", "durationMs": 20,
         "shotIndex": [{"step": 99, "label": "断言前：text", "file": "CASE-02-99-001.png"}],
         "artifacts": {"shots": [f".aat/runs/{RUN_ID}/shots/CASE-02-99-001.png"]}},
    ],
}
PLAN = {"schemaVersion": 1, "feature": "演示", "notCovered": [{"what": "审批", "reason": "不测"}],
        "cases": [{"id": "CASE-01"}, {"id": "CASE-02"}]}


def triage(rid=RUN_ID, klass="A"):
    return {"schemaVersion": 1, "runId": rid,
            "items": [{"caseId": "CASE-01", "class": "B"}, {"caseId": "CASE-02", "class": klass}],
            "stillUndetermined": []}


EMPTY_RUN = {
    "schemaVersion": 1, "runId": "20261211-110000-abcd", "startedAt": "2026-12-11T11:00:00+08:00", "durationMs": 0,
    "fingerprint": {"os": "windows-amd64", "browser": "chrome", "runner": "pytest-playwright/1.66", "python": "3.12.14"},
    "evidence": {"enabled": False, "source": "runner"},
    "summary": {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "flaky": 0},
    "cases": [],
}


class GateTest(unittest.TestCase):
    def text(self):
        return render_markdown(RUN, triage(), PLAN)

    def test_empty_run_is_rejected(self):
        text = render_markdown(EMPTY_RUN, None, PLAN)
        problems = check(EMPTY_RUN, None, PLAN, text)
        self.assertTrue(any("没有用例" in p for p in problems), problems)

    def test_failed_case_without_evidence_is_rejected(self):
        run = json.loads(json.dumps(RUN))
        run["evidence"] = {"enabled": False, "source": "runner"}
        for case in run["cases"]:
            case.pop("artifacts", None)
            case.pop("shotIndex", None)
        problems = check(run, triage(), PLAN, render_markdown(run, triage(), PLAN))
        self.assertTrue(any("没有证据" in p and "evidence.enabled=false" in p for p in problems), problems)

    def test_failed_case_with_trace_only_is_accepted(self):
        """失败用例没有截图、但有 trace → 也算给了证据（案例：goto 抛错时 shot 还没执行）。"""
        run = json.loads(json.dumps(RUN))
        for case in run["cases"]:
            case.pop("shotIndex", None)
            if case["status"] == "failed":
                case["artifacts"] = {"trace": f".aat/runs/{RUN_ID}/test-results/x-CASE-02/trace.zip"}
        problems = check(run, triage(), PLAN, render_markdown(run, triage(), PLAN))
        self.assertEqual(problems, [])

    def test_clean_passes(self):
        self.assertEqual(check(RUN, triage(), PLAN, self.text()), [])

    def test_bad_triage_run_is_rejected(self):
        problems = check(RUN, triage(rid="OTHER"), PLAN, self.text())
        self.assertTrue(any("归因来自" not in p and "不是这一轮" in p for p in problems), problems)

    def test_missing_not_covered(self):
        problems = check(RUN, triage(), {"cases": []}, self.text())
        self.assertTrue(any("notCovered" in p for p in problems))

    def test_custom_in_assert_array_without_review_blocks(self):
        run = dict(RUN)
        plan = {"schemaVersion": 1, "feature": "x", "notCovered": [{"what": "x", "reason": "y"}],
                "cases": [{"id": "CASE-01", "title": "t", "priority": "P0", "steps": [],
                           "assert": [{"type": "url", "pattern": "/"},
                                      {"type": "custom", "snippet": "assert True"}]}]}
        problems = check(run, None, plan, "R-OK\n## 这一轮没测什么\n")
        self.assertIn("custom 断言未人审：CASE-01", problems)
        plan["cases"][0]["needsHumanReview"] = True
        self.assertNotIn("custom 断言未人审：CASE-01",
                         check(run, None, plan, "R-OK\n## 这一轮没测什么\n"))

    def test_undetermined_blocks(self):
        problems = check(RUN, triage(klass="未定性"), PLAN, self.text())
        self.assertTrue(any("未定性" in p for p in problems))


class HtmlTest(unittest.TestCase):
    def test_escapes_user_text(self):
        run = json.loads(json.dumps(RUN))
        run["cases"][0]["title"] = "<script>alert(1)</script>"
        html = render_html(run, triage(), PLAN, [], True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_no_external_resources(self):
        html = render_html(RUN, triage(), PLAN, [], True)
        self.assertNotIn("http://", html.replace("http://www.w3.org", ""))
        self.assertNotIn("<script src", html)

    def test_shows_gate_failure(self):
        html = render_html(RUN, None, PLAN, ["有 1 条失败未定性"], True)
        self.assertIn("交付闸门：未通过（1 项）", html)


class CliTest(unittest.TestCase):
    def test_empty_run_gate_exits_1(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run_dir = root / ".aat" / "runs" / EMPTY_RUN["runId"]
            run_dir.mkdir(parents=True)
            (run_dir / "results.json").write_text(json.dumps(EMPTY_RUN), encoding="utf-8")
            (root / "plan.json").write_text(json.dumps(PLAN), encoding="utf-8")

            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--check", "--json"],
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})
            self.assertEqual(r.returncode, 1, r.stderr)
            data = json.loads(r.stdout)
            self.assertFalse(data["ok"])
            self.assertTrue(any("没有用例" in p for p in data["problems"]), data["problems"])

    def test_report_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run_dir = root / ".aat" / "runs" / RUN_ID
            (run_dir / "shots").mkdir(parents=True)
            (run_dir / "shots" / "CASE-01-01-001.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (run_dir / "results.json").write_text(json.dumps(RUN), encoding="utf-8")
            (root / ".aat/triage.json").write_text(json.dumps(triage()), encoding="utf-8")
            (root / "plan.json").write_text(json.dumps(PLAN), encoding="utf-8")

            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--html", "--check", "--json"],
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            self.assertTrue(data["ok"])
            self.assertTrue((root / "test-report/report.html").exists())
            self.assertTrue((root / "test-report/evidence/shots/CASE-01-01-001.png").exists())


def trace_run():
    """一条带 trace 的通过用例（P1-6）。"""
    run = json.loads(json.dumps(RUN))
    run["summary"] = {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0}
    run["cases"] = [{
        "id": "CASE-01", "title": "可用", "status": "passed", "durationMs": 10,
        "shotIndex": [{"step": 1, "label": "完成：goto", "file": "CASE-01-01-001.png"}],
        "artifacts": {"shots": [f".aat/runs/{RUN_ID}/shots/CASE-01-01-001.png"],
                      "trace": f".aat/runs/{RUN_ID}/test-results/tests-test-x-py-test-case-01-chromium/trace.zip"},
    }]
    return run


class TraceLinkTest(unittest.TestCase):
    """P1-6：summary 的 trace 链接只指向真正归档进报告目录的文件。"""

    def test_link_only_for_archived_traces(self):
        run = trace_run()
        linked = render_markdown(run, None, PLAN, trace_ids={"CASE-01"})
        self.assertIn("[trace](evidence/traces/CASE-01/trace.zip)", linked)
        unlinked = render_markdown(run, None, PLAN, trace_ids=set())
        self.assertNotIn("[trace](", unlinked, "没归档就不能给链接（否则必 404）")


class EvidenceArchiveTest(unittest.TestCase):
    """P1-6：report 把 trace.zip / events 按 CASE 号归档进 test-report/evidence/。"""

    def _project(self, d, run):
        root = Path(d)
        run_dir = root / ".aat" / "runs" / RUN_ID
        (run_dir / "shots").mkdir(parents=True)
        (run_dir / "shots" / "CASE-01-01-001.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (run_dir / "results.json").write_text(json.dumps(run), encoding="utf-8")
        (root / ".aat/triage.json").write_text(json.dumps(triage()), encoding="utf-8")
        (root / "plan.json").write_text(json.dumps(PLAN), encoding="utf-8")
        return root, run_dir

    def _report(self, root):
        return subprocess.run([sys.executable, "-m", "aatpy", "report", "--json"],
                              cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})

    def test_trace_is_archived_by_case(self):
        with tempfile.TemporaryDirectory() as d:
            root, run_dir = self._project(d, trace_run())
            trace = run_dir / "test-results" / "tests-test-x-py-test-case-01-chromium" / "trace.zip"
            trace.parent.mkdir(parents=True)
            trace.write_bytes(b"PK\x03\x04trace-bytes")

            r = self._report(root)
            self.assertEqual(r.returncode, 0, r.stderr)
            archived = root / "test-report/evidence/traces/CASE-01/trace.zip"
            self.assertTrue(archived.exists(), "trace 必须随报告归档，链接才不是 404")
            self.assertEqual(archived.read_bytes(), trace.read_bytes())
            summary = (root / "test-report/summary.md").read_text(encoding="utf-8")
            self.assertIn("[trace](evidence/traces/CASE-01/trace.zip)", summary)

    def test_legacy_event_name_is_archived_as_case(self):
        with tempfile.TemporaryDirectory() as d:
            run = trace_run()
            run["cases"][0]["artifacts"]["events"] = f".aat/runs/{RUN_ID}/events/test_case_01.jsonl"
            root, run_dir = self._project(d, run)
            (run_dir / "events").mkdir()
            (run_dir / "events" / "test_case_01.jsonl").write_text(
                '{"kind": "console", "text": "hi"}\n', encoding="utf-8")

            r = self._report(root)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue((root / "test-report/evidence/events/CASE-01.jsonl").exists())
            summary = (root / "test-report/summary.md").read_text(encoding="utf-8")
            self.assertIn("(evidence/events/CASE-01.jsonl)", summary)


class FingerprintTest(unittest.TestCase):
    """D1–D3：新结果写 python；读取 python→旧 node→-；HTML/Markdown 共用。"""

    def test_python_version_priority_and_fallback(self):
        self.assertEqual(python_version({"fingerprint": {"python": "3.12.14"}}), "3.12.14")
        self.assertEqual(python_version({"fingerprint": {"node": "3.11.9"}}), "3.11.9", "旧结果回退 node")
        self.assertEqual(python_version({"fingerprint": {"python": "3.12.14", "node": "3.11.9"}}),
                         "3.12.14", "两者都有时 python 优先")
        self.assertEqual(python_version({"fingerprint": {}}), "-")
        self.assertEqual(python_version({}), "-")
        self.assertEqual(python_version({"fingerprint": {"python": None, "node": "3.11.9"}}), "3.11.9")

    def test_runner_fingerprint_writes_python_only(self):
        fp = core_runner.fingerprint({})
        self.assertIn("python", fp)
        self.assertNotIn("node", fp, "新结果不写 node（不双写）")
        self.assertEqual(fp["python"], sys.version.split()[0])

    def test_markdown_shows_python_and_legacy_node(self):
        self.assertIn("Python 3.12.14", render_markdown(RUN, triage(), PLAN))
        legacy = json.loads(json.dumps(RUN))
        legacy["fingerprint"] = {"os": "x", "browser": "chrome", "runner": "r", "node": "3.11.9"}
        self.assertIn("Python 3.11.9", render_markdown(legacy, triage(), PLAN))
        both = json.loads(json.dumps(legacy))
        both["fingerprint"]["python"] = "3.13.0"
        self.assertIn("Python 3.13.0", render_markdown(both, triage(), PLAN))
        none = json.loads(json.dumps(RUN))
        none["fingerprint"] = {"os": "x", "browser": "chrome", "runner": "r"}
        text = render_markdown(none, triage(), PLAN)
        self.assertNotIn("Python -", text, "没有 Python 信息时不再显示自相矛盾的 Python -")

    def test_env_summary_shows_baseurl_and_omits_missing_python(self):
        run = {"fingerprint": {"baseUrl": "http://test-vclmop-www.dev.veh", "os": "windows-amd64",
                               "browser": "chrome", "runner": "playwright-node"}}
        self.assertEqual(env_summary(run),
                         "http://test-vclmop-www.dev.veh · windows-amd64 · chrome · playwright-node")
        self.assertNotIn("Python", env_summary(run))
        creds = {"fingerprint": {"baseUrl": "https://alice:secret@site.example/path?token=TOK"}}
        shown = env_summary(creds)
        self.assertNotIn("secret", shown)
        self.assertNotIn("TOK", shown)
        self.assertIn("https://site.example/path?token=***", shown)
        self.assertEqual(env_summary({}), "-")

    def test_node_run_header_has_baseurl_no_python(self):
        run = json.loads(json.dumps(RUN))
        run["fingerprint"] = {"runner": "playwright-node", "browser": "chrome",
                              "os": "windows-amd64", "baseUrl": "http://test-vclmop-www.dev.veh"}
        line = [l for l in render_markdown(run, triage(), PLAN).splitlines() if l.startswith("- 环境：")][0]
        self.assertIn("http://test-vclmop-www.dev.veh", line)
        self.assertIn("playwright-node", line)
        self.assertNotIn("Python", line)

    def test_html_shows_python_and_legacy_node(self):
        self.assertIn("Python 3.12.14", render_html(RUN, triage(), PLAN, [], True))
        legacy = json.loads(json.dumps(RUN))
        legacy["fingerprint"] = {"os": "x", "browser": "chrome", "runner": "r", "node": "3.11.9"}
        self.assertIn("Python 3.11.9", render_html(legacy, triage(), PLAN, [], True))
        both = json.loads(json.dumps(legacy))
        both["fingerprint"]["python"] = "3.13.0"
        html = render_html(both, triage(), PLAN, [], True)
        self.assertIn("Python 3.13.0", html)
        none = json.loads(json.dumps(RUN))
        none["fingerprint"] = {"os": "x", "browser": "chrome", "runner": "r"}
        self.assertNotIn("Python -", render_html(none, triage(), PLAN, [], True))


class SetupNoticeTest(unittest.TestCase):
    """N2：有 setup 时 Markdown/HTML 说明；无 setup 输出不变（无说明/无空节）。"""

    def _run_with_setup(self):
        run = json.loads(json.dumps(RUN))
        run["setup"] = {
            "login": {"runId": "R-LOGIN", "browserSessionId": "bs-0123456789ab",
                      "browserSession": "login", "save": "auth-state.json", "mode": "save-only"},
            "recon": [{"page": "order-list", "runId": "R-FACTS", "browserSessionId": "bs-0123456789ab",
                       "path": ".aat/facts/order-list.json"}],
        }
        return run

    def test_markdown_setup_notice_and_position(self):
        md = render_markdown(self._run_with_setup(), triage(), PLAN)
        for tok in ("最近准备步骤引用", "不校验本轮 `browser.authState`", "不代表本轮实际使用了它们",
                    "login --save-only", ".aat/login/state.json", "有 `runId`"):
            self.assertIn(tok, md)
        self.assertLess(md.index("## 结果"), md.index("## 准备步骤（setup）"))
        self.assertLess(md.index("## 准备步骤（setup）"), md.index("最近准备步骤引用"))
        self.assertLess(md.index("最近准备步骤引用"), md.index("## 失败归因"))

    def test_html_setup_notice_and_position(self):
        html = render_html(self._run_with_setup(), triage(), PLAN, [], True)
        self.assertIn('<p class="hint">准备步骤是<strong>最近准备步骤引用</strong>', html)
        for tok in ("不校验本轮 <code>browser.authState</code>", "不代表本轮实际使用了它们",
                    "login --save-only", ".aat/login/state.json"):
            self.assertIn(tok, html)
        self.assertLess(html.index("</ul>"), html.index("最近准备步骤引用"))
        self.assertLess(html.index("最近准备步骤引用"), html.index("<h2>失败归因</h2>"))

    def test_without_setup_output_has_no_notice(self):
        md = render_markdown(RUN, triage(), PLAN)
        html = render_html(RUN, triage(), PLAN, [], True)
        self.assertNotIn("准备步骤", md)
        self.assertNotIn("最近准备步骤引用", md)
        self.assertNotIn("准备步骤", html)
        self.assertNotIn("最近准备步骤引用", html)


class LegacyCliTest(unittest.TestCase):
    """旧结果只有 fingerprint.node 时，report 命令端到端仍可渲染。"""

    def test_report_reads_legacy_node_result(self):
        legacy = json.loads(json.dumps(RUN))
        legacy["fingerprint"] = {"os": "x", "browser": "chrome", "runner": "r", "node": "3.11.9"}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run_dir = root / ".aat" / "runs" / RUN_ID
            (run_dir / "shots").mkdir(parents=True)
            (run_dir / "shots" / "CASE-01-01-001.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (run_dir / "results.json").write_text(json.dumps(legacy), encoding="utf-8")
            (root / ".aat/triage.json").write_text(json.dumps(triage()), encoding="utf-8")
            (root / "plan.json").write_text(json.dumps(PLAN), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--html", "--json"],
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})
            self.assertEqual(r.returncode, 0, r.stderr)
            summary = (root / "test-report/summary.md").read_text(encoding="utf-8")
            html = (root / "test-report/report.html").read_text(encoding="utf-8")
        self.assertIn("Python 3.11.9", summary)
        self.assertIn("Python 3.11.9", html)
        self.assertNotIn("fingerprint.node", summary)


if __name__ == "__main__":
    unittest.main()
class N7LabelRenderTest(unittest.TestCase):
    """N7-A：report Markdown/HTML 渲染时清洗 shot 标签（含旧 dirty results）。"""

    DIRTY_LABELS = [
        ("完成：fill 010400", "完成：fill ***"),
        ("完成：goto https://alice:secret@h/p?token=TOK&phone=13800138000",
         "完成：goto https://h/p?token=***&phone=13800138000"),
        ("完成：goto /p?next=https://u:p@h/x?token=INNERTOK88&phone=1",
         "完成：goto /p?next=https://h/x?token=***&phone=1"),
        ("完成：press S3cr3tKey", "完成：press ***"),
        ("完成：click anchor-1", "完成：click anchor-1"),
        ("断言前：text", "断言前：text"),
    ]

    def _dirty_run(self):
        run = copy.deepcopy(RUN)
        run["cases"][0]["shotIndex"] = [
            {"step": i + 1, "label": raw, "file": f"CASE-01-{i + 1:02d}-001.png"}
            for i, (raw, _) in enumerate(self.DIRTY_LABELS)
        ]
        run["cases"][1]["shotIndex"] = []
        return run

    def test_render_markdown_cleans_labels(self):
        md = render_markdown(self._dirty_run(), triage(), PLAN)
        for raw, want in self.DIRTY_LABELS:
            if raw != want:
                self.assertNotIn(raw, md)
            self.assertIn(want, md)
        for bad in ("010400", "alice", "secret@h", "TOK", "INNERTOK88", "S3cr3tKey"):
            self.assertNotIn(bad, md)
        self.assertIn("phone=13800138000", md)
        self.assertIn("完成：goto", md)

    def test_render_html_cleans_alt_and_figcaption(self):
        html = render_html(self._dirty_run(), triage(), PLAN, [], True)
        for bad in ("010400", "alice", "secret@h", "TOK", "INNERTOK88", "S3cr3tKey"):
            self.assertNotIn(bad, html)
        for _, want in self.DIRTY_LABELS:
            # HTML 里 & 被转义为 &amp;；断言关键片段即可
            key = want.split("&")[0]
            self.assertIn(key, html)
        self.assertIn("phone=13800138000", html)
        self.assertIn("alt=\"完成：fill ***\"", html)
        self.assertIn("完成：press ***", html)

    def test_old_dirty_run_report_e2e_source_raw_and_png_bytes(self):
        run_id = "R-N7-OLD"
        dirty = [
            {"schemaVersion": 1, "caseId": "CASE-01", "step": 1,
             "label": "完成：fill 010400", "file": "CASE-01-01-001.png", "extra": "keep-me"},
            {"schemaVersion": 1, "caseId": "CASE-01", "step": 2,
             "label": "完成：goto https://alice:secret@h/p?token=TOK&phone=13800138000",
             "file": "CASE-01-02-001.png"},
        ]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            rd = root / ".aat" / "runs" / run_id
            (rd / "shots").mkdir(parents=True)
            png = rd / "shots" / "CASE-01-01-001.png"
            png.write_bytes(b"\x89PNG\r\n\x1a\nOLD-PNG")
            source_text = ("\n".join(json.dumps(x, ensure_ascii=False) for x in dirty)
                           + "\n{broken-line\n")
            source = rd / "shots" / "index.jsonl"
            source.write_text(source_text, encoding="utf-8")
            results = {
                "schemaVersion": 1, "runId": run_id, "startedAt": "2026-12-14T10:00:00+08:00",
                "durationMs": 1, "fingerprint": {"python": "3.12.14"},
                "evidence": {"enabled": True, "source": "runner"},
                "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
                "cases": [{"id": "CASE-01", "title": "t", "status": "passed", "durationMs": 1,
                           "artifacts": {"shots": [f".aat/runs/{run_id}/shots/CASE-01-01-001.png"]},
                           "shotIndex": [dict(x) for x in dirty]}],
            }
            rp = rd / "results.json"
            results_text = json.dumps(results, ensure_ascii=False)
            rp.write_text(results_text, encoding="utf-8")
            (root / "plan.json").write_text(json.dumps({
                "schemaVersion": 1, "feature": "f",
                "notCovered": [{"what": "x", "reason": "y"}], "cases": [{"id": "CASE-01"}]}),
                encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--run", run_id,
                                "--html", "--json"], cwd=root, capture_output=True, text=True,
                               env={"PYTHONPATH": str(ROOT)})
            self.assertEqual(r.returncode, 0, r.stderr)
            summary = (root / "test-report/summary.md").read_text(encoding="utf-8")
            html = (root / "test-report/report.html").read_text(encoding="utf-8")
            idx = (root / "test-report/evidence/shots/index.jsonl").read_text(encoding="utf-8")
            copied_png = (root / "test-report/evidence/shots/CASE-01-01-001.png").read_bytes()
            self.assertEqual(source.read_text(encoding="utf-8"), source_text, "源 index 保持 raw")
            self.assertEqual(rp.read_text(encoding="utf-8"), results_text, "旧 results 不迁移")
            self.assertEqual(copied_png, b"\x89PNG\r\n\x1a\nOLD-PNG")
            rows = [json.loads(x) for x in idx.splitlines()]
            self.assertEqual(len(rows), 2, "坏行跳过")
            self.assertEqual(rows[0]["label"], "完成：fill ***")
            self.assertEqual(rows[0]["extra"], "keep-me")
            self.assertEqual(rows[1]["label"], "完成：goto https://h/p?token=***&phone=13800138000")
            for text in (summary, html, r.stdout + r.stderr):
                for bad in ("010400", "alice", "secret@h", "TOK"):
                    self.assertNotIn(bad, text)
            self.assertNotIn("完成：", r.stdout, "--json 不输出标签")
            self.assertIn("phone=13800138000", summary)
            self.assertIn("phone=13800138000", html)


class LightboxTest(unittest.TestCase):
    """v0.9.12 R1（#142）：图片灯箱预览（纯内联，无外链）。"""

    def test_lightbox_markup_and_inline_script(self):
        html = render_html(RUN, triage(), PLAN, [], True)
        self.assertIn('id="lb"', html)
        self.assertIn('class="shot-link"', html)
        self.assertIn("ArrowLeft", html)
        self.assertIn("ArrowRight", html)
        self.assertIn("Escape", html)
        self.assertIn("<script>", html)
        self.assertNotIn("<script src", html)
        self.assertNotIn("http://", html.replace("http://www.w3.org", ""))

    def test_every_shot_is_a_lightbox_link(self):
        html = render_html(RUN, triage(), PLAN, [], True)
        self.assertEqual(html.count('class="shot-link"'), 2, "两张截图都应可点开灯箱")
        self.assertIn('href="evidence/shots/CASE-01-01-001.png"', html)

    def test_shot_urls_override(self):
        urls = {"CASE-01-01-001.png": "data:image/png;base64,AAAA",
                "CASE-02-99-001.png": "data:image/png;base64,BBBB"}
        html = render_html(RUN, triage(), PLAN, [], True, shot_urls=urls, standalone=True)
        self.assertIn('href="data:image/png;base64,AAAA"', html)
        self.assertIn('src="data:image/png;base64,BBBB"', html)
        self.assertNotIn("evidence/shots", html)
        self.assertIn("单文件分享版", html)


def _read_xlsx(data: bytes):
    """极简 xlsx 读回（仅 inlineStr/数字）：返回 {sheet 名: [[cell 文本...], ...]}。"""
    import io as _io
    import xml.etree.ElementTree as ET
    import zipfile as _zipfile
    z = _zipfile.ZipFile(_io.BytesIO(data))
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    names = [sh.get("name") for sh in wb.findall(".//m:sheet", ns)]
    out = {}
    for i, name in enumerate(names, start=1):
        root = ET.fromstring(z.read(f"xl/worksheets/sheet{i}.xml"))
        rows = []
        for row in root.findall(".//m:sheetData/m:row", ns):
            vals = []
            for c in row.findall("m:c", ns):
                if c.get("t") == "inlineStr":
                    vals.append("".join(t.text or "" for t in c.findall(".//m:t", ns)))
                else:
                    v = c.find("m:v", ns)
                    vals.append(v.text if v is not None else "")
            rows.append(vals)
        out[name] = rows
    return out


class XlsxReportTest(unittest.TestCase):
    """v0.9.12 R2（#142）：report --xlsx（纯标准库 xlsx）。"""

    def test_sheets_and_numbers(self):
        from aatpy.core.report_xlsx import SHEETS, build_xlsx
        data = build_xlsx(RUN, triage(), PLAN, [], scrub=None)
        book = _read_xlsx(data)
        self.assertEqual(list(book), list(SHEETS))
        summ = dict((r[0], r[1]) for r in book["汇总"][1:] if len(r) >= 2)
        self.assertEqual(book["汇总"][0], ["字段", "值"])
        self.assertEqual(summ["run-id"], RUN_ID)
        self.assertEqual(summ["功能"], "演示")
        self.assertEqual(summ["总数"], "2")
        self.assertEqual(summ["通过"], "1")
        self.assertEqual(summ["失败"], "1")
        self.assertEqual(summ["交付闸门"], "通过")

    def test_detail_triage_cover_evidence(self):
        from aatpy.core.report_xlsx import build_xlsx
        run = json.loads(json.dumps(RUN))
        run["cases"][1]["error"] = {"message": "expect 失败：没看到 列表"}
        book = _read_xlsx(build_xlsx(run, triage(), PLAN, ["有 1 条失败未定性"], scrub=None))
        self.assertEqual(book["用例明细"][0], ["用例", "标题", "状态", "耗时(ms)", "证据数", "错误"])
        rows = book["用例明细"][1:]
        self.assertEqual(rows[0][0], "CASE-01")
        self.assertEqual(rows[1][5], "expect 失败：没看到 列表")
        self.assertEqual(rows[1][4], "1", "证据数 = artifacts.shots 数")
        self.assertEqual(book["失败归因"][0], ["用例", "定性", "依据", "建议动作"])
        self.assertIn("CASE-02", [r[0] for r in book["失败归因"][1:]])
        self.assertEqual(book["覆盖"][0], ["没测什么", "原因"])
        self.assertEqual(book["覆盖"][1][0], "审批")
        ev = book["证据索引"]
        self.assertEqual(ev[0], ["用例", "step", "label", "图片相对路径", "事件流", "trace"])
        flat = " ".join(" ".join(r) for r in ev[1:])
        self.assertIn("evidence/shots/CASE-01-01-001.png", flat)
        self.assertIn("断言前", flat)

    def test_problems_and_scrub(self):
        from aatpy.core.report_xlsx import build_xlsx
        data = build_xlsx(RUN, triage(), PLAN, ["有 1 条失败未定性"], scrub=lambda t: t.replace("未定性", "***"))
        summ = dict((r[0], r[1]) for r in _read_xlsx(data)["汇总"][1:] if len(r) >= 2)
        self.assertEqual(summ["交付闸门"], "未通过（1 项）")
        self.assertEqual(summ["问题 1"], "有 1 条失败***")

    def test_zip_entries(self):
        import io as _io
        import zipfile as _zipfile
        from aatpy.core.report_xlsx import build_xlsx
        data = build_xlsx(RUN, triage(), PLAN, [], scrub=None)
        z = _zipfile.ZipFile(_io.BytesIO(data))
        self.assertIsNone(z.testzip())
        names = z.namelist()
        for need in ("[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels",
                     "xl/styles.xml", "xl/worksheets/sheet1.xml", "xl/worksheets/sheet5.xml"):
            self.assertIn(need, names)


class ReportExportCliTest(unittest.TestCase):
    """v0.9.12 R2/R3：report --xlsx / --html --standalone 端到端。"""

    def _root(self, d):
        root = Path(d)
        run_dir = root / ".aat" / "runs" / RUN_ID
        (run_dir / "shots").mkdir(parents=True)
        (run_dir / "shots" / "CASE-01-01-001.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"1" * 3000)
        (run_dir / "shots" / "CASE-02-99-001.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"2" * 3000)
        (run_dir / "results.json").write_text(json.dumps(RUN), encoding="utf-8")
        (root / ".aat/triage.json").write_text(json.dumps(triage()), encoding="utf-8")
        (root / "plan.json").write_text(json.dumps(PLAN), encoding="utf-8")
        return root

    def test_xlsx_and_standalone_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._root(d)
            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--html", "--standalone", "--xlsx",
                                "--check", "--json"], cwd=root, capture_output=True, text=True,
                               env={"PYTHONPATH": str(ROOT)})
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["xlsxPath"], "test-report/report.xlsx")
            self.assertEqual(data["standalonePath"], "test-report/report-share.html")
            self.assertGreater(data["standaloneBytes"], 1000)
            self.assertTrue((root / "test-report/report.html").exists())
            self.assertTrue((root / "test-report/report.xlsx").exists())

            share = (root / "test-report/report-share.html").read_text(encoding="utf-8")
            self.assertIn("data:image/png;base64,", share)
            self.assertNotIn("evidence/shots/", share, "单文件版不能依赖 evidence/ 相对路径")
            self.assertIn("单文件分享版", share)

            book = _read_xlsx((root / "test-report/report.xlsx").read_bytes())
            self.assertEqual(len(book), 5)

    def test_standalone_survives_copy_without_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._root(d)
            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--standalone", "--json"],
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data["standalonePath"], "test-report/report-share.html")
            other = root / "elsewhere"
            other.mkdir()
            moved = other / "share.html"
            moved.write_text((root / "test-report/report-share.html").read_text(encoding="utf-8"), encoding="utf-8")
            self.assertIn("data:image/png;base64,", moved.read_text(encoding="utf-8"))

    def test_xlsx_only_does_not_write_html(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._root(d)
            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--xlsx", "--json"],
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT)})
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data.get("xlsxPath"), "test-report/report.xlsx")
            self.assertNotIn("htmlPath", data)
            self.assertTrue((root / "test-report/report.xlsx").exists())
            self.assertFalse((root / "test-report/report.html").exists())
