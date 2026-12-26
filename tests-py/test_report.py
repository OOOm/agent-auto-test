"""report：闸门规则与 HTML 渲染（标准库 unittest）。"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from aatpy.core import runner as core_runner
from aatpy.core.report import check, env_summary, python_version, render_markdown, shot_step_label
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
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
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
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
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
                              cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})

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
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(r.returncode, 0, r.stderr)
            summary = (root / "test-report/summary.md").read_text(encoding="utf-8")
            html = (root / "test-report/report.html").read_text(encoding="utf-8")
        self.assertIn("Python 3.11.9", summary)
        self.assertIn("Python 3.11.9", html)
        self.assertNotIn("fingerprint.node", summary)




# ================================================================ ATO-2026-009（#146）：provenance 报告 + report --compare

import contextlib
import io
import shutil

from aatpy.cli.main import main as _cli_main
from aatpy.core.compare import build_compare, render_markdown as render_compare
from aatpy.core.report import provenance_summary


def _report_cli(args, cwd):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = _cli_main([*args, "--cwd", str(cwd)])
    return rc, out.getvalue(), err.getvalue()


def _simple_run(rid, statuses, provenance=None, error=False):
    cases = []
    for i, st in enumerate(statuses, start=1):
        c = {"id": f"CASE-0{i}", "title": f"标题 {i}", "status": st, "durationMs": 1,
             "artifacts": {"shots": [f".aat/runs/{rid}/shots/CASE-0{i}-01-001.png"]}}
        if error:
            c["error"] = {"message": "CANARY_ERR_009 raw failure", "stderr": "CANARY_STDERR_009"}
            c["title"] = "CANARY_TITLE_009"
        cases.append(c)
    s = {"total": len(statuses), "passed": statuses.count("passed"), "failed": statuses.count("failed"),
         "skipped": statuses.count("skipped")}
    doc = {"schemaVersion": 1, "runId": rid, "startedAt": "2026-12-16T10:00:00+08:00",
           "durationMs": 1, "fingerprint": {"os": "mac", "browser": "chrome", "runner": "pytest-playwright"},
           "evidence": {"enabled": True, "source": "runner"}, "summary": s, "cases": cases}
    if provenance is not None:
        doc["provenance"] = provenance
    return doc


def _report_project(root, runs, plan=None, config=None):
    root = Path(root)
    for rid, doc in runs.items():
        d = root / ".aat" / "runs" / rid
        (d / "shots").mkdir(parents=True, exist_ok=True)
        (d / "results.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    (root / "plan.json").write_text(json.dumps(plan or {
        "schemaVersion": 1, "feature": "对比", "notCovered": [{"what": "x", "reason": "y"}],
        "cases": [{"id": "CASE-01"}]}, ensure_ascii=False), encoding="utf-8")
    if config:
        (root / ".aat" / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return root


class ProvenanceReportTest(unittest.TestCase):
    def test_summary_wording_exact(self):
        self.assertEqual(provenance_summary({"mode": "fresh"}), "fresh（覆盖范围声明，非质量标签）")
        self.assertEqual(provenance_summary({"mode": "from-assets", "assetDigest": "sha256:" + "a" * 64}),
                         "from-assets · 资产 sha256:" + "a" * 64 + "（覆盖范围声明，非质量标签）")
        self.assertEqual(provenance_summary({"mode": "mixed", "assetDigest": "sha256:" + "b" * 64,
                                             "freshReconPages": ["home", "list"]}),
                         "mixed · 资产 sha256:" + "b" * 64 + " · 新增/变化页：home、list（覆盖范围声明，非质量标签）")

    def test_old_run_without_provenance_outputs_unchanged(self):
        run = json.loads(json.dumps(RUN))
        run.pop("provenance", None)
        md = render_markdown(run, triage(), PLAN)
        self.assertNotIn("来源：", md)
        html = render_html(run, triage(), PLAN, [], False)
        self.assertNotIn("来源", html)
        from aatpy.core.report_xlsx import build_xlsx
        book = _read_xlsx(build_xlsx(run, triage(), PLAN, [], scrub=None))
        self.assertNotIn("来源", [r[0] for r in book["汇总"]])
        self.assertEqual(list(book), ["汇总", "用例明细", "失败归因", "覆盖", "证据索引"])

    def test_md_html_xlsx_standalone_and_json_show_provenance(self):
        run = json.loads(json.dumps(RUN))
        prov = {"mode": "mixed", "assetDigest": "sha256:" + "c" * 64,
                "importedAt": "2026-12-16T20:00:00+08:00", "freshReconPages": ["home"]}
        run["provenance"] = prov
        line = f"- 来源：{provenance_summary(prov)}"
        md = render_markdown(run, triage(), PLAN)
        self.assertIn(line, md)
        self.assertLess(md.index("- 结果："), md.index(line), "来源行在结果行之后")
        html = render_html(run, triage(), PLAN, [], False)
        self.assertIn("来源", html)
        self.assertIn("mixed · 资产 sha256:" + "c" * 64, html)
        self.assertIn("新增/变化页：home", html)
        from aatpy.core.report_xlsx import build_xlsx
        rows = _read_xlsx(build_xlsx(run, triage(), PLAN, ["p"], scrub=None))["汇总"]
        self.assertEqual(rows[-1], ["来源", provenance_summary(prov)], "汇总 sheet 末尾增来源行")
        self.assertEqual(rows[1][0], "run-id")
        standalone = render_html(run, triage(), PLAN, [], False, standalone=True)
        self.assertIn("覆盖范围声明，非质量标签", standalone)

    def test_cli_provenance_json_and_old_json_no_key(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            old = _simple_run("R-OLD", ["passed"])
            _report_project(root, {"R-OLD": old})
            rc, out, err = _report_cli(["report", "--run", "R-OLD", "--json"], root)
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertNotIn("provenance", data)
            self.assertNotIn("compare", data)
            # 新 run 带 provenance
            prov = {"mode": "from-assets", "assetDigest": "sha256:" + "d" * 64,
                    "importedAt": "2026-12-16T20:00:00+08:00", "freshReconPages": []}
            new = _simple_run("R-NEW", ["passed"], provenance=prov)
            _report_project(root, {"R-NEW": new})
            rc, out, err = _report_cli(["report", "--run", "R-NEW", "--json", "--html", "--xlsx", "--standalone"], root)
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(data["provenance"], prov)
            self.assertNotIn("compare", data)
            self.assertIn("来源", (root / "test-report/summary.md").read_text(encoding="utf-8"))
            self.assertIn("from-assets · 资产 sha256:" + "d" * 64,
                          (root / "test-report/report.html").read_text(encoding="utf-8"))
            self.assertIn("来源", (root / "test-report/report-share.html").read_text(encoding="utf-8"))
            self.assertTrue((root / "test-report/report.xlsx").is_file())


class CompareReportTest(unittest.TestCase):
    def _docs(self):
        base = _simple_run("BASE", ["failed", "passed", "passed", "passed", "skipped"])
        cur = _simple_run("CUR", ["passed", "failed", "passed", "skipped", "passed"])
        # CASE-01 failed→passed fixed; CASE-02 passed→failed regressed; CASE-03 unchanged;
        # CASE-04 passed→skipped changed; CASE-05 skipped→passed changed; + CASE-06 new, CASE-07 removed
        cur["cases"].append({"id": "CASE-06", "title": "新", "status": "passed", "artifacts": {"shots": ["x"]}})
        base["cases"].append({"id": "CASE-07", "title": "旧", "status": "passed", "artifacts": {"shots": ["y"]}})
        base["summary"] = {"total": 6, "passed": 3, "failed": 1, "skipped": 2}
        cur["summary"] = {"total": 6, "passed": 4, "failed": 1, "skipped": 1}
        base["provenance"] = {"mode": "from-assets", "assetDigest": "sha256:" + "a" * 64,
                              "importedAt": "x", "freshReconPages": []}
        cur["provenance"] = {"mode": "fresh", "assetDigest": None, "importedAt": None, "freshReconPages": []}
        return base, cur

    def test_build_compare_transitions_summary_and_provenance(self):
        base, cur = self._docs()
        cmp = build_compare(base, cur, "BASE", "CUR")
        self.assertEqual(cmp["schemaVersion"], 1)
        self.assertFalse(cmp["sameRun"])
        self.assertEqual(cmp["summary"]["delta"], {"total": 0, "passed": 1, "failed": 0, "skipped": -1})
        c = cmp["cases"]
        self.assertEqual([x["id"] for x in c["fixed"]], ["CASE-01"])
        self.assertEqual([x["id"] for x in c["regressed"]], ["CASE-02"])
        self.assertEqual([x["id"] for x in c["unchanged"]], ["CASE-03"])
        self.assertEqual([x["id"] for x in c["changed"]], ["CASE-04", "CASE-05"])
        self.assertEqual([x["id"] for x in c["new"]], ["CASE-06"])
        self.assertEqual([x["id"] for x in c["removed"]], ["CASE-07"])
        self.assertEqual((c["baseTotal"], c["currentTotal"]), (6, 6))
        self.assertEqual(cmp["provenance"]["base"]["mode"], "from-assets")
        self.assertEqual(cmp["provenance"]["current"]["mode"], "fresh")
        self.assertIs(cmp["provenance"]["sameAssetDigest"], None, "fresh 侧 digest=null → sameAssetDigest=null")
        self.assertIs(cmp["provenance"]["changed"], True)
        # 两侧 digest 均非 null：相等/不等；changed 按 (mode,digest,freshPages) 比较
        b2, c2 = self._docs()
        c2["provenance"] = {"mode": "from-assets", "assetDigest": "sha256:" + "a" * 64,
                            "importedAt": "y", "freshReconPages": []}
        eq = build_compare(b2, c2, "BASE", "CUR")
        self.assertIs(eq["provenance"]["sameAssetDigest"], True)
        self.assertIs(eq["provenance"]["changed"], False)
        c2["provenance"] = {"mode": "mixed", "assetDigest": "sha256:" + "b" * 64,
                            "importedAt": "y", "freshReconPages": ["home"]}
        ne = build_compare(b2, c2, "BASE", "CUR")
        self.assertIs(ne["provenance"]["sameAssetDigest"], False)
        self.assertIs(ne["provenance"]["changed"], True)
        self.assertEqual(cmp["collectError"], {"base": False, "current": False})
        # 自比较
        same = build_compare(base, base, "BASE", "BASE")
        self.assertTrue(same["sameRun"])
        self.assertIs(same["provenance"]["changed"], False)
        # 旧 run unknown → changed null；两边 unknown → sameAssetDigest null
        old1, old2 = _simple_run("A", ["passed"]), _simple_run("B", ["failed"])
        u = build_compare(old1, old2, "A", "B")
        self.assertEqual(u["provenance"]["base"], {"mode": "unknown", "assetDigest": None, "freshReconPages": []})
        self.assertIsNone(u["provenance"]["sameAssetDigest"])
        self.assertIsNone(u["provenance"]["changed"])
        # 重复 id 取首次 + warning
        dup = _simple_run("D", ["passed"])
        dup["cases"].append({"id": "CASE-01", "title": "重复", "status": "failed"})
        d = build_compare(dup, dup, "D", "D")
        self.assertEqual(d["warnings"], ["duplicate-case-id"])
        self.assertEqual([x["id"] for x in d["cases"]["unchanged"]], ["CASE-01"])

    def test_compare_md_structure_and_no_raw_error_title(self):
        base, cur = self._docs()
        base["cases"][0]["error"] = {"message": "CANARY_ERR_009", "stderr": "CANARY_STDERR_009"}
        base["cases"][0]["title"] = "CANARY_TITLE_009"
        cur["cases"][1]["error"] = {"message": "CANARY_CUR_009"}
        cur["collectError"] = {"message": "CANARY_COLLECT_009", "stderr": "CANARY_STDERR_009"}
        cmp = build_compare(base, cur, "BASE", "CUR")
        md = render_compare(cmp)
        self.assertTrue(md.startswith("# 运行对比 · BASE → CUR"))
        for part in ("## 汇总", "## 状态迁移", "## 来源", "## collectError", "不构成质量结论", "独立文件不改变默认报告"):
            self.assertIn(part, md)
        for bad in ("CANARY_ERR_009", "CANARY_STDERR_009", "CANARY_TITLE_009", "CANARY_CUR_009", "CANARY_COLLECT_009"):
            self.assertNotIn(bad, md)
        self.assertIn("true", md.split("## collectError")[1])

    def test_cli_compare_default_files_byte_identical_and_compare_md(self):
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            base = _simple_run("BASE", ["passed", "failed"])
            cur = _simple_run("CUR", ["passed", "passed"])
            base["provenance"] = {"mode": "fresh", "assetDigest": None, "importedAt": None, "freshReconPages": []}
            cur["provenance"] = {"mode": "from-assets", "assetDigest": "sha256:" + "e" * 64,
                                 "importedAt": "2026-12-16T20:00:00+08:00", "freshReconPages": []}
            r1 = _report_project(Path(d1), {"BASE": base, "CUR": cur})
            r2 = _report_project(Path(d2), {"BASE": base, "CUR": cur})
            flags = ["--run", "CUR", "--html", "--xlsx", "--standalone", "--no-log"]
            rc1, out1, err1 = _report_cli(["report", *flags], r1)
            self.assertEqual(rc1, 0, err1)
            rc2, out2, err2 = _report_cli(["report", *flags, "--compare", "BASE"], r2)
            self.assertEqual(rc2, 0, err2)
            for name in ("summary.md", "report.html", "report.xlsx", "report-share.html"):
                self.assertEqual((r1 / "test-report" / name).read_bytes(), (r2 / "test-report" / name).read_bytes(),
                                 f"默认文件 {name} 有无 --compare 逐字节相同")
            self.assertFalse((r1 / "test-report/compare.md").exists())
            cm = (r2 / "test-report/compare.md").read_text(encoding="utf-8")
            self.assertIn("# 运行对比 · BASE → CUR", cm)
            self.assertIn("from-assets", cm)
            self.assertIn("sha256:" + "e" * 64, cm)
            # 文本 render 含对比行
            rc, text, _ = _report_cli(["report", "--run", "CUR", "--compare", "BASE", "--no-log"], r2)
            self.assertEqual(rc, 0)
            self.assertIn("对比：test-report/compare.md", text)
            # 不传 compare 不删旧 compare.md
            (r2 / "test-report/compare.md").write_text("OLD", encoding="utf-8")
            rc, _, _ = _report_cli(["report", "--run", "CUR", "--no-log"], r2)
            self.assertEqual((r2 / "test-report/compare.md").read_text(encoding="utf-8"), "OLD")

    def test_cli_compare_json_schema_and_check_semantics(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            base = _simple_run("BASE", ["passed"])
            cur = _simple_run("CUR", ["passed"], provenance={
                "mode": "mixed", "assetDigest": "sha256:" + "f" * 64,
                "importedAt": "i", "freshReconPages": ["home"]})
            _report_project(root, {"BASE": base, "CUR": cur})
            rc, out, err = _report_cli(["report", "--run", "CUR", "--compare", "BASE", "--json", "--no-log"], root)
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(data["comparePath"], "test-report/compare.md")
            cmp = data["compare"]
            self.assertEqual(cmp["baseRunId"], "BASE")
            self.assertEqual(cmp["currentRunId"], "CUR")
            self.assertEqual(cmp["provenance"]["base"]["mode"], "unknown")
            self.assertEqual(cmp["provenance"]["current"]["mode"], "mixed")
            self.assertIs(cmp["provenance"]["sameAssetDigest"], None)
            self.assertIs(cmp["provenance"]["changed"], None)
            # same run
            rc, out, _ = _report_cli(["report", "--run", "CUR", "--compare", "CUR", "--json", "--no-log"], root)
            self.assertEqual(rc, 0)
            self.assertIs(json.loads(out)["compare"]["sameRun"], True)
            # --check 只看当前 problems：空 run → exit 1（即使有 compare）
            empty = _simple_run("EMPTY", [])
            _report_project(root, {"EMPTY": empty})
            rc, out, err = _report_cli(["report", "--run", "EMPTY", "--compare", "BASE", "--check", "--json", "--no-log"], root)
            self.assertEqual(rc, 1, err)
            self.assertFalse(json.loads(out)["ok"])
            self.assertTrue(json.loads(out)["comparePath"])

    def test_cli_compare_usage_and_bad_runs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _report_project(root, {"BASE": _simple_run("BASE", ["passed"]), "CUR": _simple_run("CUR", ["passed"])})
            cases = [
                (["report", "--compare", "--json"], 2, "usage.bad-value"),
                (["report", "--compare", "", "--json"], 2, "usage.bad-value"),
                (["report", "--run", "CUR", "--compare", "MISSING", "--json"], 1, "content.run-not-found"),
            ]
            for args, want_rc, want in cases:
                with self.subTest(args=args):
                    rc, out, err = _report_cli([*args, "--no-log"], root)
                    self.assertEqual(rc, want_rc, err)
                    self.assertEqual(json.loads(out)["error"]["code"], want)
            # 坏 base JSON
            bad = root / ".aat/runs/BAD/results.json"
            bad.parent.mkdir(parents=True)
            bad.write_text("{bad", encoding="utf-8")
            rc, out, _ = _report_cli(["report", "--run", "CUR", "--compare", "BAD", "--json", "--no-log"], root)
            self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.run-bad-json"))
            # 坏 current JSON
            curp = root / ".aat/runs/CUR/results.json"
            good = curp.read_text(encoding="utf-8")
            curp.write_text("{bad", encoding="utf-8")
            rc, out, _ = _report_cli(["report", "--run", "CUR", "--compare", "BASE", "--json", "--no-log"], root)
            self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.run-bad-json"))
            # 根非对象/cases 非 list
            curp.write_text('{"runId":"CUR","cases":{}}', encoding="utf-8")
            rc, out, _ = _report_cli(["report", "--run", "CUR", "--compare", "BASE", "--json", "--no-log"], root)
            self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.run-bad-json"))
            curp.write_text(good, encoding="utf-8")
            # 无 current → content.no-run（去掉 --run 且 runs 全删）
            shutil.rmtree(root / ".aat/runs")
            rc, out, _ = _report_cli(["report", "--compare", "BASE", "--json", "--no-log"], root)
            self.assertEqual((rc, json.loads(out)["error"]["code"]), (1, "content.no-run"))

    def test_cli_compare_scrubs_canaries_and_handles_combos(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            base = _simple_run("BASE", ["failed"], error=True)
            cur = _simple_run("CUR", ["passed"])
            base["cases"][0]["error"] = {"message": "CANARY_ERR_009", "stderr": "CANARY_STDERR_009"}
            cur["cases"][0]["title"] = "CANARY_TITLE_009"
            _report_project(root, {"BASE": base, "CUR": cur},
                            config={"baseUrl": "https://***@h/x?token=***"})
            rc, out, err = _report_cli(["report", "--run", "CUR", "--compare", "BASE", "--html", "--xlsx",
                                        "--standalone", "--json"], root)
            self.assertEqual(rc, 0, err)
            cm = (root / "test-report/compare.md").read_text(encoding="utf-8")
            for bad in ("CANARY_ERR_009", "CANARY_STDERR_009", "CANARY_TITLE_009"):
                self.assertNotIn(bad, cm)
                self.assertNotIn(bad, out + err)
            self.assertTrue((root / "test-report/compare.md").is_file())
            self.assertIn("compare", json.loads(out))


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
                               env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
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
                               env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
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
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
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
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data.get("xlsxPath"), "test-report/report.xlsx")
            self.assertNotIn("htmlPath", data)
            self.assertTrue((root / "test-report/report.xlsx").exists())
            self.assertFalse((root / "test-report/report.html").exists())


class ShotTimingTest(unittest.TestCase):
    """v0.9.16（#176 A）：报告识别 step=101「断言后」；md / html / standalone / xlsx；--check 不新增规则。"""

    RUN_ID = "20261217-100000-aftr"
    PLAN = {"schemaVersion": 1, "feature": "演示", "notCovered": [{"what": "审批", "reason": "不测"}],
            "cases": [{"id": "CASE-01"}, {"id": "CASE-02"}]}

    def run_doc(self):
        return {
            "schemaVersion": 1, "runId": self.RUN_ID, "startedAt": "2026-12-17T10:00:00+08:00",
            "durationMs": 1200,
            "fingerprint": {"os": "macos-arm64", "browser": "chrome", "runner": "playwright-node/1.66"},
            "evidence": {"enabled": True, "source": "runner"},
            "summary": {"total": 2, "passed": 1, "failed": 1, "skipped": 0, "flaky": 0},
            "cases": [
                {"id": "CASE-01", "title": "列表有数据", "status": "passed", "durationMs": 10,
                 "shotIndex": [
                     {"step": 99, "label": "断言前：minRows+contains", "file": "CASE-01-99-001.png"},
                     {"step": 101, "label": "断言后：全部断言通过", "file": "CASE-01-101-002.png"},
                 ],
                 "artifacts": {"shots": [
                     f".aat/runs/{self.RUN_ID}/shots/CASE-01-99-001.png",
                     f".aat/runs/{self.RUN_ID}/shots/CASE-01-101-002.png",
                 ]}},
                {"id": "CASE-02", "title": "挂了", "status": "failed", "durationMs": 20,
                 "shotIndex": [
                     {"step": 99, "label": "断言前：text", "file": "CASE-02-99-001.png"},
                     {"step": 100, "label": "失败", "file": "CASE-02-100-002.png"},
                 ],
                 "artifacts": {"shots": [
                     f".aat/runs/{self.RUN_ID}/shots/CASE-02-99-001.png",
                     f".aat/runs/{self.RUN_ID}/shots/CASE-02-100-002.png",
                 ], "trace": f".aat/runs/{self.RUN_ID}/test-results/x-CASE-02/trace.zip"}},
            ],
        }

    def triage(self):
        return {"schemaVersion": 1, "runId": self.RUN_ID,
                "items": [{"caseId": "CASE-02", "class": "A"}], "stillUndetermined": []}

    def test_shot_step_label_mapping(self):
        self.assertEqual(shot_step_label(99), "断言前")
        self.assertEqual(shot_step_label(101), "断言后")
        self.assertEqual(shot_step_label(100), "第 100 步")
        self.assertEqual(shot_step_label(1), "第 1 步")
        self.assertEqual(shot_step_label(None), "第 None 步")

    def test_markdown_renders_after_assertion_caption(self):
        md = render_markdown(self.run_doc(), self.triage(), self.PLAN)
        self.assertIn("断言前 · 断言前：minRows+contains", md)
        self.assertIn("断言后 · 断言后：全部断言通过", md)
        self.assertIn("第 100 步 · 失败", md)
        self.assertLess(md.index("断言前 · 断言前：minRows+contains"),
                        md.index("断言后 · 断言后：全部断言通过"), "按 shotIndex 顺序：99 在 101 前")
        self.assertLess(md.index("断言后 · 断言后：全部断言通过"), md.index("第 100 步 · 失败"))
        self.assertNotIn("第 101 步", md)
        # 即使 101 的文件名按字典序排在 99 前，也不影响渲染顺序（按 shotIndex，不按文件名）
        self.assertLess("CASE-01-101-002.png", "CASE-01-99-001.png")

    def test_html_renders_after_assertion_caption(self):
        html = render_html(self.run_doc(), self.triage(), self.PLAN, [], True)
        self.assertIn("<figcaption>断言前 · 断言前：minRows+contains</figcaption>", html)
        self.assertIn("<figcaption>断言后 · 断言后：全部断言通过</figcaption>", html)
        self.assertIn("<figcaption>第 100 步 · 失败</figcaption>", html)
        self.assertLess(html.index("<figcaption>断言前 · 断言前：minRows+contains</figcaption>"),
                        html.index("<figcaption>断言后 · 断言后：全部断言通过</figcaption>"))

    def test_standalone_inherits_after_assertion_caption(self):
        html = render_html(self.run_doc(), self.triage(), self.PLAN, [], True, standalone=True)
        self.assertIn("<figcaption>断言后 · 断言后：全部断言通过</figcaption>", html)
        self.assertIn("单文件分享版", html)

    def test_xlsx_evidence_index_step_101_and_label(self):
        from aatpy.core.report_xlsx import SHEETS, build_xlsx
        book = _read_xlsx(build_xlsx(self.run_doc(), self.triage(), self.PLAN, [], scrub=None))
        self.assertEqual(list(book), list(SHEETS), "sheet 数不变")
        ev = book["证据索引"]
        self.assertEqual(ev[0], ["用例", "step", "label", "图片相对路径", "事件流", "trace"],
                         "表头 6 列不变")
        row101 = [r for r in ev[1:] if len(r) > 1 and r[1] == "101"]
        self.assertEqual(len(row101), 1, ev)
        self.assertEqual(row101[0][0], "CASE-01")
        self.assertEqual(row101[0][2], "断言后：全部断言通过")
        self.assertEqual(row101[0][3], "evidence/shots/CASE-01-101-002.png")
        flat = " ".join(" ".join(r) for r in ev[1:])
        self.assertIn("失败", flat, "xlsx 保留 step=100 + label=失败")
        self.assertIn("CASE-01-101-002.png", flat)

    def test_report_check_does_not_require_after_shot(self):
        plan = self.PLAN
        run = self.run_doc()
        self.assertEqual(check(run, self.triage(), plan, render_markdown(run, self.triage(), plan)), [])
        # 旧 run：passed 只有 99（无 101）→ 仍 []；failed 99+100 → 仍 []
        old = self.run_doc()
        old["cases"][0]["shotIndex"] = old["cases"][0]["shotIndex"][:1]
        old["cases"][0]["artifacts"]["shots"] = old["cases"][0]["artifacts"]["shots"][:1]
        md_old = render_markdown(old, self.triage(), plan)
        problems = check(old, self.triage(), plan, md_old)
        self.assertEqual(problems, [], "旧 run（通过用例只有 99）必须仍通过 --check")
        self.assertNotIn("断言后", md_old)
        self.assertFalse(any("101" in p for p in problems))
        # 99+101 → 也不拦；failed 99+100 → 不拦
        md = render_markdown(run, self.triage(), plan)
        self.assertEqual(check(run, self.triage(), plan, md), [])
        self.assertFalse(any("断言后" in p or "101" in p for p in check(run, self.triage(), plan, md)))

    def test_standalone_embeds_after_shot_and_check_passes(self):
        """端到端：101 图也内嵌进单文件分享版；--check 对 99+101 通过。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self.run_doc()
            run_dir = root / ".aat" / "runs" / self.RUN_ID
            (run_dir / "shots").mkdir(parents=True)
            for name, byte in (("CASE-01-99-001.png", b"1"), ("CASE-01-101-002.png", b"2"),
                               ("CASE-02-99-001.png", b"3"), ("CASE-02-100-002.png", b"4")):
                (run_dir / "shots" / name).write_bytes(b"\x89PNG\r\n\x1a\n" + byte * 100)
            (run_dir / "results.json").write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
            (root / ".aat" / "triage.json").write_text(json.dumps(self.triage(), ensure_ascii=False),
                                                       encoding="utf-8")
            (root / "plan.json").write_text(json.dumps(self.PLAN, ensure_ascii=False), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "aatpy", "report", "--standalone", "--check", "--json"],
                               cwd=root, capture_output=True, text=True, env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            data = json.loads(r.stdout)
            self.assertTrue(data.get("ok"), data)
            share = (root / "test-report" / "report-share.html").read_text(encoding="utf-8")
            self.assertIn("<figcaption>断言后 · 断言后：全部断言通过</figcaption>", share)
            self.assertEqual(share.count('src="data:image/png;base64,'), 4, "101 图也内嵌（4 张图各一次）")
            self.assertNotIn("evidence/shots/", share)


class BlankShotReportTest(unittest.TestCase):
    """v0.9.18 / #184 R2-2：blank 截图行尾后缀；report --check 判定不变。"""

    def test_blank_shot_line_suffix(self):
        run = copy.deepcopy(RUN)
        run["cases"][0]["shotIndex"][0].update({"blank": True, "textLength": 0,
                                                "visibleElements": 0})
        md = render_markdown(run, triage(), PLAN)
        self.assertIn("疑似空白（可能未渲染/登录态过期）", md)
        base_md = render_markdown(RUN, triage(), PLAN)
        self.assertNotIn("疑似空白", base_md)
        self.assertEqual(check(run, triage(), PLAN, md),
                         check(RUN, triage(), PLAN, base_md),
                         "blank 不改变 report --check 的判定集合")

    def test_blank_false_has_no_suffix(self):
        run = copy.deepcopy(RUN)
        run["cases"][0]["shotIndex"][0].update({"blank": False})
        self.assertNotIn("疑似空白", render_markdown(run, triage(), PLAN))
