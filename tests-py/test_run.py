"""run 命令：pytest 退出码与 0 收集必须映射成失败（标准库 unittest）。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aatpy.cli.commands import run as run_cmd
from aatpy.core.errors import AatError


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


if __name__ == "__main__":
    unittest.main()
