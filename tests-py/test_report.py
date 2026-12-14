"""report：闸门规则与 HTML 渲染（标准库 unittest）。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from aatpy.core.report import check, render_markdown
from aatpy.core.report_html import render as render_html

ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "20261211-100000-abcd"

RUN = {
    "schemaVersion": 1, "runId": RUN_ID, "startedAt": "2026-12-11T10:00:00+08:00", "durationMs": 1200,
    "fingerprint": {"os": "windows-amd64", "browser": "chrome", "runner": "pytest-playwright/1.66", "node": "3.12.14"},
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
    "fingerprint": {"os": "windows-amd64", "browser": "chrome", "runner": "pytest-playwright/1.66", "node": "3.12.14"},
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
        self.assertTrue(any("没有截图" in p and "evidence.enabled=false" in p for p in problems), problems)

    def test_clean_passes(self):
        self.assertEqual(check(RUN, triage(), PLAN, self.text()), [])

    def test_bad_triage_run_is_rejected(self):
        problems = check(RUN, triage(rid="OTHER"), PLAN, self.text())
        self.assertTrue(any("归因来自" not in p and "不是这一轮" in p for p in problems), problems)

    def test_missing_not_covered(self):
        problems = check(RUN, triage(), {"cases": []}, self.text())
        self.assertTrue(any("notCovered" in p for p in problems))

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


if __name__ == "__main__":
    unittest.main()
