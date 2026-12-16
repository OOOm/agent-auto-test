"""审计日志 B0（标准库 unittest）：seq 连续 / command.end 最后一条 / --no-log / 脱敏。"""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import aatpy.cli.commands.version as version_cmd
from aatpy.cli.main import main
from aatpy.core.audit import create_logger, create_run_id, redact, truncate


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


class RedactTest(unittest.TestCase):
    def test_url_drops_userinfo(self):
        self.assertEqual(redact("https://u:p@h/x"), "https://h/x")
        self.assertEqual(redact("http://user:pass@example.com:8080/a/b"),
                         "http://example.com:8080/a/b")

    def test_url_keeps_only_key_names_in_query(self):
        self.assertEqual(redact("https://u:p@example.com/a?token=abc&ok=1"),
                         "https://example.com/a?token=***&ok=***")

    def test_bad_url_becomes_stars(self):
        # urlsplit 对未闭合的 IPv6 方括号抛 ValueError
        self.assertEqual(redact("http://[::1/x"), "***")

    def test_redacted_string_still_truncated(self):
        with tempfile.TemporaryDirectory() as d:
            logger = create_logger(d, "ingest", [], redact=True)
            long = "y" * 5000
            logger.event("probe", {"detail": long})
            events = _read(next((Path(d) / ".aat" / "logs").glob("*.jsonl")))
            cut = events[1]["detail"]
            self.assertLessEqual(len(cut), 2048 + len("…[+2952 chars]"))
            self.assertTrue(cut.endswith("…[+2952 chars]"))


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

    def test_render_exception_writes_only_one_end(self):
        with tempfile.TemporaryDirectory() as d, patch.object(
                version_cmd, "render", side_effect=RuntimeError("render boom")):
            code, _, err = _run_main(["version", "--cwd", d])
            self.assertEqual(code, 1)
            self.assertIn("internal.unexpected: RuntimeError: render boom", err)

            events = _read(next((Path(d) / ".aat" / "logs").glob("*.jsonl")))
            self.assertEqual([e["seq"] for e in events], [1, 2])
            self.assertEqual([e["event"] for e in events], ["command.start", "command.end"])
            self.assertEqual(events[-1]["error"], "internal.unexpected")
            self.assertEqual(events[-1]["exitCode"], 1)


if __name__ == "__main__":
    unittest.main()


class RunIdCollisionTest(unittest.TestCase):
    """同一秒 + 同 4 位随机撞过（CI 上 test_bad_auth_state_matrix_both_drivers 就是因此挂了）。"""

    def test_logger_never_reuses_existing_file(self):
        import tempfile
        from pathlib import Path as _P
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as d:
            root = _P(d)
            first = create_logger(root, "recon", ["recon"])
            # 让 create_run_id 永远返回同一个值：第二次必须被逼去重
            # 第一次给碰撞的 id，之后给新的（真实随机只见过 1 次碰撞，不会连续 100 次）
            seq = iter([first.run_id, "20990101-000000-aaaa"] + [f"20990101-000000-{i:04x}" for i in range(200)])
            with _patch("aatpy.core.audit.create_run_id", side_effect=lambda *a, **k: next(seq)):
                second = create_logger(root, "recon", ["recon"])
            self.assertNotEqual(first.run_id, second.run_id)
            self.assertNotEqual(first.file, second.file)


class FingerprintRunnerTest(unittest.TestCase):
    """v0.9.11 R8：command.start.fingerprint.runner = 真实执行器（以前写死 pytest）。"""

    def _start(self, d, **kw):
        logger = create_logger(d, "run", ["run"], **kw)
        logger.end(0, {})
        path = Path(d) / ".aat" / "logs" / f"{logger.run_id}.jsonl"
        return json.loads(path.read_text(encoding="utf-8").splitlines()[0])

    def test_runner_kwarg_is_recorded(self):
        with tempfile.TemporaryDirectory() as d:
            start = self._start(d, runner="playwright-node")
            self.assertEqual(start["fingerprint"]["runner"], "playwright-node")
            start2 = self._start(d, runner="pytest")
            self.assertEqual(start2["fingerprint"]["runner"], "pytest")
            start3 = self._start(d)
            self.assertEqual(start3["fingerprint"]["runner"], "pytest", "不传时沿用旧默认")

    def test_cli_records_configured_runner_kind(self):
        import contextlib
        import io as _io
        from aatpy.cli import main as cli_main
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".aat").mkdir(parents=True)
            (Path(d) / ".aat" / "config.json").write_text(json.dumps(
                {"runner": {"kind": "playwright-node"}}), encoding="utf-8")
            out, err = _io.StringIO(), _io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                cli_main.main(["version", "--cwd", d])
            logs = list((Path(d) / ".aat" / "logs").glob("*.jsonl"))
            self.assertTrue(logs)
            start = json.loads(logs[0].read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(start["cmd"], "version")
            self.assertEqual(start["fingerprint"]["runner"], "playwright-node")

    def test_default_config_is_playwright_node(self):
        """没写 config 时 runner.kind 默认 playwright-node（0.9.x）→ 指纹也用默认。"""
        import contextlib
        import io as _io
        from aatpy.cli import main as cli_main
        with tempfile.TemporaryDirectory() as d:
            with contextlib.redirect_stdout(_io.StringIO()), contextlib.redirect_stderr(_io.StringIO()):
                cli_main.main(["version", "--cwd", d])
            logs = list((Path(d) / ".aat" / "logs").glob("*.jsonl"))
            start = json.loads(logs[0].read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(start["fingerprint"]["runner"], "playwright-node")
