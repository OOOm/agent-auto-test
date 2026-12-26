"""连通性探测与 pipeline 编排（标准库 unittest）。"""
import http.server
import json
import socketserver
import tempfile
import threading
import unittest
from pathlib import Path

from aatpy.core.net import reachable


class ReachTest(unittest.TestCase):
    def test_closed_port_is_unreachable(self):
        ok, why = reachable("http://127.0.0.1:59999/", timeout=2)
        self.assertFalse(ok)
        # Windows(GitHub runner)对 closed loopback port 可能被静默丢弃而报超时，
        # 不是 ConnectionRefusedError；两种都算不可达。
        self.assertTrue("拒绝" in why or "超时" in why, why)

    def test_live_server_is_reachable_even_if_4xx(self):
        with tempfile.TemporaryDirectory() as d:
            handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=d, **k)  # noqa: E731
            with socketserver.TCPServer(("127.0.0.1", 0), handler) as httpd:
                port = httpd.server_address[1]
                threading.Thread(target=httpd.serve_forever, daemon=True).start()
                ok, why = reachable(f"http://127.0.0.1:{port}/nope.html", timeout=3)
                self.assertTrue(ok, why)       # 404 也算可达：服务器在跑
                httpd.shutdown()

    def test_no_base_url(self):
        self.assertFalse(reachable("")[0])

    def test_invalid_url_userinfo_does_not_leak_in_why(self):
        """R7：真实 urllib 的 InvalidURL 会回显 `secret@host`（无 scheme）；why 必须已清洗。"""
        url = "https://alice:secret@fake.example/?token=TOK&phone=13800138000"
        ok, why = reachable(url, timeout=1)
        self.assertFalse(ok)
        self.assertIn("InvalidURL", why)
        for bad in ("alice", "secret", "TOK", "secret@fake.example"):
            self.assertNotIn(bad, why)
        self.assertIn("***", why)


class PipelineTest(unittest.TestCase):
    def _ctx(self, root, **flags):
        return {"root": Path(root), "flags": flags, "sub": None, "positional": []}

    def test_step_error_propagates_cleanly(self):
        """gen 缺 plan 时抛 AatError，pipeline 不吞它（CLI 会据此给退出码）。"""
        from aatpy.cli.commands import pipeline
        from aatpy.core.errors import AatError
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(AatError) as e:
                pipeline.run(self._ctx(d))
            self.assertEqual(e.exception.code, "content.plan-missing")

    def test_passes_check_flag_through(self):
        from aatpy.cli.commands import pipeline
        seen = {}

        class FakeGen:
            @staticmethod
            def run(ctx):
                return {"data": {"written": []}, "exitCode": 0}

        class FakeVerify:
            @staticmethod
            def run(ctx):
                return {"data": {"violations": []}, "exitCode": 0}

        class FakeRun:
            @staticmethod
            def run(ctx):
                return {"data": {"runId": "R1", "summary": {"total": 1, "passed": 1, "failed": 0}}, "exitCode": 0}

        class FakeReport:
            @staticmethod
            def run(ctx):
                seen.update(ctx["flags"])
                return {"data": {"path": "test-report/summary.md", "ok": True, "problems": []}, "exitCode": 0}

        orig = (pipeline.gen_cmd, pipeline.verify_cmd, pipeline.run_cmd, pipeline.report_cmd)
        try:
            pipeline.gen_cmd, pipeline.verify_cmd, pipeline.run_cmd, pipeline.report_cmd = (
                FakeGen, FakeVerify, FakeRun, FakeReport)
            r = pipeline.run(self._ctx("/tmp", check=True))
        finally:
            pipeline.gen_cmd, pipeline.verify_cmd, pipeline.run_cmd, pipeline.report_cmd = orig

        self.assertTrue(r["data"]["ok"])
        self.assertEqual(r["data"]["runId"], "R1")
        self.assertTrue(seen.get("html"), "pipeline 必须出 HTML")
        self.assertTrue(seen.get("check"), "--check 要透传给 report")


if __name__ == "__main__":
    unittest.main()
