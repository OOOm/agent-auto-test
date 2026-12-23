"""#184 / ATO-2026-020：VEHCLAIM-8591 实测反馈（auth-exp / BOM / 真实 error 回归）。"""
import base64
import io
import json
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aatpy.cli.main import main
from aatpy.core.auth_expiry import (EXPIRY_WARN_HOURS, document_exp, expiry_from_file,
                                    expiry_iso, jwt_exp, parse_iso, warning_for)
from aatpy.core.config import load_config
from aatpy.core.node_runner import _error_doc
from aatpy.core.plan import load_plan, load_plan_lock
from aatpy.core.triage import classify, triage_run

import test_browser_commands as tbc


def make_jwt(exp, extra=None) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
    payload = {"exp": exp}
    payload.update(extra or {})
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    return f"{header}.{body}.c2lnbmF0dXJl"


# 7 条真实 error（.analysis/.../session/.aat/runs/*/results.json，v0.9.17 现场）
REAL_TEST_TIMEOUT = "Test timeout of 30000ms exceeded."
REAL_LOCATOR_TIMEOUT = "TimeoutError: locator.click: Timeout 8000ms exceeded."
REAL_LOCATOR_DETAIL = (
    "TimeoutError: locator.click: Timeout 8000ms exceeded.\n\n"
    "Call log:\n"
    "  - waiting for locator('.top-bar-icon.upload:visible').first()\n"
    "    - locator resolved to <div ng-click=\"saveAll()\" class=\"top-bar-icon upload\">…</div>\n"
    "  - attempting click action\n"
    "    2 × waiting for element to be visible, enabled and stable\n"
    "      - element is visible, enabled and stable\n"
    "      - scrolling into view if needed\n"
    "      - done scrolling\n"
    "      - <div tabindex=\"-1\" class=\"sweet-overlay\"></div> intercepts pointer events\n"
    "    - retrying click action\n"
    "    - waiting 20ms"
)
SEVEN_REAL_ERRORS = ([REAL_TEST_TIMEOUT] * 5 + [REAL_LOCATOR_TIMEOUT] * 2)


class AuthExpiryParseTest(unittest.TestCase):
    def test_cookie_jwt_exp(self):
        exp = 1700000000
        doc = {"cookies": [{"name": "sid", "value": make_jwt(exp)}]}
        self.assertEqual(jwt_exp(make_jwt(exp)), exp)
        self.assertEqual(document_exp(doc), exp)

    def test_local_and_session_storage_jwt_exp(self):
        exp_ls, exp_ss = 1700000100, 1700000200
        doc = {"cookies": [], "origins": [{
            "origin": "http://x",
            "localStorage": [{"name": "token", "value": json.dumps({"token": make_jwt(exp_ls)})}],
            "sessionStorage": [{"name": "token", "value": "x " + make_jwt(exp_ss) + " y"}],
        }]}
        self.assertEqual(document_exp(doc), exp_ls, "localStorage/JSON 嵌套与 sessionStorage 都要找到")
        self.assertIn(exp_ss, [jwt_exp(make_jwt(exp_ss))])

    def test_earliest_exp_wins(self):
        doc = {"cookies": [{"value": make_jwt(1700000500)}],
               "origins": [{"localStorage": [{"value": make_jwt(1700000100)}]}]}
        self.assertEqual(document_exp(doc), 1700000100)

    def test_no_jwt_is_none(self):
        self.assertIsNone(document_exp({"cookies": [{"value": "fake-token"}], "origins": []}))
        self.assertIsNone(jwt_exp("not-a-jwt"))
        self.assertIsNone(document_exp({}))

    def test_invalid_jwt_is_ignored(self):
        bad_parts = ["x.!!!.z", "eyJhbGciOiJIUzI1NiJ9.bm90IGpzb24.sig"]
        for value in bad_parts:
            self.assertIsNone(jwt_exp(value), value)
        # exp 非数字 / 无 exp 的 payload 也要忽略（不抛）
        def raw(payload):
            h = base64.urlsafe_b64encode(b"{}").rstrip(b"=").decode()
            b = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
            return f"{h}.{b}.sig"
        self.assertIsNone(jwt_exp(raw({"exp": "1700000000"})))
        self.assertIsNone(jwt_exp(raw({"exp": True})))
        self.assertIsNone(jwt_exp(raw({"sub": "x"})))
        self.assertEqual(document_exp({"cookies": [{"value": raw({"exp": "x"})}]}), None)


