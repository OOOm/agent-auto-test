"""审计日志 B0（标准库 unittest）：seq 连续 / command.end 最后一条 / --no-log。"""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path

from aatpy.cli.main import main
from aatpy.core.audit import create_logger, create_run_id, truncate


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _run_main(argv) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class LoggerTest(unittest.TestCase):
    def test_event_seq_and_end(self):
        with tempfile.TemporaryDirectory() as d:
            logger = create_logger(d, "ingest", ["ingest", "--probe"])
            logger.event("probe", {"name": "browser", "ok": True})
            logger.event("file.write", {"path": "a.json", "bytes": 3})
            logger.end(0, {"durationMs": 12})

            files = sorted((Path(d) / ".aat" / "logs").glob("*.jsonl"))
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0].stem, logger.run_id)
            events = _read(files[0])

            self.assertEqual([e["seq"] for e in events], [1, 2, 3, 4])
            self.assertEqual(events[0]["event"], "command.start")
            self.assertEqual(events[-1]["event"], "command.end")
            self.assertEqual(events[-1]["exitCode"], 0)
            self.assertEqual(events[-1]["durationMs"], 12)
            for event in events:
                self.assertEqual(event["runId"], logger.run_id)
                self.assertIsNotNone(datetime.fromisoformat(event["ts"]).tzinfo)

            start = events[0]
            self.assertEqual(start["cmd"], "ingest")
            self.assertEqual(start["argv"], ["ingest", "--probe"])
            self.assertEqual(start["actor"], "agent")
            self.assertFalse(start["redacted"])
            self.assertIn("python", start["fingerprint"])
            self.assertIn("platform", start["fingerprint"])

    def test_run_id_format(self):
        run_id = create_run_id(datetime(2026, 12, 11, 9, 40, 0))
        self.assertRegex(run_id, r"^20261211-094000-[0-9a-f]{4}$")

    def test_truncate_long_string_and_nested(self):
        long = "x" * 3000
        cut = truncate(long)
        self.assertTrue(cut.endswith("…[+952 chars]"))
        self.assertEqual(len(cut), 2048 + len("…[+952 chars]"))
        self.assertEqual(truncate({"a": [long], "n": 1}), {"a": [cut], "n": 1})


class MainWiringTest(unittest.TestCase):
    def test_no_log_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, _ = _run_main(["version", "--json", "--no-log", "--cwd", d])
            self.assertEqual(code, 0)
            self.assertFalse((Path(d) / ".aat" / "logs").exists())
            self.assertIn("implemented", json.loads(out))

    def test_success_writes_start_and_end(self):
        with tempfile.TemporaryDirectory() as d:
            code, _, _ = _run_main(["version", "--json", "--cwd", d])
            self.assertEqual(code, 0)
            files = list((Path(d) / ".aat" / "logs").glob("*.jsonl"))
            self.assertEqual(len(files), 1)
            events = _read(files[0])
            self.assertEqual([e["seq"] for e in events], [1, 2])
            self.assertEqual(events[0]["event"], "command.start")
            self.assertEqual(events[0]["cmd"], "version")
            self.assertEqual(events[-1]["event"], "command.end")
            self.assertEqual(events[-1]["exitCode"], 0)
            self.assertIsInstance(events[-1]["durationMs"], int)

    def test_failure_records_error_code(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = _run_main(["plan", "lint", "--json", "--cwd", d])
            self.assertEqual(code, 1)
            self.assertIn("content.plan-missing", err)
            self.assertEqual(json.loads(out)["error"]["code"], "content.plan-missing")

            events = _read(next((Path(d) / ".aat" / "logs").glob("*.jsonl")))
            self.assertEqual([e["seq"] for e in events], [1, 2])
            self.assertEqual(events[-1]["event"], "command.end")
            self.assertEqual(events[-1]["exitCode"], 1)
            self.assertEqual(events[-1]["error"], "content.plan-missing")


if __name__ == "__main__":
    unittest.main()
