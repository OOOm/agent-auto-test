"""关键命令的 CLI 级行为测试（标准库 unittest）。

任务 ATO-2026-011 / P1-4：run / gen / triage / decide / recon / doctor / pipeline
原先只有 core 函数测试，命令层（main() 分发 → 退出码 → stdout/stderr → 落盘副作用）
没有任何断言。这里统一走 `main(argv)`（in-process，但和 `python -m aatpy` 同一条
分发路径），外部依赖（pytest 子进程、playwright）一律打桩，离线可跑。

每条测试都对应 PR 里的一个反向变异：把被测实现改坏，这条测试必须红。
"""
import io
import json
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aatpy.cli.main import main

# ---------------------------------------------------------------- 公共夹具


def run_cli(argv):
    """与 `python -m aatpy ...` 同一条分发路径；返回 (rc, stdout, stderr)。"""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def force_pytest(root: Path) -> None:
    """这些用例测的是 Python 执行器；默认已经是 Node，所以显式写回 pytest。"""
    write_json(Path(root) / ".aat" / "config.json",
               {"runner": {"kind": "pytest"}, "browser": {"driver": "pytest"}})


def write_json(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


FACTS = {
    "schemaVersion": 1,
    "page": "index",
    "url": "http://x/index.html",
    "title": "演示页",
    "anchors": [
        {"id": "anchor-1", "locator": "getByRole('button', { name: '登录' })",
         "role": "button", "name": "登录", "stability": "high"},
        {"id": "anchor-2", "locator": "getByLabel('用户名')", "stability": "high"},
    ],
    "stats": {"nodes": 2, "anchors": 2},
}

PLAN = {
    "schemaVersion": 1,
    "feature": "登录与任务列表",
    "notCovered": [{"what": "并发", "reason": "本轮不做"}],
    "cases": [{
        "id": "CASE-01", "title": "登录页可用", "priority": "P0", "page": "index",
        "steps": [{"action": "click", "anchorId": "anchor-1"}],
        "assert": {"type": "text", "anchorId": "anchor-2", "expected": "用户名"},
    }],
}


def make_locked_project(root: Path, plan: dict | None = None, facts: dict | None = None, lock: bool = True) -> None:
    """plan + facts + plan.lock.json 的最小可生成工程（与 test_gen 同形）。"""
    from aatpy.core.gen import plan_hash

    plan = plan if plan is not None else PLAN
    if facts is not False:
        write_json(root / ".aat" / "facts" / "index.json", facts if facts is not None else FACTS)
    write_json(root / "plan.json", plan)
    if lock:
        write_json(root / ".aat" / "plan.lock.json",
                   {"schemaVersion": 1, "hash": plan_hash(plan)})


def make_run(root: Path, run_id: str, cases: list[dict], **over) -> Path:
    """写一份 run results.json（triage/decide/report 的输入）。"""
    doc = {
        "schemaVersion": 1, "runId": run_id, "startedAt": "2026-12-14T10:00:00+08:00",
        "durationMs": 10,
        "fingerprint": {"os": "darwin-arm64", "browser": "chrome", "runner": "pytest-playwright/1.66"},
        "evidence": {"enabled": False, "source": "runner"},
        "summary": {
            "total": len(cases),
            "passed": sum(1 for c in cases if c["status"] == "passed"),
            "failed": sum(1 for c in cases if c["status"] == "failed"),
            "skipped": sum(1 for c in cases if c["status"] == "skipped"),
            "flaky": 0,
        },
        "cases": cases,
    }
    doc.update(over)
    path = root / ".aat" / "runs" / run_id / "results.json"
    write_json(path, doc)
    return path


class _Proc:
    def __init__(self, rc, stderr="", stdout=""):
        self.returncode = rc
        self.stderr = stderr
        self.stdout = stdout


def fake_pytest(report_tests, rc, stderr=""):
    """伪造 pytest 子进程：按 --json-report-file 落报告，返回指定退出码。"""
    def fake(cmd, **kwargs):
        arg = next(a for a in cmd if a.startswith("--json-report-file="))
        Path(arg.split("=", 1)[1]).write_text(
            json.dumps({"tests": report_tests}, ensure_ascii=False), encoding="utf-8")
        return _Proc(rc, stderr)
    return fake


def only_results(root: Path) -> dict:
    root = Path(root)
    files = list((root / ".aat" / "runs").glob("*/results.json"))
    assert len(files) == 1, files
    return read_json(files[0])


# ---------------------------------------------------------------- run


class ErrorJsonExitCodeTest(unittest.TestCase):
    """0.9.6 实测：PowerShell 下 process exitCode 可能被吞成 0 → --json 的 error 也带真实 exitCode。"""

    def test_error_json_carries_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = run_cli(["log", "show", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 2, err)
            doc = json.loads(out)
            self.assertEqual(doc["exitCode"], 2)
            self.assertEqual(doc["error"]["code"], "usage.missing-arg")
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = run_cli(["plan", "lint", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            doc = json.loads(out)
            self.assertEqual(doc["exitCode"], 1)
            self.assertIn("error", doc)


class StatusNextTest(unittest.TestCase):
    """0.9.6 反馈 3：报告已生成后 status 仍提示「下一步：aatpy report --html --check」。"""

    def _done_project(self, d):
        root = Path(d)
        (root / ".aat" / "facts").mkdir(parents=True)
        (root / ".aat" / "facts" / "index.json").write_text("{}", encoding="utf-8")
        write_json(root / "plan.json", {"schemaVersion": 1, "feature": "x", "cases": []})
        write_json(root / ".aat" / "plan.lock.json", {})
        write_json(root / ".aat" / "gen.json", {"files": []})
        write_json(root / ".aat" / "session.json", {"sessionId": "x"})
        (root / ".aat" / "runs" / "R1").mkdir(parents=True)
        write_json(root / ".aat" / "runs" / "R1" / "results.json", {"runId": "R1"})
        (root / "test-report").mkdir()
        (root / "test-report" / "report.html").write_text("<html></html>", encoding="utf-8")

    def test_all_steps_done_does_not_ask_for_report_again(self):
        with tempfile.TemporaryDirectory() as d:
            self._done_project(d)
            rc, out, err = run_cli(["status", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["next"], "")
            rc, out, err = run_cli(["status", "--cwd", d, "--no-log"])
            self.assertNotIn("下一步：aatpy report --html --check", out)
            self.assertIn("全部步骤已完成", out)
            self.assertIn("report.html", out)

    def test_missing_report_still_points_to_report(self):
        with tempfile.TemporaryDirectory() as d:
            self._done_project(d)
            (Path(d) / "test-report" / "report.html").unlink()
            rc, out, err = run_cli(["status", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(json.loads(out)["next"], "aatpy report --html --check")


class RunCommandCliTest(unittest.TestCase):
    def test_missing_tests_dir_is_env_error(self):
        """run ①：没有 tests 目录 → exit 3 env.tests-missing，不启动 pytest。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            with patch("aatpy.cli.commands.run.subprocess.run") as sub:
                rc, out, err = run_cli(["run", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 3, err)
            self.assertEqual(json.loads(out)["error"]["code"], "env.tests-missing")
            self.assertIn("env.tests-missing", err)
            self.assertIn("没有测试目录 tests", err)
            self.assertIn("修复：", err)
            sub.assert_not_called()

    def test_missing_pytest_maps_to_env_error(self):
        """run ②：python -m pytest 起不来（rc=1 且没有报告）→ env.run-report-missing。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            (Path(d) / "tests").mkdir()
            proc = _Proc(1, "No module named pytest")
            with patch("aatpy.cli.commands.run.subprocess.run", return_value=proc):
                rc, out, err = run_cli(["run", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 3, err)
            self.assertEqual(json.loads(out)["error"]["code"], "env.run-report-missing")
            self.assertIn("env.run-report-missing", err)
            self.assertIn("pytest 没有产出 JSON 报告", err)

    def test_zero_collected_is_content_error(self):
        """run：rc=0 但收集到 0 条也是空跑 → content.run-failed，结果仍落盘。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            (Path(d) / "tests").mkdir()
            with patch("aatpy.cli.commands.run.subprocess.run", side_effect=fake_pytest([], 0)):
                rc, out, err = run_cli(["run", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.run-failed")
            self.assertIn("0 条用例", err)
            doc = only_results(d)
            self.assertEqual(doc["summary"]["total"], 0)
            self.assertIn("0 条用例", doc["collectError"]["message"])
            self.assertEqual(doc["collectError"]["exitCode"], 0)

    def test_workers_and_trace_flags_validation_and_forwarding(self):
        """1.1（0.9.6 反馈）：run --workers / --trace 校验 + 透传到 Node 执行器。"""
        import aatpy.core.node_runner as node_runner
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tests").mkdir()
            for args in (["--workers", "abc"], ["--workers", "0"], ["--trace", "bogus"]):
                with self.subTest(args=args):
                    rc, out, err = run_cli(["run", "--cwd", d, "--no-log", "--json", *args])
                    self.assertEqual(rc, 2, err)
                    self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
            rc, out, err = run_cli(["run", "--workers", "1", "--driver", "pytest",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 2, err)
            self.assertIn("只对 Node", err)
            seen = {}

            def fake(root, run_dir, config, **kw):
                seen.update(kw)
                return ({"schemaVersion": 1, "runId": run_dir.name,
                         "summary": {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "flaky": 0},
                         "cases": []}, 0)

            with patch.object(node_runner, "run_node", side_effect=fake):
                rc, out, err = run_cli(["run", "--workers", "1", "--trace", "off",
                                        "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            self.assertEqual((seen.get("workers"), seen.get("trace")), (1, "off"))

    def test_run_id_links_audit_log_for_log_show(self):
        """0.9.6 实测：results.json 的 runId 在 .aat/logs/ 下没有同名日志 → log show 报 run-not-found。

        现在 run 用本次命令的审计 runId → log show <runId> 能看事件 + results。
        """
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            (root / "tests").mkdir()
            tests = [{"nodeid": "tests/test_x.py::test_case_01_ok", "outcome": "passed",
                      "duration": 0.1}]
            with patch("aatpy.cli.commands.run.subprocess.run", side_effect=fake_pytest(tests, 0)):
                rc, out, err = run_cli(["run", "--cwd", d, "--json"])
            self.assertEqual(rc, 0, err)
            run_id = json.loads(out)["runId"]
            self.assertTrue((root / ".aat" / "logs" / f"{run_id}.jsonl").is_file(),
                            "results.json 的 runId 要有同名审计日志")
            rc2, out2, err2 = run_cli(["log", "show", run_id, "--cwd", d, "--json"])
            self.assertEqual(rc2, 0, err2)
            shown = json.loads(out2)
            self.assertEqual(shown["runId"], run_id)
            self.assertEqual(shown["results"]["summary"]["passed"], 1)
            self.assertTrue(any(e.get("event") == "command.end" for e in shown["events"]))

    def test_results_structure_and_exit_code_mapping(self):
        """run ④：正常跑 + mock pytest → results.json 结构 + exitCode 0/1 映射。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            (root / "tests").mkdir()
            ok_tests = [{"nodeid": "tests/test_登录.py::test_case_01_可用",
                         "outcome": "passed", "duration": 0.12}]
            with patch("aatpy.cli.commands.run.subprocess.run", side_effect=fake_pytest(ok_tests, 0)):
                rc, out, err = run_cli(["run", "--run", "R-OK", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(data["exitCode"], 0)
            self.assertEqual(data["summary"], {"total": 1, "passed": 1, "failed": 0,
                                               "skipped": 0, "flaky": 0})
            doc = read_json(root / ".aat" / "runs" / "R-OK" / "results.json")
            for key in ("schemaVersion", "runId", "startedAt", "durationMs", "command",
                        "fingerprint", "evidence", "summary", "cases"):
                self.assertIn(key, doc)
            self.assertEqual(doc["runId"], "R-OK")
            self.assertEqual(doc["cases"][0]["id"], "CASE-01")
            self.assertEqual(doc["cases"][0]["status"], "passed")
            self.assertFalse(doc["evidence"]["enabled"])

            bad_tests = [{"nodeid": "tests/test_登录.py::test_case_01_可用", "outcome": "failed",
                          "duration": 0.2,
                          "call": {"longrepr": "AssertionError: expect(locator).to_have_text() failed"}}]
            with patch("aatpy.cli.commands.run.subprocess.run", side_effect=fake_pytest(bad_tests, 1)):
                rc, out, err = run_cli(["run", "--run", "R-FAIL", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            data = json.loads(out)
            self.assertEqual(data["exitCode"], 1)
            self.assertEqual(data["summary"]["failed"], 1)
            doc = read_json(root / ".aat" / "runs" / "R-FAIL" / "results.json")
            self.assertEqual(doc["cases"][0]["status"], "failed")
            self.assertIn("AssertionError", doc["cases"][0]["error"]["message"])
            self.assertNotIn("collectError", doc)

    def test_smoke_passes_marker_and_records_command(self):
        """run ⑤：--smoke 必须真的把 `-m smoke` 传给 pytest，并记进 command。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            (Path(d) / "tests").mkdir()
            tests = [{"nodeid": "tests/test_x.py::test_case_01_ok", "outcome": "passed", "duration": 0.1}]
            seen = {}

            def capture(cmd, **kwargs):
                seen["cmd"] = cmd
                return fake_pytest(tests, 0)(cmd, **kwargs)

            with patch("aatpy.cli.commands.run.subprocess.run", side_effect=capture):
                rc, out, err = run_cli(["run", "--smoke", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            cmd = seen["cmd"]
            self.assertTrue(any(cmd[i] == "-m" and cmd[i + 1] == "smoke"
                                for i in range(len(cmd) - 1)), cmd)
            doc = only_results(d)
            self.assertEqual(doc["command"], "aatpy run --smoke")

    def test_evidence_attaches_shots_and_events_to_case(self):
        """run：_evidence 坏掉（返回空 dict）时，这条必须红。

        审计用「把 run._evidence 改成返回空 dict，209 条测试仍全绿」证明没有行为测试。
        """
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            (root / "tests").mkdir()
            run_dir = root / ".aat" / "runs" / "R-EVT"
            (run_dir / "shots").mkdir(parents=True)
            (run_dir / "shots" / "index.jsonl").write_text(
                json.dumps({"caseId": "CASE-01", "step": 1, "label": "登录页",
                            "file": "s1.png", "schemaVersion": 1}, ensure_ascii=False) + "\n",
                encoding="utf-8")
            (run_dir / "events").mkdir(parents=True)
            (run_dir / "events" / "CASE-01.jsonl").write_text('{"kind":"console"}\n', encoding="utf-8")

            tests = [{"nodeid": "tests/test_x.py::test_case_01", "outcome": "passed", "duration": 0.1}]
            with patch("aatpy.cli.commands.run.subprocess.run", side_effect=fake_pytest(tests, 0)):
                rc, out, err = run_cli(["run", "--run", "R-EVT", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            doc = read_json(run_dir / "results.json")
            self.assertTrue(doc["evidence"]["enabled"])
            case = doc["cases"][0]
            self.assertEqual(case["artifacts"]["shots"], [".aat/runs/R-EVT/shots/s1.png"])
            self.assertEqual(case["artifacts"]["events"], ".aat/runs/R-EVT/events/CASE-01.jsonl")
            self.assertEqual(case["shotIndex"][0]["label"], "登录页")


# ---------------------------------------------------------------- gen


class GenCommandCliTest(unittest.TestCase):
    def test_no_facts_is_content_error(self):
        """gen ①：没有事实卡 → exit 1 content.facts-missing（不落半成品）。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            make_locked_project(Path(d), facts=False)
            rc, out, err = run_cli(["gen", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.facts-missing")
            self.assertIn("content.facts-missing", err)
            self.assertIn("aat recon", err)
            self.assertFalse((Path(d) / "tests").exists())
            self.assertFalse((Path(d) / ".aat" / "gen.json").exists())

    def test_generates_files_and_manifest(self):
        """gen ②：正常生成 → 3 个文件 + .aat/gen.json（sha256 清单）。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            make_locked_project(root)
            rc, out, err = run_cli(["gen", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 0, err)
            self.assertIn("生成 3 个文件", out)
            expected = ["tests/test_登录与任务列表.py", "support/evidence.py",
                        "support/pages/登录与任务列表.py"]
            for rel in expected:
                self.assertTrue((root / rel).is_file(), rel)
            self.assertIn("expect(", (root / expected[0]).read_text(encoding="utf-8"))

            rc, out, err = run_cli(["gen", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertFalse(data["dryRun"])
            self.assertEqual(data["files"], expected)
            manifest = read_json(root / ".aat" / "gen.json")
            self.assertEqual([f["path"] for f in manifest["files"]], expected)
            self.assertTrue(all(f["sha256"].startswith("sha256:") for f in manifest["files"]))

    def test_plan_changed_is_content_error(self):
        """gen：plan 在 lock 之后被改过 → exit 1 content.plan-changed（run 侧由 gen 负责）。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            make_locked_project(root)
            changed = json.loads(json.dumps(PLAN))
            changed["cases"][0]["title"] = "登录页可用（改了）"
            write_json(root / "plan.json", changed)
            rc, out, err = run_cli(["gen", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.plan-changed")
            self.assertIn("plan 在 lock 之后被改过", err)
            self.assertIn("aat plan lock", err)
            self.assertFalse((root / "tests").exists())


# ---------------------------------------------------------------- triage


class TriageCommandCliTest(unittest.TestCase):
    def test_no_run_is_content_error(self):
        """triage ①：没有任何 run → exit 1 content.no-run。"""
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = run_cli(["triage", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.no-run")
            self.assertIn("content.no-run", err)
            self.assertIn("先跑 aatpy run", err)

    def test_apply_with_decision_merges_class_and_writes_triage_json(self):
        """triage ②：有失败 → 规则命中 + 本轮决策合并 → .aat/triage.json、exit 0。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            results = make_run(root, "R-TRI", [
                {"id": "CASE-01", "title": "找不到元素", "status": "failed",
                 "error": {"message": "strict mode violation: resolved to 0 elements",
                           "stackFirstLine": "strict mode violation"}},
            ])
            write_json(root / "decision.json", {
                "caseId": "CASE-01", "class": "A", "action": "修锚点",
                "rationale": "元素定位器失效，手工确认页面上已改名，按用例/锚点问题处理。",
                "evidence": [".aat/runs/R-TRI/results.json"],
            })
            rc, out, err = run_cli(["decide", "--kind", "triage", "--file", "decision.json",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)

            rc, out, err = run_cli(["triage", "--apply", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(data["path"], ".aat/triage.json")
            self.assertEqual(data["stillUndetermined"], [])
            item = data["items"][0]
            self.assertEqual(item["class"], "A")
            self.assertIn("locator-missing", item["ruleHits"])
            self.assertEqual(item["action"], "修锚点")
            self.assertTrue(item["decisionId"])
            on_disk = read_json(root / ".aat" / "triage.json")
            self.assertEqual(on_disk["runId"], "R-TRI")
            self.assertEqual(on_disk["items"][0]["class"], "A")
            self.assertEqual(on_disk["items"][0]["ruleHits"], ["locator-missing"])
            self.assertTrue(results.is_file())

    def test_apply_undetermined_is_marked_and_exits_content(self):
        """triage ③：没定性就 --apply → 不假装定性成功：落盘标注 + exit 1。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_run(root, "R-UND", [
                {"id": "CASE-01", "title": "超时", "status": "failed",
                 "error": {"message": "Timeout 7000ms exceeded", "stackFirstLine": "Timeout"}},
            ])
            rc, out, err = run_cli(["triage", "--apply", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            data = json.loads(out)
            self.assertEqual(data["stillUndetermined"], ["CASE-01"])
            self.assertEqual(data["items"][0]["class"], "未定性")
            self.assertIn("timeout-no-network", data["items"][0]["ruleHits"])
            on_disk = read_json(root / ".aat" / "triage.json")
            self.assertEqual(on_disk["stillUndetermined"], ["CASE-01"])
            self.assertEqual(on_disk["items"][0]["class"], "未定性")
            # 不带 --apply 的默认输出也必须标"未定性（候选 C）"，不能露出 None
            text = run_cli(["triage", "--cwd", d, "--no-log"])[1]
            self.assertIn("未定性（候选 C）", text)
            self.assertIn("aatpy decide", text)


# ---------------------------------------------------------------- decide


class DecideCommandCliTest(unittest.TestCase):
    def test_writes_decision_binds_run_and_audits(self):
        """decide ①：正常落盘 → decision 文件（绑定最近 run）+ 审计 command.start/end。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_run(root, "R-DEC", [
                {"id": "CASE-01", "title": "可用", "status": "passed", "durationMs": 1},
            ])
            write_json(root / "decision.json", {
                "caseId": "CASE-01", "class": "A", "action": "修锚点",
                "rationale": "定位器在页面上已改名，手工复现同样失败，按用例问题处理。",
                "evidence": [".aat/runs/R-DEC/results.json"],
            })
            rc, out, err = run_cli(["decide", "--kind", "triage", "--file", "decision.json",
                                    "--cwd", d, "--json"])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertTrue(data["decisionId"].startswith("triage-CASE-01"))
            self.assertEqual(data["path"], f".aat/decisions/{data['decisionId']}.json")
            on_disk = read_json(root / data["path"])
            self.assertEqual(on_disk["payload"]["runId"], "R-DEC", "证据类决策要绑定本轮 run")
            self.assertEqual(on_disk["payload"]["class"], "A")
            self.assertEqual(on_disk["evidence"], [".aat/runs/R-DEC/results.json"])
            self.assertIn("定位器", on_disk["rationale"])
            text = run_cli(["decide", "--kind", "triage", "--file", "decision.json",
                            "--cwd", d, "--no-log"])[1]
            self.assertIn("已记录：", text)
            self.assertIn("kind：triage", text)

            logs = list((root / ".aat" / "logs").glob("*.jsonl"))
            self.assertEqual(len(logs), 1, logs)  # 第二次 --no-log，不建日志
            events = [json.loads(line) for line in logs[0].read_text(encoding="utf-8").splitlines()]
            self.assertEqual([e["event"] for e in events], ["command.start", "command.end"])
            self.assertEqual([e["seq"] for e in events], [1, 2])
            self.assertEqual(events[1]["exitCode"], 0)
            self.assertEqual(events[1]["cmd"], "decide")

    def test_short_rationale_is_usage_error(self):
        """decide ②：rationale 太短 → exit 2 usage.bad-decision（带可执行 fix）。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_json(root / "decision.json", {"caseId": "CASE-01", "class": "A", "rationale": "太短"})
            rc, out, err = run_cli(["decide", "--kind", "case", "--file", "decision.json",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-decision")
            self.assertIn("rationale 太短", err)
            self.assertIn("至少 20", err)
            self.assertIn("修复：", err)
            self.assertFalse((root / ".aat" / "decisions").exists())


class DecideInputCompatCliTest(unittest.TestCase):
    """decide 输入兼容：UTF-8 BOM、decision 记录形状的包装、triage 字段校验（v0.9.3）。"""

    def _root(self, d):
        root = Path(d)
        make_run(root, "R-DEC2", [
            {"id": "CASE-01", "title": "查询页", "status": "failed",
             "error": {"message": "boom", "stackFirstLine": "boom"}},
        ])
        return root

    def test_bom_decision_file_is_accepted(self):
        """Windows PowerShell 写出的 UTF-8 BOM 文件不该卡在 usage.bad-json。"""
        with tempfile.TemporaryDirectory() as d:
            root = self._root(d)
            doc = {"caseId": "CASE-01", "class": "C", "action": "重跑",
                   "rationale": "执行上下文落在登录页，判定为环境/工具问题，修复后重跑。",
                   "evidence": [".aat/runs/R-DEC2/results.json"]}
            (root / "decision.json").write_text("\ufeff" + json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            rc, out, err = run_cli(["decide", "--kind", "triage", "--file", "decision.json",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertTrue(data["decisionId"].startswith("triage-CASE-01"))

    def test_wrapper_shaped_decision_file_is_unwrapped(self):
        """照 decision 记录形状写的 {payload:{...}, rationale, evidence} 也要能用。"""
        with tempfile.TemporaryDirectory() as d:
            root = self._root(d)
            write_json(root / "decision.json", {
                "schemaVersion": 1,
                "payload": {"caseId": "CASE-01", "class": "C", "action": "重跑"},
                "rationale": "执行上下文落在登录页，判定为环境/工具问题，修复后重跑。",
                "evidence": [".aat/runs/R-DEC2/results.json"],
            })
            rc, out, err = run_cli(["decide", "--kind", "triage", "--file", "decision.json",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertTrue(data["decisionId"].startswith("triage-CASE-01"), data["decisionId"])
            self.assertEqual(data["payload"]["caseId"], "CASE-01")
            self.assertEqual(data["payload"]["class"], "C")
            self.assertEqual(data["payload"]["runId"], "R-DEC2")
            self.assertEqual(data["evidence"], [".aat/runs/R-DEC2/results.json"])

            rc, out, err = run_cli(["triage", "--run", "R-DEC2", "--apply",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            merged = json.loads(out)
            self.assertEqual(merged["stillUndetermined"], [])
            self.assertEqual(merged["items"][0]["class"], "C")

    def test_triage_requires_caseid_and_valid_class(self):
        """triage 决策少了 caseId / class 不是"写进去但没人用"——当场 usage.bad-decision。"""
        with tempfile.TemporaryDirectory() as d:
            root = self._root(d)
            write_json(root / "decision.json", {
                "class": "C", "action": "重跑",
                "rationale": "执行上下文落在登录页，判定为环境/工具问题，修复后重跑。",
                "evidence": [".aat/runs/R-DEC2/results.json"],
            })
            rc, out, err = run_cli(["decide", "--kind", "triage", "--file", "decision.json",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-decision")
            self.assertIn("caseId", err)

            write_json(root / "decision.json", {
                "caseId": "CASE-01", "class": "Z", "action": "重跑",
                "rationale": "执行上下文落在登录页，判定为环境/工具问题，修复后重跑。",
                "evidence": [".aat/runs/R-DEC2/results.json"],
            })
            rc, out, err = run_cli(["decide", "--kind", "triage", "--file", "decision.json",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-decision")


# ---------------------------------------------------------------- recon


def _fake_playwright(launch):
    """把 playwright.sync_api 换成假模块（离线跑，不依赖真 playwright/Chrome）。"""
    pkg = types.ModuleType("playwright")
    pkg.__path__ = []
    sync_api = types.ModuleType("playwright.sync_api")
    sync_api.sync_playwright = launch
    pkg.sync_api = sync_api
    return patch.dict(sys.modules, {"playwright": pkg, "playwright.sync_api": sync_api})


class ReconCommandCliTest(unittest.TestCase):
    def test_browser_launch_failure_is_env_error(self):
        """recon ①：浏览器起不来 → exit 3 env.browser-launch，不写 facts。"""
        class Chromium:
            def launch(self, **kwargs):
                raise RuntimeError("Executable doesn't exist at /nope/chrome")

        class Cm:
            chromium = Chromium()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            with _fake_playwright(lambda: Cm()):
                rc, out, err = run_cli(["recon", "--url", "http://x/index.html", "--name", "index",
                                        "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 3, err)
            self.assertEqual(json.loads(out)["error"]["code"], "env.browser-launch")
            self.assertIn("env.browser-launch", err)
            self.assertIn("打不开浏览器（channel=chrome）", err)
            self.assertFalse(list((Path(d) / ".aat" / "facts").glob("*.json")))

    def test_writes_facts_with_anchors_rect_and_screenshot(self):
        """recon ②：正常探查 → facts 结构（anchors/rect/screenshot/stats）+ PNG 落盘。"""
        nodes = [
            {"tag": "button", "id": "", "testid": "login", "role": "button", "type": "",
             "nameAttr": "", "ariaLabel": "登录", "placeholder": "", "label": "", "text": "登录",
             "visible": True, "rect": {"x": 10, "y": 20, "w": 80, "h": 32}},
            {"tag": "h1", "id": "", "testid": "", "role": "", "type": "",
             "nameAttr": "", "ariaLabel": "", "placeholder": "", "label": "", "text": "演示页",
             "visible": True, "rect": {"x": 0, "y": 0, "w": 400, "h": 40}},
        ]

        class Page:
            def goto(self, *args, **kwargs):
                pass

            def evaluate(self, script):
                return nodes

            def title(self):
                return "演示页"

            def screenshot(self, path, full_page=False):
                Path(path).write_bytes(b"\x89PNG")

        class Browser:
            def new_page(self):
                return Page()

            def close(self):
                pass

        class Chromium:
            def launch(self, **kwargs):
                return Browser()

        class Cm:
            chromium = Chromium()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            with _fake_playwright(lambda: Cm()):
                rc, out, err = run_cli(["recon", "--url", "http://x/index.html", "--name", "index",
                                        "--cwd", d, "--no-log", "--json"])
                text = run_cli(["recon", "--url", "http://x/index.html", "--name", "index",
                                "--cwd", d, "--no-log"])[1]
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(data["page"], "index")
            self.assertEqual(data["title"], "演示页")
            self.assertEqual(data["screenshot"], ".aat/facts/index.png")
            self.assertEqual(data["path"], ".aat/facts/index.json")
            self.assertEqual(data["stats"], {"nodes": 2, "anchors": 2})
            self.assertGreaterEqual(len(data["anchors"]), 1)
            self.assertTrue(all("rect" in a for a in data["anchors"]))
            self.assertEqual(data["anchors"][0]["id"], "anchor-index-1")
            self.assertTrue((root / ".aat" / "facts" / "index.png").is_file())
            on_disk = read_json(root / ".aat" / "facts" / "index.json")
            self.assertEqual(on_disk["anchors"], data["anchors"])
            self.assertIn("探查完成：index（演示页）", text)
            self.assertIn("锚点 2 个", text)


# ---------------------------------------------------------------- doctor


def _probe(name, ok=True, blocking=True, detail="ok", fix=""):
    return {"name": name, "ok": ok, "blocking": blocking, "detail": detail, "fix": fix}


class DoctorCommandCliTest(unittest.TestCase):
    """doctor（默认配置 playwright-node × cli）：6 探针；全部打桩，离线可跑。"""

    def _patches(self, overrides=None):
        """叶子探针全部打桩为 OK；overrides: {探针名: probe dict}。"""
        from contextlib import ExitStack
        ok = {
            "python": _probe("python", True, True, "3.12.0"),
            "browser": _probe("browser", True, True, "chrome"),
            "browser-driver": _probe("browser-driver", True, True, "cli 0.1.26"),
            "node": _probe("node", True, True, "v20"),
            "playwright-test": _probe("playwright-test", True, True, "node_modules"),
            "target": _probe("target", True, False, "没配 baseUrl"),
        }
        ok.update(overrides or {})
        return ok

    def _run(self, d, overrides=None, extra=()):
        from contextlib import ExitStack
        by = self._patches(overrides)
        with ExitStack() as stack:
            stack.enter_context(patch("aatpy.cli.commands.doctor.probe_python", return_value=by["python"]))
            stack.enter_context(patch("aatpy.cli.commands.doctor.probe_browser", return_value=by["browser"]))
            stack.enter_context(patch("aatpy.cli.commands.doctor.probe_cli", return_value=by["browser-driver"]))
            stack.enter_context(patch("aatpy.cli.commands.doctor.probe_node", return_value=by["node"]))
            stack.enter_context(patch("aatpy.cli.commands.doctor.probe_playwright_test",
                                      return_value=by["playwright-test"]))
            stack.enter_context(patch("aatpy.cli.commands.doctor.probe_target", return_value=by["target"]))
            return run_cli(["doctor", "--cwd", d, "--no-log", *extra])

    def test_blocking_probe_exits_3(self):
        """doctor ①：阻塞探针失败 → exit 3，文本里给出阻塞与修复。"""
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = self._run(d, {
                "browser-driver": _probe("browser-driver", False, True,
                                         "CLI 不可用：boom", "手动跑一次 npx -y @playwright/cli --version 看报错")})
            self.assertEqual(rc, 3, out)
            self.assertIn("环境自检：有问题", out)
            self.assertIn("[阻塞] browser-driver", out)
            self.assertIn("修复：手动跑一次", out)

    def test_all_green_exits_0(self):
        """doctor ②：全部探针 OK → exit 0（--json 里 ok=true、blocking 空、默认矩阵 6 项）。"""
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = self._run(d, extra=("--json",))
            self.assertEqual(rc, 0, out)
            data = json.loads(out)
            self.assertTrue(data["ok"])
            self.assertEqual(data["blocking"], [])
            self.assertEqual([p["name"] for p in data["probes"]],
                             ["python", "browser", "browser-driver", "node", "playwright-test", "target"])


# ---------------------------------------------------------------- pipeline


class PipelineCommandCliTest(unittest.TestCase):
    def test_stops_at_failed_run_without_report(self):
        """pipeline ①：gen/verify 过了，run 收集失败 → 停在 run，exit 1，不出报告。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            make_locked_project(root)
            with patch("aatpy.cli.commands.run.subprocess.run",
                       return_value=_Proc(5, "no tests ran")):
                rc, out, err = run_cli(["pipeline", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 1, err)
            self.assertIn("content.run-failed", err)
            self.assertIn("没有跑出结果", err)
            # 确实已经走到 run：gen 产物 + 失败结果都在
            self.assertTrue((root / ".aat" / "gen.json").is_file())
            doc = only_results(root)
            self.assertEqual(doc["collectError"]["exitCode"], 5)
            # 但没有继续到 report
            self.assertFalse((root / "test-report").exists())

    def test_green_writes_report_and_prints_path(self):
        """pipeline ②：全绿 → 生成 report.html/summary.md 并打印报告路径，exit 0。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            make_locked_project(root)
            tests = [{"nodeid": "tests/test_登录与任务列表.py::test_case_01_登录页可用",
                      "outcome": "passed", "duration": 0.2}]
            with patch("aatpy.cli.commands.run.subprocess.run", side_effect=fake_pytest(tests, 0)):
                rc, out, err = run_cli(["pipeline", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 0, err)
            self.assertIn("pipeline 完成。", out)
            self.assertIn("报告：test-report/report.html", out)
            self.assertTrue((root / "test-report" / "summary.md").is_file())
            self.assertTrue((root / "test-report" / "report.html").is_file())
            self.assertTrue((root / "test-report" / "summary.md")
                            .read_text(encoding="utf-8").count("这一轮没测什么") >= 1)
            doc = only_results(root)
            self.assertEqual(doc["summary"]["total"], 1)
            self.assertEqual(doc["summary"]["passed"], 1)

# ---------------------------------------------------------------- 补充：错误路径与停止条件


class RunExtraCliTest(unittest.TestCase):
    def test_site_unreachable_is_env_error(self):
        """run：baseUrl 连不上 → exit 3 env.site-unreachable，一条用例都不执行。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            (root / "tests").mkdir()
            write_json(root / ".aat" / "config.json",
                       {"schemaVersion": 1, "baseUrl": "http://127.0.0.1:59999"})
            with patch("aatpy.core.net.reachable", return_value=(False, "连接被拒绝")), \
                    patch("aatpy.cli.commands.run.subprocess.run") as sub:
                rc, out, err = run_cli(["run", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 3, err)
            self.assertEqual(json.loads(out)["error"]["code"], "env.site-unreachable")
            self.assertIn("目标站点连不上", err)
            self.assertIn("127.0.0.1:59999", err)
            self.assertIn("本轮没有执行任何用例", err)
            sub.assert_not_called()

    def test_pytest_interrupted_maps_to_collect_error(self):
        """run：pytest 被中断（rc=2）→ content.run-failed，collectError 带原因。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            (Path(d) / "tests").mkdir()
            with patch("aatpy.cli.commands.run.subprocess.run",
                       return_value=_Proc(2, "KeyboardInterrupt")):
                rc, out, err = run_cli(["run", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            self.assertIn("content.run-failed", err)
            self.assertIn("被中断", err)
            doc = only_results(d)
            self.assertEqual(doc["collectError"]["exitCode"], 2)
            self.assertIn("被中断", doc["collectError"]["message"])


class GenExtraCliTest(unittest.TestCase):
    def test_force_overwrites_hand_edit(self):
        """gen：手改生成物默认跳过；--force 才覆盖，并刷新 manifest。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            make_locked_project(root)
            self.assertEqual(run_cli(["gen", "--cwd", d, "--no-log"])[0], 0)
            target = root / "tests" / "test_登录与任务列表.py"
            target.write_text("HAND EDIT\n", encoding="utf-8")

            rc, out, err = run_cli(["gen", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(data["written"], [])
            self.assertIn("手改", data["skipped"][0]["reason"])
            self.assertEqual(target.read_text(encoding="utf-8"), "HAND EDIT\n")

            rc, out, err = run_cli(["gen", "--force", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(len(data["written"]), 3)
            self.assertIn("expect(", target.read_text(encoding="utf-8"))
            from aatpy.core.gen import sha256
            manifest = read_json(root / ".aat" / "gen.json")
            by = {f["path"]: f["sha256"] for f in manifest["files"]}
            self.assertEqual(by["tests/test_登录与任务列表.py"],
                             sha256(target.read_text(encoding="utf-8")))

    def test_missing_plan_is_content_error(self):
        """gen：没有 plan.json → exit 1 content.plan-missing。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            rc, out, err = run_cli(["gen", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.plan-missing")
            self.assertIn("先写 plan.json", err)

    def test_bad_plan_json_is_content_error(self):
        """gen：plan.json 不是合法 JSON → exit 1 content.plan-bad-json。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            (root / "plan.json").write_text("{not json", encoding="utf-8")
            rc, out, err = run_cli(["gen", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.plan-bad-json")
            self.assertIn("不是合法 JSON", err)


class TriageExtraCliTest(unittest.TestCase):
    def test_unknown_run_id_is_content_run_not_found(self):
        """triage：--run 指向不存在的 run → exit 1 content.run-not-found。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_run(root, "R1", [{"id": "CASE-01", "title": "x", "status": "passed"}])
            rc, out, err = run_cli(["triage", "--run", "NOPE", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.run-not-found")
            self.assertIn("NOPE", err)
            self.assertIn("aatpy log list", err)

    def test_stale_decisions_from_other_run_are_ignored(self):
        """triage：只合并本轮决策；别的 run 的决策 ignored 且不算定性。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_run(root, "R0", [
                {"id": "CASE-01", "title": "找不到", "status": "failed",
                 "error": {"message": "strict mode violation: resolved to 0 elements"}},
            ])
            write_json(root / "decision.json", {
                "caseId": "CASE-01", "class": "A", "action": "修锚点",
                "rationale": "元素定位器失效，手工确认页面上已改名，按用例/锚点问题处理。",
                "evidence": [".aat/runs/R0/results.json"],
            })
            rc, out, err = run_cli(["decide", "--kind", "triage", "--file", "decision.json",
                                    "--run", "R2", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)

            rc, out, err = run_cli(["triage", "--run", "R0", "--apply",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 1, err)
            data = json.loads(out)
            self.assertEqual(data["ignoredDecisions"], 1)
            self.assertEqual(data["stillUndetermined"], ["CASE-01"])
            self.assertEqual(data["items"][0]["class"], "未定性")
            on_disk = read_json(root / ".aat" / "triage.json")
            self.assertEqual(on_disk["ignoredDecisions"], 1)

    def test_node_string_error_does_not_crash_triage(self):
        """Node 执行器旧结果的 cases[].error 是字符串 → triage 曾 AttributeError（pipeline 同崩）。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_run(root, "R-NODE", [{
                "id": "CASE-01", "title": "查询页", "status": "failed",
                "error": "Error: \x1b[2mexpect(\x1b[22mpage\x1b[2m).\x1b[22mtoHaveURL\x1b[2m(\x1b[22mexpected\x1b[2m)\x1b[22m failed"}]),
            rc, out, err = run_cli(["triage", "--run", "R-NODE", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual(data["items"][0]["caseId"], "CASE-01")
            self.assertIn("assertion-failed", data["items"][0]["ruleHits"])
            self.assertIn("toHaveURL(expected) failed", data["items"][0]["errorSignature"])

    def test_plain_triage_does_not_write_triage_json(self):
        """triage：不带 --apply 只做规则初判，不落 .aat/triage.json。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_run(root, "R0", [
                {"id": "CASE-01", "title": "超时", "status": "failed",
                 "error": {"message": "Timeout 7000ms exceeded"}},
            ])
            rc, out, err = run_cli(["triage", "--run", "R0", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertIn("timeout-no-network", data["items"][0]["ruleHits"])
            self.assertFalse((root / ".aat" / "triage.json").exists())


class DecideExtraCliTest(unittest.TestCase):
    def test_triage_without_evidence_is_usage_error(self):
        """decide：triage 决策没带 evidence → exit 2 usage.evidence-required。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_json(root / "decision.json", {
                "caseId": "CASE-01", "class": "A",
                "rationale": "元素定位器失效，手工确认页面上已改名，按用例/锚点问题处理。",
            })
            rc, out, err = run_cli(["decide", "--kind", "triage", "--file", "decision.json",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.evidence-required")
            self.assertIn("必须带 evidence", err)
            self.assertFalse((root / ".aat" / "decisions").exists())

    def test_absolute_evidence_path_is_usage_error(self):
        """decide：evidence 必须是项目内相对路径 → 绝对路径 exit 2 usage.evidence-bad。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_json(root / "decision.json", {
                "caseId": "CASE-01", "class": "A",
                "rationale": "元素定位器失效，手工确认页面上已改名，按用例/锚点问题处理。",
                "evidence": [str(root / "outside.json")],
            })
            rc, out, err = run_cli(["decide", "--kind", "triage", "--file", "decision.json",
                                    "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.evidence-bad")
            self.assertIn("相对项目根", err)


class ReconExtraCliTest(unittest.TestCase):
    def test_missing_url_is_usage_error(self):
        """recon：缺 --url → exit 2 usage.missing-arg。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            rc, out, err = run_cli(["recon", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.missing-arg")
            self.assertIn("缺 --url", err)

    def test_playwright_import_failure_is_env_error(self):
        """recon：没装 playwright → exit 3 env.playwright-missing。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            with patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}):
                rc, out, err = run_cli(["recon", "--url", "http://x/i.html",
                                        "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 3, err)
            self.assertEqual(json.loads(out)["error"]["code"], "env.playwright-missing")
            self.assertIn("导入 playwright 失败", err)
            self.assertIn("requirements-pytest.txt", err)
            self.assertIn("离线包默认 Node 栈", err, "R3：引导改走 Node 栈，而不是声称离线包装了 Python 栈")


class DoctorExtraCliTest(unittest.TestCase):
    """W5 起的阻塞语义（#92 一-2）：pytest 栈缺件在 runner.kind=pytest 时阻塞，不再假绿。"""

    def test_pytest_runner_missing_pytest_blocks(self):
        """runner.kind=pytest 且缺 pytest → exit 3 + 可执行 fix（全绿假象修掉）。"""
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as d:
            write_json(Path(d) / ".aat" / "config.json",
                       {"runner": {"kind": "pytest"}, "browser": {"driver": "pytest"}})
            by = {
                "python": _probe("python", True, True, "3.12"),
                "browser": _probe("browser", True, True, "chrome"),
                "browser-driver": _probe("browser-driver", True, True, "1.66"),
                "pytest": _probe("pytest", False, True, "未安装",
                                 "pip install -r requirements-pytest.txt"),
                "pytest-json-report": _probe("pytest-json-report", True, True, "1.5"),
                "pytest-playwright": _probe("pytest-playwright", True, True, "0.5"),
                "target": _probe("target", True, False, "跳过"),
            }
            with ExitStack() as stack:
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_python", return_value=by["python"]))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_browser", return_value=by["browser"]))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_playwright_py",
                                          return_value=by["browser-driver"]))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_pytest", return_value=by["pytest"]))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_pytest_json_report",
                                          return_value=by["pytest-json-report"]))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_pytest_playwright",
                                          return_value=by["pytest-playwright"]))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_target", return_value=by["target"]))
                rc, out, err = run_cli(["doctor", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 3, out)
            self.assertIn("环境自检：有问题", out)
            self.assertIn("[阻塞] pytest", out)
            self.assertIn("修复：pip install -r requirements-pytest.txt", out)

    def test_playwright_node_does_not_probe_pytest(self):
        """默认 runner.kind=playwright-node 时根本不探测 pytest 栈。"""
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as d:
            ok = lambda name, blocking=True: _probe(name, True, blocking, "ok")
            with ExitStack() as stack:
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_python", return_value=ok("python")))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_browser", return_value=ok("browser")))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_cli",
                                          return_value=ok("browser-driver")))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_node", return_value=ok("node")))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_playwright_test",
                                          return_value=ok("playwright-test")))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_target",
                                          return_value=_probe("target", True, False, "ok")))
                stack.enter_context(patch("aatpy.cli.commands.doctor.probe_pytest",
                                          side_effect=AssertionError("playwright-node 不应探测 pytest")))
                rc, out, err = run_cli(["doctor", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, out + err)
            names = [p["name"] for p in json.loads(out)["probes"]]
            self.assertEqual(names, ["python", "browser", "browser-driver", "node", "playwright-test", "target"])
            self.assertNotIn("pytest", names)


class PipelineExtraCliTest(unittest.TestCase):
    def test_stops_at_gen_when_facts_missing(self):
        """pipeline：gen 失败 → 不进入 verify/run/report。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            make_locked_project(root, facts=False)
            rc, out, err = run_cli(["pipeline", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 1, err)
            self.assertIn("content.facts-missing", err)
            self.assertFalse((root / "tests").exists())
            self.assertFalse((root / ".aat" / "gen.json").exists())
            self.assertFalse((root / "test-report").exists())

    def test_stops_at_verify_when_generated_file_hand_edited(self):
        """pipeline：verify 发现手改 → 停在该步（有 stoppedAt 文本），不出报告。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            make_locked_project(root)
            (root / "tests").mkdir()
            (root / "tests" / "test_登录与任务列表.py").write_text("HAND EDIT\n", encoding="utf-8")
            rc, out, err = run_cli(["pipeline", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 1, err)
            self.assertIn("pipeline 在「verify」停下。", out)
            self.assertIn("verify  exit 1", out)
            self.assertFalse((root / "test-report").exists())

    def test_smoke_flag_reaches_pytest(self):
        """pipeline --smoke：透传到 run，pytest 命令带 -m smoke。"""
        with tempfile.TemporaryDirectory() as d:
            force_pytest(d)
            root = Path(d)
            make_locked_project(root)
            tests = [{"nodeid": "tests/test_登录与任务列表.py::test_case_01_登录页可用",
                      "outcome": "passed", "duration": 0.1}]
            seen = {}

            def capture(cmd, **kwargs):
                seen["cmd"] = cmd
                return fake_pytest(tests, 0)(cmd, **kwargs)

            with patch("aatpy.cli.commands.run.subprocess.run", side_effect=capture):
                rc, out, err = run_cli(["pipeline", "--smoke", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 0, err)
            cmd = seen["cmd"]
            self.assertTrue(any(cmd[i] == "-m" and cmd[i + 1] == "smoke"
                                for i in range(len(cmd) - 1)), cmd)
            self.assertEqual(only_results(root)["command"], "aatpy run --smoke")
            self.assertIn("报告：test-report/report.html", out)



if __name__ == "__main__":
    unittest.main()


class AskHeadedTest(unittest.TestCase):
    """开跑前问"要不要看过程"：只在交互终端里问，AI/CI 不能被挂住。"""

    @staticmethod
    def _scope(root: Path, name: str, headed, created: str = "2026-12-25T10:00:00+08:00"):
        write_json(root / ".aat" / "decisions" / name,
                  {"schemaVersion": 1, "decisionId": name[:-5], "kind": "scope",
                   "createdAt": created, "payload": {"headed": headed},
                   "rationale": "x" * 20})

    def test_no_tty_does_not_ask(self):
        from aatpy.cli.commands.run import _ask_headed
        with patch("sys.stdin.isatty", return_value=False):
            self.assertFalse(_ask_headed({}, {}))

    def test_tty_yes(self):
        from aatpy.cli.commands.run import _ask_headed
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="y"):
            self.assertTrue(_ask_headed({}, {}))

    def test_tty_default_no(self):
        from aatpy.cli.commands.run import _ask_headed
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value=""):
            self.assertFalse(_ask_headed({}, {}))

    def test_explicit_flags_skip_prompt(self):
        from aatpy.cli.commands.run import _ask_headed
        with patch("builtins.input", side_effect=AssertionError("不该问")):
            self.assertTrue(_ask_headed({"headed": True}, {}))
            self.assertFalse(_ask_headed({"no-ask": True}, {}))
            self.assertTrue(_ask_headed({}, {"runner": {"options": {"headed": True}}}))

    def test_eof_is_no(self):
        from aatpy.cli.commands.run import _ask_headed
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", side_effect=EOFError):
            self.assertFalse(_ask_headed({}, {}))

    def test_scope_headed_false_skips_prompt_even_on_tty(self):
        from aatpy.cli.commands.run import _ask_headed
        with tempfile.TemporaryDirectory() as d:
            self._scope(Path(d), "scope-x-a.json", False)
            with patch("sys.stdin.isatty", return_value=True), \
                    patch("builtins.input", side_effect=AssertionError("scope 已有决定，不该问")):
                self.assertFalse(_ask_headed({}, {}, Path(d)))

    def test_scope_headed_true_is_adopted_without_prompt(self):
        from aatpy.cli.commands.run import _ask_headed
        with tempfile.TemporaryDirectory() as d:
            self._scope(Path(d), "scope-x-b.json", True)
            with patch("sys.stdin.isatty", return_value=True), \
                    patch("builtins.input", side_effect=AssertionError("scope 已有决定，不该问")):
                self.assertTrue(_ask_headed({}, {}, Path(d)))

    def test_latest_scope_is_by_created_at_not_hash_filename(self):
        from aatpy.cli.commands.run import _ask_headed
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._scope(root, "scope-z-old.json", True, "2026-12-24T10:00:00+08:00")
            self._scope(root, "scope-a-new.json", False, "2026-12-25T10:00:00+08:00")
            with patch("builtins.input", side_effect=AssertionError("不该问")):
                self.assertFalse(_ask_headed({}, {}, root))

    def test_headed_flag_overrides_scope_false(self):
        from aatpy.cli.commands.run import _ask_headed
        with tempfile.TemporaryDirectory() as d:
            self._scope(Path(d), "scope-x-c.json", False)
            with patch("builtins.input", side_effect=AssertionError("不该问")):
                self.assertTrue(_ask_headed({"headed": True}, {}, Path(d)))

    def test_no_ask_still_no_prompt_and_scope_wins_over_config_and_no_ask(self):
        from aatpy.cli.commands.run import _ask_headed
        config = {"runner": {"options": {"headed": True}}}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("builtins.input", side_effect=AssertionError("--no-ask 不该问")):
                self.assertFalse(_ask_headed({"no-ask": True}, config, root))
            self._scope(root, "scope-x-d.json", True)
            with patch("builtins.input", side_effect=AssertionError("--no-ask 不该问")):
                self.assertTrue(_ask_headed({"no-ask": True}, config, root),
                                "scope 的第 7 问答案优先于 --no-ask/config")

    def test_json_never_prompts_and_missing_or_bad_scope_falls_back(self):
        from aatpy.cli.commands.run import _ask_headed
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bad = root / ".aat" / "decisions" / "scope-bad.json"
            bad.parent.mkdir(parents=True, exist_ok=True)
            bad.write_text("{not json", encoding="utf-8")
            write_json(root / ".aat" / "decisions" / "case-x.json",
                       {"kind": "case", "payload": {"headed": True}})
            self._scope(root, "scope-str.json", "yes")
            with patch("sys.stdin.isatty", return_value=False):
                self.assertFalse(_ask_headed({}, {}, root),
                                 "坏 JSON / 非 scope / 非 bool headed 都要忽略并回退旧行为")
            with patch("sys.stdin.isatty", return_value=True), \
                    patch("builtins.input", side_effect=AssertionError("--json 不该问")):
                self.assertFalse(_ask_headed({"json": True}, {}, root))
            with patch("sys.stdin.isatty", return_value=True), \
                    patch("builtins.input", return_value="y"):
                self.assertTrue(_ask_headed({}, {}, root), "没有有效 scope 时回退旧 TTY 询问")


class SmokeCliTest(unittest.TestCase):
    """smoke：页面清单 → 生成 → 跑 → 报告（不需要 facts、不需要手写 plan）。"""

    def test_needs_pages(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = run_cli(["smoke", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 2, err)
            self.assertIn("usage.missing-arg", err)

    def test_from_facts_without_links_is_content_error(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_json(root / ".aat" / "facts" / "home.json",
                       {"schemaVersion": 1, "page": "home", "anchors": [{"id": "a1", "name": "登录"}]})
            rc, out, err = run_cli(["smoke", "--cwd", d, "--from-facts", "home", "--no-log"])
            self.assertEqual(rc, 1, err)
            self.assertIn("content.no-pages", err)

    def test_build_plan_has_smoke_tags_and_url_assert(self):
        from aatpy.cli.commands.smoke import _build_plan
        plan = _build_plan([{"id": "P1", "title": "派工人员", "url": "/#/personManage"}], "冒烟")
        case = plan["cases"][0]
        self.assertEqual(case["assert"], {"type": "url", "pattern": "/#/personManage"})
        self.assertIn("@smoke", case["tags"])
        self.assertTrue(any("search" in n["what"] for n in plan["notCovered"]),
                        "冒烟要把不测的类别写全，否则 lint 会拦")

    def test_pages_file_requires_url(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_json(root / "pages.json", {"pages": [{"title": "没有 url"}]})
            rc, out, err = run_cli(["smoke", "--cwd", d, "--pages", "pages.json", "--no-log"])
            self.assertEqual(rc, 1, err)
            self.assertIn("content.no-pages", err)


class DoCliTest(unittest.TestCase):
    """do：探索原语，不写 plan 也能操作并留证据。"""

    def test_unknown_action_is_usage(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = run_cli(["do", "teleport", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 2, err)
            self.assertIn("usage.bad-value", err)

    def test_missing_action_is_usage(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = run_cli(["do", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 2, err)
            self.assertIn("usage.missing-arg", err)

    def test_click_writes_evidence(self):
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with _patch("aatpy.cli.commands.do.CliDriver") as drv:
                instance = drv.return_value
                instance.screenshot.side_effect = lambda p: Path(p).write_bytes(b"\x89PNG")
                rc, out, err = run_cli(["do", "click", "查询", "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            self.assertIn("explore", json.loads(out)["dir"])


class SessionFlagTest(unittest.TestCase):
    def test_session_flag_position(self):
        from aatpy.core.clidriver import resolve_command
        self.assertEqual(resolve_command("npx -y @playwright/cli", session="smoke"),
                         ["npx", "-y", "@playwright/cli", "-s=smoke"])
        self.assertEqual(resolve_command("npx -y @playwright/cli"),
                         ["npx", "-y", "@playwright/cli"])


class LoginCliTest(unittest.TestCase):
    """login：一次人工登录 → 存登录态 → 之后无头自动跑。"""

    def test_requires_url(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = run_cli(["login", "--cwd", d, "--no-log"])
            self.assertEqual(rc, 2, err)
            self.assertIn("usage.missing-arg", err)

    def test_detects_login_and_saves_state(self):
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            seq = [{"url": "http://x/#/login", "keys": 0, "pwd": 1},
                   {"url": "http://x/#/home", "keys": 2, "pwd": 0}]

            with _patch("aatpy.cli.commands.login.CliDriver") as drv, \
                 _patch("aatpy.cli.commands.login.time.sleep", lambda s: None):
                instance = drv.return_value
                instance.run_code.side_effect = lambda js: seq.pop(0) if seq else {"url": "http://x/#/home", "keys": 2, "pwd": 0}
                instance.save_state.side_effect = lambda p: Path(p).write_text("{}", encoding="utf-8")
                rc, out, err = run_cli(["login", "--url", "http://x/#/login", "--save", "auth.json",
                                        "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            self.assertIn("auth.json", json.loads(out)["saved"])
            self.assertTrue((root / "auth.json").is_file())

    def test_timeout_is_human_error(self):
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as d:
            with _patch("aatpy.cli.commands.login.CliDriver") as drv, \
                 _patch("aatpy.cli.commands.login.time.sleep", lambda s: None), \
                 _patch("aatpy.cli.commands.login.time.time", side_effect=[0, 1, 2, 999]):
                drv.return_value.run_code.return_value = {"url": "http://x/#/login", "keys": 0, "pwd": 1}
                rc, out, err = run_cli(["login", "--url", "http://x/#/login", "--timeout", "1",
                                        "--cwd", d, "--no-log"])
            self.assertEqual(rc, 4, err)
            self.assertIn("human.login-timeout", err)


class CaptchaLoginTest(unittest.TestCase):
    """验证码：截下来交给多模态模型读图；同一 session 回填后继续（不重新 open）。"""

    def test_no_captcha_answer_asks_with_image(self):
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with _patch("aatpy.cli.commands.login.CliDriver") as drv, \
                 _patch("aatpy.cli.commands.login.time.sleep", lambda s: None):
                instance = drv.return_value
                instance.element_screenshot.return_value = True
                instance.run_code.return_value = {"url": "http://x/#/login", "keys": 0, "pwd": 1}
                rc, out, err = run_cli(["login", "--url", "http://x/#/login", "--session", "login",
                                        "--captcha-selector", "#captchaImg",
                                        "--captcha-input", "#code", "--submit", "#ok",
                                        "--cwd", d, "--no-log"])
            self.assertEqual(rc, 4, err)
            self.assertIn("human.captcha-required", err)
            self.assertIn("验证码", err)
            q = json.loads((root / ".aat" / "login" / "question.json").read_text(encoding="utf-8"))
            self.assertEqual(q["kind"], "captcha")
            self.assertIn("captcha.png", q["image"])
            self.assertIn("--captcha", q["then"])
            self.assertIn("--session login", q["then"])
            self.assertEqual(q["captchaSelector"], "#captchaImg")
            self.assertEqual(q["captchaInput"], "#code")
            self.assertEqual(q["submit"], "#ok")
            self.assertTrue(q["browserSessionId"].startswith("bs-"))

    def test_given_captcha_fills_without_reopen(self):
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_json(root / ".aat" / "login" / "question.json", {
                "kind": "captcha", "image": ".aat/login/captcha.png", "url": "http://x/#/login",
                "session": "login", "captchaSelector": "#captchaImg", "captchaInput": "#code",
                "submit": "#ok", "save": "auth.json",
            })
            seq = [{"url": "http://x/#/login", "keys": 0, "pwd": 1},
                   {"url": "http://x/#/login", "keys": 0, "pwd": 1},
                   {"url": "http://x/#/home", "keys": 2, "pwd": 0}]
            with _patch("aatpy.cli.commands.login.CliDriver") as drv, \
                 _patch("aatpy.cli.commands.login.time.sleep", lambda s: None):
                instance = drv.return_value
                instance.run_code.side_effect = lambda js: seq.pop(0) if seq else {"url": "http://x/#/home", "keys": 2, "pwd": 0}
                instance.element_screenshot.return_value = True
                instance.save_state.side_effect = lambda p: Path(p).write_text("{}", encoding="utf-8")
                rc, out, err = run_cli(["login", "--session", "login",
                                        "--captcha", "1870", "--save", "auth.json",
                                        "--cwd", d, "--no-log", "--json"])
            self.assertEqual(rc, 0, err)
            instance.open.assert_not_called()          # 续跑不能重新导航，否则验证码变了
            js_calls = " ".join(str(c) for c in instance.run_code.call_args_list)
            self.assertIn("1870", js_calls, "续跑要把 --captcha 答案填进页面")
            self.assertIn("#ok", js_calls, "续跑要点击 submit")
            self.assertTrue((root / "auth.json").is_file())
            self.assertFalse((root / ".aat" / "login" / "question.json").exists(), "成功后删除 question")
            state = read_json(root / ".aat" / "login" / "state.json")
            self.assertEqual(state["mode"], "login")
            self.assertEqual(state["save"], "auth.json")
            self.assertNotIn("1870", json.dumps(state, ensure_ascii=False))

    def test_user_password_selectors_filled(self):
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as d:
            with _patch("aatpy.cli.commands.login.CliDriver") as drv, \
                 _patch("aatpy.cli.commands.login.time.sleep", lambda s: None), \
                 _patch("aatpy.cli.commands.login.time.time", side_effect=[0, 1, 2, 999]):
                instance = drv.return_value
                instance.run_code.return_value = {"url": "http://x/#/login", "keys": 0, "pwd": 1}
                run_cli(["login", "--url", "http://x/#/login", "--session", "login",
                         "--user-selector", "#u", "--user", "010400",
                         "--password-selector", "#p", "--password", "pw",
                         "--cwd", d, "--no-log"])
            js = " ".join(str(c) for c in instance.run_code.call_args_list)
            self.assertIn("010400", js)
            self.assertIn("#u", js)


class WindowsEncodingTest(unittest.TestCase):
    """Windows 上 `subprocess.run(text=True)` 默认 GBK，CLI 输出 UTF-8 会解码失败。"""

    def test_all_subprocess_calls_declare_utf8(self):
        from pathlib import Path as _P
        root = _P(__file__).resolve().parents[1] / "aatpy"
        bad = []
        for f in root.rglob("*.py"):
            text = f.read_text(encoding="utf-8")
            for i, line in enumerate(text.splitlines(), 1):
                if "text=True" in line and "encoding=" not in line:
                    bad.append(f"{f.name}:{i}")
        self.assertEqual(bad, [], "这些地方没指定编码：" + ", ".join(bad))


class AuditRedactionTest(unittest.TestCase):
    """审计日志的 argv 不能留明文密码。"""

    def test_redacts_password_and_captcha(self):
        from aatpy.core.audit import redact_argv
        out = redact_argv(["login", "--url", "http://x", "--user", "010400",
                           "--password", "S3cret!", "--captcha", "1870"])
        joined = " ".join(out)
        self.assertNotIn("S3cret!", joined)
        self.assertNotIn("1870", joined)
        self.assertIn("--password", joined)
        self.assertIn("***", joined)

    def test_redacts_equals_form(self):
        from aatpy.core.audit import redact_argv
        self.assertEqual(redact_argv(["x", "--token=abc"]), ["x", "--token=***"])

    def test_keeps_ordinary_args(self):
        from aatpy.core.audit import redact_argv
        self.assertEqual(redact_argv(["plan", "lint", "--json"]), ["plan", "lint", "--json"])


class HelpAutoFlagsTest(unittest.TestCase):
    """v0.9.18 / #184：--help 自动追加 allowed_flags 全量参数行。"""

    def test_every_command_help_lists_allowed_flags(self):
        from aatpy.cli.args import allowed_flags
        from aatpy.cli.registry import implemented
        with tempfile.TemporaryDirectory() as d:
            for cmd in implemented():
                with self.subTest(cmd=cmd):
                    rc, out, err = run_cli([cmd, "--help", "--cwd", d])
                    self.assertEqual(rc, 0, err)
                    self.assertIn("用法：", out)
                    self.assertIn("参数：", out)
                    for flag in allowed_flags(cmd):
                        self.assertIn(f"--{flag}", out)
                    self.assertFalse((Path(d) / ".aat").exists(), "help 不建日志/不执行命令")

    def test_run_timeout_gen_dryrun_do_flags_in_help(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = run_cli(["run", "--help", "--cwd", d])
            self.assertEqual(rc, 0, err)
            for flag in ("--timeout", "--workers", "--trace", "--headed", "--driver",
                         "--no-ask", "--smoke", "--run"):
                self.assertIn(flag, out)
            rc, out, err = run_cli(["gen", "--help", "--cwd", d])
            for flag in ("--dry-run", "--force"):
                self.assertIn(flag, out)
            rc, out, err = run_cli(["do", "--help", "--cwd", d])
            for flag in ("--selector", "--nth", "--all", "--timeout"):
                self.assertIn(flag, out)


class RunTimeoutCliTest(unittest.TestCase):
    """P0-2：run --timeout <秒> 校验（正数、非法、pytest 栈拒）且不写任何结果。"""

    def _root(self, kind):
        import tempfile as _tf
        self._tmp = _tf.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        write_json(root / ".aat" / "config.json", {"runner": {"kind": kind}})
        (root / "tests").mkdir()
        return root

    def test_timeout_invalid_values_are_usage_errors(self):
        root = self._root("playwright-node")
        for bad in ("0", "-1", "abc", "86401", "inf", "nan"):
            with self.subTest(bad=bad):
                rc, out, err = run_cli(["run", "--timeout", bad, "--cwd", str(root), "--json"])
                self.assertEqual(rc, 2, err)
                self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        rc, out, err = run_cli(["run", "--timeout", "--cwd", str(root), "--json"])
        self.assertEqual(rc, 2, err + " --timeout 无值也是 usage.bad-value")
        self.assertFalse((root / ".aat" / "runs").exists(), "校验失败不写任何结果")

    def test_timeout_on_pytest_stack_is_rejected(self):
        root = self._root("pytest")
        rc, out, err = run_cli(["run", "--timeout", "30", "--cwd", str(root), "--json"])
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        self.assertIn("steps[].timeout", err)
        self.assertFalse((root / ".aat" / "runs").exists())

    def test_timeout_reaches_node_runner(self):
        root = self._root("playwright-node")
        seen = {}

        def fake_run_node(root_arg, run_dir, config, **kw):
            seen.update(kw)
            return ({"schemaVersion": 1, "runId": run_dir.name,
                     "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
                     "cases": []}, 0)

        with patch("aatpy.core.node_runner.run_node", side_effect=fake_run_node):
            rc, out, err = run_cli(["run", "--timeout", "12.5", "--cwd", str(root), "--json"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(seen.get("test_timeout"), 12500)