class RealErrorsTest(unittest.TestCase):
    def test_seven_real_failures_classified(self):
        for message in SEVEN_REAL_ERRORS[:5]:
            hits = [c["rule"] for c in classify(message)]
            self.assertEqual(hits, ["test-timeout", "test-timeout-env"])
            self.assertEqual(classify(message)[0]["class"], "A")
            self.assertEqual(classify(message)[0]["confidence"], 0.4)
        for message in SEVEN_REAL_ERRORS[5:]:
            hits = [c["rule"] for c in classify(message)]
            self.assertEqual(hits[0], "locator-timeout")
            self.assertEqual(classify(message)[0]["class"], "A")
            self.assertEqual(classify(message)[0]["confidence"], 0.8)

    def test_detail_is_used_for_classification(self):
        doc = {"runId": "R", "cases": [{"id": "CASE-01", "title": "t", "status": "failed",
                                        "error": _error_doc(REAL_LOCATOR_DETAIL)}]}
        tri = triage_run(doc)
        hits = tri["items"][0]["ruleHits"]
        self.assertIn("locator-timeout", hits[:1])
        self.assertIn("locator-missing", hits)
        self.assertIn("timeout-no-network", hits)
        self.assertEqual(tri["items"][0]["errorSignature"],
                         "TimeoutError: locator.click: Timeout Nms exceeded.")

    def test_old_error_without_detail_still_works(self):
        old = {"message": REAL_LOCATOR_TIMEOUT, "stackFirstLine": REAL_LOCATOR_TIMEOUT,
               "signature": "TimeoutError: locator.click: Timeout Nms exceeded."}
        tri = triage_run({"runId": "R", "cases": [{"id": "CASE-01", "status": "failed",
                                                  "error": old}]})
        hits = tri["items"][0]["ruleHits"]
        self.assertEqual(hits, ["locator-timeout", "timeout-no-network"])
        self.assertEqual(tri["items"][0]["errorSignature"], old["signature"])


class LoginExpiryTest(tbc.FakeCliBase):
    def setUp(self):
        super().setUp()
        sleep = patch("aatpy.cli.commands.login.time.sleep", lambda s: None)
        sleep.start()
        self.addCleanup(sleep.stop)

    def _save_with(self, exp=None):
        from aatpy.core.clidriver import CliDriver

        def fake_save(cli_self, path):
            doc = {"cookies": [{"name": "sid", "value": make_jwt(exp) if exp else "fake-cookie",
                                "domain": "fake", "path": "/"}], "origins": []}
            Path(path).write_text(json.dumps(doc), encoding="utf-8")

        self.patch_state(open=True, url=tbc.HOME_URL)
        with patch.object(CliDriver, "save_state", fake_save):
            rc, out, err = self.invoke("login", "--save-only", "--session", "login",
                                       "--save", "auth.json", "--json")
        self.assertEqual(rc, 0, err)
        return self.read_json(self.root / ".aat" / "login" / "state.json")

    def test_login_writes_expires_at_without_token(self):
        exp = 1700000000
        state = self._save_with(exp)
        self.assertEqual(state["expiresAt"], expiry_iso(exp))
        text = (self.root / ".aat" / "login" / "state.json").read_text(encoding="utf-8")
        self.assertNotIn(make_jwt(exp).split(".")[1], text)
        self.assertNotIn("eyJ", text)

    def test_no_exp_keeps_state_unchanged(self):
        state = self._save_with(None)
        self.assertNotIn("expiresAt", state)
        self.assertEqual(list(state.keys()),
                         ["schemaVersion", "savedAt", "runId", "browserSessionId",
                          "browserSession", "save", "mode", "url"])


class AuthExpiryWarnTest(tbc.FakeCliBase):
    """run/recon/do 在启动浏览器/子进程前 stderr 预警；无 exp/有效 >24h 静默。"""

    def write_auth(self, exp):
        tbc.write_json(self.root / "auth-state.json", {
            "cookies": [{"name": "sid", "value": make_jwt(exp), "domain": "fake", "path": "/"}],
            "origins": []})

    def _run_with(self, exp):
        self.write_auth(exp)
        cfg = self.read_json(self.root / ".aat" / "config.json")
        cfg.setdefault("browser", {})["authState"] = "auth-state.json"
        cfg.setdefault("runner", {})["kind"] = "playwright-node"
        self.write_json(self.root / ".aat" / "config.json", cfg)
        (self.root / "tests").mkdir(exist_ok=True)
        captured = {}

        def fake_run_node(root, run_dir, config, **kw):
            captured["stderr"] = err.getvalue()
            return ({"schemaVersion": 1, "runId": run_dir.name,
                     "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
                     "cases": []}, 0)

        out, err = io.StringIO(), io.StringIO()
        with patch("aatpy.core.node_runner.run_node", side_effect=fake_run_node):
            with redirect_stdout(out), redirect_stderr(err):
                rc = main(["run", "--cwd", str(self.root), "--json"])
        return rc, captured.get("stderr", ""), err.getvalue()

    def test_run_warns_expired_before_execution(self):
        exp = int(time.time()) - 3600
        rc, at_exec, err = self._run_with(exp)
        self.assertEqual(rc, 0, err)
        self.assertIn("warning: 登录态已过期", at_exec,
                      "warning 必须在 run_node（启动子进程）之前打印")
        self.assertIn("expiresAt=" + expiry_iso(exp), at_exec)
        self.assertIn("aaatpy login" if False else "aatpy login", err)

    def test_recon_warns_expired(self):
        exp = int(time.time()) - 3600
        self.write_auth(exp)
        self.patch_state(open=True, url=tbc.HOME_URL)
        rc, out, err = self.invoke("recon", "--url", tbc.HOME_URL, "--name", "warn",
                                   "--auth-state", "auth-state.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertIn("warning: 登录态已过期", err)
        self.assertIn("expiresAt=" + expiry_iso(exp), err)

    def test_do_warns_from_login_state(self):
        exp = int(time.time()) + 3600  # 24h 内 → 临期
        state = {"schemaVersion": 1, "expiresAt": expiry_iso(exp)}
        tbc.write_json(self.root / ".aat" / "login" / "state.json", state)
        rc, out, err = self.invoke("do", "close", "--json")
        self.assertEqual(rc, 0, err)
        self.assertIn("warning: 登录态将在 24 小时内过期", err)
        self.assertIn("expiresAt=" + expiry_iso(exp), err)

    def test_valid_token_no_warning(self):
        rc, at_exec, err = self._run_with(int(time.time()) + 48 * 3600)
        self.assertEqual(rc, 0, err)
        self.assertNotIn("warning: 登录态", at_exec)
        self.assertNotIn("warning: 登录态", err)


class BomInputTest(tbc.FakeCliBase):
    def _write_pages(self, bom):
        doc = [{"name": "bompage", "url": "http://fake/#/list"}]
        text = json.dumps(doc, ensure_ascii=False)
        (self.root / "pages.json").write_text(("\ufeff" if bom else "") + text, encoding="utf-8")

    def test_from_pages_with_bom_same_as_without(self):
        self.patch_state(open=False, nodes=tbc.NODES)
        self._write_pages(False)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        plain_data = json.loads(out)
        plain_facts = self.read_json(self.root / ".aat" / "facts" / "bompage.json")
        self._write_pages(True)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        bom_data = json.loads(out)
        bom_facts = self.read_json(self.root / ".aat" / "facts" / "bompage.json")
        self.assertEqual(bom_data, plain_data)
        for doc in (plain_facts, bom_facts):
            doc.pop("runId", None)
            doc.pop("collectedAt", None)
        self.assertEqual(bom_facts, plain_facts)

    def test_plan_and_config_with_bom(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".aat").mkdir()
            plan = {"schemaVersion": 1, "feature": "BOM", "cases": []}
            (root / "plan.json").write_text("\ufeff" + json.dumps(plan), encoding="utf-8")
            (root / ".aat" / "config.json").write_text(
                "\ufeff" + json.dumps({"baseUrl": "http://x", "runner": {"options": {"timeout": 10}}}),
                encoding="utf-8")
            (root / ".aat" / "plan.lock.json").write_text(
                "\ufeff" + json.dumps({"schemaVersion": 1, "hash": "sha256:" + "0" * 64}),
                encoding="utf-8")
            self.assertEqual(load_plan(root)["feature"], "BOM")
            cfg = load_config(root)
            self.assertEqual(cfg["baseUrl"], "http://x")
            self.assertEqual(cfg["runner"]["options"]["timeout"], 10)
            self.assertEqual(load_plan_lock(root)["hash"], "sha256:" + "0" * 64)


class AuthExpiryHelpersTest(unittest.TestCase):
    def test_parse_iso_and_warning_edges(self):
        self.assertIsNone(warning_for(None))
        self.assertEqual(warning_for(1000, now=2000)["code"], "auth-state-expired")
        self.assertEqual(warning_for(2000 + 3600, now=2000)["code"], "auth-state-expiring")
        self.assertIsNone(warning_for(2000 + EXPIRY_WARN_HOURS * 3600 + 1, now=2000))
        dt = parse_iso("2030-01-01T00:00:00Z")
        self.assertIsNotNone(dt)
        self.assertEqual(dt.timestamp(), 1893456000)
        self.assertIsNone(parse_iso("nope"))
        self.assertIsNone(expiry_from_file(Path("/no/such/file.json")))


if __name__ == "__main__":
    unittest.main()
