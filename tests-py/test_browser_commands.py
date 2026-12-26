"""浏览器命令离线端到端（假 CLI）：会话续用、弹窗、登录续跑、审计链、setup 引用。

全部走 `main(argv)` 分发 + `tests-py/fake_cli.py`（不联网、不启动浏览器、不依赖 Node）。
"""
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aatpy.cli.main import main
from aatpy.core.audit import create_logger
from aatpy.core.browser_session import browser_session_id
from aatpy.core.setup_refs import collect_setup

FAKE = Path(__file__).with_name("fake_cli.py")
LOGIN_URL = "http://fake/#/login"
HOME_URL = "http://fake/#/home"
NODES = [{"tag": "button", "role": "button", "text": "查询", "visible": True,
          "rect": {"x": 1, "y": 2, "w": 3, "h": 4}}]
# #215 3b 的登录页样本：9 个可见节点，无业务表格/菜单，含 password + “登录”文案。
LOGIN_PAGE_NODES = [
    {"tag": "h1", "text": "用户登录", "visible": True,
     "rect": {"x": 1, "y": 1, "w": 100, "h": 30}},
    {"tag": "input", "type": "text", "placeholder": "请输入用户名", "visible": True,
     "rect": {"x": 1, "y": 40, "w": 200, "h": 30}},
    {"tag": "input", "type": "password", "placeholder": "请输入密码", "visible": True,
     "rect": {"x": 1, "y": 80, "w": 200, "h": 30}},
    {"tag": "input", "type": "text", "placeholder": "请输入验证码", "visible": True,
     "rect": {"x": 1, "y": 120, "w": 100, "h": 30}},
    {"tag": "img", "alt": "验证码", "visible": True,
     "rect": {"x": 110, "y": 120, "w": 90, "h": 30}},
    {"tag": "button", "role": "button", "text": "登 录", "visible": True,
     "rect": {"x": 1, "y": 160, "w": 200, "h": 30}},
    {"tag": "a", "text": "忘记密码", "visible": True,
     "rect": {"x": 1, "y": 200, "w": 80, "h": 20}},
    {"tag": "a", "text": "登录日志", "visible": True,
     "rect": {"x": 90, "y": 200, "w": 80, "h": 20}},
    {"tag": "img", "alt": "logo", "visible": True,
     "rect": {"x": 1, "y": 230, "w": 40, "h": 40}},
]
SECRET = "FakeSecret!23"
CAPTCHA_ANSWER = "1870"
# R4：auth-state 内容（cookie / localStorage / sessionStorage 值）；值与文件名都要避开假 CLI 的自动状态
AUTH_SECRETS = ("COOKIE_SECRET_123", "LS_SECRET_456", "SS_SECRET_789")
AUTH_STATE = {
    "cookies": [{"name": "sid", "value": "COOKIE_SECRET_123", "domain": "fake", "path": "/"}],
    "origins": [{"origin": "http://fake",
                 "localStorage": [{"name": "token", "value": "LS_SECRET_456"}],
                 "sessionStorage": [{"name": "token", "value": "SS_SECRET_789"}]}],
}
AUTH_FILE = "recon-auth.json"
# 登录表单自动识别用：仿 vclmop 登录页的探测结果（placeholder 文案 + 验证码图 + 「登 录」按钮）
LOGIN_FORM = {
    "url": LOGIN_URL,
    "inputs": [
        {"tag": "input", "type": "text", "placeholder": "请输入用户名",
         "sel": 'input[placeholder="请输入用户名"]', "visible": True,
         "rect": {"x": 915, "y": 220, "w": 246, "h": 40}},
        {"tag": "input", "type": "password", "placeholder": "请输入密码",
         "sel": 'input[placeholder="请输入密码"]', "visible": True,
         "rect": {"x": 915, "y": 306, "w": 246, "h": 40}},
        {"tag": "input", "type": "text", "placeholder": "请输入验证码",
         "sel": 'input[placeholder="请输入验证码"]', "visible": True,
         "rect": {"x": 915, "y": 392, "w": 126, "h": 40}},
    ],
    "buttons": [
        {"tag": "button", "text": "登 录", "type": "", "sel": "button", "visible": True,
         "rect": {"x": 915, "y": 477, "w": 246, "h": 40}},
    ],
    "images": [
        {"tag": "img", "src": "/prod-api/captchaImage", "alt": "",
         "sel": "div:nth-of-type(2) > img", "visible": True,
         "rect": {"x": 1060, "y": 392, "w": 100, "h": 40}},
    ],
}
# G8：带 userinfo + 凭据 query 的 URL；脱敏后应为 https://fake.example/login?token=***&x=1
DIRTY_URL = "https://alice:secret@fake.example/login?token=TOK&x=1"
SAFE_URL = "https://fake.example/login?token=***&x=1"
# R6/R7/R8：path / hash 路由 / 无 scheme 回显片段
DIRTY_PATH_URL = "https://alice:secret@site.example/order/list?token=SECRETTOKEN123&phone=13800138000"
SAFE_PATH_URL = "https://site.example/order/list?token=***&phone=13800138000"
DIRTY_FRAG_URL = "https://alice:secret@site.example/#/home?token=FRAGTOK789&phone=13800138000"
SAFE_FRAG_URL = "https://site.example/#/home?token=***&phone=13800138000"
FRAG_LOGIN_URL = "https://alice:secret@site.example/#/login?token=FRAGTOK789&phone=13800138000"
SAFE_LOGIN_URL = "https://site.example/#/login?token=***&phone=13800138000"
INVALID_URL_MSG = "Error: InvalidURL: nonnumeric port: 'secret@fake.example'"
TOKEN_ECHO_MSG = "Error: unauthorized token=SECRETTOK456"
TOKEN_ECHO_URL = "https://site.example/home?token=SECRETTOK456&phone=13800138000"


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, doc):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def make_wrapper(root: Path) -> Path:
    """可执行的假 CLI 启动器：POSIX 用 sh，Windows 用 .cmd（两者都接受 `-s=<名>`）。"""
    if os.name == "nt":
        wrapper = root / "fake-cli.cmd"
        wrapper.write_text(f'@"{sys.executable}" "{FAKE}" %*\r\n', encoding="utf-8")
    else:
        wrapper = root / "fake-cli"
        wrapper.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(FAKE))} \"$@\"\n",
                           encoding="utf-8")
        wrapper.chmod(0o755)
    return wrapper


class FakeCliBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state_path = self.root / ".fake-cli-state.json"
        self.ledger = self.root / ".fake-cli-argv.jsonl"
        self.runcode_log = self.root / ".fake-cli-runcode.jsonl"
        self.runcode_log.unlink(missing_ok=True)
        self.write_state({"open": False, "pwd": 1, "keys": 0,
                          "login_url": LOGIN_URL, "home_url": HOME_URL, "nodes": NODES})
        self.env = patch.dict(os.environ, {
            "AAT_FAKE_CLI_STATE": str(self.state_path),
            "AAT_FAKE_CLI_ARGV": str(self.ledger),
            "AAT_FAKE_CLI_RUNCODE": str(self.runcode_log),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.tmp.cleanup)
        self.last_run_id = None
        wrapper = make_wrapper(self.root)
        self.write_json(self.root / ".aat" / "config.json", {
            "browser": {"driver": "cli", "cli": str(wrapper)},
        })

    # ---- 小工具
    def write_json(self, path, doc):
        write_json(path, doc)

    def read_json(self, path):
        return read_json(path)

    def write_state(self, doc):
        write_json(self.state_path, doc)

    def state(self):
        return read_json(self.state_path)

    def patch_state(self, **over):
        doc = self.state()
        doc.update(over)
        self.write_state(doc)

    def write_auth_state(self, name=AUTH_FILE, doc=None):
        write_json(self.root / name, doc if doc is not None else AUTH_STATE)
        return name

    def set_browser_timeout(self, seconds=1):
        cfg_path = self.root / ".aat" / "config.json"
        cfg = read_json(cfg_path)
        cfg.setdefault("browser", {})["timeout"] = seconds
        write_json(cfg_path, cfg)

    def calls(self):
        if not self.ledger.exists():
            return []
        return [json.loads(line)["argv"]
                for line in self.ledger.read_text(encoding="utf-8").splitlines() if line.strip()]

    def run_code_records(self):
        """fake CLI 记录的 run-code JS（Windows 的 --filename 形式在 argv 里只有路径）。"""
        if not self.runcode_log.exists():
            return []
        return [json.loads(line) for line
                in self.runcode_log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def run_code_texts(self):
        return [record["js"] for record in self.run_code_records()]

    def subcommands(self):
        out = []
        for argv in self.calls():
            rest = argv[1:] if argv and argv[0].startswith("-s=") else argv
            if rest:
                out.append(rest[0])
        return out

    def logs(self):
        d = self.root / ".aat" / "logs"
        if not d.is_dir():
            return {}
        out = {}
        for f in sorted(d.glob("*.jsonl")):
            out[f.stem] = [json.loads(line) for line in
                           f.read_text(encoding="utf-8").splitlines() if line.strip()]
        return out

    def events(self, run_id=None):
        logs = self.logs()
        if run_id is not None:
            return logs.get(run_id, [])
        return [e for ev in logs.values() for e in ev]

    def browser_events(self, run_id):
        return [e for e in self.events(run_id)
                if e.get("event") in ("browser.session", "browser.action", "human.intervention")]

    def invoke(self, *args, env=None):
        before = set(self.logs())
        if env:
            with patch.dict(os.environ, env):
                rc, out, err = run_cli([*args, "--cwd", str(self.root)])
        else:
            rc, out, err = run_cli([*args, "--cwd", str(self.root)])
        new = set(self.logs()) - before
        self.last_run_id = next(iter(new), None)
        return rc, out, err

    def all_text_artifacts(self):
        """会落盘的文本产物：日志 / 探索证据 / login 问题与状态 / run 结果 / 报告。"""
        bases = [self.root / ".aat" / "logs", self.root / ".aat" / "explore",
                 self.root / ".aat" / "login", self.root / ".aat" / "runs",
                 self.root / ".aat" / "facts", self.root / "test-report"]
        out = []
        for base in bases:
            if base.is_dir():
                out += [p for p in base.rglob("*")
                        if p.is_file() and p.suffix in (".jsonl", ".json", ".md", ".html")]
        for extra in (self.root / "auth-state.json", self.root / "auth.json"):
            if extra.is_file():
                out.append(extra)
        return out

    def assert_no_secret(self, *secrets, texts=()):
        hits = []
        for path in self.all_text_artifacts():
            text = path.read_text(encoding="utf-8", errors="ignore")
            for secret in secrets:
                if secret and secret in text:
                    hits.append(f"{path.relative_to(self.root)} 含明文 {secret!r}")
        for label, text in zip(("stdout", "stderr", "text"), texts):
            for secret in secrets:
                if secret and secret in (text or ""):
                    hits.append(f"{label} 含明文 {secret!r}")
        self.assertEqual(hits, [], "凭据不得落盘/回显：" + "；".join(hits))

    def assert_no_secret_paths(self, *secrets):
        hits = []
        for path in self.root.rglob("*"):
            for secret in secrets:
                if secret and secret in path.name:
                    hits.append(f"{path.relative_to(self.root)} 文件名含 {secret!r}")
        self.assertEqual(hits, [], "文件名/路径不得含凭据：" + "；".join(hits))

    def explore_rows(self):
        rows = []
        base = self.root / ".aat" / "explore"
        if base.is_dir():
            for f in sorted(base.glob("*/actions.jsonl")):
                rows += [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
        return rows

    def actions(self, run_id):
        return [e for e in self.events(run_id) if e.get("event") == "browser.action"]

    def session_event(self, run_id):
        return next((e for e in self.events(run_id) if e.get("event") == "browser.session"), None)


# ---------------------------------------------------------------- do


class DoCommandTest(FakeCliBase):
    def test_attach_not_open_without_url_is_env_browser_not_open(self):
        rc, out, err = self.invoke("do", "attach", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.browser-not-open")
        self.assertIn("env.browser-not-open", err)
        self.assertIn("do attach --url", err)
        events = self.events(self.last_run_id)
        self.assertEqual([e["event"] for e in events],
                         ["command.start", "browser.session", "browser.action", "command.end"])
        session = events[1]
        self.assertEqual(session["driver"], "cli")
        self.assertEqual(session["browserSession"], "default")
        self.assertEqual(session["source"], "default")
        self.assertEqual(session["browserSessionId"], browser_session_id("default"))
        action = events[2]
        self.assertEqual(action["action"], "attach")
        self.assertFalse(action["ok"])
        self.assertNotIn("close", self.subcommands())

    def test_attach_opens_when_closed_then_reuses_when_open(self):
        rc, out, err = self.invoke("do", "attach", "--url", LOGIN_URL, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["action"], data["opened"], data["url"]),
                         ("attach", True, LOGIN_URL))
        self.assertEqual(data["session"], "default")
        self.assertEqual(data["browserSessionId"], browser_session_id("default"))
        self.assertEqual(data["runId"], self.last_run_id)
        st = self.state()
        self.assertTrue(st["open"])
        self.assertEqual(st["url"], LOGIN_URL)
        self.assertEqual(st["open_count"], 1)
        self.assertIn("-s=default", self.calls()[0], "默认会话要传 -s=default")

        rc, out, err = self.invoke("do", "attach", "--url", "http://fake/#/other", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["action"], data["opened"], data["url"]), ("attach", False, LOGIN_URL),
                         "已开会话 attach 不导航（--url 被忽略）")
        self.assertEqual(self.state()["open_count"], 1)
        action = self.actions(self.last_run_id)[0]
        self.assertEqual(action["action"], "attach")
        self.assertTrue(action["ok"])
        self.assertFalse(action["opened"])

    def test_goto_opens_then_reuses_with_goto(self):
        rc, out, err = self.invoke("do", "goto", "http://fake/#/first", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertTrue(data["opened"])
        self.assertEqual(data["runId"], self.last_run_id)
        self.assertEqual(self.state()["open_count"], 1)
        action = self.actions(self.last_run_id)[0]
        self.assertEqual((action["action"], action["opened"], action["target"]),
                         ("open", True, "http://fake/#/first"))
        self.assertTrue(action["evidence"].endswith("goto.png"))

        rc, out, err = self.invoke("do", "goto", "http://fake/#/second", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertFalse(data["opened"], "会话已开时 goto 复用当前页")
        st = self.state()
        self.assertEqual((st["open_count"], st["goto_count"]), (1, 1))
        action = self.actions(self.last_run_id)[0]
        self.assertEqual((action["action"], action["opened"], action["target"]),
                         ("goto", False, "http://fake/#/second"))
        self.assertNotIn("close", self.subcommands())
        self.assertTrue(st["open"], "do goto 之后会话保持打开")

    def test_dialog_maps_to_cli_and_failure_is_not_swallowed(self):
        self.patch_state(open=True, url=LOGIN_URL)
        rc, out, err = self.invoke("do", "dialog", "dismiss", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["mode"], "dismiss")
        self.assertEqual(self.state()["dialog"], "dialog-dismiss")
        action = self.actions(self.last_run_id)[0]
        self.assertEqual((action["action"], action["ok"], action["mode"]),
                         ("dialog-dismiss", True, "dismiss"))

        rc, out, err = self.invoke("do", "dialog", "accept", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.state()["dialog"], "dialog-accept")
        action = self.actions(self.last_run_id)[0]
        self.assertEqual((action["action"], action["mode"]), ("dialog-accept", "accept"))

        self.patch_state(fail_dialog=True)
        rc, out, err = self.invoke("do", "dialog", "accept", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.do-failed")
        self.assertIn("do attach", err)
        action = self.actions(self.last_run_id)[0]
        self.assertEqual((action["action"], action["ok"], action["mode"]),
                         ("dialog-accept", False, "accept"))
        self.assertTrue(action["error"])
        self.assertTrue(self.state()["open"], "弹窗失败不许关会话")
        self.assertNotIn("close", self.subcommands())

    def test_dialog_mode_validation(self):
        self.patch_state(open=True)
        rc, out, err = self.invoke("do", "dialog", "--json")
        self.assertEqual(rc, 2, err)
        self.assertIn("usage.missing-arg", err)
        rc, out, err = self.invoke("do", "dialog", "approve", "--json")
        self.assertEqual(rc, 2, err)
        self.assertIn("usage.bad-value", err)
        self.assertFalse(self.state().get("open_count"), "校验失败不应打开浏览器")

    def test_close_is_idempotent_and_audited(self):
        self.patch_state(open=True, url=LOGIN_URL)
        rc, out, err = self.invoke("do", "close", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["action"], data["closed"]), ("close", True))
        self.assertFalse(self.state()["open"])
        self.assertEqual(self.state()["close_count"], 1)
        action = self.actions(self.last_run_id)[0]
        self.assertEqual(action["action"], "close")
        rc, out, err = self.invoke("do", "close", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.state()["close_count"], 2, "重复 do close 仍成功")

    def test_snapshot_js_is_valid_javascript(self):
        """do snapshot 的 run-code JS 括号必须配平；v0.9.2 多一个 `)` → CLI 报 SyntaxError。"""
        from aatpy.cli.commands.do import _SNAPSHOT_JS
        self.assertEqual(_SNAPSHOT_JS.count("("), _SNAPSHOT_JS.count(")"))
        self.assertEqual(_SNAPSHOT_JS.count("{"), _SNAPSHOT_JS.count("}"))
        node = shutil.which("node")
        if not node:
            self.skipTest("本机没有 node，跳过 JS 语法解析")
        proc = subprocess.run([node, "-e", "new Function('return (' + process.argv[1] + ')')", _SNAPSHOT_JS],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_unknown_action_fix_lists_nine_actions(self):
        rc, out, err = self.invoke("do", "teleport", "--no-log")
        self.assertEqual(rc, 2, err)
        self.assertIn("usage.bad-value", err)
        for action in ("goto", "attach", "click", "fill", "press", "shot", "snapshot", "dialog", "close"):
            self.assertIn(action, err, action)
        self.assertIsNone(self.last_run_id, "--no-log 不建日志")

    def test_click_fill_press_shot_snapshot_audit_and_explore(self):
        self.patch_state(open=True, url="http://fake/#/list",
                         nodes=[{"tag": "div", "text": "内部节点文本", "visible": True}])
        rc, out, err = self.invoke("do", "click", "查询", "--json")
        self.assertEqual(rc, 0, err)
        click_run = self.last_run_id
        rc, out, err = self.invoke("do", "fill", "请输入用户名", "示例填值", "--json")
        self.assertEqual(rc, 0, err)
        fill_run = self.last_run_id
        rc, out, err = self.invoke("do", "press", "Enter", "--json")
        self.assertEqual(rc, 0, err)
        press_run = self.last_run_id
        rc, out, err = self.invoke("do", "shot", "首页", "--json")
        self.assertEqual(rc, 0, err)
        shot_run = self.last_run_id
        rc, out, err = self.invoke("do", "snapshot", "--json")
        self.assertEqual(rc, 0, err)
        snap_run = self.last_run_id

        click_action = self.actions(click_run)[0]
        self.assertEqual((click_action["action"], click_action["ok"], click_action["target"]),
                         ("click", True, "查询"))
        self.assertTrue(click_action["evidence"].endswith("click-1.png"))
        fill_action = self.actions(fill_run)[0]
        self.assertEqual((fill_action["action"], fill_action["target"]), ("fill", "请输入用户名"))
        self.assertNotIn("示例填值", json.dumps(fill_action, ensure_ascii=False))
        self.assertEqual(self.actions(press_run)[0]["target"], "Enter")
        shot_action = self.actions(shot_run)[0]
        self.assertEqual(shot_action["action"], "shot")
        self.assertTrue(shot_action["target"].endswith("首页.png"))
        self.assertEqual(shot_action["target"], shot_action["evidence"])
        snap_action = self.actions(snap_run)[0]
        self.assertEqual((snap_action["action"], snap_action["count"]), ("snapshot", 1))
        self.assertEqual(snap_action["target"], "http://fake/#/list")
        snap_text = json.dumps(self.events(snap_run), ensure_ascii=False)
        self.assertNotIn("内部节点文本", snap_text, "日志不记节点文本")

        rows = self.explore_rows()
        kinds = {r["kind"] for r in rows}
        self.assertTrue({"click", "fill", "press", "shot", "snapshot"} <= kinds, kinds)
        for row in rows:
            self.assertIn("browserSessionId", row)
            self.assertEqual(row["browserSessionId"], browser_session_id("default"))
            self.assertEqual(row["browserSession"], "default")
        fill_row = next(r for r in rows if r["kind"] == "fill")
        self.assertEqual(fill_row["value"], "***", "explore 不记填充值")
        click_row = next(r for r in rows if r["kind"] == "click")
        self.assertEqual(click_row["runId"], click_run)
        for f in (self.root / ".aat" / "explore").glob("*/actions.jsonl"):
            self.assertNotIn("示例填值", f.read_text(encoding="utf-8"), "explore 不落填充值")
        self.assertNotIn("示例填值", out)

    def test_fill_value_masked_in_argv_and_never_logged_on_success(self):
        """R2：do fill 的值在 argv、audit、explore、--json 里全部打码（成功路径）。"""
        self.patch_state(open=True, url="http://fake/#/list")
        value = "MyDoSecret!99"
        rc, out, err = self.invoke("do", "fill", "密码框", value, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["action"], data["label"]), ("fill", "密码框"))
        self.assertNotIn(value, out + err)
        self.assert_no_secret(value, texts=(out, err))
        argv = self.events(self.last_run_id)[0]["argv"]
        self.assertEqual(argv[:4], ["do", "fill", "密码框", "***"],
                         "do fill 的位置参数值必须在 command.start.argv 里打码（标签保留）")
        rows = self.explore_rows()
        fill_row = next(r for r in rows if r["kind"] == "fill")
        self.assertEqual((fill_row["label"], fill_row["value"]), ("密码框", "***"))
        fill_action = self.actions(self.last_run_id)[0]
        self.assertEqual((fill_action["action"], fill_action["ok"], fill_action["target"]),
                         ("fill", True, "密码框"))
        self.assertNotIn(value, json.dumps(fill_action, ensure_ascii=False))

    def test_fill_failure_echoing_js_never_leaks_value(self):
        """R2：CLI 报错回显 run-code JS（含引号/反斜杠转义）时，值不进 audit/explore/stderr/--json。"""
        value = 'MyDo"Secret\\99'
        escaped = json.dumps(value, ensure_ascii=False)[1:-1]
        self.patch_state(open=True, url="http://fake/#/list", fail_fill_contains="MyDo")
        rc, out, err = self.invoke("do", "fill", "密码框", value, "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.do-failed")
        self.assertIn("fill failed", err, "确认测试真的走到了 fake CLI 回显 JS 的失败路径")
        self.assertIn("***", json.loads(out)["error"]["message"])
        self.assert_no_secret(value, escaped, "MyDo", texts=(out, err))
        events = self.events(self.last_run_id)
        fill_action = next(e for e in events
                           if e.get("event") == "browser.action" and e.get("action") == "fill")
        self.assertEqual((fill_action["ok"], fill_action["target"]), (False, "密码框"))
        self.assertIn("***", fill_action["error"])
        self.assertNotIn("MyDo", json.dumps(events, ensure_ascii=False))
        self.assertEqual(events[0]["argv"][3], "***")
        err_row = next(r for r in self.explore_rows() if r["kind"] == "error")
        self.assertNotIn("MyDo", json.dumps(err_row, ensure_ascii=False))
        for path in self.all_text_artifacts():
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn("MyDo", text, f"{path.relative_to(self.root)} 泄露了 fill 值")

    # ---- G8：do 的失败/成功输出不得带 URL 凭据
    def test_goto_failure_redacts_url_credentials(self):
        self.patch_state(open=True, url=HOME_URL, fail_goto_echo=True)
        rc, out, err = self.invoke("do", "goto", DIRTY_URL, "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.do-failed")
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))
        self.assertIn(SAFE_URL, out + err)
        actions = self.actions(self.last_run_id)
        self.assertEqual((actions[0]["action"], actions[0]["ok"], actions[0]["target"]),
                         ("open", False, SAFE_URL))
        self.assertNotIn("alice", json.dumps(actions, ensure_ascii=False))
        err_row = next(r for r in self.explore_rows() if r["kind"] == "error")
        self.assertNotIn("alice", json.dumps(err_row, ensure_ascii=False))
        self.assertIn("token=***", err_row["error"])

    def test_attach_probe_failure_redacts_url_credentials(self):
        self.patch_state(open=True, url=DIRTY_URL, fail_current_url_echo=True)
        rc, out, err = self.invoke("do", "attach", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.session-unavailable")
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))
        self.assertIn("token=***", err)
        actions = self.actions(self.last_run_id)
        self.assertEqual((actions[0]["action"], actions[0]["ok"]), ("attach", False))
        self.assertIn("token=***", actions[0]["error"])
        self.assertNotIn("alice", json.dumps(actions, ensure_ascii=False))

    def test_goto_success_url_redacted_in_outputs_and_artifacts(self):
        self.patch_state(open=False)
        rc, out, err = self.invoke("do", "goto", DIRTY_URL, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["url"], SAFE_URL)
        rows = self.explore_rows()
        goto_row = next(r for r in rows if r["kind"] == "goto")
        self.assertEqual(goto_row["url"], SAFE_URL)
        actions = self.actions(self.last_run_id)
        self.assertEqual(actions[0]["target"], SAFE_URL)
        argv = self.events(self.last_run_id)[0]["argv"]
        self.assertIn(SAFE_URL, argv, "command.start.argv 里的 URL 也必须经 logger 脱敏")
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))

    def test_attach_success_current_url_redacted(self):
        self.patch_state(open=True, url=DIRTY_URL)
        rc, out, err = self.invoke("do", "attach", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["url"], SAFE_URL)
        row = next(r for r in self.explore_rows() if r["kind"] == "attach")
        self.assertEqual(row["url"], SAFE_URL)
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))

    def test_ensure_open_implicit_open_is_audited(self):
        self.patch_state(open=False)
        rc, out, err = self.invoke("do", "click", "查询", "--json")
        self.assertEqual(rc, 0, err)
        st = self.state()
        self.assertTrue(st["open"])
        self.assertEqual(st["open_count"], 1)
        actions = self.actions(self.last_run_id)
        self.assertEqual([(a["action"], a["ok"]) for a in actions],
                         [("open", True), ("click", True)])
        ensure = actions[0]
        self.assertEqual((ensure["target"], ensure["reason"], ensure["opened"]),
                         ("about:blank", "ensure-open", True))
        rows = self.explore_rows()
        self.assertIn("open", [r["kind"] for r in rows])

    def test_click_js_prefers_exact_visible_and_lists_candidates(self):
        """2.2（0.9.6 反馈）：do click 不再盲点 getByText(...).first() —— 精确+可见优先，找不到带候选。"""
        from aatpy.cli.commands.do import _click_js
        js = _click_js("查询")
        self.assertIn('const want = "查询"', js)
        self.assertIn("getByText(want, { exact: true }).filter({ visible: true })", js)
        self.assertIn("candidates", js)
        self.assertIn("没找到可点的元素", js)
        self.assertNotIn('getByText("查询").first()', js)

    def test_click_js_has_whitespace_loose_fallback_after_four_levels(self):
        """#193：4 级 exact/visible 都不中时，才用忽略字符间空白的 anchored regex 兜底。"""
        from aatpy.cli.commands.do import _click_js
        js = _click_js("关闭")
        self.assertIn("new RegExp", js, "缺少空白宽松 anchored regex 兜底（#193）")
        ordered = [
            "let hit = await pick(page.getByText(want, { exact: true }).filter({ visible: true }));",
            "if (!hit) hit = await pick(page.getByText(want, { exact: true }));",
            "if (!hit) hit = await pick(page.getByText(want).filter({ visible: true }));",
            "if (!hit) hit = await pick(page.getByText(want));",
            "if (!hit && loose) hit = await pick(page.getByText(loose).filter({ visible: true }));",
            "if (!hit && loose) hit = await pick(page.getByText(loose));",
            "if (!hit) {",
        ]
        last = -1
        for part in ordered:
            at = js.find(part)
            self.assertGreater(at, last, part)
            last = at

    def test_whitespace_regex_source_is_anchored_escaped_and_blank_safe(self):
        from aatpy.cli.commands.do import _whitespace_regex_source
        self.assertEqual(_whitespace_regex_source("关 闭"), "^\\s*关\\s*闭\\s*$")
        self.assertEqual(_whitespace_regex_source(" 关闭\t"), "^\\s*关\\s*闭\\s*$")
        self.assertEqual(_whitespace_regex_source("a.b+(x)[y]"),
                         "^\\s*a\\s*\\.\\s*b\\s*\\+\\s*\\(\\s*x\\s*\\)\\s*\\[\\s*y\\s*\\]\\s*$")
        self.assertEqual(_whitespace_regex_source("a\\b{c}|d?e"),
                         "^\\s*a\\s*\\\\\\s*b\\s*\\{\\s*c\\s*\\}\\s*\\|\\s*d\\s*\\?\\s*e\\s*$")
        self.assertIsNone(_whitespace_regex_source("  \t\n"))
        self.assertIsNone(_whitespace_regex_source(""))

    def test_click_js_blank_want_has_no_loose_regex(self):
        from aatpy.cli.commands.do import _click_js
        js = _click_js("   ")
        self.assertIn("const loose = null", js)
        self.assertNotIn("new RegExp", js)

    def test_click_nth_and_selector_do_not_get_whitespace_fallback(self):
        from aatpy.cli.commands.do import _click_nth_js, _click_selector_js
        self.assertNotIn("new RegExp", _click_nth_js("关闭", 1))
        self.assertNotIn("new RegExp", _click_selector_js("button", None))

    def test_whitespace_regex_matches_only_ignoring_whitespace(self):
        """用 node 验证 JS RegExp：字间/两端空白变体可匹配；带尾巴/换符号的文本不匹配。"""
        from aatpy.cli.commands.do import _whitespace_regex_source
        node = shutil.which("node")
        if not node:
            self.skipTest("本机没有 node，跳过 JS RegExp 语义验证")
        src = _whitespace_regex_source("关闭")
        script = ("const r = new RegExp(process.argv[1]);"
                  "const out = ['关闭','关 闭','关  闭','关\\n闭','  关 闭  ','\\n关 闭\\n','关 闭中','关-闭']"
                  ".map(s => r.test(s)); console.log(JSON.stringify(out));")
        proc = subprocess.run([node, "-e", script, src], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout),
                         [True, True, True, True, True, True, False, False])

    def test_all_do_click_fill_paths_carry_preflight_fields(self):
        """#187：六条 click/fill 路径都带 elementFromPoint 预检与诊断字段；生成的 JS 可解析。"""
        from aatpy.cli.commands.do import (_click_js, _click_selector_js, _click_nth_js,
                                           _fill_js, _fill_selector_js, _fill_nth_js)
        js_list = [_click_js("被遮按钮", 1500), _click_selector_js("#a", None, 1500),
                   _click_nth_js("按钮", 2, 1500), _fill_js("请输入", "abc", 1500),
                   _fill_selector_js("#a", "abc", None, 1500),
                   _fill_nth_js("请输入", "abc", 2, 1500)]
        for js in js_list:
            for token in ("__aatPreflight", "elementFromPoint", "blockedBy", "visible",
                          "enabled", "stable", "matchCount", "目标不可操作"):
                self.assertIn(token, js)
        node = shutil.which("node")
        if node:
            script = ("const xs=" + json.dumps(js_list, ensure_ascii=False) + ";"
                      "for (const s of xs) new Function('return (' + s + ')'); console.log('ok');")
            proc = subprocess.run([node, "-e", script], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_fill_js_candidates_and_readonly_hint(self):
        """2.3：placeholder 多命中给候选、readonly 给明确提示（不再裸 strict mode）。"""
        from aatpy.cli.commands.do import _fill_js
        js = _fill_js("请选择", "北京")
        self.assertIn('const val = "北京"', js)
        self.assertIn("getByPlaceholder(label)", js)
        self.assertIn("readonly", js)
        self.assertIn("strict mode", js)
        self.assertIn("loc.nth(pick.i)", js)

    def test_do_timeout_flag_sets_playwright_action_timeout(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "click", "查询", "--timeout", "5", "--json")
        self.assertEqual(rc, 0, err)
        self.assertIn("timeout: 5000", " ".join(self.state().get("clicks") or []))
        rc, out, err = self.invoke("do", "fill", "密码框", "v", "--timeout", "2", "--json")
        self.assertEqual(rc, 0, err)
        self.assertIn("timeout: 2000", " ".join(self.state().get("fills") or []))

    def test_do_timeout_invalid_is_usage_error(self):
        self.patch_state(open=True, url=HOME_URL)
        for bad in ("abc", "0", "-1"):
            with self.subTest(bad=bad):
                rc, out, err = self.invoke("do", "click", "查询", "--timeout", bad, "--json")
                self.assertEqual(rc, 2, err)
                self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")


# ---------------------------------------------------------------- recon


class ReconCommandTest(FakeCliBase):
    def test_recon_reuses_open_session_never_closes_and_keeps_session(self):
        self.patch_state(open=True, url=LOGIN_URL)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/list", "--session", "login",
                                   "--name", "order-list", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["page"], "order-list")
        self.assertEqual(data["driver"], "cli")
        self.assertEqual(data["browserSession"], "login")
        self.assertEqual(data["browserSessionId"], browser_session_id("login"))
        self.assertEqual(data["runId"], self.last_run_id)
        self.assertEqual(data["path"], ".aat/facts/order-list.json")
        self.assertEqual(len(data["anchors"]), 1)

        st = self.state()
        self.assertEqual((st.get("open_count", 0), st["goto_count"]), (0, 1), "已开会话用 goto 复用页面")
        self.assertTrue(st["open"])
        self.assertNotIn("close", self.subcommands(), "recon 不许隐式 close")
        for argv in self.calls():
            self.assertIn("-s=login", argv, "recon 必须把 --session 传给 CLI")
        events = self.events(self.last_run_id)
        self.assertEqual([e["event"] for e in events],
                         ["command.start", "browser.session", "browser.action",
                          "browser.action", "browser.action", "command.end"])
        session = events[1]
        self.assertEqual((session["driver"], session["browserSession"], session["source"]),
                         ("cli", "login", "flag"))
        actions = [e for e in events if e["event"] == "browser.action"]
        self.assertEqual([a["action"] for a in actions], ["goto", "collect", "shot"])
        self.assertEqual((actions[0]["target"], actions[0]["opened"]), ("http://fake/#/list", False))
        self.assertEqual(actions[1]["count"], 1)
        self.assertEqual(actions[2]["target"], ".aat/facts/order-list.png")
        facts = self.read_json(self.root / ".aat" / "facts" / "order-list.json")
        self.assertEqual(facts["runId"], self.last_run_id)
        self.assertEqual(facts["browserSessionId"], browser_session_id("login"))

    def test_recon_retries_collect_when_first_collect_is_empty(self):
        """慢首屏：第一次 collect 0 节点，短轮询重试后拿到节点 → facts 不再静默 0 锚点。"""
        self.patch_state(open=True, url=LOGIN_URL, nodes_sequence=[[], NODES])
        with patch("aatpy.cli.commands.recon.time.sleep", return_value=None):
            rc, out, err = self.invoke("recon", "--url", "http://fake/#/list", "--name", "slow", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["stats"]["anchors"], 1)
        self.assertEqual(len(data["anchors"]), 1)

    def test_recon_opens_when_closed_and_does_not_close(self):
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/list", "--name", "list", "--json")
        self.assertEqual(rc, 0, err)
        st = self.state()
        self.assertTrue(st["open"])
        self.assertEqual(st["open_count"], 1)
        self.assertNotIn("close", self.subcommands())
        action = self.actions(self.last_run_id)[0]
        self.assertEqual((action["action"], action["opened"]), ("open", True))

    def test_recon_failure_keeps_session_and_audits_failed_action(self):
        self.patch_state(open=True, url=LOGIN_URL, fail_run_code=True)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/list", "--name", "broken", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-failed")
        self.assertTrue(self.state()["open"], "recon 失败不许关会话")
        self.assertNotIn("close", self.subcommands())
        actions = self.actions(self.last_run_id)
        self.assertTrue(actions and actions[0]["ok"] is False)
        self.assertFalse((self.root / ".aat" / "facts" / "broken.json").exists())

    def test_recon_auth_state_applies_to_open_session(self):
        write_json(self.root / "auth-state.json", {
            "cookies": [{"name": "sid", "value": "x", "domain": "fake", "path": "/"}],
            "origins": [{"origin": "http://fake", "localStorage": [], "sessionStorage": []}],
        })
        self.patch_state(open=True, url=LOGIN_URL)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/list", "--name", "authed",
                                   "--auth-state", "auth-state.json", "--json")
        self.assertEqual(rc, 0, err)
        actions = self.actions(self.last_run_id)
        self.assertEqual([a["action"] for a in actions], ["state-apply", "collect", "shot"])
        self.assertEqual(actions[0]["target"], "auth-state.json")
        self.assertNotIn("close", self.subcommands())
        self.assertTrue(self.state()["open"])

    def test_recon_missing_auth_state_is_env_error_and_audited(self):
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/list", "--name", "nope",
                                   "--auth-state", "missing-state.json", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.auth-state-missing")
        actions = self.actions(self.last_run_id)
        self.assertEqual((actions[0]["action"], actions[0]["ok"]), ("state-apply", False))
        self.assertFalse((self.root / ".aat" / "facts" / "nope.json").exists())

    # ---- R4：--auth-state 注入失败/超时不得泄露 cookie/localStorage/sessionStorage 值或 JS
    def _auth_state_failure(self, *, name="authed", extra=(), env=None):
        self.write_auth_state()
        return self.invoke("recon", "--url", HOME_URL, "--name", name,
                           "--auth-state", AUTH_FILE, "--json", *extra, env=env)

    def test_auth_state_add_cookies_timeout_never_leaks(self):
        self.set_browser_timeout(1)
        self.patch_state(open=True, url=HOME_URL, sleep_add_cookies=2)
        rc, out, err = self._auth_state_failure(name="r4-timeout")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-timeout")
        self.assertIn("auth-state 注入失败（addCookies 步骤）", err)
        self.assertIn("参数已省略", err, "超时消息不能带 run-code 的 JS 参数")
        self.assert_no_secret(*AUTH_SECRETS, "const st", "page.context()", texts=(out, err))
        self.assertNotIn("const st", err)
        actions = self.actions(self.last_run_id)
        self.assertEqual((actions[0]["action"], actions[0]["ok"], actions[0]["target"]),
                         ("state-apply", False, AUTH_FILE))
        self.assertIn("addCookies", actions[0]["error"])
        self.assertNotIn("const st", json.dumps(actions, ensure_ascii=False))
        self.assertFalse((self.root / ".aat" / "facts" / "r4-timeout.json").exists())
        self.assertTrue(self.state()["open"], "state-apply 失败不关闭会话")

    def test_auth_state_add_cookies_js_echo_never_leaks(self):
        self.patch_state(open=True, url=HOME_URL, fail_add_cookies=True)
        rc, out, err = self._auth_state_failure(name="r4-echo")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-failed")
        self.assertIn("auth-state 注入失败（addCookies 步骤）", err)
        self.assertIn("原文已隐去", err)
        self.assert_no_secret(*AUTH_SECRETS, "const st", "page.context()", texts=(out, err))
        actions = self.actions(self.last_run_id)
        self.assertEqual((actions[0]["action"], actions[0]["ok"]), ("state-apply", False))
        self.assertIn("原文已隐去", actions[0]["error"])
        self.assertNotIn("const st", json.dumps(actions, ensure_ascii=False))
        self.assertFalse((self.root / ".aat" / "facts" / "r4-echo.json").exists())

    def test_auth_state_add_init_script_timeout_never_leaks(self):
        self.set_browser_timeout(1)
        self.patch_state(open=True, url=HOME_URL, sleep_add_init_script=2)
        rc, out, err = self._auth_state_failure(name="r4-ls-timeout")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-timeout")
        self.assertIn("auth-state 注入失败（addInitScript 步骤）", err)
        self.assertIn("参数已省略", err)
        self.assert_no_secret(*AUTH_SECRETS, "location.origin", "localStorage.setItem",
                              texts=(out, err))
        actions = self.actions(self.last_run_id)
        self.assertIn("addInitScript", actions[0]["error"])
        self.assertNotIn("location.origin", json.dumps(actions, ensure_ascii=False))
        self.assertFalse((self.root / ".aat" / "facts" / "r4-ls-timeout.json").exists())

    def test_auth_state_add_init_script_echo_no_log_never_leaks(self):
        """R4：addInitScript 回显 JS 失败；--no-log 下 stderr/--json 也不得出现 localStorage/sessionStorage 值。"""
        self.write_auth_state()
        self.patch_state(open=True, url=HOME_URL, fail_add_init_script=True)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "r4-nolog",
                                   "--auth-state", AUTH_FILE, "--json", "--no-log")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-failed")
        self.assertIn("auth-state 注入失败（addInitScript 步骤）", err)
        self.assertIn("原文已隐去", err)
        self.assert_no_secret(*AUTH_SECRETS, "location.origin", "localStorage.setItem",
                              texts=(out, err))
        self.assertFalse((self.root / ".aat" / "logs").exists(), "--no-log 不建日志目录")
        self.assertFalse((self.root / ".aat" / "facts" / "r4-nolog.json").exists())

    def test_recon_auth_state_on_closed_session_still_succeeds(self):
        """R4：保留 --auth-state 成功路径（未开会话 → open → addCookies → addInitScript → goto）。"""
        self.write_auth_state()
        self.patch_state(open=False, url=HOME_URL)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "r4-ok",
                                   "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["page"], data["url"]), ("r4-ok", HOME_URL))
        self.assertTrue((self.root / ".aat" / "facts" / "r4-ok.json").is_file())
        actions = self.actions(self.last_run_id)
        self.assertEqual([a["action"] for a in actions], ["state-apply", "collect", "shot"])
        self.assertTrue(self.state()["open"])
        self.assertNotIn("close", self.subcommands())
        self.assert_no_secret(*AUTH_SECRETS, texts=(out, err))

    # ---- G8：recon 失败/成功输出里的 URL 凭据
    def test_recon_open_failure_redacts_url_credentials(self):
        self.patch_state(open=False, fail_open_echo=True)
        rc, out, err = self.invoke("recon", "--url", DIRTY_URL, "--name", "dirty-open", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-failed")
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))
        self.assertIn(SAFE_URL, out + err)
        actions = self.actions(self.last_run_id)
        self.assertEqual((actions[0]["action"], actions[0]["ok"]), ("open", False))
        self.assertNotIn("alice", json.dumps(actions, ensure_ascii=False))
        self.assertFalse((self.root / ".aat" / "facts" / "dirty-open.json").exists())

    def test_recon_collect_failure_echoing_url_and_js_is_redacted(self):
        self.patch_state(open=True, url=DIRTY_URL, fail_collect_echo=True)
        rc, out, err = self.invoke("recon", "--url", DIRTY_URL, "--name", "dirty-collect", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-failed")
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))
        self.assertIn("token=***", out + err)
        actions = self.actions(self.last_run_id)
        self.assertEqual([(a["action"], a["ok"]) for a in actions],
                         [("goto", True), ("collect", False)])
        self.assertIn("token=***", actions[-1]["error"])

    def test_recon_success_url_is_redacted_in_facts_and_output(self):
        self.patch_state(open=False)
        rc, out, err = self.invoke("recon", "--url", DIRTY_URL, "--name", "dirty-ok", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["url"], SAFE_URL)
        facts = self.read_json(self.root / ".aat" / "facts" / "dirty-ok.json")
        self.assertEqual(facts["url"], SAFE_URL)
        actions = self.actions(self.last_run_id)
        self.assertEqual(actions[0]["target"], SAFE_URL)
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))



# ------------------------------------------------ #215 3b 登录页 facts 防护


class LoginPageHeuristicTest(unittest.TestCase):
    """pure function：登录页判据正反例（不启动浏览器/CLI）。"""

    def test_url_login_route_is_suspected(self):
        from aatpy.cli.commands.recon import looks_like_login_page
        for url in ("https://x/login", "https://x/user/login/",
                    "https://x/#/login?redirect=/home",
                    "https://x/index.html#/signin", "https://x/#sign-in"):
            with self.subTest(url=url):
                self.assertTrue(looks_like_login_page([], url))
        for url in ("https://x/#/home?next=/login", "https://x/login-history",
                    "https://x/#/home", "https://x/?redirect=login"):
            with self.subTest(url=url):
                self.assertFalse(looks_like_login_page(
                    [{"tag": "button", "text": "查询"}], url))

    def test_password_or_login_copy_with_few_nodes_is_suspected(self):
        from aatpy.cli.commands.recon import looks_like_login_page
        self.assertTrue(looks_like_login_page(LOGIN_PAGE_NODES, HOME_URL))
        self.assertTrue(looks_like_login_page(
            [{"tag": "input", "type": "password", "visible": True},
             {"tag": "button", "text": "提交"}], HOME_URL))
        self.assertTrue(looks_like_login_page(
            [{"tag": "button", "text": "请登录"}, {"tag": "a", "text": "帮助"}], HOME_URL))

    def test_business_page_with_password_or_many_menus_is_not_suspected(self):
        from aatpy.cli.commands.recon import looks_like_login_page
        business_with_password = [
            {"tag": "table", "visible": True},
            {"tag": "input", "type": "password", "placeholder": "请输入新密码"},
            {"tag": "button", "text": "保存"},
            {"tag": "button", "text": "查询"},
        ]
        self.assertFalse(looks_like_login_page(business_with_password, HOME_URL))
        menu_page = [{"tag": "div", "role": "menuitem", "text": "登录日志"},
                     {"tag": "input", "type": "password"},
                     {"tag": "button", "text": "保存"}]
        self.assertFalse(looks_like_login_page(menu_page, HOME_URL))
        many_nodes = [{"tag": "a", "text": f"订单{i}"} for i in range(25)]
        many_nodes.append({"tag": "input", "type": "password"})
        self.assertFalse(looks_like_login_page(many_nodes, HOME_URL))
        self.assertFalse(looks_like_login_page(
            [{"tag": "button", "text": "退出登录"}, {"tag": "button", "text": "查询"}], HOME_URL))
        self.assertFalse(looks_like_login_page(NODES, HOME_URL))
        self.assertFalse(looks_like_login_page([], HOME_URL))


class LoginPageFactGuardTest(FakeCliBase):
    """auth-state 路径疑似登录页 → env.cli-failed，不写/不覆盖 facts；无 auth 只 warning。"""

    def test_auth_state_login_page_fails_and_writes_no_facts(self):
        self.write_auth_state()
        self.patch_state(open=True, url=HOME_URL, nodes=LOGIN_PAGE_NODES)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "guarded",
                                   "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 3, err)
        data = json.loads(out)
        self.assertEqual(data["error"]["code"], "env.cli-failed")
        self.assertIn("疑似登录页", data["error"]["message"])
        self.assertFalse((self.root / ".aat" / "facts" / "guarded.json").exists())
        self.assertFalse((self.root / ".aat" / "facts" / "guarded.png").exists())
        actions = self.actions(self.last_run_id)
        self.assertEqual([a["action"] for a in actions], ["state-apply", "collect"])
        self.assertEqual((actions[1]["action"], actions[1]["ok"]), ("collect", False))
        self.assert_no_secret(*AUTH_SECRETS, texts=(out, err))

    def test_auth_state_login_url_fails_even_with_business_nodes(self):
        self.write_auth_state()
        self.patch_state(open=True, url=LOGIN_URL, nodes=NODES)
        rc, out, err = self.invoke("recon", "--url", LOGIN_URL, "--name", "login-url",
                                   "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-failed")
        self.assertFalse((self.root / ".aat" / "facts" / "login-url.json").exists())

    def test_login_page_without_auth_state_warns_but_writes_facts(self):
        self.patch_state(open=True, url=HOME_URL, nodes=LOGIN_PAGE_NODES)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "login-warning", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["warnings"], ["looks-like-login-page"])
        facts = self.read_json(self.root / ".aat" / "facts" / "login-warning.json")
        self.assertEqual(facts["warnings"], ["looks-like-login-page"])
        self.assertIn("looks-like-login-page", err)

    def test_batch_auth_state_login_page_is_failed_not_ok(self):
        self.write_auth_state()
        self.write_json(self.root / "pages.json", [
            {"name": "a", "url": HOME_URL}, {"name": "b", "url": "http://fake/#/list"}])
        self.patch_state(open=True, url=HOME_URL, nodes_sequence=[LOGIN_PAGE_NODES, NODES])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 3, err)
        data = json.loads(out)
        self.assertEqual([p["status"] for p in data["pages"]], ["failed", "ok"])
        self.assertEqual(data["pages"][0]["error"]["code"], "env.cli-failed")
        self.assertFalse((self.root / ".aat" / "facts" / "a.json").exists())
        self.assertEqual(self.read_json(self.root / ".aat" / "facts" / "b.json")["page"], "b")
        self.assertEqual(data["summary"]["failed"], 1)
        self.assertEqual(data["summary"]["ok"], 1)

    def test_auth_state_reload_recovers_business_page(self):
        """模拟同 URL goto 没重新加载：reload 后 initScript 生效，页面变回业务页 → 成功。"""
        self.write_auth_state()
        self.patch_state(open=True, url=HOME_URL, nodes=LOGIN_PAGE_NODES,
                         nodes_after_reload=NODES)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "reloaded",
                                   "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.state().get("reload_count"), 1)
        facts = self.read_json(self.root / ".aat" / "facts" / "reloaded.json")
        self.assertEqual(facts["anchors"][0]["name"], "查询")
        self.assertNotIn("warnings", facts)

    def test_collect_survives_two_consecutive_alerts(self):
        """#215 3a：连续两次 alert（第一次 dismiss 后又弹）→ 有限次重试后 collect 成功。"""
        self.patch_state(open=True, url=HOME_URL, nodes=NODES, alert_collect_times=2)
        with patch("aatpy.cli.commands.recon.time.sleep", return_value=None):
            rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "repeat-alert",
                                       "--json")
        self.assertEqual(rc, 0, err)
        facts = self.read_json(self.root / ".aat" / "facts" / "repeat-alert.json")
        self.assertEqual(len(facts["anchors"]), 1)
        self.assertEqual(self.state().get("alert_collect_times"), 0)
        self.assertGreaterEqual(self.state().get("dialog_count", 0), 2)


# ---------------------------------------------------------------- login


class LoginAutoDetectTest(FakeCliBase):
    """登录表单自动识别：--*-selector 可省略；显式 flag 仍优先。"""

    def write_question(self, **over):
        doc = {"kind": "captcha", "image": ".aat/login/captcha.png", "url": LOGIN_URL,
               "session": "login", "captchaSelector": "#captchaImg", "captchaInput": "#captcha",
               "submit": "#loginBtn", "save": "auth-state.json"}
        doc.update(over)
        write_json(self.root / ".aat" / "login" / "question.json", doc)

    def test_classify_vclmop_like_form(self):
        from aatpy.cli.commands.login import classify_login_form
        sel = classify_login_form(LOGIN_FORM)
        self.assertEqual(sel["user"], 'input[placeholder="请输入用户名"]')
        self.assertEqual(sel["password"], 'input[placeholder="请输入密码"]')
        self.assertEqual(sel["captchaInput"], 'input[placeholder="请输入验证码"]')
        self.assertEqual(sel["captcha"], "div:nth-of-type(2) > img")
        self.assertEqual(sel["submit"], "button")

    def test_first_login_auto_detects_form_without_selectors(self):
        """只给 --user/--password-env（一个 selector 都不给）→ 自动识别 → 截验证码 exit 4。"""
        self.patch_state(login_form=LOGIN_FORM)
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--session", "login",
            "--user", "010400", "--password-env", "AAT_FAKE_PW",
            "--save", "auth-state.json", "--json", env={"AAT_FAKE_PW": SECRET})
        self.assertEqual(rc, 4, err)
        self.assertEqual(json.loads(out)["error"]["code"], "human.captcha-required")
        q = self.read_json(self.root / ".aat" / "login" / "question.json")
        self.assertEqual(q["captchaSelector"], "div:nth-of-type(2) > img")
        self.assertEqual(q["captchaInput"], 'input[placeholder="请输入验证码"]')
        self.assertEqual(q["submit"], "button")
        self.assertEqual(q["userSelector"], 'input[placeholder="请输入用户名"]')
        self.assertEqual(q["passwordSelector"], 'input[placeholder="请输入密码"]')
        fills = " ".join(self.state().get("fills") or [])
        self.assertIn("010400", fills)
        self.assertIn(SECRET, fills)
        actions = self.actions(self.last_run_id)
        self.assertEqual([a["action"] for a in actions],
                         ["open", "login-fill", "login-fill", "captcha-shot"])

    def test_explicit_selector_overrides_detected(self):
        self.patch_state(login_form=LOGIN_FORM)
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--session", "login",
            "--user-selector", "#custom-user", "--user", "010400",
            "--password-selector", "#custom-pwd", "--password-env", "AAT_FAKE_PW",
            "--json", env={"AAT_FAKE_PW": SECRET})
        self.assertEqual(rc, 4, err)
        fills = " ".join(self.state().get("fills") or [])
        self.assertIn("#custom-user", fills)
        self.assertIn("#custom-pwd", fills)
        q = self.read_json(self.root / ".aat" / "login" / "question.json")
        self.assertEqual(q["userSelector"], "#custom-user")
        self.assertEqual(q["passwordSelector"], "#custom-pwd")
        self.assertEqual(q["captchaSelector"], "div:nth-of-type(2) > img")

    def test_resume_after_auto_detected_question_completes(self):
        """自动识别 → question.json 记住选择器 → --captcha 续跑（不重新 open）成功。"""
        self.patch_state(login_form=LOGIN_FORM)
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--session", "login",
            "--user", "010400", "--password-env", "AAT_FAKE_PW", "--json",
            env={"AAT_FAKE_PW": SECRET})
        self.assertEqual(rc, 4, err)
        self.patch_state(open=True, url=LOGIN_URL, pwd=1, keys=0, login_on_submit=True)
        before = len(self.calls())
        rc, out, err = self.invoke("login", "--captcha", CAPTCHA_ANSWER, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["url"], HOME_URL)
        resume_subs = []
        for argv in self.calls()[before:]:
            rest = argv[1:] if argv and argv[0].startswith("-s=") else argv
            resume_subs.append(rest[0] if rest else "")
        self.assertNotIn("open", resume_subs, "续跑不许重新 open")
        fills = " ".join(self.state().get("fills") or [])
        self.assertIn(CAPTCHA_ANSWER, fills)
        self.assertIn("placeholder", fills, "自动识别出的验证码输入框选择器被用于填表")
        self.assertIn("button", " ".join(self.state().get("clicks") or []))
        self.assertTrue((self.root / "auth-state.json").is_file())

    def test_resume_detects_when_question_has_no_selectors(self):
        """question.json 里 selector 缺了（旧版/手改）→ 续跑时在已开会话的登录页上再自动识别。"""
        self.write_question(captchaSelector=None, captchaInput=None, submit=None)
        self.patch_state(open=True, url=LOGIN_URL, pwd=1, keys=0,
                         login_form=LOGIN_FORM, login_on_submit=True)
        rc, out, err = self.invoke("login", "--captcha", CAPTCHA_ANSWER, "--json")
        self.assertEqual(rc, 0, err)
        fills = " ".join(self.state().get("fills") or [])
        self.assertIn("placeholder", fills, "续跑时从当前登录页自动识别出验证码输入框")
        self.assertIn("button", " ".join(self.state().get("clicks") or []))

    def test_unknown_page_keeps_usage_error(self):
        """自动识别不出、也没给 flag：与老行为一致的 usage.missing-arg（不静默乱填）。"""
        self.patch_state(open=False)
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--user", "010400", "--password-env", "AAT_FAKE_PW",
            "--json", env={"AAT_FAKE_PW": SECRET})
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.missing-arg")
        self.assertIn("--user-selector", err)

    def test_rejected_logo_reports_captcha_selector_guidance(self):
        """#215 P1：验证码图被置信门槛拒绝 → 不把 logo 当 captcha.png；报 usage.missing-arg
        并明确告知 --captcha-selector / do shot loginpage（退出码合同不变，仍是 2）。"""
        probe = json.loads(json.dumps(LOGIN_FORM))
        probe["images"] = [{
            "tag": "img", "alt": "logo", "src": "/logo.png", "sel": "#logo",
            "visible": True, "rect": {"x": 1000, "y": 402, "w": 16, "h": 16}}]
        self.patch_state(login_form=probe)
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--session", "login",
            "--user", "010400", "--password-env", "AAT_FAKE_PW",
            "--save", "auth-state.json", "--json", env={"AAT_FAKE_PW": SECRET})
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.missing-arg")
        self.assertIn("--captcha-selector", err)
        self.assertIn("do shot loginpage", err)


class CaptchaGeometryConfidenceTest(unittest.TestCase):
    """#215 P1：无关键词 hint 时验证码图必须过几何置信门槛；hint 仍优先；旧缺 rect 兜底。"""

    @staticmethod
    def _captcha_input(rect=None):
        return {"tag": "input", "type": "text", "placeholder": "请输入验证码",
                "sel": "#code", "visible": True,
                "rect": rect or {"x": 900, "y": 390, "w": 180, "h": 40}}

    @staticmethod
    def _image(sel, rect, **over):
        doc = {"tag": "img", "alt": "", "src": "/img.png", "sel": sel, "visible": True}
        if rect is not None:
            doc["rect"] = rect
        doc.update(over)
        return doc

    def test_small_logo_adjacent_to_captcha_input_is_rejected(self):
        from aatpy.cli.commands.login import classify_login_form
        probe = {"inputs": [self._captcha_input()],
                 "images": [self._image("#logo", {"x": 1000, "y": 402, "w": 16, "h": 16},
                                        alt="logo", src="/logo.png")]}
        sel = classify_login_form(probe)
        self.assertIsNone(sel["captcha"])
        self.assertEqual(sel["captchaInput"], "#code", "captchaInput 识别逻辑不变")

    def test_top_navigation_image_is_rejected_even_when_close_and_well_sized(self):
        from aatpy.cli.commands.login import classify_login_form
        probe = {"inputs": [self._captcha_input({"x": 900, "y": 100, "w": 180, "h": 40})],
                 "images": [self._image("#nav-logo", {"x": 900, "y": 10, "w": 100, "h": 40},
                                        alt="logo")]}
        self.assertIsNone(classify_login_form(probe)["captcha"])

    def test_wide_banner_is_rejected(self):
        from aatpy.cli.commands.login import classify_login_form
        probe = {"inputs": [self._captcha_input()],
                 "images": [self._image("#banner", {"x": 700, "y": 396, "w": 600, "h": 28})]}
        self.assertIsNone(classify_login_form(probe)["captcha"])

    def test_real_captcha_without_hint_is_selected(self):
        from aatpy.cli.commands.login import classify_login_form
        probe = {"inputs": [self._captcha_input()],
                 "images": [self._image("div:nth-of-type(2) > img",
                                        {"x": 1030, "y": 392, "w": 100, "h": 40})]}
        sel = classify_login_form(probe)
        self.assertEqual(sel["captcha"], "div:nth-of-type(2) > img")
        self.assertEqual(sel["captchaInput"], "#code")

    def test_closest_qualified_candidate_wins_and_tiny_logo_ignored(self):
        from aatpy.cli.commands.login import classify_login_form
        probe = {"inputs": [self._captcha_input()], "images": [
            self._image("#logo", {"x": 1000, "y": 402, "w": 16, "h": 16}, alt="logo"),
            self._image("#far", {"x": 1120, "y": 392, "w": 100, "h": 40}),
            self._image("#near", {"x": 1030, "y": 392, "w": 100, "h": 40}),
        ]}
        self.assertEqual(classify_login_form(probe)["captcha"], "#near")

    def test_hint_still_beats_geometry(self):
        from aatpy.cli.commands.login import classify_login_form
        probe = {"inputs": [self._captcha_input()], "images": [
            self._image("#hint", {"x": 10, "y": 10, "w": 16, "h": 16}, alt="验证码"),
            self._image("#near", {"x": 1030, "y": 392, "w": 100, "h": 40}),
        ]}
        self.assertEqual(classify_login_form(probe)["captcha"], "#hint")

    def test_missing_rect_keeps_legacy_nearest_fallback(self):
        """旧探测数据没有 rect：不做几何门槛，保留旧的最近邻（600）兜底行为。"""
        from aatpy.cli.commands.login import classify_login_form
        probe = {"inputs": [self._captcha_input({"x": 10, "y": 10, "w": 100, "h": 40})],
                 "images": [self._image("#legacy", None)]}
        self.assertEqual(classify_login_form(probe)["captcha"], "#legacy")

    def test_captcha_input_fallback_still_picks_nearest_non_password_input(self):
        from aatpy.cli.commands.login import classify_login_form
        probe = {"inputs": [
            {"tag": "input", "type": "text", "placeholder": "请输入用户名",
             "sel": "#user", "visible": True, "rect": {"x": 900, "y": 250, "w": 180, "h": 40}},
            {"tag": "input", "type": "password", "placeholder": "请输入密码",
             "sel": "#pwd", "visible": True, "rect": {"x": 900, "y": 320, "w": 180, "h": 40}},
            {"tag": "input", "type": "text", "placeholder": "输入字符",
             "sel": "#sign", "visible": True, "rect": {"x": 1030, "y": 392, "w": 100, "h": 40}},
        ], "images": [self._image("#hint", {"x": 1150, "y": 392, "w": 100, "h": 40},
                                  alt="验证码")]}
        sel = classify_login_form(probe)
        self.assertEqual(sel["captcha"], "#hint")
        self.assertEqual(sel["captchaInput"], "#sign")


class LoginCommandTest(FakeCliBase):
    def setUp(self):
        super().setUp()
        self.sleep = patch("aatpy.cli.commands.login.time.sleep", lambda s: None)
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def write_question(self, **over):
        doc = {
            "kind": "captcha", "image": ".aat/login/captcha.png", "url": LOGIN_URL,
            "session": "login", "browserSessionId": browser_session_id("login"),
            "captchaSelector": "#captchaImg", "captchaInput": "#captcha", "submit": "#loginBtn",
            "userSelector": None, "passwordSelector": None, "save": "auth-state.json",
            "ask": "读出验证码", "then": "aatpy login --session login --captcha <答案> --save auth-state.json",
        }
        doc.update(over)
        write_json(self.root / ".aat" / "login" / "question.json", doc)

    def test_first_login_requires_captcha_trio(self):
        """只给一半验证码选择器：先开页面自动识别（fake 页面没有登录表单）→ 仍缺 → usage.missing-arg。"""
        rc, out, err = self.invoke("login", "--url", LOGIN_URL, "--captcha-selector", "#captchaImg",
                                   "--json")
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.missing-arg")
        self.assertIn("--captcha-input", err)
        self.assertIn("--submit", err)
        self.assertEqual(self.state().get("open_count"), 1, "自动识别登录表单需要先开页面")
        events = self.events(self.last_run_id)
        self.assertEqual([e["event"] for e in events],
                         ["command.start", "browser.session", "browser.action", "command.end"])
        self.assertFalse((self.root / ".aat" / "login" / "question.json").exists())

    def test_first_login_with_captcha_exits_4_and_writes_question(self):
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--session", "login",
            "--user-selector", "#user", "--user", "010400",
            "--password-selector", "#pwd", "--password-env", "AAT_FAKE_PW",
            "--captcha-selector", "#captchaImg", "--captcha-input", "#captcha",
            "--submit", "#loginBtn", "--save", "auth-state.json", "--json",
            env={"AAT_FAKE_PW": SECRET})
        self.assertEqual(rc, 4, err)
        self.assertEqual(json.loads(out)["error"]["code"], "human.captcha-required")
        self.assertNotIn(SECRET, out)
        q = self.read_json(self.root / ".aat" / "login" / "question.json")
        self.assertEqual(q["kind"], "captcha")
        self.assertEqual(q["url"], LOGIN_URL)
        self.assertEqual(q["session"], "login")
        self.assertEqual(q["browserSessionId"], browser_session_id("login"))
        self.assertEqual(q["runId"], self.last_run_id)
        self.assertEqual((q["captchaSelector"], q["captchaInput"], q["submit"]),
                         ("#captchaImg", "#captcha", "#loginBtn"))
        self.assertEqual((q["userSelector"], q["passwordSelector"]), ("#user", "#pwd"))
        self.assertEqual(q["save"], "auth-state.json")
        self.assertIn("--session login", q["then"])
        self.assertIn("--captcha", q["then"])
        q_text = (self.root / ".aat" / "login" / "question.json").read_text(encoding="utf-8")
        for forbidden in (SECRET, "010400", '"user"'):
            self.assertNotIn(forbidden, q_text, "question 不得含账号/密码/来源")
        self.assertTrue((self.root / ".aat" / "login" / "captcha.png").is_file())

        events = self.events(self.last_run_id)
        self.assertEqual([e["event"] for e in events],
                         ["command.start", "browser.session", "browser.action", "browser.action",
                          "browser.action", "browser.action", "human.intervention", "command.end"])
        self.assertEqual(events[1]["browserSessionId"], browser_session_id("login"))
        self.assertEqual(events[1]["source"], "flag")
        actions = [e for e in events if e["event"] == "browser.action"]
        self.assertEqual([a["action"] for a in actions],
                         ["open", "login-fill", "login-fill", "captcha-shot"])
        self.assertEqual([a.get("field") for a in actions[1:3]], ["user", "password"])
        self.assertEqual(actions[1]["target"], "#user")
        self.assertEqual(actions[2]["target"], "#pwd")
        self.assertEqual(actions[3]["target"], "#captchaImg")
        self.assertEqual(actions[3]["evidence"], ".aat/login/captcha.png")
        human = events[6]
        self.assertEqual((human["kind"], human["phase"], human["image"]),
                         ("captcha", "requested", ".aat/login/captcha.png"))
        self.assert_no_secret(SECRET)
        start_argv = " ".join(events[0]["argv"])
        self.assertIn("--password-env", start_argv)
        self.assertNotIn("AAT_FAKE_PW", start_argv, "argv 日志里变量名也应打码")
        self.assertTrue(self.state()["open"])
        self.assertNotIn("close", self.subcommands())

    def test_resume_fills_captcha_without_open_and_completes(self):
        self.write_question()
        self.patch_state(open=True, url=LOGIN_URL, pwd=1, keys=0, login_on_submit=True)
        rc, out, err = self.invoke("login", "--captcha", CAPTCHA_ANSWER, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["session"], "login")
        self.assertEqual(data["url"], HOME_URL)
        self.assertEqual(data["runId"], self.last_run_id)
        self.assertEqual(data["browserSessionId"], browser_session_id("login"))
        self.assertEqual(data["captchaImage"], ".aat/login/captcha.png")
        self.assertFalse(data["saveOnly"])
        st = self.state()
        self.assertEqual(st.get("open_count"), None, "续跑不许重新 open")
        self.assertNotIn("open", self.subcommands())
        fills = " ".join(st.get("fills") or [])
        self.assertIn(CAPTCHA_ANSWER, fills)
        clicks = " ".join(st.get("clicks") or [])
        self.assertIn("#loginBtn", clicks)
        self.assertTrue((self.root / "auth-state.json").is_file())
        self.assertFalse((self.root / ".aat" / "login" / "question.json").exists())
        state = self.read_json(self.root / ".aat" / "login" / "state.json")
        self.assertEqual(state["mode"], "login")
        self.assertEqual(state["url"], HOME_URL)
        self.assertEqual(state["save"], "auth-state.json")
        self.assertEqual(state["runId"], self.last_run_id)
        self.assertEqual(state["browserSessionId"], browser_session_id("login"))
        self.assertIn("savedAt", state)

        events = self.events(self.last_run_id)
        self.assertEqual(events[1]["event"], "browser.session")
        self.assertEqual(events[1]["source"], "question")
        self.assertEqual([e["event"] for e in events[2:-1]],
                         ["human.intervention", "browser.action", "browser.action",
                          "browser.action", "browser.action"])
        human = next(e for e in events if e["event"] == "human.intervention")
        self.assertEqual((human["kind"], human["phase"]), ("captcha", "resolved"))
        actions = [e for e in events if e["event"] == "browser.action"]
        self.assertEqual([a["action"] for a in actions],
                         ["captcha-shot", "login-fill", "login-submit", "state-save"])
        self.assertEqual(actions[1]["field"], "captcha")
        self.assertEqual(actions[2]["target"], "#loginBtn")
        self.assertEqual(actions[3]["target"], "auth-state.json")
        self.assert_no_secret(CAPTCHA_ANSWER)

    def test_resume_refills_user_and_password_when_given(self):
        self.write_question(userSelector="#user", passwordSelector="#pwd")
        self.patch_state(open=True, url=LOGIN_URL, pwd=1, keys=0, login_on_submit=True)
        rc, out, err = self.invoke(
            "login", "--session", "login", "--captcha", CAPTCHA_ANSWER,
            "--user", "010400", "--password-env", "AAT_FAKE_PW", "--json",
            env={"AAT_FAKE_PW": SECRET})
        self.assertEqual(rc, 0, err)
        fills = " ".join(self.state().get("fills") or [])
        self.assertIn("010400", fills)
        self.assertIn("#user", fills)
        self.assertIn(SECRET, fills)
        self.assertIn("#pwd", fills)
        self.assertIn(CAPTCHA_ANSWER, fills)
        actions = self.actions(self.last_run_id)
        fields = [a.get("field") for a in actions if a["action"] == "login-fill"]
        self.assertEqual(fields, ["user", "password", "captcha"])
        fills_audit = json.dumps([a for a in actions if a["action"] == "login-fill"], ensure_ascii=False)
        self.assertNotIn(SECRET, fills_audit)
        self.assertNotIn("010400", fills_audit)
        self.assert_no_secret(SECRET, CAPTCHA_ANSWER)

    def test_resume_with_closed_session_is_env_browser_not_open(self):
        self.write_question()
        rc, out, err = self.invoke("login", "--session", "login", "--captcha", CAPTCHA_ANSWER, "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.browser-not-open")
        self.assertIn("--session login", err)
        actions = self.actions(self.last_run_id)
        self.assertEqual((actions[0]["action"], actions[0]["ok"]), ("attach", False))
        self.assertNotIn("open", self.subcommands())
        self.assertTrue((self.root / ".aat" / "login" / "question.json").exists())
        self.assertFalse((self.root / ".aat" / "login" / "state.json").exists())

    def test_resume_probe_failure_is_session_unavailable(self):
        self.write_question()
        self.patch_state(open=True, url=LOGIN_URL, fail_run_code=True)
        rc, out, err = self.invoke("login", "--session", "login", "--captcha", CAPTCHA_ANSWER, "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.session-unavailable")
        actions = self.actions(self.last_run_id)
        self.assertEqual((actions[0]["action"], actions[0]["ok"]), ("attach", False))
        self.assertIn("do dialog dismiss", err)

    def test_resume_requires_trio_when_question_missing(self):
        self.patch_state(open=True, url=LOGIN_URL)
        rc, out, err = self.invoke("login", "--session", "login", "--url", LOGIN_URL,
                                   "--captcha", CAPTCHA_ANSWER, "--json")
        self.assertEqual(rc, 2, err)
        self.assertIn("usage.missing-arg", err)
        for flag in ("--captcha-selector", "--captcha-input", "--submit"):
            self.assertIn(flag, err)
        self.assertNotIn("open", self.subcommands())

    def test_question_from_other_session_is_ignored(self):
        self.write_question()
        self.patch_state(open=True, url=LOGIN_URL)
        rc, out, err = self.invoke("login", "--session", "other", "--url", LOGIN_URL,
                                   "--captcha", CAPTCHA_ANSWER, "--json")
        self.assertEqual(rc, 2, err)
        self.assertIn("usage.missing-arg", err)
        self.assertIn("--captcha-selector", err)
        self.assertNotIn("open", self.subcommands())

    def test_password_env_missing(self):
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--user-selector", "#u", "--user", "010400",
            "--password-selector", "#p", "--password-env", "AAT_NOT_SET_VAR", "--json")
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.password-env-missing")
        self.assertIn("AAT_NOT_SET_VAR", err)
        self.assertEqual(self.state().get("open_count"), None)
        self.assertEqual(self.state().get("fills"), None)

    def test_password_stdin_empty(self):
        for payload in ("", "\n", "\r\n"):
            with self.subTest(payload=repr(payload)), patch("sys.stdin", io.StringIO(payload)):
                rc, out, err = self.invoke(
                    "login", "--url", LOGIN_URL, "--user-selector", "#u", "--user", "010400",
                    "--password-selector", "#p", "--password-stdin", "--json")
            self.assertEqual(rc, 2, err)
            self.assertEqual(json.loads(out)["error"]["code"], "usage.password-stdin-empty")
        self.assertEqual(self.state().get("open_count"), None)

    def test_password_source_mutual_exclusion_and_pairing(self):
        # 启动浏览器前就拦的：密码来源互斥、给了 selector 却缺对应值
        early = [
            (["--password-env", "A", "--password", "x"], "只保留一种密码来源", "usage.bad-value"),
            (["--user-selector", "#u"], "--user", "usage.missing-arg"),
            (["--password-selector", "#p"], "密码来源", "usage.missing-arg"),
        ]
        for extra, hint, code in early:
            with self.subTest(extra=extra):
                rc, out, err = self.invoke("login", "--url", LOGIN_URL, *extra, "--json")
                self.assertEqual(rc, 2, err)
                self.assertEqual(json.loads(out)["error"]["code"], code)
                self.assertIn(hint, err)
        self.assertEqual(self.state().get("open_count"), None, "以上校验都发生在启动浏览器之前")

        # 缺 selector 的（--user / 密码来源）：先开页面自动识别；fake 页面没登录表单 → 识别不出才报 usage
        deferred = [
            (["--user", "010400"], "--user-selector"),
            (["--user-selector", "#u", "--user", "010400", "--password-stdin"], "--password-selector"),
        ]
        for extra, hint in deferred:
            with self.subTest(extra=extra):
                with patch("sys.stdin", io.StringIO("x\n")):
                    rc, out, err = self.invoke("login", "--url", LOGIN_URL, *extra, "--json")
                self.assertEqual(rc, 2, err)
                self.assertEqual(json.loads(out)["error"]["code"], "usage.missing-arg")
                self.assertIn(hint, err)
        self.assertEqual(self.state().get("open_count"), 2, "这两条要开页面自动识别后才判缺")

    def test_login_success_remembers_auth_state_and_base_url_in_config(self):
        """v0.9.3 实测：要手改 config 加 authState/baseUrl 才 gen 得出登录态注入 → 登录成功自动写回。"""
        self.patch_state(open=False, pwd=1, keys=0, login_on_fill=True)
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--user-selector", "#u", "--user", "010400",
            "--password-selector", "#p", "--password-env", "AAT_FAKE_PW",
            "--save", "auth-state.json", "--json", env={"AAT_FAKE_PW": SECRET})
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["config"], {"browser.authState": "auth-state.json",
                                          "baseUrl": "http://fake"})
        cfg = self.read_json(self.root / ".aat" / "config.json")
        self.assertEqual(cfg["browser"]["authState"], "auth-state.json")
        self.assertEqual(cfg["baseUrl"], "http://fake")
        self.assertEqual(cfg["browser"]["driver"], "cli", "其余 config 原样保留")

    def test_login_keeps_explicit_base_url(self):
        cfg_path = self.root / ".aat" / "config.json"
        cfg = self.read_json(cfg_path)
        cfg["baseUrl"] = "http://configured.example"
        self.write_json(cfg_path, cfg)
        self.patch_state(open=False, pwd=1, keys=0, login_on_fill=True)
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--user-selector", "#u", "--user", "010400",
            "--password-selector", "#p", "--password-env", "AAT_FAKE_PW",
            "--save", "auth-state.json", "--json", env={"AAT_FAKE_PW": SECRET})
        self.assertEqual(rc, 0, err)
        cfg = self.read_json(cfg_path)
        self.assertEqual(cfg["baseUrl"], "http://configured.example", "已配的 baseUrl 不覆盖")
        self.assertEqual(cfg["browser"]["authState"], "auth-state.json")

    def test_password_argv_warns_and_is_masked(self):
        self.patch_state(open=False, pwd=1, keys=0, login_on_fill=True)
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--user-selector", "#u", "--user", "010400",
            "--password-selector", "#p", "--password", "ArgSecret!7",
            "--save", "auth-state.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertIn("--password 明文会进 shell 历史与子进程参数", err)
        self.assertIn("--password-env", err)
        self.assertIn("--password-stdin", err)
        fills = " ".join(self.state().get("fills") or [])
        self.assertIn("ArgSecret!7", fills)
        events = self.events(self.last_run_id)
        argv_text = " ".join(events[0]["argv"])
        self.assertNotIn("ArgSecret!7", argv_text, "argv 日志必须打码 --password")
        self.assertIn("--password ***", argv_text)
        self.assertEqual(self.actions(self.last_run_id)[0]["action"], "open")
        self.assertTrue(any(e["event"] == "human.intervention" and e["phase"] == "completed"
                            for e in events))
        self.assert_no_secret("ArgSecret!7")

    def test_password_stdin_success_keeps_following_args(self):
        self.patch_state(open=False, pwd=1, keys=0, login_on_fill=True)
        with patch("sys.stdin", io.StringIO("PipeSecret!9\r\n")):
            rc, out, err = self.invoke(
                "login", "--url", LOGIN_URL, "--user-selector", "#u", "--user", "010400",
                "--password-selector", "#p", "--password-stdin", "--save", "auth-state.json", "--json")
        self.assertEqual(rc, 0, err)
        fills = " ".join(self.state().get("fills") or [])
        self.assertIn("PipeSecret!9", fills)
        self.assertNotIn("\r", fills, "--password-stdin 只去掉行尾 \\r\\n")
        events = self.events(self.last_run_id)
        argv = events[0]["argv"]
        self.assertIn("--password-stdin", argv)
        idx = argv.index("--password-stdin")
        self.assertEqual(argv[idx + 1:idx + 3], ["--save", "auth-state.json"],
                         "--password-stdin 是布尔 flag，不能把 --save 当值打码")
        self.assert_no_secret("PipeSecret!9")

    def test_first_login_without_captcha_manual_login_completed(self):
        self.patch_state(open=False, pwd=1, keys=0)

        def human_logs_in(_seconds):
            doc = self.state()
            doc.update(url=HOME_URL, keys=2, pwd=0)
            self.write_state(doc)

        with patch("aatpy.cli.commands.login.time.sleep", side_effect=human_logs_in):
            rc, out, err = self.invoke("login", "--url", LOGIN_URL, "--session", "acct",
                                       "--save", "auth-state.json", "--json")
        self.assertEqual(rc, 0, err)
        events = self.events(self.last_run_id)
        human = next(e for e in events if e["event"] == "human.intervention")
        self.assertEqual((human["kind"], human["phase"]), ("manual-login", "completed"))
        actions = [e for e in events if e["event"] == "browser.action"]
        self.assertEqual([a["action"] for a in actions], ["open", "state-save"])
        self.assertTrue((self.root / "auth-state.json").is_file())
        self.assertFalse((self.root / ".aat" / "login" / "question.json").exists())

    def test_login_timeout_audits_and_exits_4(self):
        self.write_question()
        self.patch_state(open=True, url=LOGIN_URL, pwd=1, keys=0, login_on_submit=False)
        with patch("aatpy.cli.commands.login.time.time", side_effect=[0, 1]):
            rc, out, err = self.invoke("login", "--session", "login", "--captcha", CAPTCHA_ANSWER,
                                       "--timeout", "1", "--json")
        self.assertEqual(rc, 4, err)
        self.assertEqual(json.loads(out)["error"]["code"], "human.login-timeout")
        human = [e for e in self.events(self.last_run_id) if e["event"] == "human.intervention"]
        self.assertEqual([(h["kind"], h["phase"]) for h in human],
                         [("captcha", "resolved"), ("captcha", "timeout")])
        self.assertTrue(human[-1].get("image", "").endswith("captcha.png"))
        self.assertFalse((self.root / ".aat" / "login" / "state.json").exists())

    def test_manual_login_timeout_audits_kind(self):
        self.patch_state(open=False, pwd=1, keys=0)
        with patch("aatpy.cli.commands.login.time.time", side_effect=[0, 1]):
            rc, out, err = self.invoke("login", "--url", LOGIN_URL, "--session", "acct",
                                       "--timeout", "1", "--json")
        self.assertEqual(rc, 4, err)
        human = [e for e in self.events(self.last_run_id) if e["event"] == "human.intervention"]
        self.assertEqual([(h["kind"], h["phase"]) for h in human], [("manual-login", "timeout")])
        self.assertNotIn("image", human[0])

    def test_save_only_saves_without_navigation_or_fill(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("login", "--save-only", "--session", "login",
                                   "--save", "auth.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertTrue(data["saveOnly"])
        self.assertEqual(data["url"], HOME_URL)
        self.assertEqual(data["session"], "login")
        self.assertEqual(data["browserSessionId"], browser_session_id("login"))
        self.assertIsNone(data["captchaImage"])
        self.assertTrue((self.root / "auth.json").is_file())
        state = self.read_json(self.root / ".aat" / "login" / "state.json")
        self.assertEqual((state["mode"], state["save"], state["url"]), ("save-only", "auth.json", HOME_URL))
        st = self.state()
        self.assertEqual(st.get("fills"), None)
        self.assertEqual(st.get("clicks"), None)
        self.assertEqual(st.get("open_count"), None)
        self.assertNotIn("open", self.subcommands())
        events = self.events(self.last_run_id)
        self.assertEqual([e["event"] for e in events],
                         ["command.start", "browser.session", "browser.action", "command.end"])
        self.assertEqual((events[2]["action"], events[2]["ok"]), ("state-save", True))
        self.assertFalse(any(e["event"] == "human.intervention" for e in events))

    def test_save_only_closed_session_and_mixed_flags(self):
        rc, out, err = self.invoke("login", "--save-only", "--save", "auth.json", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.browser-not-open")
        actions = self.actions(self.last_run_id)
        self.assertEqual((actions[0]["action"], actions[0]["ok"]), ("attach", False))

        for extra in (["--user", "010400"], ["--captcha", CAPTCHA_ANSWER],
                      ["--password-env", "X"], ["--captcha-selector", "#c"],
                      ["--password-selector", "#p"]):
            with self.subTest(extra=extra):
                rc, out, err = self.invoke("login", "--save-only", *extra, "--json")
                self.assertEqual(rc, 2, err)
                self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
                self.assertIn("--save-only", err)

    def test_save_only_ignores_url(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("login", "--save-only", "--url", "http://ignore/#/x",
                                   "--timeout", "5", "--save", "auth.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.state()["url"], HOME_URL, "save-only 的 --url 允许但不导航")
        self.assertNotIn("open", self.subcommands())
        self.assertNotIn("goto", self.subcommands())

    def _assert_account_not_in_error_payloads(self, out, err):
        """账号按 docs/04 不进 error payload / --json / stderr；command.start.argv 按 DECISION-003 保留。"""
        self.assertNotIn("010400", out + err)
        self.assertNotIn("010400", json.dumps(self.browser_events(self.last_run_id), ensure_ascii=False))
        for path in self.all_text_artifacts():
            if path.parent.name == "logs":
                continue
            self.assertNotIn("010400", path.read_text(encoding="utf-8", errors="ignore"))

    def test_password_fill_failure_echoing_js_never_leaks(self):
        """R1：密码 fill 失败且 CLI 回显 run-code JS → 密码/账号不进 audit/stderr/--json。"""
        secret = 'Leak"Me!42'
        escaped = json.dumps(secret, ensure_ascii=False)[1:-1]
        self.patch_state(open=False, pwd=1, keys=0, fail_fill_contains="#pwd")
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--session", "login",
            "--user-selector", "#user", "--user", "010400",
            "--password-selector", "#pwd", "--password-env", "AAT_LEAK_PW",
            "--save", "auth-state.json", "--json", env={"AAT_LEAK_PW": secret})
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.login-failed")
        self.assertIn("fill failed", err, "确认测试真的走到了 fake CLI 回显 JS 的失败路径")
        self.assert_no_secret(secret, escaped, "Leak", texts=(out, err))
        events = self.events(self.last_run_id)
        fills = [e for e in events if e.get("event") == "browser.action" and e.get("action") == "login-fill"]
        self.assertEqual([(f["ok"], f["field"]) for f in fills], [(True, "user"), (False, "password")])
        fill_action = fills[-1]
        self.assertEqual(fill_action["target"], "#pwd")
        self.assertIn("***", fill_action["error"])
        self.assertNotIn("Leak", json.dumps(events, ensure_ascii=False))
        argv_text = " ".join(events[0]["argv"])
        self.assertNotIn("AAT_LEAK_PW", argv_text, "--password-env 变量名打码")
        self.assertNotIn(secret, argv_text)
        self._assert_account_not_in_error_payloads(out, err)
        self.assertFalse((self.root / ".aat" / "login" / "state.json").exists())

    def test_user_fill_failure_echoing_js_scrubs_account(self):
        """R1：账号 fill 失败且 CLI 回显 JS → 账号不进 browser.action.error / --json / stderr。"""
        self.patch_state(open=False, pwd=1, keys=0, fail_fill_contains="#user")
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--session", "login",
            "--user-selector", "#user", "--user", "010400",
            "--password-selector", "#pwd", "--password-env", "AAT_LEAK_PW",
            "--save", "auth-state.json", "--json", env={"AAT_LEAK_PW": "FakeSecret!23"})
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.login-failed")
        self.assertIn("fill failed", err)
        self.assert_no_secret("FakeSecret!23", texts=(out, err))
        events = self.events(self.last_run_id)
        fill_action = next(e for e in events
                           if e.get("event") == "browser.action" and e.get("action") == "login-fill")
        self.assertEqual((fill_action["ok"], fill_action["field"], fill_action["target"]),
                         (False, "user", "#user"))
        self.assertIn("***", fill_action["error"])
        self._assert_account_not_in_error_payloads(out, err)
        # argv 仍保留 --user 业务数据（DECISION-003 / docs/04），但账号不出现在错误载荷里
        self.assertIn("010400", events[0]["argv"])
        self.assertIn("--user", events[0]["argv"])

    def test_captcha_resume_fill_failure_echoing_js_never_leaks_answer(self):
        """R1：验证码续跑 fill 失败且 CLI 回显 JS → 答案不进 audit/stderr/--json，question 保留。"""
        answer = "9876"
        self.write_question()
        self.patch_state(open=True, url=LOGIN_URL, pwd=1, keys=0, fail_fill_contains="#captcha")
        rc, out, err = self.invoke("login", "--session", "login", "--captcha", answer, "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.login-failed")
        self.assertIn("fill failed", err)
        self.assert_no_secret(answer, texts=(out, err))
        events = self.events(self.last_run_id)
        fill_action = next(e for e in events
                           if e.get("event") == "browser.action" and e.get("action") == "login-fill"
                           and not e.get("ok"))
        self.assertEqual((fill_action["field"], fill_action["target"]), ("captcha", "#captcha"))
        self.assertIn("***", fill_action["error"])
        self.assertNotIn(answer, json.dumps(events, ensure_ascii=False))
        argv = events[0]["argv"]
        self.assertIn("--captcha", argv)
        self.assertNotIn(answer, argv)
        self.assertTrue((self.root / ".aat" / "login" / "question.json").exists(), "失败不删除 question")
        self.assertFalse((self.root / ".aat" / "login" / "state.json").exists())

    def test_submit_failure_echoing_js_is_audited(self):
        """R1：submit 失败路径同样进审计、退出码不变、答案不进日志/输出。"""
        self.write_question()
        self.patch_state(open=True, url=LOGIN_URL, pwd=1, keys=0, fail_click_contains="#loginBtn")
        rc, out, err = self.invoke("login", "--session", "login", "--captcha", "1870", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.login-failed")
        self.assertIn("click failed", err)
        submit = next(e for e in self.events(self.last_run_id)
                      if e.get("event") == "browser.action" and e.get("action") == "login-submit")
        self.assertFalse(submit["ok"])
        self.assertEqual(submit["target"], "#loginBtn")
        self.assert_no_secret("1870", texts=(out, err))

    def test_question_url_is_redacted(self):
        """N3：登录 URL 里的 userinfo / 凭据 query 不原样落进 question.json。"""
        dirty = "http://alice:S3cret@fake/?token=TOK123#/login"
        self.patch_state(open=False, pwd=1, keys=0)
        rc, out, err = self.invoke(
            "login", "--url", dirty, "--session", "login",
            "--captcha-selector", "#captchaImg", "--captcha-input", "#captcha",
            "--submit", "#loginBtn", "--save", "auth-state.json")
        self.assertEqual(rc, 4, err)
        q = self.read_json(self.root / ".aat" / "login" / "question.json")
        self.assertEqual(q["url"], "http://fake/?token=***#/login")
        self.assert_no_secret("alice", "S3cret", "TOK123", texts=(out, err))

    # ---- R5：_probe_session 用原始 CLI 文本分类，清洗文本只用于展示
    def test_resume_closed_session_with_user_open_still_browser_not_open(self):
        self.write_question(userSelector="#user")
        self.patch_state(open=False, url=LOGIN_URL)
        rc, out, err = self.invoke(
            "login", "--session", "login", "--captcha", CAPTCHA_ANSWER,
            "--user-selector", "#user", "--user", "open", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.browser-not-open")
        self.assertIn("没有打开的页面", err)
        err_doc = json.loads(out)["error"]
        self.assertNotIn("open", err_doc["message"] + err_doc["fix"],
                         "账号 open 不出现在错误 message/fix（错误码 env.browser-not-open 是协议 token）")
        attach = next(e for e in self.events(self.last_run_id)
                      if e.get("event") == "browser.action" and e.get("action") == "attach")
        self.assertIn("browser is not ***", attach["error"], "账号 open 在展示文本里被清洗")
        self._assert_account_not_in_error_payloads(out, err)
        self.assertTrue((self.root / ".aat" / "login" / "question.json").exists())
        self.assertFalse((self.state().get("open")), "未开会话不应被探测失败改变状态")

    def test_resume_closed_session_with_password_not_open_still_browser_not_open(self):
        self.write_question(passwordSelector="#pwd")
        self.patch_state(open=False, url=LOGIN_URL)
        rc, out, err = self.invoke(
            "login", "--session", "login", "--captcha", CAPTCHA_ANSWER,
            "--password-selector", "#pwd", "--password-env", "AAT_R5_PW2",
            "--json", env={"AAT_R5_PW2": "not open"})
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.browser-not-open")
        self.assertIn("没有打开的页面", err)
        self.assertNotIn("not open", out + err)
        attach = next(e for e in self.events(self.last_run_id)
                      if e.get("event") == "browser.action" and e.get("action") == "attach")
        self.assertIn("browser is ***", attach["error"])
        self.assert_no_secret("not open", texts=(out, err))

    # ---- G8：login 失败/成功输出里的 URL 凭据
    def test_login_open_failure_redacts_url_and_secrets(self):
        self.patch_state(open=False, fail_open_echo=True)
        rc, out, err = self.invoke(
            "login", "--url", DIRTY_URL, "--session", "login",
            "--user-selector", "#user", "--user", "010400",
            "--password-selector", "#pwd", "--password-env", "AAT_DIRTY_PW",
            "--save", "auth-state.json", "--json", env={"AAT_DIRTY_PW": "PwLeak!55"})
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.login-failed")
        self.assert_no_secret("alice", "secret", "TOK", "PwLeak!55", texts=(out, err))
        self.assertIn(SAFE_URL, out + err)
        actions = [e for e in self.events(self.last_run_id) if e.get("event") == "browser.action"]
        self.assertEqual((actions[0]["action"], actions[0]["ok"]), ("open", False))
        self.assertIn("token=***", actions[0]["error"])
        self._assert_account_not_in_error_payloads(out, err)

    def test_login_save_only_redacts_current_url(self):
        self.patch_state(open=True, url=DIRTY_URL)
        rc, out, err = self.invoke("login", "--save-only", "--session", "login",
                                   "--save", "auth.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["url"], SAFE_URL)
        state = self.read_json(self.root / ".aat" / "login" / "state.json")
        self.assertEqual(state["url"], SAFE_URL)
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))

    def test_no_log_writes_no_logs_and_null_run_id(self):
        self.patch_state(open=False, pwd=1, keys=0, login_on_fill=True)
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--user-selector", "#u", "--user", "010400",
            "--password-selector", "#p", "--password", "NoLogSecret!5", "--save", "auth.json",
            "--no-log", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertIsNone(data["runId"])
        self.assertFalse((self.root / ".aat" / "logs").exists(), "--no-log 不创建 .aat/logs/")
        state = self.read_json(self.root / ".aat" / "login" / "state.json")
        self.assertIsNone(state["runId"])
        self.assertEqual(state["browserSessionId"], browser_session_id("default"))
        self.assert_no_secret("NoLogSecret!5")

        self.patch_state(open=True, url=LOGIN_URL)
        rc, out, err = self.invoke("do", "attach", "--no-log", "--json")
        self.assertEqual(rc, 0, err)
        self.assertFalse((self.root / ".aat" / "logs").exists())
        rows = self.explore_rows()
        self.assertTrue(rows)
        self.assertTrue(all(r["runId"] is None for r in rows), "explore 证据照写，runId 为 null")
        self.assertTrue(all(r["browserSessionId"] == browser_session_id("default") for r in rows))


# ---------------------------------------------------------------- 审计链 / log 查询


class ReconDefaultPageNameTest(FakeCliBase):
    """R6：recon 默认 page 名只取 path / hash 路由末段，userinfo/query/fragment query 不参与。"""

    def test_default_page_name_helper_cases(self):
        from aatpy.core.anchors import page_name_from_url, page_slug
        cases = {
            "http://x/": "x",
            "http://fake/#/list": "list",
            "https://alice:secret@site.example/": "site-example",
            "https://alice:secret@site.example/order/list?token=SECRETTOKEN123&phone=13800138000": "list",
            "https://alice:secret@site.example/#/login?token=TOK": "login",
            "https://alice:secret@site.example/#/orders/detail?token=TOK": "detail",
            "https://site.example/?token=TOK": "site-example",
            "http://127.0.0.1:4173/": "127-0-0-1-4173",
            "https://site.example/index.html#/login": "login",
            "https://site.example/order/list#section": "list",
            "https://site.example/#access_token=TOK&token_type=bearer": "site-example",
            "http://x/index.html": "index-html",
        }
        for url, want in cases.items():
            with self.subTest(url=url):
                self.assertEqual(page_slug(page_name_from_url(url)), want)
        self.assertEqual(page_name_from_url(""), "")
        self.assertEqual(page_name_from_url("http://[::1/x"), "")

    def test_recon_default_page_names_matrix(self):
        """不传 --name：path / hash 路由 / host 回退与 URL 凭据脱敏（含 phone 保留）。"""
        matrix = [
            ("http://fake/#/list", "list", (), "http://fake/#/list"),
            ("http://x/", "x", (), "http://x/"),
            (DIRTY_PATH_URL, "list", ("alice", "secret", "SECRETTOKEN123", "TOK"), SAFE_PATH_URL),
            (FRAG_LOGIN_URL, "login", ("alice", "secret", "FRAGTOK789", "TOK"), SAFE_LOGIN_URL),
            ("https://site.example/?token=TOK&phone=13800138000", "site-example",
             ("TOK",), "https://site.example/?token=***&phone=13800138000"),
        ]
        for url, page, secrets, safe_url in matrix:
            with self.subTest(url=url):
                self.patch_state(open=False, url="", nodes=NODES)
                rc, out, err = self.invoke("recon", "--url", url, "--json")
                self.assertEqual(rc, 0, err)
                data = json.loads(out)
                self.assertEqual(data["page"], page)
                self.assertEqual(data["path"], f".aat/facts/{page}.json")
                self.assertEqual(data["screenshot"], f".aat/facts/{page}.png")
                self.assertEqual(data["url"], safe_url)
                facts = self.read_json(self.root / ".aat" / "facts" / f"{page}.json")
                self.assertEqual(facts["url"], safe_url)
                self.assert_no_secret(*secrets, texts=(out, err))
                self.assert_no_secret_paths(*secrets)
                if "phone=" in url:
                    self.assertIn("phone=13800138000", data["url"])
                shot_actions = [a for a in self.actions(self.last_run_id) if a["action"] == "shot"]
                # 极低概率同一秒 run-id 撞车时日志会追加：取最后一条（当前命令）的 shot
                self.assertEqual(shot_actions[-1]["target"], f".aat/facts/{page}.png")

    def test_recon_without_name_collect_failure_no_leak(self):
        self.patch_state(open=True, url=DIRTY_PATH_URL, fail_collect_echo=True)
        rc, out, err = self.invoke("recon", "--url", DIRTY_PATH_URL, "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-failed")
        self.assert_no_secret("alice", "secret", "SECRETTOKEN123", "TOK", texts=(out, err))
        self.assert_no_secret_paths("alice", "secret", "SECRETTOKEN123", "TOK")
        facts_dir = self.root / ".aat" / "facts"
        self.assertEqual(list(facts_dir.iterdir()) if facts_dir.is_dir() else [], [],
                         "失败时不应写出 facts 文件（文件名也不得带凭据）")
        actions = self.actions(self.last_run_id)
        failed = next(a for a in actions if a["ok"] is False)
        self.assertEqual(failed["action"], "collect")
        self.assertIn("token=***", failed["error"])
        self.assertNotIn("alice", json.dumps(actions, ensure_ascii=False))

    def test_recon_without_name_no_log_open_failure_no_leak(self):
        self.patch_state(open=False, open_fail_message=INVALID_URL_MSG)
        rc, out, err = self.invoke("recon", "--url", "https://alice:secret@fake.example/home?token=TOK",
                                   "--no-log", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-failed")
        self.assertIn("InvalidURL", err)
        self.assert_no_secret("alice", "secret", "TOK", "secret@fake.example", texts=(out, err))
        self.assert_no_secret_paths("alice", "secret", "TOK", "secret@fake.example")
        self.assertFalse((self.root / ".aat" / "logs").exists(), "--no-log 不建日志目录")

    def test_recon_explicit_name_that_is_dirty_url_is_sanitized(self):
        self.patch_state(open=False, url="")
        rc, out, err = self.invoke("recon", "--url", DIRTY_PATH_URL, "--name", DIRTY_PATH_URL, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["page"], data["path"]), ("list", ".aat/facts/list.json"))
        self.assert_no_secret("alice", "secret", "SECRETTOKEN123", "TOK", texts=(out, err))
        self.assert_no_secret_paths("alice", "secret", "SECRETTOKEN123", "TOK")


class FragmentEchoSweepTest(FakeCliBase):
    """R7 矩阵：无 scheme 凭据片段（InvalidURL `secret@host` / `token=...`）经 fake CLI 回显。"""

    CASES = [
        ("invalidurl", "https://alice:secret@fake.example/home?token=TOK",
         INVALID_URL_MSG, ("alice", "secret", "TOK", "secret@fake.example")),
        ("token", TOKEN_ECHO_URL, TOKEN_ECHO_MSG,
         ("SECRETTOK456",)),
    ]

    def _commands(self, url, no_log=False):
        tail = ["--no-log", "--json"] if no_log else ["--json"]
        return {
            "do goto": ["do", "goto", url, *tail],
            "do attach": ["do", "attach", "--url", url, *tail],
            "recon": ["recon", "--url", url, *tail],
            "login": ["login", "--url", url, "--session", "login",
                      "--user-selector", "#user", "--user", "010400",
                      "--password-selector", "#pwd", "--password-env", "AAT_SWEEP_PW",
                      "--save", "auth-state.json", *tail],
        }

    CODES = {"do goto": "env.do-failed", "do attach": "env.do-failed",
             "recon": "env.cli-failed", "login": "env.login-failed"}

    def _run_matrix(self, no_log=False):
        for label, url, message, secrets in self.CASES:
            for cmd_label, argv in self._commands(url, no_log=no_log).items():
                with self.subTest(case=label, cmd=cmd_label):
                    self.patch_state(open=False, url="", open_fail_message=message)
                    rc, out, err = self.invoke(*argv, env={"AAT_SWEEP_PW": "SweepSecret!88"})
                    self.assertEqual(rc, 3, err)
                    self.assertEqual(json.loads(out)["error"]["code"], self.CODES[cmd_label])
                    self.assert_no_secret(*secrets, "SweepSecret!88", texts=(out, err))
                    self.assert_no_secret_paths(*secrets)
                    self.assertIn("***", out + err)
                    if cmd_label == "login":
                        # 账号按 DECISION-003 仅保留在 command.start.argv；错误载荷/其他产物不得含
                        self.assertNotIn("010400", out + err)
                        self.assertNotIn("SweepSecret!88", out + err)
                        for path in self.all_text_artifacts():
                            if path.parent.name == "logs":
                                continue
                            self.assertNotIn("010400", path.read_text(encoding="utf-8", errors="ignore"))
                        browser = [e for e in self.events(self.last_run_id)
                                   if e.get("event") in ("browser.action", "human.intervention")]
                        self.assertNotIn("010400", json.dumps(browser, ensure_ascii=False))

    def test_fragment_echo_never_leaks_across_commands(self):
        self._run_matrix(no_log=False)

    def test_fragment_echo_no_log_never_leaks(self):
        self._run_matrix(no_log=True)
        self.assertFalse((self.root / ".aat" / "logs").exists(), "--no-log 不建日志目录")


class FragmentAndExploreRedactionTest(FakeCliBase):
    """R8 fragment/hash query 与 R9 explore 文本字段（click.text/fill.label/press.key）脱敏。"""

    def test_do_goto_fragment_credentials_redacted(self):
        self.patch_state(open=False, url="")
        rc, out, err = self.invoke("do", "goto", DIRTY_FRAG_URL, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["url"], SAFE_FRAG_URL)
        row = next(r for r in self.explore_rows() if r["kind"] == "goto")
        self.assertEqual(row["url"], SAFE_FRAG_URL)
        action = self.actions(self.last_run_id)[0]
        self.assertEqual(action["target"], SAFE_FRAG_URL)
        argv = self.events(self.last_run_id)[0]["argv"]
        self.assertTrue(any(SAFE_FRAG_URL in str(x) for x in argv))
        self.assert_no_secret("alice", "secret", "FRAGTOK789", "TOK", texts=(out, err))
        self.assertIn("phone=13800138000", out)

    def test_do_click_url_text_redacted_in_explore_and_output(self):
        self.patch_state(open=True, url=HOME_URL)
        dirty_text = "https://alice:secret@site.example/x?token=TOK&phone=13800138000"
        rc, out, err = self.invoke("do", "click", dirty_text, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["text"], "https://site.example/x?token=***&phone=13800138000")
        row = next(r for r in self.explore_rows() if r["kind"] == "click")
        self.assertEqual(row["text"], "https://site.example/x?token=***&phone=13800138000")
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))
        self.assertIn("phone=13800138000", out)

    def test_do_fill_url_label_redacted_in_explore_and_output(self):
        self.patch_state(open=True, url=HOME_URL)
        label = "https://alice:secret@site.example/label?token=TOK"
        rc, out, err = self.invoke("do", "fill", label, "MyVal!99", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["label"], "https://site.example/label?token=***")
        row = next(r for r in self.explore_rows() if r["kind"] == "fill")
        self.assertEqual((row["label"], row["value"]), ("https://site.example/label?token=***", "***"))
        self.assert_no_secret("alice", "secret", "TOK", "MyVal!99", texts=(out, err))

    def test_do_press_url_key_redacted(self):
        self.patch_state(open=True, url=HOME_URL)
        key = "https://alice:secret@site.example/x?token=TOK"
        rc, out, err = self.invoke("do", "press", key, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["key"], "https://site.example/x?token=***")
        row = next(r for r in self.explore_rows() if r["kind"] == "press")
        self.assertEqual(row["key"], "https://site.example/x?token=***")
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))

    def test_do_shot_url_like_name_uses_route_segment(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke(
            "do", "shot", "https://alice:secret@site.example/report?token=TOK", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["shot"].rsplit("/", 1)[-1], "report.png")
        self.assert_no_secret("alice", "secret", "TOK", texts=(out, err))
        self.assert_no_secret_paths("alice", "secret", "TOK")

    def test_login_question_url_fragment_redacted(self):
        self.patch_state(open=False, url="", captcha_present=True)
        rc, out, err = self.invoke(
            "login", "--url", FRAG_LOGIN_URL, "--session", "login",
            "--captcha-selector", "#captchaImg", "--captcha-input", "#captcha",
            "--submit", "#loginBtn", "--save", "auth-state.json", "--json")
        self.assertEqual(rc, 4, err)
        q = self.read_json(self.root / ".aat" / "login" / "question.json")
        self.assertEqual(q["url"], SAFE_LOGIN_URL)
        self.assert_no_secret("alice", "secret", "FRAGTOK789", "TOK", texts=(out, err))
        self.assert_no_secret_paths("alice", "secret", "FRAGTOK789", "TOK")

    def test_login_save_only_fragment_url_redacted(self):
        self.patch_state(open=True, url=DIRTY_FRAG_URL)
        rc, out, err = self.invoke("login", "--save-only", "--session", "login",
                                   "--save", "auth.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["url"], SAFE_FRAG_URL)
        state = self.read_json(self.root / ".aat" / "login" / "state.json")
        self.assertEqual(state["url"], SAFE_FRAG_URL)
        self.assert_no_secret("alice", "secret", "FRAGTOK789", "TOK", texts=(out, err))


class R10UrlShapedSecretsTest(FakeCliBase):
    """R10：URL 形态/URL 内/URL 形态 token 的已知敏感值在错误回显中零泄漏（含 --no-log）。"""

    URL_PW = "https://example.com/MyPassw0rd!"
    URL_CAPTCHA = "https://example.com/CaptchaSecret99"
    URL_FILL = "https://example.com/MyDoSecret99"
    URL_FILL_UI = "https://u:p@example.com/SECRETPATH99"
    URL_COOKIE = "https://auth.example/COOKIEURLSECRET"
    URL_TOKEN = "https://res.example/TOKENVALUE99"

    def write_question(self, **over):
        doc = {
            "kind": "captcha", "image": ".aat/login/captcha.png", "url": LOGIN_URL,
            "session": "login", "browserSessionId": browser_session_id("login"),
            "captchaSelector": "#captchaImg", "captchaInput": "#captcha", "submit": "#loginBtn",
            "userSelector": None, "passwordSelector": None, "save": "auth-state.json",
            "ask": "读出验证码", "then": "aatpy login --session login --captcha <答案> --save auth-state.json",
        }
        doc.update(over)
        write_json(self.root / ".aat" / "login" / "question.json", doc)

    def _assert_fill_clean(self, value, secrets):
        self.assert_no_secret(*secrets, texts=(self._out, self._err))
        self.assert_no_secret_paths(*secrets)
        rows = self.explore_rows()
        if rows:
            for row in rows:
                text = json.dumps(row, ensure_ascii=False)
                for secret in secrets:
                    self.assertNotIn(secret, text)
        if self.last_run_id:
            actions = self.actions(self.last_run_id)
            for action in actions:
                for secret in secrets:
                    self.assertNotIn(secret, json.dumps(action, ensure_ascii=False))

    def test_do_fill_url_shaped_value_echo_never_leaks(self):
        for value, extra in [(self.URL_FILL, ("MyDoSecret99",)),
                             (self.URL_FILL_UI, ("SECRETPATH99", "u:p@example.com"))]:
            with self.subTest(value=value):
                self.patch_state(open=True, url=HOME_URL, fail_fill=True)
                self._out, self._err = "", ""
                rc, out, err = self.invoke("do", "fill", "网址", value, "--json")
                self._out, self._err = out, err
                self.assertEqual(rc, 3, err)
                self.assertEqual(json.loads(out)["error"]["code"], "env.do-failed")
                secrets = (value, *extra)
                self._assert_fill_clean(value, secrets)
                self.assertIn("***", out + err)
                fill_action = next(a for a in self.actions(self.last_run_id)
                                   if a["action"] == "fill")
                self.assertFalse(fill_action["ok"])
                self.assertIn("***", fill_action["error"])
                argv = " ".join(self.events(self.last_run_id)[0]["argv"])
                self.assertNotIn(value, argv, "command.start.argv 的 fill 值仍打码")
                self.assertIn("***", argv)

    def test_do_fill_url_shaped_value_no_log_never_leaks(self):
        value = self.URL_FILL_UI
        self.patch_state(open=True, url=HOME_URL, fail_fill=True)
        rc, out, err = self.invoke("do", "fill", "网址", value, "--json", "--no-log")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.do-failed")
        self.assert_no_secret(value, "SECRETPATH99", "u:p@example.com", texts=(out, err))
        self.assert_no_secret_paths(value, "SECRETPATH99", "u:p@example.com")
        self.assertFalse((self.root / ".aat" / "logs").exists(), "--no-log 不建日志目录")
        err_row = next(r for r in self.explore_rows() if r["kind"] == "error")
        self.assertIn("***", err_row["error"])
        self.assertNotIn("SECRETPATH99", json.dumps(err_row, ensure_ascii=False))

    def test_do_fill_url_shaped_value_success_still_works(self):
        value = self.URL_FILL
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "fill", "网址", value, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["label"], "网址")
        row = next(r for r in self.explore_rows() if r["kind"] == "fill")
        self.assertEqual((row["label"], row["value"]), ("网址", "***"))
        argv = self.events(self.last_run_id)[0]["argv"]
        self.assertEqual(argv[3], "***")
        self.assert_no_secret(value, "MyDoSecret99", texts=(out, err))

    def test_login_url_shaped_password_echo_never_leaks(self):
        self.patch_state(open=False, pwd=1, keys=0, fail_fill_contains="#pwd")
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--session", "login",
            "--user-selector", "#user", "--user", "010400",
            "--password-selector", "#pwd", "--password-env", "AAT_R10_PW",
            "--save", "auth-state.json", "--json", env={"AAT_R10_PW": self.URL_PW})
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.login-failed")
        secrets = (self.URL_PW, "MyPassw0rd", "MyPassw0rd!")
        self.assert_no_secret(*secrets, texts=(out, err))
        self.assert_no_secret_paths(*secrets)
        self.assertNotIn("010400", out + err)
        for path in self.all_text_artifacts():
            if path.parent.name == "logs":
                continue
            self.assertNotIn("010400", path.read_text(encoding="utf-8", errors="ignore"))
        fills = [a for a in self.actions(self.last_run_id) if a["action"] == "login-fill"]
        failed = next(a for a in fills if a["ok"] is False)
        self.assertEqual(failed["field"], "password")
        self.assertIn("***", failed["error"])
        self.assertNotIn("MyPassw0rd", json.dumps(fills, ensure_ascii=False))
        self.assertIn("***", err)
        self.assertTrue(self.state()["open"], "首开成功、fill 失败后会话不关闭")

    def test_login_url_shaped_password_no_log_never_leaks(self):
        self.patch_state(open=False, pwd=1, keys=0, fail_fill_contains="#pwd")
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--session", "login",
            "--user-selector", "#user", "--user", "010400",
            "--password-selector", "#pwd", "--password-env", "AAT_R10_PW",
            "--save", "auth-state.json", "--json", "--no-log",
            env={"AAT_R10_PW": self.URL_PW})
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.login-failed")
        self.assert_no_secret(self.URL_PW, "MyPassw0rd", texts=(out, err))
        self.assertFalse((self.root / ".aat" / "logs").exists(), "--no-log 不建日志目录")

    def test_login_url_shaped_captcha_answer_echo_never_leaks(self):
        self.write_question()
        self.patch_state(open=True, url=LOGIN_URL, pwd=1, keys=0, fail_fill_contains="#captcha")
        rc, out, err = self.invoke("login", "--session", "login", "--captcha",
                                   self.URL_CAPTCHA, "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.login-failed")
        secrets = (self.URL_CAPTCHA, "CaptchaSecret99")
        self.assert_no_secret(*secrets, texts=(out, err))
        self.assert_no_secret_paths(*secrets)
        fills = [a for a in self.actions(self.last_run_id) if a["action"] == "login-fill"]
        failed = next(a for a in fills if a["ok"] is False)
        self.assertEqual(failed["field"], "captcha")
        self.assertIn("***", failed["error"])
        self.assertNotIn("CaptchaSecret99", json.dumps(fills, ensure_ascii=False))
        self.assertTrue((self.root / ".aat" / "login" / "question.json").exists())
        self.assertFalse((self.root / ".aat" / "login" / "state.json").exists())

    def _write_url_auth_state(self):
        doc = {
            "cookies": [{"name": "sid", "value": self.URL_COOKIE,
                         "domain": "auth.example", "path": "/"}],
            "origins": [{"origin": "http://fake",
                         "localStorage": [{"name": "t", "value": "LS_URL_SECRET_456"}],
                         "sessionStorage": []}],
        }
        write_json(self.root / AUTH_FILE, doc)

    def test_recon_url_shaped_auth_state_cookie_echo_never_leaks(self):
        self._write_url_auth_state()
        msg = ("Error: goto failed cookie=" + self.URL_COOKIE +
               " local=LS_URL_SECRET_456")
        self.patch_state(open=True, url=HOME_URL, goto_fail_message=msg)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "authed",
                                   "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-failed")
        secrets = (self.URL_COOKIE, "COOKIEURLSECRET", "LS_URL_SECRET_456")
        self.assert_no_secret(*secrets, texts=(out, err))
        self.assert_no_secret_paths(*secrets)
        actions = self.actions(self.last_run_id)
        state_apply = next(a for a in actions if a["action"] == "state-apply")
        self.assertFalse(state_apply["ok"])
        self.assertIn("***", state_apply["error"])
        self.assertNotIn("COOKIEURLSECRET", json.dumps(actions, ensure_ascii=False))
        self.assertFalse((self.root / ".aat" / "facts" / "authed.json").exists())
        self.assertTrue(self.state()["open"], "state-apply 失败不关闭会话")

    def test_recon_url_shaped_auth_state_no_log_never_leaks(self):
        self._write_url_auth_state()
        msg = "Error: goto failed cookie=" + self.URL_COOKIE
        self.patch_state(open=True, url=HOME_URL, goto_fail_message=msg)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "authed",
                                   "--auth-state", AUTH_FILE, "--json", "--no-log")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.cli-failed")
        self.assert_no_secret(self.URL_COOKIE, "COOKIEURLSECRET", texts=(out, err))
        self.assertFalse((self.root / ".aat" / "logs").exists(), "--no-log 不建日志目录")
        self.assertFalse((self.root / ".aat" / "facts" / "authed.json").exists())

    def test_do_goto_url_shaped_token_echo_never_leaks(self):
        url = "https://site.example/home?token=" + self.URL_TOKEN + "&phone=13800138000"
        msg = "Error: unauthorized token=" + self.URL_TOKEN
        self.patch_state(open=True, url=HOME_URL, goto_fail_message=msg)
        rc, out, err = self.invoke("do", "goto", url, "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.do-failed")
        secrets = (self.URL_TOKEN, "TOKENVALUE99")
        self.assert_no_secret(*secrets, texts=(out, err))
        self.assert_no_secret_paths(*secrets)
        err_row = next(r for r in self.explore_rows() if r["kind"] == "error")
        self.assertNotIn("TOKENVALUE99", json.dumps(err_row, ensure_ascii=False))
        self.assertIn("***", err_row["error"])
        self.assertIn("***", err)


class AuditChainTest(FakeCliBase):
    def setUp(self):
        super().setUp()
        self.sleep = patch("aatpy.cli.commands.login.time.sleep", lambda s: None)
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def _login_then_recon_then_do(self):
        self.patch_state(open=False, url="", pwd=1, keys=0, login_on_submit=True, captcha_present=True)
        rc, out, err = self.invoke(
            "login", "--url", LOGIN_URL, "--session", "login",
            "--user-selector", "#user", "--user", "010400",
            "--password-selector", "#pwd", "--password-env", "AAT_FAKE_PW",
            "--captcha-selector", "#captchaImg", "--captcha-input", "#captcha",
            "--submit", "#loginBtn", "--save", "auth-state.json", "--json",
            env={"AAT_FAKE_PW": SECRET})
        self.assertEqual(rc, 4, err)
        login_first = self.last_run_id
        rc, out, err = self.invoke("login", "--captcha", CAPTCHA_ANSWER, "--json")
        self.assertEqual(rc, 0, err)
        login_resume = self.last_run_id
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/order-list", "--session", "login",
                                   "--name", "order-list", "--json")
        self.assertEqual(rc, 0, err)
        recon_run = self.last_run_id
        rc, out, err = self.invoke("do", "attach", "--session", "login", "--json")
        self.assertEqual(rc, 0, err)
        attach_run = self.last_run_id
        rc, out, err = self.invoke("do", "dialog", "dismiss", "--session", "login", "--json")
        self.assertEqual(rc, 0, err)
        dialog_run = self.last_run_id
        rc, out, err = self.invoke("do", "close", "--session", "login", "--json")
        self.assertEqual(rc, 0, err)
        close_run = self.last_run_id
        return {"login_first": login_first, "login_resume": login_resume, "recon": recon_run,
                "attach": attach_run, "dialog": dialog_run, "close": close_run}

    def test_browser_events_share_session_and_run_ids(self):
        runs = self._login_then_recon_then_do()
        sid = browser_session_id("login")
        for label, run_id in runs.items():
            with self.subTest(run=label):
                events = self.events(run_id)
                self.assertTrue(events, f"{label} 应有日志")
                self.assertTrue(all(e["runId"] == run_id for e in events))
                session = self.session_event(run_id)
                self.assertIsNotNone(session, f"{label} 缺少 browser.session")
                self.assertEqual(session["browserSessionId"], sid)
                self.assertEqual(session["browserSession"], "login")
                self.assertEqual(session["driver"], "cli")
                for e in events:
                    if e["event"] in ("browser.action", "human.intervention"):
                        self.assertEqual(e["browserSessionId"], sid, f"{label} {e['event']}")
                        self.assertEqual(e["browserSession"], "login")
        self.assertEqual(self.session_event(runs["login_first"])["source"], "flag")
        self.assertEqual(self.session_event(runs["login_resume"])["source"], "question")
        # 登录成功后 _remember_config 会把 browser.authState 写回 config → recon 走 state-apply
        self.assertEqual([a["action"] for a in self.actions(runs["recon"])],
                         ["state-apply", "collect", "shot"])
        self.assertEqual([a["action"] for a in self.actions(runs["attach"])], ["attach"])
        self.assertEqual([a["action"] for a in self.actions(runs["dialog"])], ["dialog-dismiss"])
        self.assertEqual([a["action"] for a in self.actions(runs["close"])], ["close"])
        self.assert_no_secret(SECRET, CAPTCHA_ANSWER)

    def test_log_list_fields_and_session_filter(self):
        runs = self._login_then_recon_then_do()
        sid = browser_session_id("login")
        rc, out, err = self.invoke("log", "list", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        listed = {r["runId"]: r for r in json.loads(out)["runs"]}
        self.assertEqual(set(listed), set(runs.values()))
        resume = listed[runs["login_resume"]]
        self.assertEqual(resume["browserSessionId"], sid)
        self.assertEqual(resume["browserSession"], "login")
        self.assertEqual(resume["browserActions"], 4)
        self.assertEqual(resume["humanInterventions"], 1)
        first = listed[runs["login_first"]]
        self.assertEqual(first["humanInterventions"], 1)
        self.assertEqual(first["browserActions"], 4)
        for run in listed.values():
            for key in ("runId", "command", "startedAt", "exitCode", "events", "incomplete"):
                self.assertIn(key, run, "既有字段不能丢")

        rc, out, err = self.invoke("log", "list", "--session", "login", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertEqual({r["runId"] for r in json.loads(out)["runs"]}, set(runs.values()))
        rc, out, err = self.invoke("log", "list", "--session", sid, "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertEqual({r["runId"] for r in json.loads(out)["runs"]}, set(runs.values()))
        rc, out, err = self.invoke("log", "list", "--session", "other", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["runs"], [])
        rc, out, err = self.invoke("log", "list", "--session", "--json", "--no-log")
        self.assertEqual(rc, 2, err)
        self.assertIn("usage.bad-value", err)

    def test_log_show_render_includes_action_and_session(self):
        runs = self._login_then_recon_then_do()
        sid = browser_session_id("login")
        rc, out, err = self.invoke("log", "show", runs["recon"], "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertIn("browser.action", out)
        self.assertIn("action=state-apply", out)   # 登录后 config.authState 已写回 → recon 注入登录态
        self.assertIn("browserSessionId=bs-", out)
        rc, out, err = self.invoke("log", "show", runs["login_resume"], "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertIn("human.intervention", out)
        self.assertIn("kind=captcha", out)
        self.assertIn("phase=resolved", out)
        rc, out, err = self.invoke("log", "list", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertIn(f"session={sid}", out)
        self.assertIn("actions=", out)
        self.assertIn("human=", out)

    def test_log_list_old_logs_and_non_list_session_flag(self):
        (self.root / ".aat" / "logs").mkdir(parents=True, exist_ok=True)
        old = self.root / ".aat" / "logs" / "R-OLD.jsonl"
        old.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in [
            {"seq": 1, "event": "command.start", "cmd": "version", "runId": "R-OLD",
             "ts": "2026-12-11T10:00:00+08:00"},
            {"seq": 2, "event": "command.end", "cmd": "version", "exitCode": 0, "runId": "R-OLD"},
        ]) + "\n", encoding="utf-8")
        rc, out, err = self.invoke("log", "list", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        row = next(r for r in json.loads(out)["runs"] if r["runId"] == "R-OLD")
        self.assertIsNone(row["browserSessionId"])
        self.assertIsNone(row["browserSession"])
        self.assertEqual((row["browserActions"], row["humanInterventions"]), (0, 0))
        rc, out, err = self.invoke("log", "list", "--session", "login", "--no-log", "--json")
        self.assertEqual(json.loads(out)["runs"], [])
        rc, out, err = self.invoke("log", "decisions", "--session", "login", "--no-log", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["decisions"], [])


# ---------------------------------------------------------------- setup 引用 / 报告


class SetupRefsTest(FakeCliBase):
    def _write_login_state(self, run_id="20261214-203000-abcd"):
        write_json(self.root / ".aat" / "login" / "state.json", {
            "schemaVersion": 1, "savedAt": "2026-12-14T20:30:00+08:00", "runId": run_id,
            "browserSessionId": browser_session_id("login"), "browserSession": "login",
            "save": "auth-state.json", "mode": "login", "url": LOGIN_URL,
        })

    def _write_facts(self, name, run_id, anchor_id, page=None):
        write_json(self.root / ".aat" / "facts" / f"{name}.json", {
            "schemaVersion": 1, "page": page or name, "url": "http://fake/#/" + name,
            "title": "t", "screenshot": f".aat/facts/{name}.png", "driver": "cli",
            "runId": run_id, "browserSessionId": browser_session_id("login"),
            "browserSession": "login",
            "anchors": [{"id": anchor_id, "locator": "getByRole('button')", "stability": "high"}],
            "stats": {"nodes": 1, "anchors": 1},
        })

    def _plan(self, anchor_id="anchor-a-1"):
        return {
            "schemaVersion": 1, "feature": "演示",
            "notCovered": [{"what": "search paging boundary validation permission flow", "reason": "本轮不做"}],
            "cases": [{
                "id": "CASE-01", "title": "列表", "priority": "P0", "category": "render",
                "page": "order-list", "steps": [{"action": "click", "anchorId": anchor_id}],
                "assert": {"type": "visible", "anchorId": anchor_id},
            }],
        }

    def test_collect_setup_selects_only_referenced_facts_with_run_id(self):
        self._write_login_state("R-LOGIN")
        self._write_facts("order-list", "R-A", "anchor-a-1")
        self._write_facts("other", "R-B", "anchor-b-1")
        write_json(self.root / ".aat" / "facts" / "stale.json", {
            "schemaVersion": 1, "page": "stale", "anchors": [{"id": "anchor-a-1"}]})
        (self.root / ".aat" / "facts" / "bad.json").write_text("{not json", encoding="utf-8")

        setup = collect_setup(self.root, self._plan("anchor-a-1"))
        self.assertEqual(setup["login"]["runId"], "R-LOGIN")
        self.assertEqual(setup["login"]["browserSessionId"], browser_session_id("login"))
        self.assertEqual([r["runId"] for r in setup["recon"]], ["R-A"])
        self.assertEqual(setup["recon"][0]["page"], "order-list")
        self.assertEqual(setup["recon"][0]["path"], ".aat/facts/order-list.json")

    def test_collect_setup_none_when_nothing_has_run_id(self):
        write_json(self.root / ".aat" / "login" / "state.json", {"schemaVersion": 1, "runId": None})
        self._write_facts("order-list", None, "anchor-a-1")
        self.assertIsNone(collect_setup(self.root, self._plan("anchor-a-1")))
        self._write_login_state("R-LOGIN")
        setup = collect_setup(self.root, self._plan("anchor-missing"))
        self.assertEqual(set(setup), {"login"}, "没被 plan 引用到锚点的 facts 不收录")
        setup = collect_setup(self.root, None)
        self.assertEqual(set(setup), {"login"}, "没有 plan 时只收 login")

    def test_setup_reports_are_sorted_by_page(self):
        self._write_login_state("R-LOGIN")
        self._write_facts("zeta", "R-Z", "anchor-a-1")
        self._write_facts("alpha", "R-ALPHA", "anchor-a-1")
        plan = self._plan("anchor-a-1")
        plan["cases"][0]["assert"] = [{"type": "visible", "anchorId": "anchor-a-1"}]
        setup = collect_setup(self.root, plan)
        self.assertEqual([r["page"] for r in setup["recon"]], ["alpha", "zeta"])


    def test_run_node_path_writes_setup_and_old_results_have_no_setup(self):
        (self.root / "tests").mkdir()
        self._write_login_state("R-LOGIN")
        self._write_facts("order-list", "R-FACTS", "anchor-a-1")
        write_json(self.root / "plan.json", self._plan("anchor-a-1"))
        fake_results = {
            "schemaVersion": 1, "runId": "R1", "startedAt": "2026-12-14T10:00:00+08:00",
            "durationMs": 1, "command": {"kind": "playwright-node", "argv": []},
            "fingerprint": {"runner": "playwright-node"},
            "evidence": {"enabled": True, "source": "runner"},
            "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
            "cases": [],
        }
        with patch("aatpy.core.node_runner.run_node", return_value=(dict(fake_results), 0)):
            rc, out, err = self.invoke("run", "--no-ask", "--json")
        self.assertEqual(rc, 0, err)
        run_id = json.loads(out)["runId"]
        results = self.read_json(self.root / ".aat" / "runs" / run_id / "results.json")
        self.assertEqual(results["setup"]["login"]["runId"], "R-LOGIN")
        self.assertEqual(results["setup"]["recon"][0]["runId"], "R-FACTS")

        # 没有 setup 时结果里不写 setup 键（旧形状不变）
        write_json(self.root / ".aat" / "login" / "state.json", {"schemaVersion": 1, "runId": None})
        write_json(self.root / "plan.json", {
            "schemaVersion": 1, "feature": "演示",
            "notCovered": [{"what": "search paging boundary validation permission flow", "reason": "x"}],
            "cases": [{"id": "CASE-01", "title": "t", "priority": "P0", "category": "render",
                       "steps": [{"action": "goto", "value": "/"}],
                       "assert": {"type": "url", "pattern": "/"}}],
        })
        with patch("aatpy.core.node_runner.run_node", return_value=(dict(fake_results), 0)):
            rc, out, err = self.invoke("run", "--no-ask", "--json")
        self.assertEqual(rc, 0, err)
        results = self.read_json(self.root / ".aat" / "runs" / json.loads(out)["runId"] / "results.json")
        self.assertNotIn("setup", results)

    def test_report_renders_setup_section_markdown_and_html(self):
        from aatpy.core.report import render_markdown
        from aatpy.core.report_html import render as render_html

        run = {
            "schemaVersion": 1, "runId": "R-RUN", "startedAt": "2026-12-14T10:00:00+08:00",
            "durationMs": 10, "fingerprint": {"os": "darwin", "browser": "chrome", "runner": "x"},
            "evidence": {"enabled": True, "source": "runner"},
            "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
            "cases": [{"id": "CASE-01", "title": "可用", "status": "passed", "durationMs": 1,
                       "artifacts": {"shots": []}}],
            "setup": {
                "login": {"runId": "R-LOGIN", "browserSessionId": "bs-0123456789ab",
                          "browserSession": "login", "save": "auth-state.json",
                          "savedAt": "2026-12-14T20:30:00+08:00", "mode": "login"},
                "recon": [{"page": "order-list", "runId": "R-FACTS",
                           "browserSessionId": "bs-0123456789ab",
                           "path": ".aat/facts/order-list.json"}],
            },
        }
        plan = self._plan("anchor-a-1")
        md = render_markdown(run, None, plan)
        self.assertIn("## 准备步骤（setup）", md)
        self.assertIn("R-LOGIN", md)
        self.assertIn("bs-0123456789ab", md)
        self.assertIn("R-FACTS", md)
        self.assertIn("页面事实卡 `order-list`", md)
        self.assertLess(md.index("## 结果"), md.index("## 准备步骤（setup）"))
        self.assertLess(md.index("## 准备步骤（setup）"), md.index("## 失败归因"))

        html = render_html(run, None, plan, [], check_requested=True)
        self.assertIn("<h2>准备步骤</h2>", html)
        self.assertIn("R-LOGIN", html)
        self.assertIn("bs-0123456789ab", html)
        self.assertIn("R-FACTS", html)

        bare = dict(run)
        bare.pop("setup")
        md_bare = render_markdown(bare, None, plan)
        html_bare = render_html(bare, None, plan, [], check_requested=True)
        self.assertNotIn("准备步骤", md_bare)
        self.assertNotIn("准备步骤", html_bare)

    def test_report_command_outputs_setup_section(self):
        self._write_login_state("R-LOGIN")
        self._write_facts("order-list", "R-FACTS", "anchor-a-1")
        write_json(self.root / "plan.json", self._plan("anchor-a-1"))
        write_json(self.root / ".aat" / "runs" / "R1" / "results.json", {
            "schemaVersion": 1, "runId": "R1", "startedAt": "2026-12-14T10:00:00+08:00",
            "durationMs": 10, "fingerprint": {"os": "darwin", "browser": "chrome", "runner": "x"},
            "evidence": {"enabled": True, "source": "runner"},
            "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
            "cases": [{"id": "CASE-01", "title": "可用", "status": "passed", "durationMs": 1}],
            "setup": {"login": {"runId": "R-LOGIN", "browserSessionId": "bs-0123456789ab",
                                "browserSession": "login", "save": "auth-state.json",
                                "savedAt": "2026-12-14T20:30:00+08:00", "mode": "login"}},
        })
        rc, out, err = self.invoke("report", "--run", "R1", "--html", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        md = (self.root / data["path"]).read_text(encoding="utf-8")
        self.assertIn("## 准备步骤（setup）", md)
        self.assertIn("R-LOGIN", md)
        html = (self.root / data["htmlPath"]).read_text(encoding="utf-8")
        self.assertIn("<h2>准备步骤</h2>", html)
        self.assertIn("R-LOGIN", html)
        self.assertIn("最近准备步骤引用", md)
        self.assertIn("最近准备步骤引用", html)
        self.assertIn("不校验本轮", md)
        self.assertIn("不校验本轮", html)

    def test_setup_login_ignores_current_auth_state_and_config(self):
        from aatpy.core.report import render_markdown
        self._write_login_state("R-LOGIN")
        plan = self._plan("anchor-a-1")
        write_json(self.root / ".aat" / "config.json", {"browser": {"authState": "missing-auth-state.json"}})
        setup = collect_setup(self.root, plan)
        self.assertEqual(setup["login"]["runId"], "R-LOGIN", "不校验浏览器 authState 路径是否存在")
        # 配置指向另一份存在的 state：仍取项目最近一次 login 的 .aat/login/state.json
        write_json(self.root / "other-auth-state.json", {"cookies": [], "origins": []})
        write_json(self.root / ".aat" / "config.json", {"browser": {"authState": "other-auth-state.json"}})
        self.assertEqual(collect_setup(self.root, plan)["login"]["runId"], "R-LOGIN")
        # 完全不配置 browser.authState 也不影响
        (self.root / ".aat" / "config.json").unlink()
        setup = collect_setup(self.root, plan)
        self.assertEqual(setup["login"]["runId"], "R-LOGIN")
        md = render_markdown({
            "schemaVersion": 1, "runId": "R1", "fingerprint": {}, "summary": {"total": 0},
            "cases": [], "setup": setup,
        }, None, plan)
        self.assertIn("R-LOGIN", md)
        self.assertNotIn("missing-auth-state.json", md)
        self.assertNotIn("other-auth-state.json", md)

    def test_setup_login_uses_latest_state_and_save_only(self):
        self._write_login_state("R-OLD")
        write_json(self.root / ".aat" / "login" / "state.json", {
            "schemaVersion": 1, "savedAt": "2026-12-14T21:00:00+08:00", "runId": "R-NEW",
            "browserSessionId": browser_session_id("login"), "browserSession": "login",
            "save": "auth-state.json", "mode": "save-only", "url": LOGIN_URL,
        })
        logs = self.root / ".aat" / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        (logs / "old.jsonl").write_text(json.dumps({"event": "command.start", "command": "login",
                                                    "runId": "R-OLD"}) + "\n", encoding="utf-8")
        setup = collect_setup(self.root, self._plan("anchor-a-1"))
        self.assertEqual(setup["login"]["runId"], "R-NEW", "state.json 即最近一次成功 login 的产物")
        self.assertEqual(setup["login"]["mode"], "save-only", "login --save-only 被收录")
        self.assertNotIn("R-OLD", json.dumps(setup), "不在 .aat/logs 找旧 login")

    def test_setup_login_without_run_id_has_no_setup_or_report_section(self):
        from aatpy.core.report import render_markdown
        from aatpy.core.report_html import render as render_html
        write_json(self.root / ".aat" / "login" / "state.json", {"schemaVersion": 1, "runId": None})
        plan = self._plan("anchor-a-1")
        self.assertIsNone(collect_setup(self.root, plan))
        bare = {
            "schemaVersion": 1, "runId": "R1", "startedAt": "2026-12-14T10:00:00+08:00",
            "fingerprint": {"python": "3.12.14"}, "evidence": {"enabled": True, "source": "runner"},
            "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
            "cases": [{"id": "CASE-01", "title": "可用", "status": "passed", "durationMs": 1}],
        }
        md = render_markdown(bare, None, plan)
        html = render_html(bare, None, plan, [], True)
        self.assertNotIn("准备步骤", md)
        self.assertNotIn("最近准备步骤引用", md)
        self.assertNotIn("准备步骤", html)
        self.assertNotIn("最近准备步骤引用", html)

    def test_report_setup_explanation_markdown_and_html(self):
        from aatpy.core.report import render_markdown
        from aatpy.core.report_html import render as render_html
        plan = self._plan("anchor-a-1")
        run = {
            "schemaVersion": 1, "runId": "R-RUN", "startedAt": "2026-12-14T10:00:00+08:00",
            "durationMs": 10, "fingerprint": {"os": "darwin", "browser": "chrome", "runner": "x",
                                              "python": "3.12.14"},
            "evidence": {"enabled": True, "source": "runner"},
            "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "flaky": 0},
            "cases": [{"id": "CASE-01", "title": "可用", "status": "passed", "durationMs": 1}],
            "setup": {
                "login": {"runId": "R-LOGIN", "browserSessionId": "bs-0123456789ab",
                          "browserSession": "login", "save": "auth-state.json",
                          "savedAt": "2026-12-14T20:30:00+08:00", "mode": "save-only"},
                "recon": [{"page": "order-list", "runId": "R-FACTS",
                           "browserSessionId": "bs-0123456789ab",
                           "path": ".aat/facts/order-list.json"}],
            },
        }
        md = render_markdown(run, None, plan)
        for tok in ("最近准备步骤引用", "不校验本轮 `browser.authState`", "不代表本轮实际使用了它们",
                    "页面事实卡只列被 plan 引用到锚点且有 `runId` 的项"):
            self.assertIn(tok, md)
        self.assertLess(md.index("## 结果"), md.index("## 准备步骤（setup）"))
        self.assertLess(md.index("## 准备步骤（setup）"), md.index("最近准备步骤引用"))
        self.assertLess(md.index("最近准备步骤引用"), md.index("## 失败归因"))
        html = render_html(run, None, plan, [], True)
        self.assertIn('<p class="hint">准备步骤是<strong>最近准备步骤引用</strong>', html)
        self.assertIn("不校验本轮 <code>browser.authState</code>", html)
        self.assertIn("不代表本轮实际使用了它们", html)
        self.assertLess(html.index("</ul>"), html.index("最近准备步骤引用"))
        self.assertLess(html.index("最近准备步骤引用"), html.index("<h2>失败归因</h2>"))
        bare = dict(run)
        bare.pop("setup")
        self.assertNotIn("准备步骤", render_markdown(bare, None, plan))
        self.assertNotIn("最近准备步骤引用", render_html(bare, None, plan, [], True))


# ================================================================ recon pytest auth-state（ATO-2026-003）


AUTH_DIRTY_URL = "https://alice:secret@fake.example/home?token=TOK&phone=13800138000"
AUTH_SAFE_URL = "https://fake.example/home?token=***&phone=13800138000"
AUTH_RICH_STATE = {
    "unknownTopLevel": "drop-top-level",
    "cookies": [{"name": "sid", "value": "COOKIE_SECRET_123", "domain": "fake", "path": "/",
                 "expires": 1700000000, "httpOnly": True, "secure": False, "sameSite": "Lax",
                 "unknownCookieExtra": "drop-cookie-extra"}],
    "origins": [
        {"origin": "http://fake",
         "localStorage": [{"name": "token", "value": "LS_SECRET_456", "extra": "drop-ls-extra"}],
         "sessionStorage": [{"name": "token", "value": "SS_SECRET_789", "extra": "drop-ss-extra"}],
         "unknownOriginExtra": "drop-origin-extra"},
        {"origin": "http://other.example",
         "localStorage": [{"name": "ls2", "value": "LS_OTHER_111"}],
         "sessionStorage": []},
        {"origin": "http://session-only.example",
         "localStorage": [],
         "sessionStorage": [{"name": "ss2", "value": "SS_ONLY_222"}]},
    ],
}
AUTH_URL_SHAPED_STATE = {
    "cookies": [{"name": "urlc", "value": "https://auth.example/COOKIEURLSECRET",
                 "domain": "fake", "path": "/"}],
    "origins": [{"origin": "http://fake",
                 "localStorage": [{"name": "t", "value": "https://res.example/TOKENVALUE99"}],
                 "sessionStorage": [{"name": "s", "value": "https://sess.example/SSVALUE88"}]}],
}
AUTH_ECHO_STATE = {
    "cookies": [{"name": "sid", "value": "COOKIE_SECRET_123", "domain": "fake", "path": "/"},
                {"name": "urlc", "value": "https://auth.example/COOKIEURLSECRET",
                 "domain": "fake", "path": "/"}],
    "origins": [{"origin": "http://fake",
                 "localStorage": [{"name": "token", "value": "LS_SECRET_456"},
                                  {"name": "u", "value": "https://res.example/TOKENVALUE99"}],
                 "sessionStorage": [{"name": "token", "value": "SS_SECRET_789"},
                                    {"name": "v", "value": "https://sess.example/SSVALUE88"}]}],
}
AUTH_ECHO_SECRETS = ("COOKIE_SECRET_123", "LS_SECRET_456", "SS_SECRET_789",
                     "COOKIEURLSECRET", "TOKENVALUE99", "SSVALUE88")
AUTH_SCRIPT_MARKERS = ("const stores", "location.origin", "sessionStorage.setItem",
                       "origin.startsWith(s.origin)", "page.context()")
_UNSET = object()


class FakePwEnv:
    """可配置的假 playwright.sync_api：记录调用参数与顺序，可按步骤抛错。"""

    def __init__(self, *, errors=None, title="演示页", fail_goto_urls=None, fail_collect_urls=None):
        self.errors = errors or {}
        self.title_text = title
        self.fail_goto_urls = list(fail_goto_urls or [])
        self.fail_collect_urls = list(fail_collect_urls or [])
        self.current_url = ""
        self.calls = []
        self.launch_kwargs = None
        self.new_context_kwargs = None
        self.scripts = []

    def _trip(self, name):
        if name in self.errors:
            err = self.errors[name]
            raise err if isinstance(err, BaseException) else RuntimeError(err)

    def __enter__(self):
        self.calls.append(("enter", None))
        return self

    def __exit__(self, *args):
        self.calls.append(("exit", None))
        return False

    @property
    def chromium(self):
        return self

    def launch(self, **kwargs):
        self.calls.append(("launch", kwargs))
        self.launch_kwargs = kwargs
        self._trip("launch")
        return FakePwBrowser(self)

    def names(self):
        return [name for name, _ in self.calls]


class FakePwBrowser:
    def __init__(self, env: FakePwEnv):
        self.env = env

    def new_context(self, **kwargs):
        self.env.calls.append(("new_context", kwargs))
        self.env.new_context_kwargs = kwargs
        self.env._trip("context")
        return FakePwContext(self.env)

    def new_page(self):
        self.env.calls.append(("new_page_direct", None))
        self.env._trip("new_page_direct")
        return FakePwPage(self.env)

    def close(self):
        self.env.calls.append(("close", None))
        self.env._trip("close")


class FakePwContext:
    def __init__(self, env: FakePwEnv):
        self.env = env

    def add_init_script(self, script=None, **kwargs):
        self.env.calls.append(("add_init_script", {"script": script, **kwargs}))
        self.env.scripts.append(script)
        self.env._trip("init")

    def new_page(self):
        self.env.calls.append(("new_page", None))
        self.env._trip("new_page")
        return FakePwPage(self.env)


class FakePwPage:
    def __init__(self, env: FakePwEnv):
        self.env = env

    def add_init_script(self, script=None, **kwargs):
        self.env.calls.append(("add_init_script", {"script": script, **kwargs}))
        self.env.scripts.append(script)
        self.env._trip("init")

    def goto(self, url, **kwargs):
        self.env.calls.append(("goto", {"url": url, **kwargs}))
        self.env.current_url = url
        if any(part and part in url for part in self.env.fail_goto_urls):
            raise RuntimeError("injected goto failure for " + url)
        self.env._trip("goto")

    def evaluate(self, script):
        self.env.calls.append(("evaluate", None))
        if any(part and part in self.env.current_url for part in self.env.fail_collect_urls):
            raise RuntimeError("injected collect failure on " + self.env.current_url)
        self.env._trip("evaluate")
        return NODES

    def title(self):
        self.env.calls.append(("title", None))
        self.env._trip("title")
        return self.env.title_text

    def screenshot(self, path, full_page=False):
        self.env.calls.append(("screenshot", {"path": str(path), "full_page": full_page}))
        self.env._trip("screenshot")
        Path(path).write_bytes(b"\x89PNG")


def _fake_pw_modules(env):
    """把 playwright.sync_api 换成 FakePwEnv（离线，不依赖真 playwright/Chrome）。"""
    pkg = types.ModuleType("playwright")
    pkg.__path__ = []
    sync_api = types.ModuleType("playwright.sync_api")
    sync_api.sync_playwright = lambda: env
    pkg.sync_api = sync_api
    return patch.dict(sys.modules, {"playwright": pkg, "playwright.sync_api": sync_api})


def _full_script(state=None):
    """测试用“整段 sessionStorage 脚本”，用来模拟异常里回显 JS/state。"""
    doc = state if state is not None else AUTH_STATE
    stores = [{"origin": o["origin"], "sessionStorage": o.get("sessionStorage", [])}
              for o in doc.get("origins", [])]
    return ("(() => { const stores = " + json.dumps(stores, ensure_ascii=False) +
            "; const origin = location.origin; if (!origin || origin === \"null\") return;"
            " for (const s of stores) { if (!origin.startsWith(s.origin)) continue;"
            " for (const i of s.sessionStorage) { try { sessionStorage.setItem(i.name, i.value); }"
            " catch (e) {} } } })();")


class ReconAuthBase(FakeCliBase):
    def cli_path(self):
        return self.root / ("fake-cli.cmd" if os.name == "nt" else "fake-cli")

    def set_browser_cfg(self, driver="cli", *, auth_state=_UNSET, **extra):
        # pytest 栈已移除：测试默认走 Node 栈（browser.driver=cli + runner.kind=playwright-node）
        browser = {"driver": driver, "cli": str(self.cli_path())}
        if auth_state is not _UNSET:
            browser["authState"] = auth_state
        browser.update(extra)
        self.write_json(self.root / ".aat" / "config.json",
                        {"browser": browser, "runner": {"kind": "playwright-node"}})

    def assert_recon_clean(self, *secrets, texts=()):
        self.assert_no_secret(*secrets, texts=texts)
        self.assert_no_secret_paths(*secrets)







def _bad_auth_cases():
    """T3 坏文件矩阵：(标签, 文件文本, 固定安全 reason)；文本故意含秘密/JS/URL 片段。"""
    good = '{"name":"sid","value":"COOKIE_SECRET_123","domain":"fake","path":"/"}'
    return [
        ("empty", "", "不是合法 JSON"),
        ("blank", " \n\t ", "不是合法 JSON"),
        ("invalid-json", '{"cookies": ["COOKIE_SECRET_123", "page.context()"', "不是合法 JSON"),
        ("invalid-json-url-js", '{"cookies": [ "https://alice:secret@fake.example/?token=TOK", '
                                '"const stores", "SS_SECRET_789"', "不是合法 JSON"),
        ("top-list", '["COOKIE_SECRET_123"]', "顶层必须是 JSON 对象"),
        ("top-str", '"LS_SECRET_456"', "顶层必须是 JSON 对象"),
        ("top-num", "123", "顶层必须是 JSON 对象"),
        ("top-null", "null", "顶层必须是 JSON 对象"),
        ("top-bool", "true", "顶层必须是 JSON 对象"),
        ("cookies-not-list", '{"cookies": {"value": "COOKIE_SECRET_123"}}', "cookies 必须是数组"),
        ("cookie-not-object", '{"cookies": ["COOKIE_SECRET_123"]}', "cookies 条目必须是对象"),
        ("cookie-missing-name", '{"cookies": [{"value":"COOKIE_SECRET_123","domain":"fake","path":"/"}]}',
         "cookies 条目缺少必填字段或类型错误"),
        ("cookie-missing-value", '{"cookies": [{"name":"sid","domain":"fake","path":"/"}]}',
         "cookies 条目缺少必填字段或类型错误"),
        ("cookie-value-int", f'{{"cookies": [{{"name":"sid","value":123,"domain":"fake","path":"/"}}]}}',
         "cookies 条目缺少必填字段或类型错误"),
        ("cookie-empty-path", '{"cookies": [{"name":"sid","value":"COOKIE_SECRET_123",'
                              '"domain":"fake","path":""}]}',
         "cookies 条目缺少必填字段或类型错误"),
        ("cookie-expires-str", '{"cookies": [{"name":"sid","value":"COOKIE_SECRET_123",'
                               '"domain":"fake","path":"/","expires":"tomorrow"}]}',
         "cookies 条目可选字段类型错误"),
        ("cookie-httponly-str", '{"cookies": [{"name":"sid","value":"COOKIE_SECRET_123",'
                                '"domain":"fake","path":"/","httpOnly":"yes"}]}',
         "cookies 条目可选字段类型错误"),
        ("cookie-samesite-bad", '{"cookies": [{"name":"sid","value":"COOKIE_SECRET_123",'
                                '"domain":"fake","path":"/","sameSite":"Bad"}]}',
         "cookies 条目可选字段类型错误"),
        ("cookie-expires-bool", '{"cookies": [{"name":"sid","value":"COOKIE_SECRET_123",'
                                '"domain":"fake","path":"/","expires":true}]}',
         "cookies 条目可选字段类型错误"),
        ("origins-not-list", '{"origins": {"origin":"http://fake"}}', "origins 必须是数组"),
        ("origin-not-object", '{"origins": ["http://fake"]}', "origins 条目必须是对象"),
        ("origin-missing", '{"origins": [{"localStorage":[{"name":"t","value":"LS_SECRET_456"}]}]}',
         "origins 条目缺少 origin"),
        ("origin-empty", '{"origins": [{"origin":"","localStorage":[{"name":"t","value":"LS_SECRET_456"}]}]}',
         "origins 条目缺少 origin"),
        ("localstorage-not-list", '{"origins": [{"origin":"http://fake",'
                                  '"localStorage":{"name":"t","value":"LS_SECRET_456"}}]}',
         "origins 条目的存储必须是数组"),
        ("sessionstorage-not-list", '{"origins": [{"origin":"http://fake","sessionStorage":"SS_SECRET_789"}]}',
         "origins 条目的存储必须是数组"),
        ("entry-not-object", '{"origins": [{"origin":"http://fake","localStorage":["LS_SECRET_456"]}]}',
         "origins 存储条目必须是对象"),
        ("entry-missing-name", '{"origins": [{"origin":"http://fake",'
                               '"localStorage":[{"value":"LS_SECRET_456"}]}]}',
         "origins 存储条目缺少 name/value 或类型错误"),
        ("entry-value-int", '{"origins": [{"origin":"http://fake",'
                            '"sessionStorage":[{"name":"t","value":123}]}]}',
         "origins 存储条目缺少 name/value 或类型错误"),
        ("non-utf8", "", "不是合法 JSON"),
        ("empty-object", "{}", "没有可注入的 cookies/origins 条目"),
        ("empty-arrays", '{"cookies":[],"origins":[]}', "没有可注入的 cookies/origins 条目"),
        ("empty-origin-stores",
         '{"origins":[{"origin":"http://x","localStorage":[],"sessionStorage":[]}]}',
         "没有可注入的 cookies/origins 条目"),
    ]


class ReconAuthStateValidationTest(ReconAuthBase):
    """T3/T5：共享校验、错误码/退出码、失败不写 facts、CLI 坏输入显式变化。"""

    def test_missing_auth_state_both_drivers_and_sources(self):
        cases = [
            ("cli", "flag", None, "missing-flag.json"),
            ("cli", "config", "missing-config.json", None),
        ]
        for driver, source, cfg_state, flag in cases:
            with self.subTest(driver=driver, source=source):
                self.set_browser_cfg(driver, auth_state=(cfg_state if cfg_state is not None else _UNSET))
                target = flag or cfg_state
                args = ["recon", "--url", HOME_URL, "--name", "miss", "--json"]
                if flag:
                    args += ["--auth-state", flag]
                rc, out, err = self.invoke(*args)
                self.assertEqual(rc, 3, err)
                data = json.loads(out)["error"]
                msg = f"找不到登录态文件：{target}"
                self.assertEqual(data["code"], "env.auth-state-missing")
                self.assertEqual(data["message"], msg)
                self.assertIn("login --save", data["fix"])
                self.assertIn("env.auth-state-missing", err)
                self.assertIn(msg, err)
                actions = self.actions(self.last_run_id)
                self.assertEqual([(a["action"], a["ok"], a["target"], a["error"]) for a in actions],
                                 [("state-apply", False, target, msg)])
                self.assertFalse((self.root / ".aat" / "facts" / "miss.json").exists())
                self.assertEqual(self.calls(), [])

    def test_bad_auth_state_matrix_both_drivers(self):
        cases = _bad_auth_cases()
        for driver in ("cli",):
            self.set_browser_cfg(driver)
            for label, text, reason in cases:
                with self.subTest(driver=driver, case=label):
                    if label == "non-utf8":
                        (self.root / "bad-case.json").write_bytes(b"\xff\xfe\x00COOKIE_SECRET_123")
                    else:
                        (self.root / "bad-case.json").write_text(text, encoding="utf-8")
                    rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "bad",
                                               "--auth-state", "bad-case.json", "--json")
                    self.assertEqual(rc, 3, err)
                    data = json.loads(out)["error"]
                    msg = f"auth-state 文件无效：bad-case.json（{reason}）"
                    self.assertEqual(data["code"], "env.auth-state-bad")
                    self.assertEqual(data["message"], msg)
                    self.assertIn("Playwright storageState", data["fix"])
                    self.assertIn("env.auth-state-bad", err)
                    self.assertIn(msg, err)
                    actions = self.actions(self.last_run_id)
                    self.assertEqual([(a["action"], a["ok"], a["target"], a["error"]) for a in actions],
                                     [("state-apply", False, "bad-case.json", msg)])
                    self.assertFalse((self.root / ".aat" / "facts" / "bad.json").exists())
                    self.assertEqual(self.calls(), [], f"{driver} 坏文件不得调用 CLI/浏览器")
                    self.assert_recon_clean(*AUTH_SECRETS, "page.context()", "const stores",
                                             "SS_SECRET_789", "alice", "secret", "TOK",
                                             texts=(out, err))

    def test_auth_state_flag_syntax_bad_both_drivers(self):
        forms = {
            "no-value": ["--json", "--auth-state"],
            "empty": ["--json", "--auth-state="],
            "blank": ["--json", "--auth-state", "   "],
        }
        for driver in ("cli",):
            self.set_browser_cfg(driver)
            for label, tail in forms.items():
                with self.subTest(driver=driver, form=label):
                    rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "flag-bad", *tail)
                    self.assertEqual(rc, 2, err)
                    data = json.loads(out)["error"]
                    self.assertEqual(data["code"], "usage.bad-value")
                    self.assertEqual(data["message"], "--auth-state 需要一个非空文件路径")
                    self.assertIn("--auth-state auth-state.json", data["fix"])
                    self.assertIn("usage.bad-value", err)
                    events = self.events(self.last_run_id)
                    self.assertFalse([e for e in events if e["event"].startswith("browser.")])
                    self.assertFalse((self.root / ".aat" / "facts" / "flag-bad.json").exists())
                    self.assertEqual(self.calls(), [])

    def test_auth_state_config_type_bad_both_drivers(self):
        for driver in ("cli",):
            for idx, value in enumerate((123, True, [], {})):
                with self.subTest(driver=driver, value=value):
                    self.set_browser_cfg(driver, auth_state=value)
                    rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "cfg-bad", "--json")
                    self.assertEqual(rc, 1, err)
                    data = json.loads(out)["error"]
                    self.assertEqual(data["code"], "content.config-bad")
                    self.assertEqual(data["message"], "browser.authState 必须是字符串路径（.aat/config.json）")
                    self.assertEqual(data["fix"], "把 browser.authState 改成文件路径字符串，或删掉该键")
                    self.assertIn("content.config-bad", err)
                    events = self.events(self.last_run_id)
                    self.assertFalse([e for e in events if e["event"].startswith("browser.")])
                    self.assertFalse((self.root / ".aat" / "facts" / "cfg-bad.json").exists())
                    self.assertEqual(self.calls(), [])

    def test_auth_state_unconfigured_values_both_drivers(self):
        for driver in ("cli",):
            for idx, value in enumerate((None, "", "   ")):
                label = f"unconf-{driver}-{idx}"
                with self.subTest(driver=driver, value=value):
                    self.set_browser_cfg(driver, auth_state=value)
                    env = FakePwEnv()
                    ctx = _fake_pw_modules(env) if driver == "pytest" else nullcontext()
                    if driver == "cli":
                        self.patch_state(open=False, url=HOME_URL)
                    cli_calls = len(self.calls())
                    with ctx:
                        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", label, "--json")
                    self.assertEqual(rc, 0, err)
                    actions = self.actions(self.last_run_id)
                    if driver == "pytest":
                        self.assertEqual([a["action"] for a in actions],
                                         ["open", "collect", "shot", "close"])
                        self.assertIn("new_page_direct", env.names())
                        self.assertNotIn("new_context", env.names())
                        self.assertNotIn("add_init_script", env.names())
                        self.assertEqual(len(self.calls()), cli_calls, "无 auth-state 的 pytest 不调用 CLI")
                    else:
                        self.assertEqual([a["action"] for a in actions], ["open", "collect", "shot"])
                        self.assertNotIn("state-apply", [a["action"] for a in actions])
                    self.assertNotIn("state-apply", [a["action"] for a in actions])
                    self.assertTrue((self.root / ".aat" / "facts" / f"{label}.json").is_file())

    def test_auth_state_directory_unreadable_symlink_both_drivers(self):
        # 目录 → 不是普通文件
        (self.root / "auth-dir").mkdir()
        for driver in ("cli",):
            with self.subTest(driver=driver, case="dir"):
                self.set_browser_cfg(driver)
                rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "dir-page",
                                           "--auth-state", "auth-dir", "--json")
                self.assertEqual(rc, 3, err)
                msg = "auth-state 文件无效：auth-dir（不是普通文件）"
                data = json.loads(out)["error"]
                self.assertEqual((data["code"], data["message"]), ("env.auth-state-bad", msg))
                self.assertIn("env.auth-state-bad", err)
                actions = self.actions(self.last_run_id)
                self.assertEqual([(a["action"], a["ok"], a["target"], a["error"]) for a in actions],
                                 [("state-apply", False, "auth-dir", msg)])
                self.assertEqual(self.calls(), [])
        # 不可读（mock PermissionError）→ 文件不可读
        self.write_auth_state(name="unreadable.json")
        orig_read = Path.read_text

        def _fake_read(self, *args, **kwargs):
            if self.name == "unreadable.json":
                raise PermissionError("denied COOKIE_SECRET_123")
            return orig_read(self, *args, **kwargs)

        with patch.object(Path, "read_text", _fake_read):
            for driver in ("cli",):
                with self.subTest(driver=driver, case="unreadable"):
                    self.set_browser_cfg(driver)
                    rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "unread-page",
                                               "--auth-state", "unreadable.json", "--json")
                    self.assertEqual(rc, 3, err)
                    msg = "auth-state 文件无效：unreadable.json（文件不可读）"
                    data = json.loads(out)["error"]
                    self.assertEqual((data["code"], data["message"]), ("env.auth-state-bad", msg))
                    self.assertNotIn("COOKIE_SECRET_123", out + err)
                    self.assert_recon_clean(*AUTH_SECRETS, texts=(out, err))
                    self.assertEqual(self.calls(), [])
        # 断链 symlink → missing；合法 symlink → 有效
        try:
            os.symlink("no-such-target.json", self.root / "broken-link.json")
            os.symlink(self.root / AUTH_FILE, self.root / "link-auth.json")
        except OSError as exc:  # pragma: no cover - Windows 无权限时跳过
            self.skipTest(f"symlink 不可用：{exc}")
        self.write_auth_state()
        for driver in ("cli",):
            with self.subTest(driver=driver, case="broken-symlink"):
                self.set_browser_cfg(driver)
                rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "broken-page",
                                           "--auth-state", "broken-link.json", "--json")
                self.assertEqual(rc, 3, err)
                self.assertEqual(json.loads(out)["error"]["code"], "env.auth-state-missing")
                self.assertIn("找不到登录态文件：broken-link.json", err)
                self.assertEqual(self.calls(), [])
        self.set_browser_cfg("cli")
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "link-page",
                                   "--auth-state", "link-auth.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.actions(self.last_run_id)[0]["target"], "link-auth.json")
        self.assert_recon_clean(*AUTH_SECRETS, texts=(out, err))

    def test_failure_keeps_existing_facts_untouched(self):
        self.write_json(self.root / ".aat" / "facts" / "index.json", {"sentinel": "keep-json"})
        (self.root / ".aat" / "facts" / "index.png").write_bytes(b"KEEP-PNG")
        (self.root / "bad.json").write_text('{"cookies": ["COOKIE_SECRET_123"', encoding="utf-8")
        cases = [
            ("cli", ["--auth-state", "bad.json"], 3, "env.auth-state-bad"),
            ("cli", ["--json", "--auth-state="], 2, "usage.bad-value"),
        ]
        for driver, extra, expected_rc, expected_code in cases:
            with self.subTest(driver=driver, extra=extra):
                self.set_browser_cfg(driver)
                args = ["recon", "--url", HOME_URL, "--name", "index", "--json"]
                if "--json" not in extra:
                    args += extra
                else:
                    args += ["--auth-state="]
                rc, out, err = self.invoke(*args)
                self.assertEqual(rc, expected_rc, err)
                self.assertEqual(json.loads(out)["error"]["code"], expected_code)
                self.assertEqual((self.root / ".aat" / "facts" / "index.json").read_text(encoding="utf-8"),
                                 '{"sentinel": "keep-json"}')
                self.assertEqual((self.root / ".aat" / "facts" / "index.png").read_bytes(), b"KEEP-PNG")
                self.assertEqual(sorted(p.name for p in (self.root / ".aat" / "facts").iterdir()),
                                 ["index.json", "index.png"])

    def test_bad_or_missing_auth_state_no_log_both_drivers(self):
        (self.root / "bad-nolog.json").write_text('{"cookies": ["COOKIE_SECRET_123"', encoding="utf-8")
        cases = [
            ("cli", ["--auth-state", "bad-nolog.json"], 3, "env.auth-state-bad"),
            ("cli", ["--auth-state", "missing-nolog.json"], 3, "env.auth-state-missing"),
        ]
        for driver, extra, expected_rc, expected_code in cases:
            with self.subTest(driver=driver, extra=extra):
                self.set_browser_cfg(driver)
                rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "nolog",
                                           "--json", "--no-log", *extra)
                self.assertEqual(rc, expected_rc, err)
                self.assertEqual(json.loads(out)["error"]["code"], expected_code)
                self.assertFalse((self.root / ".aat" / "logs").exists(), "--no-log 不建日志目录")
                self.assertFalse((self.root / ".aat" / "facts" / "nolog.json").exists())
                self.assertEqual(self.calls(), [])
                self.assert_recon_clean(*AUTH_SECRETS, texts=(out, err))

    def test_cli_config_default_and_flag_priority(self):
        self.write_auth_state()
        # ① config 默认（无 flag）成功；CLI 动作顺序/keep-open 不变
        self.set_browser_cfg("cli", auth_state=AUTH_FILE)
        self.patch_state(open=False, url=HOME_URL)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "cli-cfg", "--json")
        self.assertEqual(rc, 0, err)
        actions = self.actions(self.last_run_id)
        self.assertEqual([a["action"] for a in actions], ["state-apply", "collect", "shot"])
        self.assertEqual((actions[0]["ok"], actions[0]["target"]), (True, AUTH_FILE))
        self.assertTrue(self.state()["open"])
        self.assertNotIn("close", self.subcommands())
        self.assertTrue((self.root / ".aat" / "facts" / "cli-cfg.json").is_file())
        self.assert_recon_clean(*AUTH_SECRETS, texts=(out, err))
        # ② config 缺失、flag 有效 → flag 成功
        self.set_browser_cfg("cli", auth_state="missing-config.json")
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "cli-flag",
                                   "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.actions(self.last_run_id)[0]["target"], AUTH_FILE)
        self.assert_recon_clean(*AUTH_SECRETS, texts=(out, err))
        # ③ config 非字符串、flag 有效 → 忽略 config，成功
        self.set_browser_cfg("cli", auth_state=123)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "cli-ignore-cfg",
                                   "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.actions(self.last_run_id)[0]["target"], AUTH_FILE)
        # ④ config 有效、flag 缺失 → 报 flag 的 missing 错，不回退 config
        self.set_browser_cfg("cli", auth_state=AUTH_FILE)
        before = len(self.calls())
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "cli-nofallback",
                                   "--auth-state", "missing-flag.json", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.auth-state-missing")
        self.assertEqual(self.actions(self.last_run_id)[0]["target"], "missing-flag.json")
        self.assertEqual(len(self.calls()), before, "flag 缺失不得回退 config 或调用 CLI")
        self.assertFalse((self.root / ".aat" / "facts" / "cli-nofallback.json").exists())
        self.assert_recon_clean(*AUTH_SECRETS, texts=(out, err))








# ================================================================ ATO-2026-006 final fallback：R1/R2 fill 值一律 ***（old-main）


class FallbackFillRegressionTest(FakeCliBase):
    """Final fallback：结构 known 值的 fill 值也必须整段 ***（非 URL/URL 上下文；失败/成功/--no-log）。"""

    STRUCTURAL = ("#secret", "//secret", "?secret", "https://", "x?secret",
                  "/p?token=SECRET99", "?token=SECRET99", "#token=SECRET99",
                  "p?token=SECRET99", "/p?token=S")

    def test_fill_structural_values_always_masked_failure(self):
        for value in self.STRUCTURAL:
            with self.subTest(value=value):
                self.patch_state(open=True, url=HOME_URL, fail_fill=True)
                self.last_run_id = None
                rc, out, err = self.invoke("do", "fill", "密码框", value, "--json")
                self.assertEqual(rc, 3, err)
                blob = out + err
                self.assertNotIn(value, blob)
                # v0.9.10：do fill 的 JS 把值放 `const val = "..."`（值放开头，CLI 回显截断后也能 scrub）
                self.assertTrue('fill("***")' in blob or 'const val = "***"' in blob,
                                "fill 值必须被 scrub 成 ***")
                self.assert_no_secret(value, texts=(out, err))
                self.assert_no_secret_paths(value)
                if self.last_run_id:
                    for row in self.explore_rows():
                        self.assertNotIn(value, json.dumps(row, ensure_ascii=False))
                    for action in self.actions(self.last_run_id):
                        self.assertNotIn(value, json.dumps(action, ensure_ascii=False))

    def test_fill_structural_values_with_url_label_and_nolog(self):
        label = "https://alice:secret@h/p?token=S&token=AB"
        for value in ("#secret", "/p?token=SECRET99", "?token=SECRET99", "#token=SECRET99"):
            with self.subTest(value=value):
                self.patch_state(open=True, url=HOME_URL, fail_fill=True)
                self.last_run_id = None
                rc, out, err = self.invoke("do", "fill", label, value, "--json", "--no-log")
                self.assertEqual(rc, 3, err)
                blob = out + err
                for bad in (value, "token=AB", "alice", "secret@h"):
                    self.assertNotIn(bad, blob)
                self.assertIn("***", blob)
                self.assertIn("https://h/p?token=***&token=***", blob)
                self.assertFalse((self.root / ".aat" / "logs").exists(), "--no-log 不建日志目录")
                for row in self.explore_rows():
                    text = json.dumps(row, ensure_ascii=False)
                    for bad in (value, "token=AB", "alice", "secret@h"):
                        self.assertNotIn(bad, text)

    def test_fill_structural_value_success_masked(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "fill", "密码框", "#secret", "--json")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("#secret", out + err)
        row = next(r for r in self.explore_rows() if r["kind"] == "fill")
        self.assertEqual((row["label"], row["value"]), ("密码框", "***"))
        self.assert_no_secret("#secret", texts=(out, err))


# ================================================================ ATO-2026-008（#140）：O1 批量 recon + O2 锚点文案过滤

FILTER_NODES = [
    {"tag": "button", "role": "button", "text": "查询", "visible": True,
     "rect": {"x": 1, "y": 1, "w": 10, "h": 10}},
    {"tag": "button", "role": "button", "text": "其他", "visible": True,
     "rect": {"x": 2, "y": 2, "w": 10, "h": 10}},
    {"tag": "button", "role": "button", "text": "新增", "visible": True,
     "rect": {"x": 3, "y": 3, "w": 10, "h": 10}},
]


class BatchReconTest(FakeCliBase):
    """O1：--from-pages 批量 recon（形状/退出/失败隔离/session/auth/audit/脱敏）。"""

    def write_pages(self, rows, raw=None, name="pages.json"):
        path = self.root / name
        path.write_text(raw if raw is not None else json.dumps(rows, ensure_ascii=False),
                        encoding="utf-8")
        return name

    def set_base_url(self, url):
        cfg_path = self.root / ".aat" / "config.json"
        cfg = self.read_json(cfg_path)
        cfg["baseUrl"] = url
        self.write_json(cfg_path, cfg)

    def test_batch_pages_success_shape_one_session_and_order(self):
        self.write_pages([
            {"name": "home", "url": "http://fake/#/home"},
            {"url": "http://fake/#/order/list"},
            {"name": "again", "href": "http://fake/#/home"},
        ])
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(set(data), {"pages", "summary", "errors"})
        self.assertEqual([p["page"] for p in data["pages"]], ["home", "list", "again"])
        self.assertEqual([p["status"] for p in data["pages"]], ["ok", "ok", "ok"])
        self.assertEqual(data["summary"], {"total": 3, "ok": 3, "failed": 0, "skipped": 0,
                                           "anchors": 9, "warnings": 0})
        self.assertEqual(data["errors"], [])
        for p in data["pages"]:
            self.assertEqual(p["path"], f".aat/facts/{p['page']}.json")
            self.assertEqual(p["anchors"], 3)
            self.assertEqual(p["stats"], {"nodes": 3, "anchors": 3})
            self.assertNotIn("filter", p)
            self.assertNotIn("warnings", p)
            on_disk = self.read_json(self.root / p["path"])
            self.assertEqual(len(on_disk["anchors"]), p["anchors"])
            self.assertEqual(on_disk["page"], p["page"])
            self.assertEqual(on_disk["runId"], self.last_run_id)
        events = self.events(self.last_run_id)
        self.assertEqual(sum(1 for e in events if e["event"] == "browser.session"), 1)
        actions = self.actions(self.last_run_id)
        self.assertEqual(len(actions), 9, "每页 open/goto + collect + shot；跳过页无动作")
        self.assertEqual(sorted({str(a.get("target")) for a in actions if a["action"] == "collect"}),
                         ["http://fake/#/home", "http://fake/#/order/list"])
        self.assertNotIn("close", self.subcommands(), "CLI 批量 keep-open")
        self.assertEqual(self.state()["open"], True)

    def test_batch_dict_shape_relative_url_baseurl_and_title_ignored(self):
        self.set_base_url("http://fake")
        self.write_pages({"pages": [
            {"url": "/#/home", "title": "中文标题不应参与命名"},
            {"href": "/order/list", "title": "另一个标题"},
        ]}, raw=None, name="pages.json")
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["page"] for p in data["pages"]], ["home", "list"])
        self.assertEqual([p["url"] for p in data["pages"]],
                         ["http://fake/#/home", "http://fake/order/list"])
        facts = self.read_json(self.root / ".aat/facts/home.json")
        self.assertEqual(facts["title"], "假页面", "title 取页面实际标题，不来自清单 title")
        self.assertEqual(facts["url"], "http://fake/#/home")

    def test_batch_relative_without_baseurl_and_bad_urls_usage_errors(self):
        self.write_pages([{"url": "#/home"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        self.assertIn("baseUrl", err)
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / ".aat" / "facts").exists() and list((self.root / ".aat" / "facts").glob("*")))
        for bad in ("javascript:alert(1)", "ftp://fake/x", "noscheme"):
            with self.subTest(bad=bad):
                self.write_pages([{"url": bad}])
                rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
                self.assertEqual(rc, 2, err)
                self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        self.set_base_url("ftp://fake")
        self.write_pages([{"url": "/#/home"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 2, err)
        self.assertIn("usage.bad-value", err)

    def test_batch_duplicate_names_fail_fast_without_browser_or_logs(self):
        old = self.write_state
        self.write_pages([{"url": "http://fake/#/home"},
                          {"url": "http://fake/#/home", "title": "x"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        self.assertIn("home", err)
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / ".aat" / "logs").exists())
        self.assertFalse((self.root / ".aat" / "facts").exists())
        # 显式不同 name 可解冲突；title 不参与命名
        self.write_pages([{"name": "a", "url": "http://fake/#/home"},
                          {"name": "b", "url": "http://fake/#/list"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertEqual([p["page"] for p in json.loads(out)["pages"]], ["a", "b"])

    def test_batch_needs_recon_false_mixed_and_all_skipped(self):
        self.write_pages([
            {"url": "http://fake/#/skip", "needsRecon": False},
            {"url": "http://fake/#/go", "needsRecon": True},
            {"url": "http://fake/#/go2", "needsRecon": "false"},
        ])
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["status"] for p in data["pages"]], ["skipped", "ok", "ok"])
        self.assertEqual(data["pages"][0], {"page": "skip", "url": "http://fake/#/skip",
                                            "status": "skipped", "reason": "needsRecon=false"})
        self.assertEqual(data["summary"]["skipped"], 1)
        self.assertEqual(data["summary"]["ok"], 2)
        self.assertFalse((self.root / ".aat/facts/skip.json").exists())
        self.assertEqual(len(self.actions(self.last_run_id)), 6, "跳过页无动作")
        # 全跳过：exit 0、无 session/无 auth 加载/无浏览器/无日志（--no-log）；stderr/render 提示
        self.write_pages([
            {"url": "http://fake/#/a", "needsRecon": False, "targets": ["查询"]},
            {"url": "http://fake/#/b", "needsRecon": False},
        ])
        before_calls = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["warnings"], ["all-pages-skipped"])
        self.assertEqual([p["status"] for p in data["pages"]], ["skipped", "skipped"])
        self.assertEqual(data["summary"], {"total": 2, "ok": 0, "failed": 0, "skipped": 2,
                                           "anchors": 0, "warnings": 0})
        self.assertEqual(len(self.calls()), before_calls, "全跳过不得启动浏览器")
        self.assertIn("all-pages-skipped", err)
        text = self.invoke("recon", "--from-pages", "pages.json", "--no-log")[1]
        self.assertIn("all-pages-skipped", text)
        self.assertIn("[SKIP]", text)
        # 全跳过 + 缺失 --auth-state：仍 exit 0（不加载 auth 文件）；有日志但不写 browser.session
        self.write_pages([{"name": "s", "url": "http://fake/#/s", "needsRecon": False}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--auth-state", "missing-auth.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["warnings"], ["all-pages-skipped"])
        self.assertEqual([e["event"] for e in self.events(self.last_run_id)],
                         ["command.start", "command.end"], "全跳过不建 browser.session")

    def test_batch_partial_failure_isolates_and_keeps_old_facts(self):
        old_bad = {"schemaVersion": 1, "page": "bad", "anchors": [{"id": "old-anchor"}],
                   "stats": {"nodes": 1, "anchors": 1}, "marker": "keep"}
        old_ok = {"schemaVersion": 1, "page": "good", "anchors": [{"id": "stale"}],
                  "stats": {"nodes": 1, "anchors": 1}, "marker": "old"}
        self.write_json(self.root / ".aat/facts/bad.json", old_bad)
        self.write_json(self.root / ".aat/facts/good.json", old_ok)
        self.write_pages([
            {"name": "bad", "url": "http://fake/#/bad"},
            {"name": "good", "url": "http://fake/#/good"},
        ])
        self.patch_state(open=True, url=HOME_URL, nodes=FILTER_NODES, fail_goto_urls=["#/bad"])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 3, err)
        data = json.loads(out)
        self.assertEqual(set(data), {"pages", "summary", "errors"})
        self.assertEqual([p["status"] for p in data["pages"]], ["failed", "ok"])
        self.assertEqual(data["summary"], {"total": 2, "ok": 1, "failed": 1, "skipped": 0,
                                           "anchors": 3, "warnings": 0})
        fail = data["pages"][0]
        self.assertEqual(fail["page"], "bad")
        self.assertEqual(fail["url"], "http://fake/#/bad")
        self.assertEqual(fail["error"]["code"], "env.cli-failed")
        self.assertIn("fix", fail["error"])
        self.assertEqual(data["errors"], [{"page": "bad", "url": "http://fake/#/bad",
                                           "error": fail["error"]}])
        self.assertEqual(self.read_json(self.root / ".aat/facts/bad.json"), old_bad,
                         "失败页不写/不覆盖旧 facts")
        new_good = self.read_json(self.root / ".aat/facts/good.json")
        self.assertNotEqual(new_good, old_ok)
        self.assertEqual(new_good["runId"], self.last_run_id)
        self.assertEqual(self.read_json(self.root / ".aat/facts/good.json")["page"], "good")
        actions = self.actions(self.last_run_id)
        failed_actions = [a for a in actions if a.get("ok") is False]
        self.assertTrue(failed_actions and failed_actions[0]["action"] == "open",
                        "失败页动作 ok:false，且继续跑后续页")
        # 文本 render 模式明确列出失败页（不打印 targets/凭据）
        rc, text, err = self.invoke("recon", "--from-pages", "pages.json")
        self.assertEqual(rc, 3, err)
        self.assertIn("[FAIL] bad", text)
        self.assertIn("[OK  ] good", text)
        # 全失败：exit 3 + aggregate；旧 facts 保留
        self.write_pages([{"name": "bad", "url": "http://fake/#/bad"},
                          {"name": "bad2", "url": "http://fake/#/bad"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 3, err)
        data = json.loads(out)
        self.assertEqual(data["summary"]["failed"], 2)
        self.assertEqual(data["summary"]["ok"], 0)
        self.assertEqual(len(data["errors"]), 2)
        self.assertEqual(self.read_json(self.root / ".aat/facts/bad.json"), old_bad)

    def test_batch_collect_failure_isolated_and_cli_usage_errors(self):
        self.write_pages([{"name": "a", "url": "http://fake/#/a"},
                          {"name": "b", "url": "http://fake/#/b"}])
        self.patch_state(open=True, url=HOME_URL, nodes=FILTER_NODES, fail_collect_urls=["#/a"])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 3, err)
        data = json.loads(out)
        self.assertEqual([p["status"] for p in data["pages"]], ["failed", "ok"])
        self.assertEqual(data["pages"][0]["error"]["code"], "env.cli-failed")
        rc, text, err = self.invoke("recon", "--from-pages", "pages.json")
        self.assertEqual(rc, 3, err)
        self.assertIn("[OK  ] b", text)
        self.assertIn("[FAIL] a", text)
        self.patch_state(fail_collect_urls=[])
        cases = [
            (["--from-pages", "pages.json", "--url", "http://fake/x"], 2, "usage.bad-value"),
            (["--from-pages", "pages.json", "--name", "x"], 2, "usage.bad-value"),
            (["--from-pages"], 2, "usage.bad-value"),
        ]
        for args, want_rc, want_code in cases:
            with self.subTest(args=args):
                rc, out, err = self.invoke("recon", *args, "--json", "--no-log")
                self.assertEqual(rc, want_rc, err)
                self.assertEqual(json.loads(out)["error"]["code"], want_code)
        rc, out, err = self.invoke("recon", "--json", "--no-log")
        self.assertEqual(rc, 2)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.missing-arg")
        self.assertIn("缺 --url", err)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--targets", "x", "--no-log")
        self.assertEqual(rc, 2)
        self.assertIn("usage.unknown-flag", err)

    def test_batch_pages_file_errors_and_targets_validation(self):
        rc, out, err = self.invoke("recon", "--from-pages", "missing.json", "--json", "--no-log")
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["error"]["code"], "content.pages-missing")
        self.write_pages(None, raw="{bad json", name="bad.json")
        rc, out, err = self.invoke("recon", "--from-pages", "bad.json", "--json", "--no-log")
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["error"]["code"], "content.pages-missing")
        for raw, want in [('{"pages": {}}', "content.pages-missing"), ('{"x": 1}', "content.pages-missing"),
                          ("[]", "content.no-pages"), ('{"pages": []}', "content.no-pages"),
                          ('["not-object"]', "content.no-pages"),
                          ('[{"name": "x"}]', "content.no-pages"),
                          ('[{"url": ""}]', "content.no-pages")]:
            with self.subTest(raw=raw):
                self.write_pages(None, raw=raw)
                rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
                self.assertEqual(rc, 1, err)
                self.assertEqual(json.loads(out)["error"]["code"], want)
        for rows, want in [
            ([{"url": "http://fake/x", "name": 123}], "usage.bad-value"),
            ([{"url": "http://fake/x", "targets": "查询"}], "usage.bad-value"),
            ([{"url": "http://fake/x", "targets": ["查询", 1]}], "usage.bad-value"),
        ]:
            with self.subTest(rows=rows):
                self.write_pages(rows)
                rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
                self.assertEqual(rc, 2, err)
                self.assertEqual(json.loads(out)["error"]["code"], want)
        # 空 targets / 全空白 targets 视为不过滤；未知字段忽略
        self.write_pages([{"url": "http://fake/#/home", "targets": [], "futureField": 1}])
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("filter", json.loads(out)["pages"][0])

    def test_batch_auth_missing_is_env_error_no_pages_no_facts(self):
        self.write_pages([{"name": "a", "url": "http://fake/#/a"},
                          {"name": "b", "url": "http://fake/#/b"}])
        self.patch_state(open=True, url=HOME_URL, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--auth-state", "missing-state.json", "--json")
        self.assertEqual(rc, 3, err)
        data = json.loads(out)
        self.assertEqual(set(data), {"error", "exitCode"})
        self.assertEqual(data["error"]["code"], "env.auth-state-missing")
        actions = self.actions(self.last_run_id)
        self.assertEqual(len(actions), 1)
        self.assertEqual((actions[0]["action"], actions[0]["ok"]), ("state-apply", False))
        self.assertFalse((self.root / ".aat/facts").exists())
        self.assertEqual(self.browser_events(self.last_run_id)[0]["event"], "browser.session")

    def test_batch_cli_auth_loaded_once_and_apply_each_page(self):
        self.write_auth_state()
        self.write_pages([{"name": "a", "url": "http://fake/#/a"},
                          {"name": "b", "url": "http://fake/#/b"}])
        self.patch_state(open=True, url=HOME_URL, nodes=FILTER_NODES)
        from aatpy.cli.commands import recon as recon_mod
        orig = recon_mod._load_auth_state
        with patch.object(recon_mod, "_load_auth_state", side_effect=orig) as loaded:
            rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                       "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(loaded.call_count, 1, "批量 auth 文件只加载/校验一次")
        data = json.loads(out)
        self.assertEqual(data["summary"]["ok"], 2)
        actions = self.actions(self.last_run_id)
        self.assertEqual([a["action"] for a in actions],
                         ["state-apply", "collect", "shot", "state-apply", "collect", "shot"])
        self.assertEqual(sum(1 for e in self.events(self.last_run_id)
                             if e["event"] == "browser.session"), 1)
        self.assertNotIn("close", self.subcommands())





class ReconPagesManifestTest(FakeCliBase):
    """#238 A：项目级探索清单 .aat/pages.json 沉淀 / 稀疏更新 / 复用入口。"""

    def write_pages(self, rows, name="pages.json"):
        (self.root / name).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return name

    def set_base_url(self, url):
        cfg_path = self.root / ".aat" / "config.json"
        cfg = self.read_json(cfg_path)
        cfg["baseUrl"] = url
        self.write_json(cfg_path, cfg)

    def test_batch_run_persists_project_manifest_order_fields_and_unknown(self):
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.set_base_url("http://fake")
        self.write_pages([
            {"name": "home", "url": "/#/home", "targets": ["查询"], "title": "首页"},
            {"url": "/#/order/list"},
            {"name": "skip", "url": "/#/skip", "needsRecon": False, "targets": ["新增"]},
        ])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["page"] for p in data["pages"]], ["home", "list", "skip"])
        self.assertEqual([p["status"] for p in data["pages"]], ["ok", "ok", "skipped"])
        manifest = self.read_json(self.root / ".aat" / "pages.json")
        self.assertEqual(manifest["schemaVersion"], 1)
        rows = manifest["pages"]
        self.assertEqual([r["name"] for r in rows], ["home", "list", "skip"])
        self.assertEqual(rows[0]["url"], "/#/home", "相对 URL 按输入原文沉淀")
        self.assertEqual(rows[0]["targets"], ["查询"])
        self.assertEqual(rows[0]["title"], "首页", "未知字段保留")
        self.assertEqual(rows[1]["url"], "/#/order/list")
        self.assertNotIn("targets", rows[1])
        self.assertIs(rows[2]["needsRecon"], False)
        self.assertEqual(rows[2]["targets"], ["新增"])

    def test_sparse_file_updates_only_listed_rows_and_runs_only_them(self):
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.write_pages([
            {"name": "a", "url": "http://fake/#/a"},
            {"name": "b", "url": "http://fake/#/b"},
            {"name": "c", "url": "http://fake/#/c"},
        ])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        old_a = self.read_json(self.root / ".aat/facts/a.json")
        old_c = self.read_json(self.root / ".aat/facts/c.json")
        self.write_pages([{"name": "b", "url": "http://fake/#/b2", "targets": ["查询"]}],
                         name="update.json")
        rc, out, err = self.invoke("recon", "--from-pages", "update.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["page"] for p in data["pages"]], ["b"], "稀疏文件只运行列出的行")
        self.assertEqual(data["pages"][0]["status"], "ok")
        self.assertEqual(self.read_json(self.root / ".aat/facts/a.json"), old_a,
                         "未列出的行 facts 不被改写")
        self.assertEqual(self.read_json(self.root / ".aat/facts/c.json"), old_c)
        new_b = self.read_json(self.root / ".aat/facts/b.json")
        self.assertEqual(new_b["url"], "http://fake/#/b2")
        self.assertEqual(new_b["filter"]["targets"], ["查询"])
        manifest = self.read_json(self.root / ".aat/pages.json")
        self.assertEqual([r["name"] for r in manifest["pages"]], ["a", "b", "c"])
        self.assertEqual(manifest["pages"][1]["url"], "http://fake/#/b2")
        self.assertEqual(manifest["pages"][1]["targets"], ["查询"])
        self.assertEqual(manifest["pages"][0]["url"], "http://fake/#/a", "已有行原位更新、保序")

        self.write_pages([{"name": "d", "url": "http://fake/#/d"}], name="add.json")
        rc, out, err = self.invoke("recon", "--from-pages", "add.json", "--json")
        self.assertEqual(rc, 0, err)
        manifest = self.read_json(self.root / ".aat/pages.json")
        self.assertEqual([r["name"] for r in manifest["pages"]], ["a", "b", "c", "d"],
                         "新行追加在末尾")

    def test_project_manifest_is_directly_reusable_and_cli_only_text_not_persisted(self):
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.write_pages([{"name": "p1", "url": "http://fake/#/p1", "targets": ["查询"]}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--only-text", "机密文案", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        manifest_text = (self.root / ".aat" / "pages.json").read_text(encoding="utf-8")
        self.assertNotIn("机密文案", manifest_text, "CLI --only-text 原文不写入项目清单")
        row = self.read_json(self.root / ".aat/pages.json")["pages"][0]
        self.assertEqual(row["targets"], ["查询"], "只沉淀页行自带 targets")

        (self.root / "pages.json").unlink()
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["page"] for p in data["pages"]], ["p1"])
        self.assertIn(data["pages"][0]["status"], ("ok", "skipped"))
        if data["pages"][0]["status"] == "skipped":
            self.assertEqual(data["pages"][0]["reason"], "unchanged")
            self.assertTrue(data["pages"][0]["reusedFrom"].startswith(".aat/facts/"))
        facts = self.read_json(self.root / ".aat/facts/p1.json")
        self.assertEqual(facts["page"], "p1")
        self.assertIn("anchors", facts)

    def test_manifest_keeps_relative_url_and_derived_name_stable(self):
        self.set_base_url("http://fake")
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.write_pages([{"url": "/#/order/list"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        row = self.read_json(self.root / ".aat/pages.json")["pages"][0]
        self.assertEqual(row["name"], "list")
        self.assertEqual(row["url"], "/#/order/list")

    def test_corrupt_project_manifest_fails_before_browser_and_is_not_clobbered(self):
        self.write_pages([{"name": "a", "url": "http://fake/#/a"}])
        bad = self.root / ".aat" / "pages.json"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_text("{bad json", encoding="utf-8")
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 1, err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.pages-missing")
        self.assertEqual(bad.read_text(encoding="utf-8"), "{bad json", "坏清单不被覆盖")
        self.assertEqual(self.calls(), [], "坏项目清单必须在任何浏览器动作前失败")

    def test_project_manifest_directory_fails_cleanly(self):
        self.write_pages([{"name": "a", "url": "http://fake/#/a"}])
        (self.root / ".aat" / "pages.json").mkdir(parents=True, exist_ok=True)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 1, err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.pages-missing")
        self.assertEqual(self.calls(), [])

    def test_empty_project_manifest_input_or_sidecar_fails_without_overwrite(self):
        empty = self.root / ".aat" / "pages.json"
        empty.parent.mkdir(parents=True, exist_ok=True)
        empty.write_text("[]", encoding="utf-8")
        self.write_pages([{"name": "a", "url": "http://fake/#/a"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 1, err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.no-pages")
        self.assertEqual(empty.read_text(encoding="utf-8"), "[]", "空项目清单不被覆盖")
        self.assertEqual(self.calls(), [])
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--json", "--no-log")
        self.assertEqual(rc, 1, err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.no-pages")
        self.assertEqual(self.calls(), [])

    def test_auth_file_failure_does_not_write_project_manifest(self):
        self.write_pages([{"name": "a", "url": "http://fake/#/a"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--auth-state", "missing-state.json", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.auth-state-missing")
        self.assertFalse((self.root / ".aat" / "pages.json").exists(),
                         "auth 文件运行期加载失败不写回页面行")


class ReconIncrementalTest(FakeCliBase):
    """#238 B：项目清单增量 recon（unchanged 本地复用 / 摘要校验 / 强制重探）。"""

    def write_pages(self, rows, name="pages.json"):
        (self.root / name).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return name

    def seed(self, rows=None):
        rows = rows or [{"name": "a", "url": "http://fake/#/a"},
                        {"name": "b", "url": "http://fake/#/b"}]
        self.write_pages(rows)
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    def manifest(self):
        return self.read_json(self.root / ".aat" / "pages.json")

    def write_manifest(self, doc):
        self.write_json(self.root / ".aat" / "pages.json", doc)

    def test_second_project_manifest_run_reuses_unchanged_without_browser(self):
        self.seed()
        facts_a = self.read_json(self.root / ".aat/facts/a.json")
        facts_b = self.read_json(self.root / ".aat/facts/b.json")
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["status"] for p in data["pages"]], ["skipped", "skipped"])
        self.assertEqual([p["reason"] for p in data["pages"]], ["unchanged", "unchanged"])
        for p, facts in zip(data["pages"], (facts_a, facts_b)):
            self.assertEqual(p["reusedFrom"], f".aat/facts/{p['page']}.json")
            self.assertEqual(p["anchors"], 3)
            self.assertEqual(p["anchorDigest"], facts["anchorDigest"])
            self.assertEqual(p["collectedAt"], facts["collectedAt"])
        self.assertEqual(data["summary"], {"total": 2, "ok": 0, "failed": 0, "skipped": 2,
                                           "anchors": 6, "warnings": 0})
        self.assertEqual(data["warnings"], ["all-pages-skipped"])
        self.assertIn("all-pages-skipped", err)
        self.assertEqual(len(self.calls()), calls_before, "unchanged 全部跳过不得启动浏览器")
        self.assertEqual([e["event"] for e in self.events(self.last_run_id)],
                         ["command.start", "command.end"])
        self.assertEqual(self.read_json(self.root / ".aat/facts/a.json"), facts_a)
        self.assertEqual(self.read_json(self.root / ".aat/facts/b.json"), facts_b)
        rc, text, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertIn("[SKIP] a  unchanged（复用 .aat/facts/a.json，锚点 3）", text)
        self.assertEqual(len(self.calls()), calls_before)
        # ATO-2026-029 R1：显式换了不可读的 auth 配置 → 指纹不再匹配 → 不复用 →
        # auth 文件缺失报错（不再静默 all-skip；仍不得启动浏览器）
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--auth-state", "missing-state.json", "--json", "--no-log")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.auth-state-missing")
        self.assertEqual(len(self.calls()), calls_before)
        # 清单形状是数组也可读（兼容既有 pages.json）
        self.write_json(self.root / ".aat/pages.json", self.manifest()["pages"])
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["reason"] for p in data["pages"]], ["unchanged", "unchanged"])
        self.assertEqual(len(self.calls()), calls_before)

    def test_changed_url_or_targets_reprobes_only_affected_page(self):
        self.seed()
        facts_a = self.read_json(self.root / ".aat/facts/a.json")
        doc = self.manifest()
        for row in doc["pages"]:
            if row["name"] == "b":
                row["url"] = "http://fake/#/b2"
        self.write_manifest(doc)
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        by = {p["page"]: p for p in data["pages"]}
        self.assertEqual((by["a"]["status"], by["a"]["reason"]), ("skipped", "unchanged"))
        self.assertEqual(by["b"]["status"], "ok")
        self.assertEqual(self.read_json(self.root / ".aat/facts/a.json"), facts_a)
        self.assertEqual(self.read_json(self.root / ".aat/facts/b.json")["url"],
                         "http://fake/#/b2")
        self.assertEqual(data["summary"]["ok"], 1)
        self.assertEqual(data["summary"]["skipped"], 1)
        collect_targets = [a["target"] for a in self.actions(self.last_run_id)
                           if a["action"] == "collect"]
        self.assertIn("http://fake/#/b2", collect_targets)
        self.assertNotIn("http://fake/#/a", collect_targets)

        doc = self.manifest()
        for row in doc["pages"]:
            if row["name"] == "a":
                row["targets"] = ["查询"]
        self.write_manifest(doc)
        facts_b = self.read_json(self.root / ".aat/facts/b.json")
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        by = {p["page"]: p for p in data["pages"]}
        self.assertEqual(by["a"]["status"], "ok")
        self.assertEqual(by["a"]["filter"]["targets"], ["查询"])
        self.assertEqual(by["a"]["anchors"], 1)
        self.assertEqual((by["b"]["status"], by["b"]["reason"]), ("skipped", "unchanged"))
        self.assertEqual(self.read_json(self.root / ".aat/facts/b.json"), facts_b)
        collect_targets = [a["target"] for a in self.actions(self.last_run_id)
                           if a["action"] == "collect"]
        self.assertIn("http://fake/#/a", collect_targets)
        self.assertNotIn("http://fake/#/b2", collect_targets)

    def test_needs_recon_true_forces_reprobe_false_skips(self):
        self.seed()
        facts_b = self.read_json(self.root / ".aat/facts/b.json")
        doc = self.manifest()
        for row in doc["pages"]:
            if row["name"] == "a":
                row["needsRecon"] = True
            if row["name"] == "b":
                row["needsRecon"] = False
        self.write_manifest(doc)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        by = {p["page"]: p for p in data["pages"]}
        self.assertEqual(by["a"]["status"], "ok", "needsRecon:true 必须强制重探")
        self.assertEqual(by["b"], {"page": "b", "url": "http://fake/#/b",
                                   "status": "skipped", "reason": "needsRecon=false"})
        self.assertEqual(self.read_json(self.root / ".aat/facts/b.json"), facts_b)
        self.assertGreater(len(self.calls()), calls_before)
        self.assertEqual(data["summary"], {"total": 2, "ok": 1, "failed": 0, "skipped": 1,
                                           "anchors": 3, "warnings": 0})
        # needsRecon:true 保留在清单行，下一次仍强制重探
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        by = {p["page"]: p for p in json.loads(out)["pages"]}
        self.assertEqual(by["a"]["status"], "ok")
        self.assertEqual(by["b"]["reason"], "needsRecon=false")

    def test_missing_facts_reprobes(self):
        self.seed([{"name": "a", "url": "http://fake/#/a"}])
        (self.root / ".aat/facts/a.json").unlink()
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["pages"][0]["status"], "ok", "facts 缺失不得复用")
        self.assertGreater(len(self.calls()), calls_before)
        facts = self.read_json(self.root / ".aat/facts/a.json")
        self.assertIn("anchorDigest", facts)

    def test_tampered_or_old_facts_reprobe(self):
        self.seed([{"name": "a", "url": "http://fake/#/a"}])
        facts_path = self.root / ".aat/facts/a.json"
        original = self.read_json(facts_path)
        # 篡改 anchors（摘要不再自洽）→ 必须重探
        tampered = json.loads(json.dumps(original))
        tampered["anchors"][0]["locator"] = "getByRole('button', { name: '被篡改', exact: true })"
        self.write_json(facts_path, tampered)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "ok",
                         "anchorDigest 与现算不符不得复用")
        self.assertGreater(len(self.calls()), calls_before)
        healed = self.read_json(facts_path)
        from aatpy.core.anchors import anchor_digest
        self.assertEqual(healed["anchorDigest"], anchor_digest(healed["anchors"]))
        # 旧 facts 缺 collectedAt/anchorDigest → 不得复用
        old_facts = {"schemaVersion": 1, "page": "a", "url": original["url"],
                     "title": original["title"], "screenshot": original["screenshot"],
                     "driver": "cli", "runId": None, "browserSessionId": original["browserSessionId"],
                     "browserSession": original["browserSession"], "anchors": original["anchors"],
                     "stats": original["stats"]}
        self.write_json(facts_path, old_facts)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "ok",
                         "旧 facts 缺 collectedAt/anchorDigest 不得复用")
        self.assertGreater(len(self.calls()), calls_before)
        self.assertIn("anchorDigest", self.read_json(facts_path))

    def test_only_text_change_reprobes_and_same_override_reuses(self):
        self.seed([{"name": "a", "url": "http://fake/#/a", "targets": ["查询"]}])
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["reason"], "unchanged")
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--only-text", "新增", "--json")
        self.assertEqual(rc, 0, err)
        p = json.loads(out)["pages"][0]
        self.assertEqual(p["status"], "ok", "CLI --only-text 变化必须重探")
        self.assertEqual(p["filter"]["targets"], ["新增"])
        self.assertGreater(len(self.calls()), calls_before)
        # 同一 CLI 覆盖再跑：指纹一致 → 复用
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--only-text", "新增", "--json")
        self.assertEqual(rc, 0, err)
        p = json.loads(out)["pages"][0]
        self.assertEqual((p["status"], p["reason"]), ("skipped", "unchanged"))
        self.assertEqual(len(self.calls()), calls_before, "相同覆盖配置可复用")
        # 去掉 CLI 覆盖回到页行 targets（查询）→ 指纹不同 → 重探
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        p = json.loads(out)["pages"][0]
        self.assertEqual(p["status"], "ok")
        self.assertEqual(p["filter"]["targets"], ["查询"])

    def test_aria_config_change_reprobes_unchanged_page(self):
        self.seed([{"name": "a", "url": "http://fake/#/a"}])
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["reason"], "unchanged")
        cfg_path = self.root / ".aat" / "config.json"
        cfg = self.read_json(cfg_path)
        cfg.setdefault("browser", {})["aria"] = {"enabled": True, "presets": ["gwt"]}
        self.write_json(cfg_path, cfg)
        self.patch_state(open=False, nodes=FILTER_NODES)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        p = json.loads(out)["pages"][0]
        self.assertEqual(p["status"], "ok", "aria 配置变化必须重探")
        self.assertGreater(len(self.calls()), calls_before)
        facts = self.read_json(self.root / ".aat/facts/a.json")
        self.assertTrue(all("semanticSource" in a for a in facts["anchors"]))


class ReconResidualsTest(FakeCliBase):
    """ATO-2026-029：auth/过期/session 复用安全、密钥 HMAC、凭据行不落清单。"""

    def write_pages(self, rows, name="pages.json"):
        (self.root / name).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return name

    def manifest(self):
        return self.read_json(self.root / ".aat" / "pages.json")

    def write_manifest(self, doc):
        self.write_json(self.root / ".aat" / "pages.json", doc)

    def seed(self, rows, *extra, auth=None):
        self.write_pages(rows)
        self.patch_state(open=False, nodes=FILTER_NODES)
        args = ["recon", "--from-pages", "pages.json", "--json"]
        if auth:
            args += ["--auth-state", auth]
        args += list(extra)
        rc, out, err = self.invoke(*args)
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    @staticmethod
    def _jwt(exp):
        import base64
        def seg(obj):
            return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")
        return f"{seg({'alg': 'none'})}.{seg({'exp': exp})}.sig"

    def write_auth(self, name, *, exp=None, ls="LSVAL"):
        value = self._jwt(exp) if exp is not None else ls
        doc = {"cookies": [{"name": "sid", "value": "COOKIEVAL", "domain": "fake", "path": "/"}],
               "origins": [{"origin": "http://fake",
                            "localStorage": [{"name": "aat_ls", "value": value}],
                            "sessionStorage": [{"name": "aat_ss", "value": "SSVAL"}]}]}
        self.write_auth_state(name, doc)
        return name

    def test_same_auth_reuses_and_auth_content_change_reprobes(self):
        self.write_auth("a1.json")
        self.seed([{"name": "a", "url": "http://fake/#/a"}], auth="a1.json")
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--auth-state", "a1.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["reason"], "unchanged")
        self.assertEqual(len(self.calls()), calls_before, "相同 auth 可复用")
        self.write_auth("a1.json", ls="LSVAL2")
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--auth-state", "a1.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "ok",
                         "auth-state 内容变化必须重探")
        self.assertGreater(len(self.calls()), calls_before)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--auth-state", "a1.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["reason"], "unchanged")
        self.assertEqual(len(self.calls()), calls_before)

    def test_auth_removed_or_added_reprobes(self):
        self.write_auth("a2.json")
        self.seed([{"name": "a", "url": "http://fake/#/a"}], auth="a2.json")
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "ok",
                         "从有 auth 变成无 auth 必须重探")
        self.assertGreater(len(self.calls()), calls_before)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--auth-state", "a2.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "ok",
                         "从无 auth 变成有 auth 必须重探")
        self.assertGreater(len(self.calls()), calls_before)

    def test_expiring_auth_reuses_and_expired_never_reuses(self):
        import time as _time
        self.write_auth("exp.json", exp=int(_time.time()) + 3600)
        self.seed([{"name": "a", "url": "http://fake/#/a"}], auth="exp.json")
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--auth-state", "exp.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["reason"], "unchanged",
                         "24h 内临期但未过期：相同指纹可复用")
        self.write_auth("exp.json", exp=int(_time.time()) - 10)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--auth-state", "exp.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "ok",
                         "auth 过期必须重探")
        self.assertGreater(len(self.calls()), calls_before)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--auth-state", "exp.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "ok",
                         "过期 auth 的 facts 永不复用")
        self.assertGreater(len(self.calls()), calls_before)

    def test_session_name_change_reprobes(self):
        self.seed([{"name": "a", "url": "http://fake/#/a"}])
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["reason"], "unchanged")
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--session", "other", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "ok",
                         "session 名变化必须重探")
        self.assertGreater(len(self.calls()), calls_before)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--session", "other", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["reason"], "unchanged")
        self.assertEqual(len(self.calls()), calls_before)

    def test_key_file_hmac_and_old_sha256_or_missing_key_reprobes(self):
        import stat as _stat
        from aatpy.core.pages_manifest import read_pages_key
        self.seed([{"name": "a", "url": "http://fake/#/a"}])
        manifest_text = (self.root / ".aat/pages.json").read_text(encoding="utf-8")
        doc = self.manifest()
        fp = doc["pages"][0]["lastRecon"]["fingerprint"]
        self.assertTrue(fp.startswith("hmac-sha256:"), fp)
        key = read_pages_key(self.root)
        self.assertIsNotNone(key)
        self.assertEqual(len(key), 32)
        self.assertNotIn(key.hex(), manifest_text, "密钥不写入项目清单")
        key_path = self.root / ".aat" / "pages.key"
        self.assertTrue(key_path.is_file())
        if os.name != "nt":
            self.assertEqual(_stat.S_IMODE(key_path.stat().st_mode), 0o600)
            self.assertEqual(_stat.S_IMODE((self.root / ".aat/pages.json").stat().st_mode),
                             0o600)
        # 旧 sha256 指纹（#238 之前/旧版本）→ 不匹配 → 一次重探后刷新为 HMAC
        doc["pages"][0]["lastRecon"]["fingerprint"] = "sha256:" + "0" * 64
        self.write_manifest(doc)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "ok")
        self.assertGreater(len(self.calls()), calls_before)
        fp2 = self.manifest()["pages"][0]["lastRecon"]["fingerprint"]
        self.assertTrue(fp2.startswith("hmac-sha256:"))
        # 密钥缺失 → 新 key 与旧元数据不匹配 → 重探并重建 key
        key_path.unlink()
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["status"], "ok")
        self.assertTrue(key_path.is_file())
        self.assertGreater(len(self.calls()), calls_before)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["pages"][0]["reason"], "unchanged")
        self.assertEqual(len(self.calls()), calls_before)

    def test_keys_differ_between_projects_and_fingerprint_uses_hmac(self):
        from aatpy.core.pages_manifest import ensure_pages_key, page_fingerprint
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            k1 = ensure_pages_key(d1)
            k2 = ensure_pages_key(d2)
            self.assertNotEqual(k1, k2)
            kw = dict(page="a", url="http://fake/#/a", targets=["查询"],
                      target_source="page", aria_script=None, auth="none", session="default")
            f1 = page_fingerprint(key=k1, **kw)
            f2 = page_fingerprint(key=k2, **kw)
            self.assertTrue(f1.startswith("hmac-sha256:"))
            self.assertNotEqual(f1, f2)
            self.assertEqual(f1, page_fingerprint(key=k1, **kw))
            self.assertEqual(f1, page_fingerprint(key=k1, **{**kw, "auth": "none"}))
            self.assertNotEqual(f1, page_fingerprint(key=k1, **{**kw, "auth": "sha256:x:ok"}))
            self.assertNotEqual(f1, page_fingerprint(key=k1, **{**kw, "session": "other"}))

    def test_credential_rows_not_persisted_and_warn_without_values(self):
        rows = [{"name": "safe", "url": "http://fake/#/safe", "targets": ["查询"]},
                {"name": "u1", "url": "https://alice:secret@fake/#/u?token=TOK"},
                {"name": "t1", "url": "http://fake/#/st",
                 "targets": ["https://bob:pw@h/x?token=TOKTARGET", "查询"]}]
        self.write_pages(rows)
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["status"] for p in data["pages"]], ["ok", "ok", "ok"],
                         "凭据行仍可运行，只是不落清单")
        self.assertIn("u1", err)
        self.assertIn("t1", err)
        self.assertIn("不写入 .aat/pages.json", err)
        self.assertEqual([r["name"] for r in self.manifest()["pages"]], ["safe"])
        manifest_text = (self.root / ".aat/pages.json").read_text(encoding="utf-8")
        logs_text = "\n".join(p.read_text(encoding="utf-8")
                              for p in (self.root / ".aat/logs").glob("*.jsonl"))
        for text in (out, err, manifest_text, logs_text):
            for bad in ("alice", "secret", "TOK", "bob", "pw", "TOKTARGET"):
                self.assertNotIn(bad, text, f"疑似凭据值不得出现在输出/日志/清单：{bad}")

    def test_project_manifest_credential_row_forced_run_and_dropped(self):
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.write_manifest({"schemaVersion": 1, "pages": [
            {"name": "safe", "url": "http://fake/#/safe", "needsRecon": False},
            {"name": "u1", "url": "https://alice:secret@fake/#/u?token=TOK"}]})
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        by = {p["page"]: p for p in json.loads(out)["pages"]}
        self.assertEqual(by["safe"]["reason"], "needsRecon=false")
        self.assertEqual(by["u1"]["status"], "ok", "项目清单里的凭据行不复用")
        self.assertEqual([r["name"] for r in self.manifest()["pages"]], ["safe"],
                         "凭据行写回时被移除")
        self.assertIn("u1", err)
        manifest_text = (self.root / ".aat/pages.json").read_text(encoding="utf-8")
        for text in (out, err, manifest_text):
            for bad in ("alice", "secret", "TOK"):
                self.assertNotIn(bad, text)

    def test_project_manifest_credential_row_with_needsrecon_false_still_forced_run(self):
        """REV-29 m1：项目清单凭据行即使 needsRecon:false 也强制运行并写回移除。"""
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.write_manifest({"schemaVersion": 1, "pages": [
            {"name": "safe", "url": "http://fake/#/safe", "needsRecon": False},
            {"name": "u1", "url": "https://alice:secret@fake/#/u?token=TOK",
             "needsRecon": False}]})
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        by = {p["page"]: p for p in json.loads(out)["pages"]}
        self.assertEqual(by["safe"]["reason"], "needsRecon=false")
        self.assertEqual(by["u1"]["status"], "ok",
                         "项目清单凭据行优先强制运行（即使 needsRecon:false）")
        self.assertGreater(len(self.calls()), calls_before)
        self.assertEqual([r["name"] for r in self.manifest()["pages"]], ["safe"])
        self.assertIn("u1", err)
        for text in (out, err, (self.root / ".aat/pages.json").read_text(encoding="utf-8")):
            for bad in ("alice", "secret", "TOK"):
                self.assertNotIn(bad, text)

    def test_clean_row_replacing_old_credential_row_is_persisted(self):
        """REV-29 m2：旧凭据行被同名干净行覆盖时，按最终生效行判定——不误删/不误警告。"""
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.write_manifest({"schemaVersion": 1, "pages": [
            {"name": "safe", "url": "http://fake/#/safe"},
            {"name": "u1", "url": "https://alice:secret@fake/#/u?token=TOK"}]})
        self.write_pages([{"name": "u1", "url": "http://fake/#/clean"},
                          {"name": "new", "url": "http://fake/#/new"}], name="fix.json")
        rc, out, err = self.invoke("recon", "--from-pages", "fix.json", "--json")
        self.assertEqual(rc, 0, err)
        rows = self.manifest()["pages"]
        self.assertEqual([r["name"] for r in rows], ["safe", "u1", "new"])
        self.assertEqual(rows[1]["url"], "http://fake/#/clean",
                         "新的干净同名行必须落盘")
        self.assertNotIn("疑似凭据", err, "旧凭据行已被干净行覆盖，不应再警告")
        for text in (out, err, (self.root / ".aat/pages.json").read_text(encoding="utf-8")):
            for bad in ("alice", "secret", "TOK"):
                self.assertNotIn(bad, text)


class ReconManifestHardeningTest(FakeCliBase):
    """ATO-2026-029 R3/R4：清单锁/原子写/符号链接/0600/临时文件清理/凭据行。"""

    def write_pages(self, rows, name="pages.json"):
        (self.root / name).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return name

    def seed(self, rows):
        self.write_pages(rows)
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    def test_symlink_manifest_and_key_rejected(self):
        link = self.root / ".aat" / "pages.json"
        target = self.root / "real-pages.json"
        target.write_text(json.dumps([{"name": "real", "url": "http://fake/#/real"}],
                                     ensure_ascii=False), encoding="utf-8")
        try:
            link.parent.mkdir(parents=True, exist_ok=True)
            if link.exists() or link.is_symlink():
                link.unlink()
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("当前平台/权限不支持 symlink")
        self.write_pages([{"name": "a", "url": "http://fake/#/a"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--json", "--no-log")
        self.assertEqual(rc, 1, err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.pages-missing")
        self.assertTrue(link.is_symlink(), "符号链接清单不得被覆盖")
        self.assertIn("符号链接", json.loads(out)["error"]["message"])
        self.assertEqual(self.calls(), [], "符号链接清单必须在浏览器动作前失败")
        link.unlink()
        self.seed([{"name": "a", "url": "http://fake/#/a"}])
        key = self.root / ".aat" / "pages.key"
        key.unlink()
        other = self.root / "other-key.txt"
        other.write_text("x" * 64, encoding="utf-8")
        os.symlink(other, key)
        calls_before = len(self.calls())
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--json", "--no-log")
        self.assertEqual(rc, 1, err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.pages-missing")
        self.assertIn("符号链接", json.loads(out)["error"]["message"])
        self.assertTrue(key.is_symlink(), "符号链接密钥不得被覆盖")
        self.assertEqual(other.read_text(encoding="utf-8"), "x" * 64)
        self.assertEqual(len(self.calls()), calls_before)

    def test_manifest_mode_temp_cleanup_and_lock_file(self):
        import stat as _stat
        self.seed([{"name": "a", "url": "http://fake/#/a"}])
        stale = self.root / ".aat" / ".pages-stale.tmp"
        stale.write_text("stale", encoding="utf-8")
        self.write_pages([{"name": "b", "url": "http://fake/#/b"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertFalse(stale.exists(), "残留 .pages-*.tmp 应被清理")
        self.assertEqual(list((self.root / ".aat").glob(".pages-*.tmp")), [])
        lock = self.root / ".aat" / "pages.lock"
        self.assertTrue(lock.is_file(), "项目清单锁文件存在")
        if os.name != "nt":
            for path in (self.root / ".aat" / "pages.json",
                         self.root / ".aat" / "pages.key", lock):
                self.assertEqual(_stat.S_IMODE(path.stat().st_mode), 0o600, str(path))

    def test_cross_process_lock_serializes_manifest_merge(self):
        import time as _time
        from aatpy.core.pages_manifest import (ensure_pages_key, project_pages_lock,
                                               write_project_pages)
        self.write_pages([{"name": "child", "url": "http://fake/#/child",
                           "needsRecon": False}], name="child-pages.json")
        repo_root = Path(__file__).resolve().parents[1]
        env = dict(os.environ)
        env["PYTHONPATH"] = str(repo_root) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        key = ensure_pages_key(self.root)
        with project_pages_lock(self.root):
            child = subprocess.Popen(
                [sys.executable, "-m", "aatpy", "recon", "--from-pages",
                 "child-pages.json", "--json", "--no-log", "--cwd", str(self.root)],
                cwd=str(repo_root), env=env, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True)
            try:
                _time.sleep(0.8)
                self.assertIsNone(child.poll(), "子进程应被项目清单锁阻塞")
                write_project_pages(
                    self.root, [{"name": "parent", "url": "http://fake/#/parent",
                                 "needsRecon": False}], key=key)
            finally:
                pass
        try:
            out, err = child.communicate(timeout=30)
        finally:
            if child.poll() is None:
                child.kill()
        self.assertEqual(child.returncode, 0, err)
        self.assertEqual(json.loads(out)["warnings"], ["all-pages-skipped"])
        rows = self.read_json(self.root / ".aat/pages.json")["pages"]
        self.assertEqual([r["name"] for r in rows], ["parent", "child"],
                         "父进程写的行与子进程合并的行都在（无丢失/无坏 JSON）")

    def test_cross_process_lock_covers_project_manifest_read(self):
        """REV-29 M1 回归：输入就是 .aat/pages.json 时，读取也必须在锁内（不得覆盖并发追加行）。"""
        import time as _time
        from aatpy.core.pages_manifest import (ensure_pages_key, project_pages_lock,
                                               write_project_pages)
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.seed([{"name": "a", "url": "http://fake/#/a", "needsRecon": False}])
        repo_root = Path(__file__).resolve().parents[1]
        env = dict(os.environ)
        env["PYTHONPATH"] = str(repo_root) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        key = ensure_pages_key(self.root)
        with project_pages_lock(self.root):
            child = subprocess.Popen(
                [sys.executable, "-m", "aatpy", "recon", "--from-pages",
                 ".aat/pages.json", "--json", "--no-log", "--cwd", str(self.root)],
                cwd=str(repo_root), env=env, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True)
            try:
                _time.sleep(0.8)
                self.assertIsNone(child.poll(), "子进程应被项目清单锁阻塞")
                # 持锁者像并发 sparse recon 一样追加一行；子进程必须在取锁后重读，而不是
                # 用取锁前的旧快照把 parent 行覆盖掉。
                write_project_pages(
                    self.root, [{"name": "a", "url": "http://fake/#/a", "needsRecon": False},
                                {"name": "parent", "url": "http://fake/#/parent",
                                 "needsRecon": False}], key=key)
            finally:
                pass
        try:
            out, err = child.communicate(timeout=30)
        finally:
            if child.poll() is None:
                child.kill()
        self.assertEqual(child.returncode, 0, err)
        self.assertEqual(json.loads(out)["warnings"], ["all-pages-skipped"])
        rows = self.read_json(self.root / ".aat/pages.json")["pages"]
        self.assertEqual([r["name"] for r in rows], ["a", "parent"],
                         "项目清单输入的 recon 不得丢失持锁期间追加的行")

    def test_aat_dir_symlink_rejected_without_writing_outside(self):
        """REV-29 m4：.aat 目录本身是符号链接时拒绝，不把清单/密钥/锁写到项目根外。"""
        import shutil as _shutil
        self.patch_state(open=False, nodes=FILTER_NODES)
        external = self.root / "external-aat"
        external.mkdir()
        cfg = self.root / ".aat" / "config.json"
        (external / "config.json").write_text(cfg.read_text(encoding="utf-8"), encoding="utf-8")
        _shutil.rmtree(self.root / ".aat")
        try:
            os.symlink(external, self.root / ".aat")
        except (OSError, NotImplementedError):
            self.skipTest("当前平台/权限不支持 symlink")
        self.write_pages([{"name": "a", "url": "http://fake/#/a"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 1, err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.pages-missing")
        self.assertIn(".aat", json.loads(out)["error"]["message"])
        for name in ("pages.json", "pages.key", "pages.lock"):
            self.assertFalse((external / name).exists(),
                             f".aat 符号链接不得被写入外部 {name}")
        self.assertEqual(self.calls(), [])

    def test_lock_non_regular_file_rejected(self):
        """REV-29 m5：.aat/pages.lock 不是普通文件（目录）→ content.pages-missing，非 internal。"""
        self.write_pages([{"name": "a", "url": "http://fake/#/a"}])
        (self.root / ".aat" / "pages.lock").mkdir(parents=True, exist_ok=True)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 1, err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.pages-missing")
        self.assertIn("pages.lock", json.loads(out)["error"]["message"])
        self.assertEqual(self.calls(), [])

    def test_readonly_aat_project_manifest_missing_is_content_error(self):
        """REV-29 Minor-2：只读 .aat 下项目清单缺失 → content.pages-missing（非 internal.unexpected）。"""
        if os.name == "nt":
            self.skipTest("Windows 只读目录语义不同")
        self.write_pages([{"name": "a", "url": "http://fake/#/a"}])
        aat = self.root / ".aat"
        aat.chmod(0o555)
        try:
            rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                       "--json", "--no-log")
        finally:
            aat.chmod(0o755)
        self.assertEqual(rc, 1, err)
        self.assertEqual(json.loads(out)["error"]["code"], "content.pages-missing")
        self.assertEqual(self.calls(), [])

    def test_owner_unreadable_key_mode_is_tightened(self):
        """REV-29 Nit-2：owner 不可读的病态 mode（0000）不保留，密钥重写为 0600。"""
        import stat as _stat
        if os.name == "nt":
            self.skipTest("Windows 不映射 POSIX 权限位")
        self.seed([{"name": "a", "url": "http://fake/#/a"}])
        key = self.root / ".aat" / "pages.key"
        key.chmod(0o000)
        self.write_pages([{"name": "b", "url": "http://fake/#/b"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertEqual(_stat.S_IMODE(key.stat().st_mode), 0o600,
                         "0000 不应被保留；密钥应重写为 0600")
        self.assertRegex(key.read_text(encoding="utf-8").strip(), r"^[0-9a-f]{64}$")

    def test_stricter_mode_preserved_on_writeback(self):
        """REV-29 m3：既有清单/密钥的更严权限（0400）在写回后保留，不放宽为 0600。"""
        import stat as _stat
        if os.name == "nt":
            self.skipTest("Windows 不映射 POSIX 0600/0400 权限位")
        self.seed([{"name": "a", "url": "http://fake/#/a"}])
        manifest = self.root / ".aat" / "pages.json"
        key = self.root / ".aat" / "pages.key"
        manifest.chmod(0o400)
        key.chmod(0o400)
        self.write_pages([{"name": "b", "url": "http://fake/#/b", "needsRecon": False}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertEqual(_stat.S_IMODE(manifest.stat().st_mode), 0o400,
                         "既有更严的清单 mode 应保留")
        self.assertEqual(_stat.S_IMODE(key.stat().st_mode), 0o400,
                         "既有更严的密钥 mode 应保留")
        # 再次以项目清单输入（只读 0400 仍可读）也能正常 all-skip 写回并保留 mode
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json",
                                   "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertEqual(_stat.S_IMODE(manifest.stat().st_mode), 0o400)
        self.assertEqual(_stat.S_IMODE(key.stat().st_mode), 0o400)

    def test_all_unsafe_rows_remove_manifest_entirely(self):
        """R4：写回后没有任何安全行时删除清单（不留下含凭据行）。"""
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.write_json(self.root / ".aat" / "pages.json", {"schemaVersion": 1, "pages": [
            {"name": "u1", "url": "https://alice:secret@fake/#/u?token=TOK"}]})
        rc, out, err = self.invoke("recon", "--from-pages", ".aat/pages.json", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual([p["status"] for p in json.loads(out)["pages"]], ["ok"])
        self.assertFalse((self.root / ".aat" / "pages.json").exists(),
                         "无安全行时删除清单，不保留凭据行")
        for text in (out, err):
            for bad in ("alice", "secret", "TOK"):
                self.assertNotIn(bad, text)

    def test_clidriver_cwd_wired_for_do_client(self):
        """R12：do._client 构造 CliDriver 时传项目根 cwd。"""
        from aatpy.cli.commands.do import _client
        drv = _client(self.root, {"cli": ["fake-cli"]}, "s")
        self.assertEqual(drv.cwd, str(self.root))
        self.assertEqual(drv.argv, ["fake-cli", "-s=s"])


class ParallelReconTest(FakeCliBase):
    """#238 C：`--from-pages --workers` 并行 recon（独立 session/page、顺序、隔离、审计）。"""

    def setUp(self):
        super().setUp()
        self.ledger_dir = self.root / ".fake-cli-argv-dir"

    def calls(self):
        """并行测试：串行 seed 的调用在普通 ledger，per-session 调用在独立目录（避免 Windows 并发写坏）。"""
        out = []
        if self.ledger.exists():
            for line in self.ledger.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    out.append(json.loads(line)["argv"])
        if self.ledger_dir.exists():
            for path in sorted(self.ledger_dir.glob("*.json")):
                try:
                    out.append(json.loads(path.read_text(encoding="utf-8"))["argv"])
                except (OSError, json.JSONDecodeError):
                    continue
        return out

    def write_pages(self, rows, name="pages.json"):
        (self.root / name).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return name

    def per_session_state(self, session, **over):
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", session)
        path = self.state_path.with_name(
            f"{self.state_path.stem}.{safe}{self.state_path.suffix}")
        doc = {"open": False, "pwd": 1, "keys": 0, "login_url": LOGIN_URL,
               "home_url": HOME_URL, "nodes": FILTER_NODES}
        doc.update(over)
        self.write_json(path, doc)
        return path

    def session_state(self, session):
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", session)
        return self.read_json(
            self.state_path.with_name(f"{self.state_path.stem}.{safe}{self.state_path.suffix}"))

    def invoke_parallel(self, *args):
        return self.invoke(*args, env={"AAT_FAKE_CLI_PER_SESSION": "1",
                                        "AAT_FAKE_CLI_LEDGER_DIR": str(self.ledger_dir)})

    @staticmethod
    def call_sessions(calls):
        out = []
        for argv in calls:
            out.append(argv[0][3:] if argv and argv[0].startswith("-s=") else None)
        return out

    @staticmethod
    def normalize_calls(calls):
        """Windows 的 run-code 走随机临时文件名；比较 CLI 调用序列时归一化。"""
        out = []
        for argv in calls:
            out.append(["--filename=<tmp>" if (isinstance(arg, str)
                                               and arg.startswith("--filename=")
                                               and "aatpy-runcode-" in arg) else arg
                        for arg in argv])
        return out

    def test_workers_invalid_values_and_single_url_rejected_before_browser(self):
        self.write_pages([{"name": "a", "url": "http://fake/#/a"}])
        for args in (["--workers", "0"], ["--workers", "abc"], ["--workers", "2.5"],
                     ["--workers"], ["--workers=-1"]):
            with self.subTest(args=args):
                rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                           *args, "--json", "--no-log")
                self.assertEqual(rc, 2, err)
                self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        self.assertEqual(self.calls(), [], "非法 --workers 不得触发任何浏览器动作")
        self.assertFalse((self.root / ".aat" / "pages.json").exists(),
                         "非法 --workers 不得写项目清单")
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/a",
                                   "--workers", "2", "--json", "--no-log")
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        self.assertEqual(self.calls(), [], "单 --url 不允许 --workers")

    def test_workers_long_session_name_rejected_before_browser_and_manifest(self):
        self.write_pages([{"name": "a", "url": "http://fake/#/a"},
                          {"name": "b", "url": "http://fake/#/b"}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--workers", "2",
                                   "--session", "s" * 64, "--json", "--no-log")
        self.assertEqual(rc, 2, err)
        doc = json.loads(out)
        self.assertEqual(doc["error"]["code"], "usage.bad-value")
        self.assertIn("--session", doc["error"]["fix"])
        self.assertIn("-aat-w2", doc["error"]["message"])
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / ".aat" / "pages.json").exists())

    def test_workers_derived_session_naming_and_config_long_name_message(self):
        from aatpy.cli.commands.recon import _worker_session_names
        self.assertEqual(_worker_session_names("base", 2), ["base", "base-aat-w2"])
        self.assertEqual(_worker_session_names("base", 3)[2], "base-aat-w3")
        self.assertEqual(len(_worker_session_names("s" * 57, 2)[1]), 64)
        self.assertEqual(len(_worker_session_names("s" * 58, 2)[1]), 65)
        self.write_pages([{"name": "a", "url": "http://fake/#/a"},
                          {"name": "b", "url": "http://fake/#/b"}])
        cfg_path = self.root / ".aat" / "config.json"
        cfg = self.read_json(cfg_path)
        cfg.setdefault("browser", {})["cliSession"] = "s" * 64
        self.write_json(cfg_path, cfg)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--workers", "2",
                                   "--json", "--no-log")
        self.assertEqual(rc, 2, err)
        doc = json.loads(out)
        self.assertEqual(doc["error"]["code"], "usage.bad-value")
        self.assertIn("browser.cliSession", doc["error"]["fix"],
                      "config 来源的长名错误应提示 browser.cliSession")
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / ".aat" / "pages.json").exists())

    def test_browser_cli_list_config_still_injects_session(self):
        self.write_pages([{"name": n, "url": f"http://fake/#/{n}"} for n in "abc"])
        cfg_path = self.root / ".aat" / "config.json"
        cfg = self.read_json(cfg_path)
        cfg.setdefault("browser", {})["cli"] = [sys.executable, str(FAKE)]
        self.write_json(cfg_path, cfg)
        self.per_session_state("default")
        self.per_session_state("default-aat-w2")
        rc, out, err = self.invoke_parallel("recon", "--from-pages", "pages.json",
                                            "--workers", "2", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["status"] for p in data["pages"]], ["ok"] * 3)
        self.assertEqual(set(self.call_sessions(self.calls())),
                         {"default", "default-aat-w2"},
                         "browser.cli 参数数组也必须注入 -s=<session>")
        for name, sess in (("a", "default"), ("b", "default-aat-w2"), ("c", "default")):
            facts = self.read_json(self.root / f".aat/facts/{name}.json")
            self.assertEqual(facts["browserSession"], sess)

    def test_workers_57_char_base_name_succeeds_at_64_boundary(self):
        """R5：base 57 字符 + `-aat-w2`（7）= 64 恰好成功（边界内）。"""
        base = "s" * 57
        self.write_pages([{"name": "a", "url": "http://fake/#/a"},
                          {"name": "b", "url": "http://fake/#/b"}])
        self.per_session_state(base)
        self.per_session_state(base + "-aat-w2")
        rc, out, err = self.invoke_parallel("recon", "--from-pages", "pages.json",
                                            "--workers", "2", "--session", base, "--json",
                                            "--no-log")
        self.assertEqual(rc, 0, err)
        self.assertEqual([p["status"] for p in json.loads(out)["pages"]], ["ok", "ok"])
        self.assertEqual(set(self.call_sessions(self.calls())),
                         {base, base + "-aat-w2"})
        self.assertEqual(len(base + "-aat-w2"), 64)
        self.assertEqual(self.read_json(self.root / ".aat/facts/a.json")["browserSession"], base)
        self.assertEqual(self.read_json(self.root / ".aat/facts/b.json")["browserSession"],
                         base + "-aat-w2")

    def test_workers_slot_pages_are_sequential_no_same_session_overlap(self):
        """REV-28-B1 回归：同一 worker slot 的页面必须串行复用同一会话，不得并发。"""
        import time as _time
        self.write_pages([{"name": n, "url": f"http://fake/#/{n}"} for n in "abc"])
        from aatpy.cli.commands import recon as recon_mod
        active = {}
        violations = []
        seen = {}

        def fake_recon(root, url, page_name, browser_cfg, **kwargs):
            session = kwargs.get("session_name")
            if active.get(session):
                violations.append((session, active[session], page_name))
            active[session] = page_name
            seen.setdefault(session, []).append(page_name)
            try:
                _time.sleep(0.35 if page_name == "a" else 0.02)
            finally:
                active[session] = None
            return {"data": {
                "page": page_name, "url": url, "path": f".aat/facts/{page_name}.json",
                "anchors": [], "stats": {"nodes": 0, "anchors": 0},
                "collectedAt": "2026-12-26T20:00:00+08:00",
                "anchorDigest": "sha256:" + "0" * 64, "runId": None,
            }, "exitCode": 0}

        with patch.object(recon_mod, "_recon_cli", side_effect=fake_recon):
            rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                       "--workers", "2", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["page"] for p in data["pages"]], ["a", "b", "c"])
        self.assertEqual([p["status"] for p in data["pages"]], ["ok"] * 3)
        self.assertEqual(violations, [], "同一 worker 会话不得被两个页面并发使用")
        self.assertEqual(seen["default"], ["a", "c"], "slot 0 的页面必须串行")
        self.assertEqual(seen["default-aat-w2"], ["b"])

    def test_workers_three_uses_base_w2_w3_and_round_robin(self):
        self.write_pages([{"name": n, "url": f"http://fake/#/{n}"} for n in "abcd"])
        for sess in ("default", "default-aat-w2", "default-aat-w3"):
            self.per_session_state(sess)
        rc, out, err = self.invoke_parallel("recon", "--from-pages", "pages.json",
                                            "--workers", "3", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["page"] for p in data["pages"]], list("abcd"))
        self.assertEqual([p["status"] for p in data["pages"]], ["ok"] * 4)
        self.assertEqual(set(self.call_sessions(self.calls())),
                         {"default", "default-aat-w2", "default-aat-w3"})
        collects = {}
        for action in self.actions(self.last_run_id):
            if action["action"] == "collect":
                collects.setdefault(action["browserSession"], []).append(action["target"])
        self.assertEqual(collects["default"], ["http://fake/#/a", "http://fake/#/d"])
        self.assertEqual(collects["default-aat-w2"], ["http://fake/#/b"])
        self.assertEqual(collects["default-aat-w3"], ["http://fake/#/c"])

    def test_workers_one_matches_serial_output_facts_and_calls(self):
        self.write_pages([{"name": "a", "url": "http://fake/#/a"},
                          {"name": "b", "url": "http://fake/#/b"}])
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        data_serial = json.loads(out)
        facts_serial = {name: self.read_json(self.root / f".aat/facts/{name}.json")
                        for name in ("a", "b")}
        calls_serial = self.calls()
        # 完全重置到同一初始状态，再带 --workers 1 跑一次
        self.write_state({"open": False, "pwd": 1, "keys": 0,
                          "login_url": LOGIN_URL, "home_url": HOME_URL, "nodes": FILTER_NODES})
        shutil.rmtree(self.root / ".aat" / "facts")
        (self.root / ".aat" / "pages.json").unlink()
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--workers", "1", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        data_workers = json.loads(out)
        calls_workers = self.calls()[len(calls_serial):]
        self.assertEqual(data_workers, data_serial, "workers=1 输出与无 --workers 逐字段一致")
        for name in ("a", "b"):
            facts_workers = self.read_json(self.root / f".aat/facts/{name}.json")
            facts_serial_norm = {k: v for k, v in facts_serial[name].items()
                                 if k != "collectedAt"}
            facts_workers_norm = {k: v for k, v in facts_workers.items()
                                  if k != "collectedAt"}
            self.assertEqual(facts_workers_norm, facts_serial_norm,
                             "workers=1 facts 与串行一致（忽略采集时间）")
        self.assertEqual(self.normalize_calls(calls_workers),
                         self.normalize_calls(calls_serial),
                         "workers=1 CLI 调用序列与串行一致（忽略 run-code 临时文件名）")
        self.assertTrue(all(not any(a.startswith("-s=default-aat-w") for a in argv)
                            for argv in calls_workers))

    def test_workers_two_independent_sessions_order_and_audit_seq(self):
        self.write_pages([{"name": n, "url": f"http://fake/#/{n}"} for n in "abcde"])
        self.per_session_state("default")
        self.per_session_state("default-aat-w2")
        rc, out, err = self.invoke_parallel("recon", "--from-pages", "pages.json",
                                            "--workers", "2", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["page"] for p in data["pages"]], list("abcde"),
                         "pages[] 保持输入顺序")
        self.assertEqual([p["status"] for p in data["pages"]], ["ok"] * 5)
        self.assertEqual(data["summary"], {"total": 5, "ok": 5, "failed": 0, "skipped": 0,
                                            "anchors": 15, "warnings": 0})
        self.assertEqual(data["errors"], [])
        sessions = self.call_sessions(self.calls())
        self.assertEqual(set(sessions), {"default", "default-aat-w2"},
                         "两个 worker 各用独立会话，不新建第三个")
        self.assertEqual(self.session_state("default")["open_count"], 1)
        self.assertEqual(self.session_state("default-aat-w2")["open_count"], 1)
        self.assertGreaterEqual(self.session_state("default")["goto_count"], 2)
        self.assertGreaterEqual(self.session_state("default-aat-w2")["goto_count"], 1)
        actions = self.actions(self.last_run_id)
        collects = {}
        for action in actions:
            if action["action"] == "collect":
                collects.setdefault(action["browserSession"], []).append(action["target"])
        # 轮询分配：0/2/4 → base worker；1/3 → base-aat-w2
        self.assertEqual(collects["default"],
                         ["http://fake/#/a", "http://fake/#/c", "http://fake/#/e"])
        self.assertEqual(collects["default-aat-w2"],
                         ["http://fake/#/b", "http://fake/#/d"])
        events = self.events(self.last_run_id)
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)),
                         "并行写审计 seq 必须连续")
        b_sessions = [e for e in events if e["event"] == "browser.session"]
        self.assertEqual([e["browserSession"] for e in b_sessions], ["default", "default-aat-w2"])
        self.assertEqual(len({e["browserSessionId"] for e in b_sessions}), 2)
        for name, sess in (("a", "default"), ("b", "default-aat-w2"), ("c", "default"),
                           ("d", "default-aat-w2"), ("e", "default")):
            facts = self.read_json(self.root / f".aat/facts/{name}.json")
            self.assertEqual(facts["browserSession"], sess)
            self.assertEqual(facts["browserSessionId"], browser_session_id(sess))
            self.assertEqual(facts["anchors"][0]["name"], "查询")
        manifest = self.read_json(self.root / ".aat/pages.json")
        self.assertEqual([r["name"] for r in manifest["pages"]], list("abcde"))
        self.assertTrue(all(isinstance(r.get("lastRecon"), dict) for r in manifest["pages"]))

    def test_workers_two_failure_isolated_and_errors_keep_input_order(self):
        self.write_pages([{"name": n, "url": f"http://fake/#/{n}"} for n in "abcd"])
        self.per_session_state("default", fail_collect_urls=["#/a"])
        self.per_session_state("default-aat-w2", fail_collect_urls=["#/b"])
        rc, out, err = self.invoke_parallel("recon", "--from-pages", "pages.json",
                                            "--workers", "2", "--json")
        self.assertEqual(rc, 3, err)
        data = json.loads(out)
        self.assertEqual([p["page"] for p in data["pages"]], list("abcd"))
        self.assertEqual([p["status"] for p in data["pages"]],
                         ["failed", "failed", "ok", "ok"])
        self.assertEqual([e["page"] for e in data["errors"]], ["a", "b"],
                         "errors[] 按输入顺序")
        self.assertEqual(data["summary"], {"total": 4, "ok": 2, "failed": 2, "skipped": 0,
                                            "anchors": 6, "warnings": 0})
        for name in ("a", "b"):
            self.assertFalse((self.root / f".aat/facts/{name}.json").exists(),
                             "失败页不写 facts")
        for name, sess in (("c", "default"), ("d", "default-aat-w2")):
            facts = self.read_json(self.root / f".aat/facts/{name}.json")
            self.assertEqual(facts["browserSession"], sess)
        self.assertTrue(self.session_state("default")["open"])
        self.assertTrue(self.session_state("default-aat-w2")["open"],
                        "一个 worker 失败不影响另一 worker")
        events = self.events(self.last_run_id)
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))
        failed = [a for a in self.actions(self.last_run_id) if a.get("ok") is False]
        self.assertEqual({a["browserSession"] for a in failed}, {"default", "default-aat-w2"})
        text = self.invoke_parallel("recon", "--from-pages", "pages.json",
                                    "--workers", "2")[1]
        self.assertIn("[FAIL] a", text)
        self.assertIn("[OK  ] c", text)

    def test_workers_two_auth_loaded_once_and_applied_per_session(self):
        self.write_pages([{"name": "a", "url": "http://fake/#/a"},
                          {"name": "b", "url": "http://fake/#/b"}])
        self.write_auth_state()
        self.per_session_state("default")
        self.per_session_state("default-aat-w2")
        from aatpy.cli.commands import recon as recon_mod
        orig = recon_mod._load_auth_state
        with patch.object(recon_mod, "_load_auth_state", side_effect=orig) as loaded:
            rc, out, err = self.invoke_parallel(
                "recon", "--from-pages", "pages.json", "--workers", "2",
                "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(loaded.call_count, 1, "auth 文件整批只加载/校验一次")
        actions = self.actions(self.last_run_id)
        state_sessions = [a["browserSession"] for a in actions if a["action"] == "state-apply"]
        self.assertEqual(sorted(state_sessions), ["default", "default-aat-w2"],
                         "两个 worker 各自注入登录态（各一页）")
        for name, sess in (("a", "default"), ("b", "default-aat-w2")):
            facts = self.read_json(self.root / f".aat/facts/{name}.json")
            self.assertEqual(facts["browserSession"], sess)
        self.assertEqual(self.session_state("default")["reload_count"], 1)
        self.assertEqual(self.session_state("default-aat-w2")["reload_count"], 1)

    def test_workers_two_with_project_manifest_skips_unchanged_and_runs_changed(self):
        self.write_pages([{"name": n, "url": f"http://fake/#/{n}"} for n in "abcd"])
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        facts_a = self.read_json(self.root / ".aat/facts/a.json")
        facts_c = self.read_json(self.root / ".aat/facts/c.json")
        doc = self.read_json(self.root / ".aat/pages.json")
        for row in doc["pages"]:
            if row["name"] in ("b", "d"):
                row["url"] = row["url"] + "?rev=2"
        self.write_json(self.root / ".aat/pages.json", doc)
        self.per_session_state("default")
        self.per_session_state("default-aat-w2")
        calls_before = len(self.calls())
        rc, out, err = self.invoke_parallel("recon", "--from-pages", ".aat/pages.json",
                                            "--workers", "2", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["page"] for p in data["pages"]], list("abcd"))
        by = {p["page"]: p for p in data["pages"]}
        self.assertEqual((by["a"]["status"], by["a"]["reason"]), ("skipped", "unchanged"))
        self.assertEqual((by["c"]["status"], by["c"]["reason"]), ("skipped", "unchanged"))
        self.assertEqual(by["b"]["status"], "ok")
        self.assertEqual(by["d"]["status"], "ok")
        self.assertEqual(self.read_json(self.root / ".aat/facts/a.json"), facts_a)
        self.assertEqual(self.read_json(self.root / ".aat/facts/c.json"), facts_c)
        collect_targets = sorted(a["target"] for a in self.actions(self.last_run_id)
                                 if a["action"] == "collect")
        self.assertEqual(collect_targets,
                         ["http://fake/#/b?rev=2", "http://fake/#/d?rev=2"])
        new_sessions = set(self.call_sessions(self.calls()[calls_before:]))
        self.assertEqual(new_sessions, {"default", "default-aat-w2"})
        self.assertEqual(data["summary"], {"total": 4, "ok": 2, "failed": 0, "skipped": 2,
                                            "anchors": 12, "warnings": 0})

    def test_workers_two_only_one_executable_page_uses_base_session(self):
        self.write_pages([{"name": n, "url": f"http://fake/#/{n}"} for n in "abc"])
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        doc = self.read_json(self.root / ".aat/pages.json")
        for row in doc["pages"]:
            if row["name"] == "b":
                row["url"] = row["url"] + "?rev=2"
        self.write_json(self.root / ".aat/pages.json", doc)
        self.per_session_state("default")
        calls_before = len(self.calls())
        rc, out, err = self.invoke_parallel("recon", "--from-pages", ".aat/pages.json",
                                            "--workers", "2", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([p["status"] for p in data["pages"]],
                         ["skipped", "ok", "skipped"])
        new_sessions = set(self.call_sessions(self.calls()[calls_before:]))
        self.assertEqual(new_sessions, {"default"},
                         "只有 1 个可执行页时退回串行 base 会话，不派生 -aat-w2")


class BatchReconAlertTest(FakeCliBase):
    """F1（#163）：默认会话 + browser.authState + 两页，open/goto/collect 遇到 alert 也能过。

    复现 0.9.13 现场：不带 --session 的批量 recon 走 default 会话，state-apply 的
    open/addInitScript/is_open/collect 被「系统有新版本可用」alert 挡。修复后自动
    dismiss 一次 + 重试一次；不新增审计动作/事件。
    """

    def write_pages(self, rows, name="pages.json"):
        (self.root / name).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return name

    def set_auth_state(self, name=AUTH_FILE):
        cfg_path = self.root / ".aat" / "config.json"
        cfg = self.read_json(cfg_path)
        cfg.setdefault("browser", {})["authState"] = name
        self.write_json(cfg_path, cfg)
        return name

    def test_batch_default_session_auth_state_survives_version_alert(self):
        self.write_auth_state()
        self.set_auth_state()
        self.write_pages([
            {"name": "a", "url": "http://fake/#/a"},
            {"name": "b", "url": "http://fake/#/b"},
        ])
        # open 后弹 alert（挡 addInitScript）；第 2 页 goto 后再弹；a 页 collect 被挡一次
        self.patch_state(open=False, nodes=NODES, alert_on_open=True,
                         alert_on_goto_urls=["#/b"], alert_on_collect_urls=["#/a"])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["summary"]["ok"], 2)
        self.assertEqual(data["summary"]["failed"], 0)
        self.assertEqual(data["errors"], [])
        for name in ("a", "b"):
            facts = self.read_json(self.root / ".aat/facts" / f"{name}.json")
            self.assertEqual(facts["page"], name)
            self.assertEqual(len(facts["anchors"]), 1)
            self.assertEqual(facts["anchors"][0]["name"], "查询")
            self.assertEqual(facts["browserSession"], "default")
            self.assertEqual(facts["driver"], "cli")
        sessions = [e for e in self.events(self.last_run_id) if e["event"] == "browser.session"]
        self.assertEqual(len(sessions), 1, "默认会话只记 1 条 browser.session")
        self.assertEqual(sessions[0]["browserSession"], "default")
        self.assertEqual([a["action"] for a in self.actions(self.last_run_id)],
                         ["state-apply", "collect", "shot", "state-apply", "collect", "shot"],
                         "不新增动作：每页仍是 state-apply → collect → shot")
        subs = self.subcommands()
        self.assertIn("dialog-dismiss", subs, "被 alert 挡时自动 dismiss")
        self.assertNotIn("close", subs, "批量 keep-open")
        self.assert_no_secret(*AUTH_SECRETS, texts=(out, err))

    def test_batch_alert_persisting_still_fails_page_with_env_cli_failed(self):
        """弹窗持续挡 collect（retry 也挡）→ 该页 env.cli-failed、其余页继续、exit 3、不覆盖旧 facts。"""
        self.write_auth_state()
        self.set_auth_state()
        self.write_pages([
            {"name": "a", "url": "http://fake/#/a"},
            {"name": "b", "url": "http://fake/#/b"},
        ])
        old_a = {"schemaVersion": 1, "page": "a", "anchors": [{"id": "old-anchor"}],
                 "stats": {"nodes": 1, "anchors": 1}, "marker": "keep"}
        self.write_json(self.root / ".aat/facts/a.json", old_a)
        self.patch_state(open=False, nodes=NODES, sticky_collect_urls=["#/a"])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 3, err)
        data = json.loads(out)
        self.assertEqual([p["status"] for p in data["pages"]], ["failed", "ok"])
        self.assertEqual(data["summary"]["ok"], 1)
        self.assertEqual(data["summary"]["failed"], 1)
        self.assertEqual(data["pages"][0]["error"]["code"], "env.cli-failed")
        self.assertEqual(self.read_json(self.root / ".aat/facts/a.json"), old_a,
                         "失败页不写/不覆盖旧 facts")
        self.assertEqual(self.read_json(self.root / ".aat/facts/b.json")["page"], "b")
        self.assertIn("dialog-dismiss", self.subcommands())
        self.assert_no_secret(*AUTH_SECRETS, texts=(out, err))


class OnlyTextFilterTest(FakeCliBase):
    """O2：--only-text / 页面 targets 过滤（语义/字段/无匹配/ID/安全/批量）。"""

    def write_pages(self, rows, name="pages.json"):
        (self.root / name).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return name

    def test_single_url_only_text_keeps_ids_order_gaps_and_additive_fields(self):
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--name", "f",
                                   "--only-text", " 查询 , 新增， 不存在 ", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([a["id"] for a in data["anchors"]], ["anchor-f-1", "anchor-f-3"])
        self.assertEqual(data["stats"], {"nodes": 3, "anchors": 2})
        self.assertEqual(data["filter"], {"targets": ["查询", "新增", "不存在"],
                                          "before": 3, "kept": 2, "dropped": 1, "source": "cli"})
        self.assertNotIn("warnings", data)
        facts = self.read_json(self.root / ".aat/facts/f.json")
        self.assertEqual(facts["filter"], data["filter"])
        self.assertNotIn("warnings", facts)
        self.assertIn("过滤：保留 2 / 过滤前 3 / 丢弃 1（来源 cli）", self.invoke(
            "recon", "--url", "http://fake/#/home", "--name", "f2", "--only-text", "查询,新增")[1])
        logs_text = "\n".join(p.read_text(encoding="utf-8") for p in (self.root / ".aat/logs").glob("*.jsonl"))
        self.assertNotIn("查询", logs_text, "--only-text 值不进 audit/log")
        self.assertNotIn("新增", logs_text)
        start = next(e for e in self.events(self.last_run_id) if e["event"] == "command.start")
        argv = start["argv"]
        idx = argv.index("--only-text")
        self.assertEqual(argv[idx + 1], "***")

    def test_only_text_no_match_writes_zero_anchors_warning_and_no_retry(self):
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--name", "none",
                                   "--only-text", "不存在", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["anchors"], [])
        self.assertEqual(data["stats"], {"nodes": 3, "anchors": 0})
        self.assertEqual(data["filter"], {"targets": ["不存在"], "before": 3, "kept": 0,
                                          "dropped": 3, "source": "cli"})
        self.assertEqual(data["warnings"], ["filter-no-match"])
        self.assertIn("filter-no-match", err)
        # 不触发 0 节点重试：本次调用 collect 只一次（在第二次文本调用之前统计）
        collect_calls = sum(1 for js in self.run_code_texts() if "querySelectorAll" in js)
        self.assertEqual(collect_calls, 1, "过滤后 0 锚点不得重新走 0 节点重试")
        self.assertIn("警告：filter-no-match", self.invoke(
            "recon", "--url", "http://fake/#/home", "--name", "none2", "--only-text", "不存在")[1])
        facts = self.read_json(self.root / ".aat/facts/none.json")
        self.assertEqual(facts["anchors"], [])
        self.assertEqual(facts["warnings"], ["filter-no-match"])

    def test_filter_over_ten_warns_not_truncates(self):
        nodes = [{"tag": "button", "role": "button", "text": f"按钮{i}", "visible": True}
                 for i in range(1, 12)]
        self.patch_state(open=False, nodes=nodes)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/many", "--name", "many",
                                   "--only-text", "按钮", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(len(data["anchors"]), 11)
        self.assertEqual(data["stats"]["anchors"], 11)
        self.assertEqual(data["warnings"], ["filter-over-target"])
        self.assertIn("filter-over-target", err)
        self.assertIn("filter-over-target", self.invoke(
            "recon", "--url", "http://fake/#/many", "--name", "many2", "--only-text", "按钮")[1])

    def test_only_text_normalization_casefold_cjk_whitespace_and_40char(self):
        nodes = [
            {"tag": "button", "role": "button", "text": "Search Page", "visible": True},
            {"tag": "button", "role": "button", "text": "派工  人员", "visible": True},
            {"tag": "heading", "role": "heading", "text": "A" * 45 + "尾", "visible": True},
        ]
        self.patch_state(open=False, nodes=nodes)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/n", "--name", "n",
                                   "--only-text", " search page ，派工 人员 ", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([a["name"] for a in data["anchors"]], ["Search Page", "派工 人员"])
        self.assertEqual(len(data["anchors"][1]["name"]), 5, "空白归一为单空格（派工 人员 = 5 字符）")
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/n", "--name", "n2",
                                   "--only-text", "尾", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["anchors"], [], "40 字截断后的 name 不含第 41 字，不应匹配")
        self.assertEqual(data["warnings"], ["filter-no-match"])

    def test_page_targets_source_override_not_union_and_skipped_ignored(self):
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.write_pages([
            {"name": "p1", "url": "http://fake/#/p1", "targets": ["查询"]},
            {"name": "p2", "url": "http://fake/#/p2", "targets": ["新增"]},
            {"name": "p3", "url": "http://fake/#/p3"},
            {"name": "skip", "url": "http://fake/#/skip", "targets": ["查询"], "needsRecon": False},
        ])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        by = {p["page"]: p for p in data["pages"]}
        self.assertEqual(by["p1"]["filter"]["source"], "page")
        self.assertEqual(by["p1"]["filter"]["targets"], ["查询"])
        self.assertEqual(by["p1"]["anchors"], 1)
        self.assertEqual(by["p2"]["filter"]["targets"], ["新增"])
        self.assertEqual(by["p2"]["anchors"], 1)
        self.assertNotIn("filter", by["p3"])
        self.assertEqual(by["p3"]["anchors"], 3)
        self.assertNotIn("filter", by["skip"])
        self.assertNotIn("warnings", by["skip"])
        # CLI 显式覆盖页面 targets（不并集）；source=cli
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json",
                                   "--only-text", "其他", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        by = {p["page"]: p for p in data["pages"]}
        self.assertEqual(by["p1"]["filter"], {"targets": ["其他"], "before": 3, "kept": 1,
                                              "dropped": 2, "source": "cli"})
        self.assertEqual(by["p2"]["filter"]["source"], "cli")
        self.assertEqual(by["p2"]["filter"]["targets"], ["其他"])
        self.assertEqual(by["p3"]["filter"]["source"], "cli")
        self.assertEqual(by["skip"]["status"], "skipped")

    def test_batch_filter_zero_match_and_summary_and_render(self):
        self.patch_state(open=False, nodes=FILTER_NODES)
        self.write_pages([
            {"name": "a", "url": "http://fake/#/a", "targets": ["查询"]},
            {"name": "b", "url": "http://fake/#/b", "targets": ["没有"]},
        ])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["summary"], {"total": 2, "ok": 2, "failed": 0, "skipped": 0,
                                           "anchors": 1, "warnings": 1})
        b = [p for p in data["pages"] if p["page"] == "b"][0]
        self.assertEqual(b["anchors"], 0)
        self.assertEqual(b["warnings"], ["filter-no-match"])
        self.assertEqual(self.read_json(self.root / ".aat/facts/b.json")["anchors"], [])
        text = self.invoke("recon", "--from-pages", "pages.json")[1]
        self.assertIn("过滤警告：1 条", text)
        self.assertIn("warning: b filter-no-match", text)

    def test_targets_redacted_and_only_text_cli_redaction(self):
        nodes = [{"tag": "button", "role": "button", "text": "查询", "visible": True}]
        self.patch_state(open=False, nodes=nodes)
        raw_target = "https://alice:secret@h/x?token=TOK"
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--name", "sec",
                                   "--only-text", raw_target + ", 查询", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["filter"]["targets"], ["https://h/x?token=***", "查询"])
        facts_text = (self.root / ".aat/facts/sec.json").read_text(encoding="utf-8")
        logs_text = "\n".join(p.read_text(encoding="utf-8") for p in (self.root / ".aat/logs").glob("*.jsonl"))
        for text in (out, err, facts_text, logs_text):
            for bad in ("alice", "secret", "TOK"):
                self.assertNotIn(bad, text)
        self.assertNotIn(raw_target, logs_text)
        # 页面 targets 也脱敏入库、不进入 argv
        self.write_pages([{"name": "p", "url": "http://fake/#/p", "targets": [raw_target]}])
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["pages"][0]["filter"]["targets"], ["https://h/x?token=***"])
        logs_text = "\n".join(p.read_text(encoding="utf-8") for p in (self.root / ".aat/logs").glob("*.jsonl"))
        for bad in ("alice", "secret", "TOK"):
            self.assertNotIn(bad, logs_text + out + err)

    def test_only_text_empty_usage_and_targets_unknown(self):
        self.patch_state(open=False, nodes=FILTER_NODES)
        for val in ("", "   ", ",", "，, ", " , ，"):
            with self.subTest(val=val):
                rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--only-text", val,
                                           "--json", "--no-log")
                self.assertEqual(rc, 2, err)
                self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--only-text", "--json")
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--targets", "查询", "--no-log")
        self.assertEqual(rc, 2)
        self.assertIn("usage.unknown-flag", err)
        self.assertIn("--targets", err)

    def test_filtered_facts_consumed_by_plan_and_old_plan_anchor_unknown(self):
        from aatpy.core.facts import load_facts
        from aatpy.core.plan import lint
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--name", "idx",
                                   "--only-text", "查询", "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        facts = load_facts(self.root)
        anchors = [a for f in facts for a in f["anchors"]]
        self.assertEqual([a["id"] for a in anchors], ["anchor-idx-1"], "过滤后只保留目标锚点")
        base = {"schemaVersion": 1, "feature": "演示", "notCovered": [{"what": "x", "reason": "y"}]}
        kept_plan = {**base, "cases": [{"id": "CASE-01", "title": "t", "priority": "P0",
                                        "category": "render",
                                        "steps": [{"action": "click", "anchorId": "anchor-idx-1"}],
                                        "assert": {"type": "visible", "anchorId": "anchor-idx-1"}}]}
        self.assertFalse([v for v in lint(kept_plan, facts) if v["rule"] == "anchor.unknown"])
        dropped_plan = {**base, "cases": [{"id": "CASE-01", "title": "t", "priority": "P0",
                                           "category": "render",
                                           "steps": [{"action": "click", "anchorId": "anchor-idx-2"}],
                                           "assert": {"type": "visible", "anchorId": "anchor-idx-2"}}]}
        rules = {v["rule"] for v in lint(dropped_plan, facts)}
        self.assertIn("anchor.unknown", rules, "被过滤锚点的旧 plan 引用应报 anchor.unknown")


class FactsFreshnessFieldsTest(FakeCliBase):
    """#168 B：recon 各写入口产出的 facts 带 collectedAt + anchorDigest（同 anchor_digest 算法）。"""

    def assert_collected_at(self, value):
        from datetime import datetime
        self.assertRegex(value, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")
        self.assertIsNotNone(datetime.fromisoformat(value).tzinfo)

    def test_recon_facts_have_collected_at_and_anchor_digest(self):
        from aatpy.core.anchors import anchor_digest
        self.patch_state(open=False, nodes=NODES)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--name", "fresh", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        facts = self.read_json(self.root / ".aat/facts/fresh.json")
        for doc in (data, facts):
            self.assert_collected_at(doc["collectedAt"])
            self.assertEqual(doc["anchorDigest"], anchor_digest(doc["anchors"]))
            self.assertEqual(doc["anchorDigest"], anchor_digest(doc["anchors"]))
        # 既有字段原样
        for key in ("schemaVersion", "page", "url", "title", "screenshot", "driver", "runId",
                    "browserSessionId", "browserSession", "anchors", "stats"):
            self.assertIn(key, facts)
        self.assertEqual(facts["runId"], self.last_run_id)
        self.assertEqual(facts["stats"], {"nodes": 1, "anchors": 1})
        self.assertEqual(facts["driver"], "cli")

    def test_recon_no_log_still_writes_freshness_fields(self):
        from aatpy.core.anchors import anchor_digest
        self.patch_state(open=False, nodes=NODES)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--name", "nolog",
                                   "--json", "--no-log")
        self.assertEqual(rc, 0, err)
        facts = self.read_json(self.root / ".aat/facts/nolog.json")
        self.assertIsNone(facts["runId"])
        self.assert_collected_at(facts["collectedAt"])
        self.assertEqual(facts["anchorDigest"], anchor_digest(facts["anchors"]))

    def test_batch_recon_facts_have_collected_at_and_anchor_digest(self):
        from aatpy.core.anchors import anchor_digest
        (self.root / "pages.json").write_text(json.dumps([
            {"name": "home", "url": "http://fake/#/home"},
            {"url": "http://fake/#/order/list"},
        ]), encoding="utf-8")
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--from-pages", "pages.json", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(set(data), {"pages", "summary", "errors"})
        for p in data["pages"]:
            self.assertEqual(set(p), {"page", "url", "status", "path", "anchors", "stats"},
                             "批量 pages[] 条目形状不变（不带新字段）")
            facts = self.read_json(self.root / p["path"])
            self.assert_collected_at(facts["collectedAt"])
            self.assertEqual(facts["anchorDigest"], anchor_digest(facts["anchors"]))
            self.assertEqual(len(facts["anchors"]), p["anchors"])


    def test_filtered_facts_anchor_digest_uses_kept_anchors(self):
        import hashlib
        from aatpy.core.anchors import anchor_digest
        self.patch_state(open=False, nodes=FILTER_NODES)
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--name", "fkeep",
                                   "--only-text", "查询", "--json")
        self.assertEqual(rc, 0, err)
        facts = self.read_json(self.root / ".aat/facts/fkeep.json")
        self.assertEqual([a["id"] for a in facts["anchors"]], ["anchor-fkeep-1"])
        self.assertEqual(facts["anchorDigest"], anchor_digest(facts["anchors"]))
        self.assertEqual(facts["stats"]["anchors"], 1)
        # 0 锚点（filter-no-match）：仍写两字段；digest == anchor_digest([])
        rc, out, err = self.invoke("recon", "--url", "http://fake/#/home", "--name", "fnone",
                                   "--only-text", "不存在", "--json")
        self.assertEqual(rc, 0, err)
        facts = self.read_json(self.root / ".aat/facts/fnone.json")
        self.assertEqual(facts["anchors"], [])
        self.assertEqual(facts["anchorDigest"], anchor_digest([]))
        self.assertEqual(facts["anchorDigest"], "sha256:" + hashlib.sha256(b"{}").hexdigest())
        self.assert_collected_at(facts["collectedAt"])


ARIA_ON_CFG = {"enabled": True, "presets": ["gwt"]}
ARIA_PATCHED_NODES = [{
    "tag": "div", "role": "button", "text": "查询", "visible": True,
    "ariaPatched": True, "rect": {"x": 1, "y": 2, "w": 3, "h": 4},
}]
ARIA_CLI_JS_RE = re.compile(r"addInitScript\(\{ content: (.*) \}\); return true; \}", re.S)


def _aria_cli_rows(case):
    rows = []
    by_file = {record["filename"]: record["js"] for record in case.run_code_records()
               if record.get("filename")}
    for i, argv in enumerate(case.calls()):
        rest = argv[1:] if argv and argv[0].startswith("-s=") else argv
        if rest and rest[0] == "run-code" and len(rest) > 1 and rest[1].startswith("--filename="):
            # Windows：JS 在临时文件里（argv 只有路径）；用 fake CLI 读到的内容还原
            rest = list(rest)
            rest[1] = by_file.get(rest[1].split("=", 1)[1], rest[1])
        rows.append((i, rest[0] if rest else "", rest))
    return rows


def _aria_cli_calls(case):
    out = []
    for i, cmd, rest in _aria_cli_rows(case):
        if cmd == "run-code" and len(rest) > 1:
            m = ARIA_CLI_JS_RE.search(rest[1])
            if m:
                out.append((i, json.loads(m.group(1)), rest[1]))
    return out


class ReconAriaCliTest(ReconAuthBase):
    """V7/V8：CLI recon 的 ARIA 组合脚本注入、已有 page、auth 共存。"""

    def set_aria(self, enabled=True):
        self.set_browser_cfg("cli", aria={"enabled": enabled, "presets": ["gwt"]})

    def expected_aria(self):
        from aatpy.core.aria import aria_init_script
        from aatpy.core.config import load_config
        return aria_init_script(load_config(self.root))

    def test_recon_aria_cli_injects_combined_script_before_final_goto(self):
        self.set_aria()
        self.patch_state(nodes=ARIA_PATCHED_NODES)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "aria-page", "--json")
        self.assertEqual(rc, 0, err)
        calls = _aria_cli_calls(self)
        self.assertEqual(len(calls), 1)
        aria_idx, decoded, js = calls[0]
        self.assertEqual(decoded, self.expected_aria())
        self.assertLess(decoded.index("__aatAriaConfig"), decoded.index("__aatAriaPatchVersion"))
        self.assertIn("page.context().addInitScript({ content:", js)
        rows = _aria_cli_rows(self)
        gotos = [i for i, cmd, _ in rows if cmd == "goto"]
        self.assertTrue(gotos)
        self.assertGreater(max(gotos), aria_idx)
        collects = [i for i, cmd, rest in rows
                    if cmd == "run-code" and len(rest) > 1
                    and "JSON.stringify(await page.evaluate(" in rest[1]]
        self.assertTrue(collects)
        self.assertGreater(min(collects), max(gotos))
        opens = [i for i, cmd, _ in rows if cmd == "open"]
        self.assertTrue(opens and max(opens) < aria_idx)
        facts = self.read_json(self.root / ".aat/facts/aria-page.json")
        patched = [a for a in facts["anchors"] if a.get("semanticSource") == "patched"]
        self.assertTrue(patched)
        self.assertEqual(patched[0]["locator"],
                         "getByRole('button', { name: '查询', exact: true })")

    def test_recon_aria_cli_reuses_open_page_without_open(self):
        self.set_aria()
        self.patch_state(open=True, url=HOME_URL, nodes=ARIA_PATCHED_NODES)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "aria-open", "--json")
        self.assertEqual(rc, 0, err)
        rows = _aria_cli_rows(self)
        self.assertNotIn("open", [cmd for _, cmd, _ in rows])
        self.assertEqual([cmd for _, cmd, _ in rows].count("goto"), 2)
        aria = _aria_cli_calls(self)
        self.assertEqual(len(aria), 1)
        self.assertEqual(aria[0][1], self.expected_aria())
        gotos = [i for i, cmd, _ in rows if cmd == "goto"]
        self.assertGreater(max(gotos), aria[0][0])

    def test_recon_aria_cli_disabled_unchanged(self):
        self.set_aria(enabled=False)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "aria-off", "--json")
        self.assertEqual(rc, 0, err)
        self.assertFalse(any("addInitScript" in js for _, _, rest in _aria_cli_rows(self)
                             for js in rest[1:]))
        self.assertEqual(_aria_cli_calls(self), [])
        facts = self.read_json(self.root / ".aat/facts/aria-off.json")
        self.assertFalse(any("semanticSource" in a for a in facts["anchors"]))

    def test_recon_aria_cli_auth_state_registers_auth_then_aria_and_gotos(self):
        self.write_auth_state()
        self.set_browser_cfg("cli", aria=ARIA_ON_CFG)
        self.patch_state(nodes=ARIA_PATCHED_NODES)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "aria-auth",
                                   "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 0, err)
        rows = _aria_cli_rows(self)
        add_cookies = [i for i, cmd, rest in rows
                       if cmd == "run-code" and len(rest) > 1 and "addCookies" in rest[1]]
        auth_init = [i for i, cmd, rest in rows
                     if cmd == "run-code" and len(rest) > 1 and "const stores" in rest[1]]
        aria = _aria_cli_calls(self)
        self.assertEqual(len(add_cookies), 1)
        self.assertEqual(len(auth_init), 1)
        self.assertEqual(len(aria), 1)
        self.assertLess(add_cookies[0], auth_init[0])
        self.assertLess(auth_init[0], aria[0][0])
        gotos = [i for i, cmd, _ in rows if cmd == "goto"]
        self.assertTrue(gotos)
        self.assertGreater(max(gotos), aria[0][0])
        self.assertEqual(aria[0][1], self.expected_aria())
        actions = self.actions(self.last_run_id)
        self.assertEqual(actions[0]["action"], "state-apply")
        self.assertEqual((actions[0]["ok"], actions[0]["target"]), (True, AUTH_FILE))
        self.assertEqual(actions[0]["action"], "state-apply")
        facts = self.read_json(self.root / ".aat/facts/aria-auth.json")
        self.assertTrue(any(a.get("semanticSource") == "patched" for a in facts["anchors"]))

    def test_recon_aria_cli_auth_state_no_session_storage_still_injects(self):
        self.write_auth_state(doc={"cookies": AUTH_STATE["cookies"]})
        self.set_browser_cfg("cli", aria=ARIA_ON_CFG, auth_state=AUTH_FILE)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "aria-auth-nostore",
                                   "--json")
        self.assertEqual(rc, 0, err)
        rows = _aria_cli_rows(self)
        self.assertFalse(any("const stores" in rest[1] for _, cmd, rest in rows
                             if cmd == "run-code" and len(rest) > 1))
        aria = _aria_cli_calls(self)
        self.assertEqual(len(aria), 1)
        self.assertEqual(aria[0][1], self.expected_aria())
        gotos = [i for i, cmd, _ in rows if cmd == "goto"]
        self.assertTrue(gotos and max(gotos) > aria[0][0])

    def test_recon_aria_cli_auth_state_open_page_injects_and_gotos(self):
        self.write_auth_state()
        self.set_browser_cfg("cli", aria=ARIA_ON_CFG)
        self.patch_state(open=True, url=HOME_URL, nodes=ARIA_PATCHED_NODES)
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "aria-auth-open",
                                   "--auth-state", AUTH_FILE, "--json")
        self.assertEqual(rc, 0, err)
        rows = _aria_cli_rows(self)
        self.assertNotIn("open", [cmd for _, cmd, _ in rows])
        aria = _aria_cli_calls(self)
        self.assertEqual(len(aria), 1)
        gotos = [i for i, cmd, _ in rows if cmd == "goto"]
        self.assertGreater(max(gotos), aria[0][0])
        facts = self.read_json(self.root / ".aat/facts/aria-auth-open.json")
        self.assertTrue(any(a.get("semanticSource") == "patched" for a in facts["anchors"]))

    def test_recon_aria_invalid_config_fails_before_session_and_browser(self):
        cfg = self.read_json(self.root / ".aat" / "config.json")
        cfg.setdefault("browser", {})["aria"] = {"enabled": "yes"}
        self.write_json(self.root / ".aat" / "config.json", cfg)
        pages = self.root / "pages.json"
        self.write_json(pages, [{"url": HOME_URL, "name": "p1"}])
        cases = [
            ("single", ["recon", "--url", HOME_URL, "--name", "badaria", "--json"]),
            ("batch", ["recon", "--from-pages", "pages.json", "--json"]),
        ]
        for label, argv in cases:
            with self.subTest(label=label):
                rc, out, err = self.invoke(*argv)
                self.assertEqual(rc, 1, out + err)
                err_doc = json.loads(out)["error"]
                self.assertEqual(err_doc["code"], "content.config-bad")
                self.assertIn("browser.aria.enabled", err_doc["message"])
                self.assertEqual(self.calls(), [], "配置错误必须在任何 CLI/浏览器动作之前")
                evs = self.browser_events(self.last_run_id) if self.last_run_id else []
                self.assertNotIn("browser.session", [e.get("event") for e in evs])
                self.assertFalse((self.root / ".aat/facts/badaria.json").exists())




class AriaReconFailureTest(ReconAuthBase):
    """V10：注入失败沿用既有错误码/审计，不写/不覆盖 facts。"""

    def test_cli_aria_add_init_script_failure_no_facts_and_existing_code(self):
        self.set_browser_cfg("cli", aria=ARIA_ON_CFG)
        # fake_cli 的 querySelectorAll 分支先于 addInitScript 分支；组合脚本文本里有
        # querySelectorAll → 用该 URL 的 collect 失败开关让「aria add_init_script」那步失败。
        self.patch_state(fail_collect_urls=[DIRTY_URL])
        facts_path = self.root / ".aat" / "facts" / "aria-fail.json"
        self.write_json(facts_path, {"sentinel": "old-facts"})
        rc, out, err = self.invoke("recon", "--url", DIRTY_URL, "--name", "aria-fail", "--json")
        self.assertEqual(rc, 3, out + err)
        data = json.loads(out)["error"]
        self.assertEqual(data["code"], "env.cli-failed")
        self.assertEqual(self.read_json(facts_path), {"sentinel": "old-facts"})
        self.assertFalse((self.root / ".aat/facts/aria-fail.png").exists())
        actions = self.actions(self.last_run_id)
        self.assertEqual(len(actions), 1, "注入失败前不应先记成功审计")
        self.assertEqual(actions[-1]["action"], "open")
        self.assertEqual(actions[-1]["ok"], False)
        self.assertNotIn("alice", out + err)
        self.assertNotIn("TOK", out + err)




if __name__ == "__main__":
    unittest.main()


# ---------------- v0.9.18 / #184：do dialog 幂等 + --all + 文案 ----------------

class DoDialogTest(FakeCliBase):
    def test_no_dialog_is_ok_noop(self):
        self.patch_state(open=True, url=HOME_URL, no_dialog=True)
        rc, out, err = self.invoke("do", "dialog", "dismiss", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["action"], data["mode"], data["all"]), ("dialog", "dismiss", False))
        self.assertEqual((data["handled"], data["dismissed"], data["accepted"], data["truncated"]),
                         (0, False, False, False))
        action = self.actions(self.last_run_id)[0]
        self.assertEqual((action["action"], action["ok"], action["handled"]),
                         ("dialog-dismiss", True, 0))
        row = [r for r in self.explore_rows() if r.get("kind") == "dialog"][0]
        self.assertEqual((row["handled"], row["all"], row["truncated"]), (0, False, False))

    def test_no_dialog_render_message(self):
        self.patch_state(open=True, url=HOME_URL, no_dialog=True)
        rc, out, err = self.invoke("do", "dialog", "dismiss")
        self.assertEqual(rc, 0, err)
        self.assertIn("当前没有待处理的弹窗（无操作）", out)

    def test_single_dialog_handled(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "dialog", "accept", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["handled"], data["accepted"], data["dismissed"]),
                         (1, True, False))
        action = self.actions(self.last_run_id)[0]
        self.assertEqual((action["action"], action["handled"]), ("dialog-accept", 1))
        self.assertNotIn("dialogType", action)
        self.assertNotIn("dialogMessage", action)

    def test_all_drains_queue_into_one_aggregate(self):
        self.patch_state(open=True, url=HOME_URL, dialog_remaining=3)
        rc, out, err = self.invoke("do", "dialog", "dismiss", "--all", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["handled"], data["dismissed"], data["all"], data["truncated"]),
                         (3, True, True, False))
        self.assertEqual(self.state().get("dialog_count"), 3)
        actions = self.actions(self.last_run_id)
        self.assertEqual(len(actions), 1, "--all 一次命令只写一条 aggregate")
        self.assertEqual((actions[0]["action"], actions[0]["handled"]), ("dialog-dismiss", 3))
        row = [r for r in self.explore_rows() if r.get("kind") == "dialog"][0]
        self.assertEqual((row["handled"], row["all"], row["truncated"]), (3, True, False))

    def test_all_caps_at_20_and_warns(self):
        self.patch_state(open=True, url=HOME_URL, dialog_remaining=25)
        rc, out, err = self.invoke("do", "dialog", "dismiss", "--all", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["handled"], data["truncated"]), (20, True))
        self.assertIn("上限 20", err)
        self.assertEqual(self.state().get("dialog_count"), 20)

    def test_all_only_for_dialog(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "snapshot", "--all", "--json")
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        self.assertEqual(self.calls(), [])

    def test_true_dialog_error_still_do_failed(self):
        self.patch_state(open=True, url=HOME_URL, fail_dialog=True)
        rc, out, err = self.invoke("do", "dialog", "dismiss", "--json")
        self.assertEqual(rc, 3, err)
        self.assertEqual(json.loads(out)["error"]["code"], "env.do-failed")


class DoDialogDetailTest(FakeCliBase):
    def test_blocked_error_dialog_fields_in_audit_and_explore(self):
        self.patch_state(open=True, url=HOME_URL, dialog_open=True)
        rc, out, err = self.invoke("do", "click", "查询", "--json")
        self.assertEqual(rc, 3, err)
        action = self.actions(self.last_run_id)[0]
        self.assertEqual(action["ok"], False)
        self.assertEqual(action["dialogType"], "alert")
        self.assertIn("系统有新版本可用", action["dialogMessage"])
        self.assertTrue(len(action["dialogMessage"]) <= 300)
        errrow = [r for r in self.explore_rows() if r.get("kind") == "error"][-1]
        self.assertEqual(errrow["dialogType"], "alert")
        self.assertIn("系统有新版本可用", errrow["dialogMessage"])

    def test_dialog_fields_are_whitelisted(self):
        from aatpy.core.audit import ACTION_FIELDS
        for key in ("handled", "dialogType", "dialogMessage"):
            self.assertIn(key, ACTION_FIELDS)


class DoSelectorNthTest(FakeCliBase):
    def test_click_selector_js_and_data(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "click", "--selector", ".toolbar .search", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["selector"], ".toolbar .search")
        self.assertNotIn("text", data)
        js = self.state()["clicks"][-1]
        self.assertIn("page.locator(sel)", js)
        self.assertIn(".toolbar .search", js)
        self.assertNotIn("getByText", js)
        action = self.actions(self.last_run_id)[0]
        self.assertEqual(action["target"], ".toolbar .search")
        row = [r for r in self.explore_rows() if r.get("kind") == "click"][-1]
        self.assertEqual(row["selector"], ".toolbar .search")
        self.assertNotIn("text", row)

    def test_click_selector_nth_is_one_based(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "click", "--selector", ".x", "--nth", "2", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual((data["selector"], data["nth"]), (".x", 2))
        js = self.state()["clicks"][-1]
        from aatpy.core.targets import Target, render_do, with_nth
        self.assertIn(render_do(with_nth(Target(kind="css", value=".x"), 2), var="sel"), js)
        self.assertIn(".nth(1)", js)
        self.assertIn("const nth = 2", js)

    def test_click_text_nth_uses_exact_only(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "click", "查询", "--nth", "2", "--json")
        self.assertEqual(rc, 0, err)
        js = self.state()["clicks"][-1]
        self.assertIn("getByText(want, { exact: true })", js)
        self.assertIn("const nth = 2", js)
        from aatpy.core.targets import Target, render_do, with_nth
        self.assertIn(render_do(with_nth(Target(kind="text", value="查询", exact=True), 2),
                                var="want"), js)
        self.assertIn("getByText(want, { exact: true }).nth(1)", js)
        self.assertNotIn("getByText(want) ", js, "不回退 substring")
        self.assertEqual(json.loads(out)["nth"], 2)

    def test_fill_selector_positional_is_only_value(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "fill", "--selector", "#accidentNo", "905001",
                                   "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["selector"], "#accidentNo")
        self.assertNotIn("actual", data, "旧 fake 返回 1 时不写 actual")
        js = self.state()["fills"][-1]
        self.assertIn("page.locator(sel)", js)
        self.assertIn("#accidentNo", js)
        self.assertIn("905001", js)
        row = [r for r in self.explore_rows() if r.get("kind") == "fill"][-1]
        self.assertEqual((row["selector"], row["value"]), ("#accidentNo", "***"))
        action = self.actions(self.last_run_id)[0]
        self.assertEqual(action["target"], "#accidentNo")

    def test_fill_placeholder_nth(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "fill", "请输入", "值", "--nth", "2", "--json")
        self.assertEqual(rc, 0, err)
        js = self.state()["fills"][-1]
        self.assertIn("getByPlaceholder(label)", js)
        self.assertIn("const nth = 2", js)
        from aatpy.core.targets import Target, render_do, with_nth
        self.assertIn(render_do(with_nth(Target(kind="placeholder", value="请输入"), 2),
                                var="label"), js)
        self.assertIn("getByPlaceholder(label).nth(1)", js)

    def test_selector_and_text_are_mutually_exclusive(self):
        self.patch_state(open=True, url=HOME_URL)
        rc, out, err = self.invoke("do", "click", "--selector", ".x", "查询", "--json")
        self.assertEqual(rc, 2, err)
        self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        rc, out, err = self.invoke("do", "fill", "--selector", "#a", "v", "extra", "--json")
        self.assertEqual(rc, 2, err)
        self.assertEqual(self.calls(), [], "校验失败不调用 CLI")

    def test_nth_validation_and_scope(self):
        self.patch_state(open=True, url=HOME_URL)
        for bad in ("0", "-1", "abc", "1.5"):
            with self.subTest(bad=bad):
                rc, out, err = self.invoke("do", "click", "查询", "--nth", bad, "--json")
                self.assertEqual(rc, 2, err)
                self.assertEqual(json.loads(out)["error"]["code"], "usage.bad-value")
        rc, out, err = self.invoke("do", "click", "--selector", "", "--json")
        self.assertEqual(rc, 2, err)
        rc, out, err = self.invoke("do", "snapshot", "--selector", ".x", "--json")
        self.assertEqual(rc, 2, err)
        rc, out, err = self.invoke("do", "goto", "http://fake/#/x", "--nth", "2", "--json")
        self.assertEqual(rc, 2, err)
        self.assertEqual(self.calls(), [])

    def test_error_texts_present_in_generated_js(self):
        from aatpy.cli.commands.do import _click_selector_js, _click_nth_js
        js = _click_selector_js("#a", 2, 5000)
        self.assertIn("没找到匹配选择器的元素", js)
        self.assertIn("匹配选择器的元素只有", js)
        self.assertIn("--nth", js)
        self.assertIn("超出范围", js)
        self.assertIn("timeout: 5000", js)
        self.assertIn("匹配选择器的元素只有", _click_nth_js("x", 3, None))
        self.assertIn("do snapshot", _click_nth_js("x", 3, None))


class DoSnapshotFillTest(FakeCliBase):
    def test_snapshot_new_fields_and_href_redaction(self):
        self.patch_state(open=True, url=HOME_URL, nodes=[
            {"tag": "input", "text": "账号", "value": "v" * 120,
             "placeholder": "请输入账号", "id": "acc", "name": "accidentNo",
             "href": "https://alice:secret@site.example/x?token=TOK&phone=1",
             "role": "textbox", "disabled": True},
        ])
        rc, out, err = self.invoke("do", "snapshot", "--json")
        self.assertEqual(rc, 0, err)
        path = self.root / json.loads(out)["path"]
        nodes = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(nodes[0]["value"], "v" * 120)
        self.assertEqual(nodes[0]["id"], "acc")
        self.assertEqual(nodes[0]["name"], "accidentNo")
        self.assertEqual(nodes[0]["role"], "textbox")
        self.assertTrue(nodes[0]["disabled"])
        self.assertEqual(nodes[0]["href"],
                         "https://site.example/x?token=***&phone=1")

    def test_snapshot_js_has_seven_fields(self):
        from aatpy.cli.commands.do import _SNAPSHOT_JS
        for token in ("value:", "placeholder:", "id:", "name:", "href:", "role:", "disabled:"):
            self.assertIn(token, _SNAPSHOT_JS)
        self.assertIn("aria-disabled", _SNAPSHOT_JS)
        self.assertIn(".slice(0, 80)", _SNAPSHOT_JS)
        self.assertIn(".slice(0, 200)", _SNAPSHOT_JS)
        self.assertIn(".slice(0, 40)", _SNAPSHOT_JS)

    def test_fill_readback_actual_and_value_matched(self):
        self.patch_state(open=True, url=HOME_URL, fill_actual="905001")
        rc, out, err = self.invoke("do", "fill", "请输入", "905001", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["actual"], "905001")
        self.assertTrue(data["valueMatched"])
        self.assertNotIn("warnings", data)
        row = [r for r in self.explore_rows() if r.get("kind") == "fill"][-1]
        self.assertEqual(row["value"], "***")
        self.assertNotIn("actual", row)
        self.assertNotIn("actual", json.dumps(self.actions(self.last_run_id), ensure_ascii=False))

    def test_fill_mismatch_warns_without_echo(self):
        self.patch_state(open=True, url=HOME_URL, fill_actual="903000")
        rc, out, err = self.invoke("do", "fill", "请输入", "905001", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertFalse(data["valueMatched"])
        self.assertEqual(data["warnings"], ["fill-mismatch"])
        self.assertIn("warning:", err)
        self.assertNotIn("905001", err)
        self.assertNotIn("903000", err)
        self.assertIn("fill-mismatch", err)

    def test_fill_actual_capped_and_not_in_default_render(self):
        self.patch_state(open=True, url=HOME_URL, fill_actual="A" * 300)
        rc, out, err = self.invoke("do", "fill", "请输入", "A" * 300, "--json")
        self.assertEqual(len(json.loads(out)["actual"]), 200)
        rc, out, err = self.invoke("do", "fill", "请输入", "B" * 30, "--json")
        rc, out, err = self.invoke("do", "fill", "请输入", "B" * 30)
        self.assertNotIn("B" * 30, out, "默认 render 不回显 actual")


_WS_CLICK_NODE_MATRIX = r"""
import { createRequire } from 'node:module';
const require = createRequire(process.cwd() + '/package.json');
const { chromium } = require('playwright');
const CLICK_CLOSE = __CLICK_CLOSE__;
const CLICK_SPECIAL = __CLICK_SPECIAL__;
const clickClose = eval('(' + CLICK_CLOSE + ')');
const clickSpecial = eval('(' + CLICK_SPECIAL + ')');
let browser = null;
let skip = '';
try { browser = await chromium.launch({ headless: true, channel: 'chrome' }); }
catch (e1) {
  try { browser = await chromium.launch({ headless: true }); }
  catch (e2) { skip = String((e2 && e2.message) || e2).split('\n')[0]; }
}
if (skip) {
  console.log('SKIP: 浏览器无法启动（' + skip + '）');
} else {
  try {
    const page = await browser.newPage();
    const wrap = (body) => '<!doctype html><html><head><meta charset="utf-8"></head><body><script>window.__hits=[]</script>' + body + '</body></html>';
    const scenario = async (click, body) => {
      await page.setContent(wrap(body));
      let error = '';
      try { await click(page); } catch (e) { error = String((e && e.message) || e); }
      const hits = await page.evaluate(() => window.__hits || []);
      return { error, hits };
    };
    const out = {};
    out['ws-only'] = await scenario(clickClose,
      `<button onclick="window.__hits.push('ws')">关 闭</button>`);
    out['ws-padded'] = await scenario(clickClose,
      `<button onclick="window.__hits.push('padded')">
         关 闭
      </button>`);
    out['normal-wins'] = await scenario(clickClose,
      `<button onclick="window.__hits.push('normal')">关闭</button><button onclick="window.__hits.push('ws')">关 闭</button>`);
    out['ws-visible-preferred'] = await scenario(clickClose,
      `<button style="display:none" onclick="window.__hits.push('hidden')">关 闭</button><button onclick="window.__hits.push('visible')">关 闭</button>`);
    out['ws-multispace-newline'] = await scenario(clickClose,
      `<button onclick="window.__hits.push('multi')">关\n\n 闭</button>`);
    out['ws-special'] = await scenario(clickSpecial,
      `<button onclick="window.__hits.push('special')">[关 闭] (测试)</button>`);
    out['ws-negative-tail'] = await scenario(clickClose,
      `<button onclick="window.__hits.push('tail')">关 闭中</button>`);
    out['ws-negative-dash'] = await scenario(clickClose,
      `<button onclick="window.__hits.push('dash')">关-闭</button>`);
    console.log(JSON.stringify(out));
  } finally {
    await browser.close();
  }
}
"""


class DoClickWhitespaceBrowserTest(unittest.TestCase):
    """#193：真实 Chromium DOM 矩阵（缺 node / node_modules/playwright / Chrome → skip，CI 可接受）。"""

    _cache = None

    @classmethod
    def matrix(cls):
        if cls._cache is not None:
            return cls._cache
        root = Path(__file__).resolve().parents[1]
        if not shutil.which("node"):
            raise unittest.SkipTest("没有 node，跳过 do click 空白 DOM 矩阵（CI 可接受）")
        if not (root / "node_modules" / "playwright").exists():
            raise unittest.SkipTest("没有 node_modules/playwright，跳过 do click 空白 DOM 矩阵（CI 可接受）")
        from aatpy.cli.commands.do import _click_js
        script = (_WS_CLICK_NODE_MATRIX
                  .replace("__CLICK_CLOSE__", json.dumps(_click_js("关闭")))
                  .replace("__CLICK_SPECIAL__", json.dumps(_click_js("[关闭] (测试)"))))
        try:
            proc = subprocess.run(["node", "--input-type=module", "-e", script], cwd=str(root),
                                  capture_output=True, text=True, timeout=180)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise unittest.SkipTest(f"node 浏览器矩阵跑不起来（{e}），跳过")
        if proc.returncode != 0:
            raise AssertionError("do click 空白 DOM 矩阵失败：\n" + (proc.stderr or "")[-3000:])
        out = (proc.stdout or "").strip()
        if out.startswith("SKIP:"):
            raise unittest.SkipTest(out[5:].strip() or "浏览器不可启动")
        cls._cache = json.loads(out)
        return cls._cache

    def test_click_ignores_whitespace_between_chars(self):
        m = self.matrix()
        for key in ("ws-only", "ws-padded", "ws-visible-preferred", "ws-multispace-newline", "ws-special"):
            with self.subTest(key=key):
                self.assertEqual(m[key]["error"], "")
                self.assertEqual(len(m[key]["hits"]), 1)

    def test_old_exact_path_still_wins(self):
        m = self.matrix()
        self.assertEqual(m["normal-wins"]["error"], "")
        self.assertEqual(m["normal-wins"]["hits"], ["normal"])

    def test_anchored_fallback_does_not_click_partial_text(self):
        m = self.matrix()
        for key in ("ws-negative-tail", "ws-negative-dash"):
            with self.subTest(key=key):
                self.assertEqual(m[key]["hits"], [])
                self.assertIn("没找到可点的元素", m[key]["error"])


_OCCLUSION_NODE_MATRIX = r"""
import { createRequire } from 'node:module';
const require = createRequire(process.cwd() + '/package.json');
const { chromium } = require('playwright');
const CLICK_OVERLAY = __CLICK_OVERLAY__;
const CLICK_HIDDEN = __CLICK_HIDDEN__;
const CLICK_BOTTOM = __CLICK_BOTTOM__;
const CLICK_NORMAL = __CLICK_NORMAL__;
const CLICK_DISABLED = __CLICK_DISABLED__;
const CLICK_SHADOW = __CLICK_SHADOW__;
const CLICK_HOST = __CLICK_HOST__;
const CLICK_ANCHOR_HOST = __CLICK_ANCHOR_HOST__;
const FILL_OVERLAY = __FILL_OVERLAY__;
const FILL_NORMAL = __FILL_NORMAL__;
const clickOverlay = eval('(' + CLICK_OVERLAY + ')');
const clickHidden = eval('(' + CLICK_HIDDEN + ')');
const clickBottom = eval('(' + CLICK_BOTTOM + ')');
const clickNormal = eval('(' + CLICK_NORMAL + ')');
const clickDisabled = eval('(' + CLICK_DISABLED + ')');
const clickShadow = eval('(' + CLICK_SHADOW + ')');
const clickHost = eval('(' + CLICK_HOST + ')');
const clickAnchorHost = eval('(' + CLICK_ANCHOR_HOST + ')');
const fillOverlay = eval('(' + FILL_OVERLAY + ')');
const fillNormal = eval('(' + FILL_NORMAL + ')');
let browser = null;
let skip = '';
try { browser = await chromium.launch({ headless: true, channel: 'chrome' }); }
catch (e1) {
  try { browser = await chromium.launch({ headless: true }); }
  catch (e2) { skip = String((e2 && e2.message) || e2).split('\n')[0]; }
}
if (skip) {
  console.log('SKIP: 浏览器无法启动（' + skip + '）');
} else {
  try {
    const page = await browser.newPage();
    const wrap = (body) => '<!doctype html><html><head><meta charset="utf-8"></head><body><script>window.__hits=[]</script>' + body + '</body></html>';
    const scenario = async (fn, body) => {
      await page.setContent(wrap(body));
      const t0 = Date.now();
      let error = '';
      let result = null;
      try { result = await fn(page); } catch (e) { error = String((e && e.message) || e); }
      const durationMs = Date.now() - t0;
      const hits = await page.evaluate(() => window.__hits || []);
      return { error, durationMs, hits, result };
    };
    const out = {};
    out['click-overlay'] = await scenario(clickOverlay,
      `<div style="position:relative;width:240px;height:60px"><button id="target" onclick="window.__hits.push('target')">被遮按钮</button><div id="overlay" class="sweet-overlay mask" style="position:absolute;inset:0;background:rgba(0,0,0,.05)"></div></div>`);
    out['click-hidden'] = await scenario(clickHidden,
      `<button style="display:none" onclick="window.__hits.push('hidden')">隐形按钮</button>`);
    out['click-bottom'] = await scenario(clickBottom,
      `<div style="height:2400px"></div><button onclick="window.__hits.push('bottom')">底部按钮</button>`);
    out['click-normal'] = await scenario(clickNormal,
      `<button onclick="window.__hits.push('normal')">正常按钮</button>`);
    out['click-disabled'] = await scenario(clickDisabled,
      `<button disabled onclick="window.__hits.push('disabled')">禁用按钮</button>`);
    out['click-host'] = await scenario(clickHost,
      `<div id="host" style="width:200px;height:50px"></div><script>
        const hr = document.getElementById('host').attachShadow({mode: 'open'});
        const hb = document.createElement('button');
        hb.textContent = '宿主内按钮';
        hb.style.width = '100%'; hb.style.height = '100%';
        hb.onclick = () => window.__hits.push('hostbtn');
        hr.appendChild(hb);
      </script>`);
    out['click-anchor-host'] = await scenario(clickAnchorHost,
      `<div id="host" style="width:200px;height:50px"></div><script>
        const ar = document.getElementById('host').attachShadow({mode: 'open'});
        const aa = document.createElement('a');
        aa.href = 'https://example.com/x'; aa.style.display = 'block'; aa.style.width = '100%'; aa.style.height = '100%';
        const ab = document.createElement('button');
        ab.textContent = '链接按钮'; ab.style.width = '100%'; ab.style.height = '100%';
        ab.onclick = (e) => { e.preventDefault(); window.__hits.push('anchorhost'); };
        aa.appendChild(ab); ar.appendChild(aa);
      </script>`);
    out['click-shadow'] = await scenario(clickShadow,
      `<div id="host"></div><script>
        const sr = document.getElementById('host').attachShadow({mode: 'open'});
        const sb = document.createElement('button');
        sb.textContent = '影子按钮';
        sb.onclick = () => window.__hits.push('shadow');
        sr.appendChild(sb);
      </script>`);
    out['fill-overlay'] = await scenario(fillOverlay,
      `<div style="position:relative;width:260px;height:50px"><input id="i1" placeholder="请输入"><div id="foverlay" class="sweet-overlay form-mask" style="position:absolute;inset:0;background:rgba(0,0,0,.05)"></div></div>`);
    out['fill-disabled'] = await scenario(fillOverlay,
      `<input id="i1" placeholder="请输入" disabled>`);
    out['fill-normal'] = await scenario(fillNormal,
      `<input id="i1" placeholder="请输入">`);
    out['fill-animated'] = await scenario(fillOverlay,
      `<style>@keyframes aatmove { from { transform: translateX(0px) } to { transform: translateX(80px) } } input { animation: aatmove .4s linear infinite alternate; }</style><input id="i1" placeholder="请输入">`);
    console.log(JSON.stringify(out));
  } finally {
    await browser.close();
  }
}
"""


class DoOcclusionDiagBrowserTest(unittest.TestCase):
    """#187：真实 Chromium DOM 矩阵（缺 node / node_modules/playwright / Chrome → skip，CI 可接受）。"""

    _cache = None

    @classmethod
    def matrix(cls):
        if cls._cache is not None:
            return cls._cache
        root = Path(__file__).resolve().parents[1]
        if not shutil.which("node"):
            raise unittest.SkipTest("没有 node，跳过 #187 遮挡诊断 DOM 矩阵（CI 可接受）")
        if not (root / "node_modules" / "playwright").exists():
            raise unittest.SkipTest("没有 node_modules/playwright，跳过 #187 遮挡诊断 DOM 矩阵（CI 可接受）")
        from aatpy.cli.commands.do import _click_js, _click_selector_js, _fill_js
        script = (_OCCLUSION_NODE_MATRIX
                  .replace("__CLICK_OVERLAY__", json.dumps(_click_js("被遮按钮", 1500)))
                  .replace("__CLICK_HIDDEN__", json.dumps(_click_js("隐形按钮", 1500)))
                  .replace("__CLICK_BOTTOM__", json.dumps(_click_js("底部按钮")))
                  .replace("__CLICK_NORMAL__", json.dumps(_click_js("正常按钮")))
                  .replace("__CLICK_DISABLED__", json.dumps(_click_js("禁用按钮", 1500)))
                  .replace("__CLICK_SHADOW__", json.dumps(_click_js("影子按钮")))
                  .replace("__CLICK_HOST__", json.dumps(_click_selector_js("#host", None, 1500)))
                  .replace("__CLICK_ANCHOR_HOST__", json.dumps(_click_selector_js("#host", None, 1500)))
                  .replace("__FILL_OVERLAY__", json.dumps(_fill_js("请输入", "abc", 1500)))
                  .replace("__FILL_NORMAL__", json.dumps(_fill_js("请输入", "abc"))))
        try:
            proc = subprocess.run(["node", "--input-type=module", "-e", script], cwd=str(root),
                                  capture_output=True, text=True, timeout=180)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise unittest.SkipTest(f"node 浏览器矩阵跑不起来（{e}），跳过")
        if proc.returncode != 0:
            raise AssertionError("#187 遮挡诊断 DOM 矩阵失败：\n" + (proc.stderr or "")[-3000:])
        out = (proc.stdout or "").strip()
        if out.startswith("SKIP:"):
            raise unittest.SkipTest(out[5:].strip() or "浏览器不可启动")
        cls._cache = json.loads(out)
        return cls._cache

    @staticmethod
    def _diag(error):
        marker = "目标不可操作："
        if marker not in error:
            return None
        try:
            return json.loads(error[error.index(marker) + len(marker):])
        except json.JSONDecodeError:
            return None

    def test_overlay_click_gets_fast_blocked_diagnostic(self):
        m = self.matrix()["click-overlay"]
        self.assertIn("blockedBy", m["error"], m["error"][:800])
        self.assertLess(m["durationMs"], 3000)
        d = self._diag(m["error"])
        self.assertIsNotNone(d, m["error"][:500])
        self.assertEqual(d["blockedBy"]["tag"], "div")
        self.assertEqual(d["blockedBy"]["id"], "overlay")
        self.assertIn("sweet-overlay", d["blockedBy"]["className"])
        self.assertTrue(d["visible"])
        self.assertTrue(d["enabled"])
        self.assertTrue(d["stable"])
        self.assertTrue(d["inView"])
        self.assertEqual(d["matchCount"], 1)
        self.assertEqual(m["hits"], [])

    def test_hidden_click_reports_visible_false(self):
        m = self.matrix()["click-hidden"]
        self.assertLess(m["durationMs"], 3000)
        d = self._diag(m["error"])
        self.assertIsNotNone(d, m["error"][:500])
        self.assertFalse(d["visible"])
        self.assertEqual(m["hits"], [])

    def test_offscreen_element_scrolls_and_clicks(self):
        m = self.matrix()["click-bottom"]
        self.assertEqual(m["error"], "")
        self.assertEqual(m["hits"], ["bottom"])

    def test_normal_click_and_fill_still_work(self):
        m = self.matrix()
        self.assertEqual(m["click-normal"]["error"], "")
        self.assertEqual(m["click-normal"]["hits"], ["normal"])
        self.assertEqual(m["fill-normal"]["error"], "")
        self.assertEqual(m["fill-normal"]["result"]["actual"], "abc")

    def test_shadow_host_click_is_not_false_blocked(self):
        m = self.matrix()["click-host"]
        self.assertEqual(m["error"], "")
        self.assertEqual(m["hits"], ["hostbtn"])

    def test_anchor_inside_shadow_host_is_not_false_blocked(self):
        m = self.matrix()["click-anchor-host"]
        self.assertEqual(m["error"], "")
        self.assertEqual(m["hits"], ["anchorhost"])

    def test_shadow_dom_target_is_not_false_blocked(self):
        m = self.matrix()["click-shadow"]
        self.assertEqual(m["error"], "")
        self.assertEqual(m["hits"], ["shadow"])

    def test_animated_fill_does_not_fail_on_stable(self):
        m = self.matrix()["fill-animated"]
        self.assertEqual(m["error"], "")
        self.assertEqual(m["result"]["actual"], "abc")

    def test_overlay_does_not_block_fill(self):
        """fill 不要求 pointer events（Playwright fill 在遮罩下仍成功）——不能误报 blocked。"""
        m = self.matrix()["fill-overlay"]
        self.assertEqual(m["error"], "")
        self.assertEqual(m["result"]["actual"], "abc")

    def test_click_and_fill_disabled_get_fast_enabled_false_diagnostic(self):
        m = self.matrix()
        for key in ("click-disabled", "fill-disabled"):
            with self.subTest(key=key):
                self.assertLess(m[key]["durationMs"], 3000)
                d = self._diag(m[key]["error"])
                self.assertIsNotNone(d, m[key]["error"][:500])
                self.assertFalse(d["enabled"])
                self.assertGreaterEqual(d["matchCount"], 1)
                self.assertEqual(m[key]["hits"], [])


class ReconMatchCountTest(unittest.TestCase):
    """#194：recon facts anchor 的 additive matchCount（dedupe 前同 locator 候选数）。"""

    @staticmethod
    def _nodes(*texts):
        return [{"tag": "button", "text": t, "visible": True} for t in texts]

    def _anchors(self, nodes, only_targets=None):
        from aatpy.cli.commands.recon import _anchors_with_filter
        anchors, _meta, _warnings = _anchors_with_filter(nodes, "p", only_targets, None)
        return anchors

    def test_duplicate_locator_match_count(self):
        anchors = self._anchors(self._nodes("带入", "带入", "带入", "一键带入", "一键带入"))
        by = {a["name"]: a for a in anchors}
        self.assertEqual(len(anchors), 2)
        self.assertEqual(by["带入"]["matchCount"], 3)
        self.assertEqual(by["一键带入"]["matchCount"], 2)

    def test_single_locator_match_count_is_one(self):
        anchors = self._anchors(self._nodes("查询"))
        self.assertEqual(anchors[0]["matchCount"], 1)

    def test_only_text_filter_keeps_match_count(self):
        anchors = self._anchors(self._nodes("带入", "带入", "一键带入", "一键带入"), only_targets=["一键带入"])
        self.assertEqual([a["name"] for a in anchors], ["一键带入"])
        self.assertEqual(anchors[0]["matchCount"], 2)

    def test_anchor_digest_ignores_match_count(self):
        from aatpy.core.anchors import anchor_digest
        anchors = self._anchors(self._nodes("带入", "带入", "查询"))
        stripped = [{k: v for k, v in a.items() if k != "matchCount"} for a in anchors]
        self.assertEqual(anchor_digest(anchors), anchor_digest(stripped))


class ReconMatchCountE2ETest(FakeCliBase):
    """#194：fake CLI recon e2e —— facts.anchors[].matchCount 写出，anchorDigest 不变。"""

    def test_recon_facts_carry_match_count(self):
        self.patch_state(open=True, url=HOME_URL, nodes=[
            {"tag": "button", "text": "带入", "visible": True},
            {"tag": "button", "text": "带入", "visible": True},
            {"tag": "button", "text": "带入", "visible": True},
            {"tag": "button", "text": "一键带入", "visible": True},
            {"tag": "button", "text": "一键带入", "visible": True},
        ])
        rc, out, err = self.invoke("recon", "--url", HOME_URL, "--name", "dups", "--json")
        self.assertEqual(rc, 0, err)
        facts = self.read_json(self.root / ".aat" / "facts" / "dups.json")
        by = {a["name"]: a for a in facts["anchors"]}
        self.assertEqual(by["带入"]["matchCount"], 3)
        self.assertEqual(by["一键带入"]["matchCount"], 2)
        from aatpy.core.anchors import anchor_digest
        stripped = [{k: v for k, v in a.items() if k != "matchCount"} for a in facts["anchors"]]
        self.assertEqual(facts["anchorDigest"], anchor_digest(stripped))


REAL_CLI_DEFAULT = (Path(__file__).resolve().parents[1] / ".cache" / "node" / "node_modules"
                    / "@playwright" / "cli" / "playwright-cli.js")


def _real_chrome_available() -> bool:
    if sys.platform == "darwin":
        return Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome").is_file()
    return bool(shutil.which("google-chrome") or shutil.which("google-chrome-stable")
                or shutil.which("chromium"))


@unittest.skipUnless(os.environ.get("AAT_REAL_CHROME_SMOKE") == "1",
                     "真实 Chrome 冒烟为 opt-in：设置 AAT_REAL_CHROME_SMOKE=1（需 Chrome + @playwright/cli）")
class RealChromeReconSmokeTest(unittest.TestCase):
    """ATO-2026-029 R7/T14：真实 @playwright/cli + Chrome 的并行/鉴权/unchanged/失败隔离（opt-in）。

    CI 默认 skip；本机运行（输出须为 `Ran 2 tests … OK`，skipped=0；若 skipped=2 说明环境不满足）：
      AAT_REAL_CHROME_SMOKE=1 \
      AAT_REAL_CLI="$PWD/.cache/node/node_modules/@playwright/cli/playwright-cli.js" \
      PATH="$HOME/.nvm/versions/node/v20.20.2/bin:$PATH" \
        python3 -m unittest -v tests-py.test_browser_commands.RealChromeReconSmokeTest
    （AAT_REAL_CLI 省略时用仓库根 `.cache/node/.../playwright-cli.js`；worktree 无 .cache 时须显式给）
    """

    HANG_SECONDS = 20

    def setUp(self):
        raw = os.environ.get("AAT_REAL_CLI") or ""
        self.cli_js = Path(raw) if raw else REAL_CLI_DEFAULT
        if not self.cli_js.is_file():
            self.skipTest("找不到 @playwright/cli（AAT_REAL_CLI 或 .cache/node/.../playwright-cli.js）")
        self.node = shutil.which("node")
        if not self.node:
            self.skipTest("找不到 node（真实 CLI 需要 Node >= 20）")
        try:
            ver = subprocess.run([self.node, "--version"], capture_output=True, text=True,
                                 timeout=10).stdout.strip()
            major = int(ver.lstrip("v").split(".")[0])
        except Exception:
            major = 0
            ver = "?"
        if major < 20:
            self.skipTest(f"node 版本过低：{ver}（需要 >=20）")
        if not _real_chrome_available():
            self.skipTest("找不到系统 Chrome/Chromium")
        # 真实 Chrome 在本机对 /var/folders/... 私有临时目录里的 profile/HOME 会 Target crashed；
        # 放 /tmp 下（POSIX 存在时）与手工真跑一致；Windows 用默认临时目录。
        self._tmp = tempfile.TemporaryDirectory(
            dir="/tmp" if Path("/tmp").is_dir() else None)
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / ".home"
        self.home.mkdir()
        self.env_patch = patch.dict(os.environ, {
            "HOME": str(self.home),
            "PWTEST_DAEMON_SESSION_DIR": str(self.root / ".pwdaemon"),
            "PLAYWRIGHT_BROWSERS_PATH": str(self.root / ".pwbrowsers"),
            "NO_UPDATE_NOTIFIER": "1",
        })
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        self.addCleanup(self._close_sessions)
        self.server = self._start_server()
        self.addCleanup(self._stop_server)
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.write_json(self.root / ".aat" / "config.json", {
            "baseUrl": self.base_url,
            "browser": {"driver": "cli", "channel": "chrome",
                        "cli": f'node "{self.cli_js}"', "timeout": 10},
            "runner": {"kind": "playwright-node"},
        })
        (self.root / ".playwright").mkdir()
        (self.root / ".playwright" / "cli.config.json").write_text(json.dumps({
            "browser": {"launchOptions": {
                "channel": "chrome", "headless": True, "chromiumSandbox": False,
                "args": ["--no-sandbox", "--disable-gpu"]}}}, indent=2), encoding="utf-8")
        self.write_json(self.root / "auth.json", self._auth_doc("LSVAL"))
        self.write_pages([
            {"name": "page1", "url": f"{self.base_url}/page1.html"},
            {"name": "page2", "url": f"{self.base_url}/page2.html"},
            {"name": "page3", "url": f"{self.base_url}/page3.html"},
        ])

    @staticmethod
    def write_json(path, doc):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def write_pages(self, rows, name="pages.json"):
        self.write_json(self.root / name, {"pages": rows})

    @staticmethod
    def _jwt(exp):
        import base64
        def seg(obj):
            return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")
        return f"{seg({'alg': 'none'})}.{seg({'exp': exp})}.sig"

    def _auth_doc(self, ls, token=None):
        local = [{"name": "aat_ls", "value": ls}]
        if token is not None:
            local.append({"name": "aat_tok", "value": token})
        return {"cookies": [], "origins": [{
            "origin": self.base_url, "localStorage": local,
            "sessionStorage": [{"name": "aat_ss", "value": "SSVAL"}]}]}

    def _start_server(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path == "/hang":
                    time.sleep(outer.HANG_SECONDS)
                    try:
                        body = b"<html><body>late</body></html>"
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    except Exception:
                        pass
                    return
                m = re.fullmatch(r"/page(\d+)\.html", path)
                if not m:
                    self.send_response(404)
                    self.end_headers()
                    self.wfile.write(b"not found")
                    return
                n = m.group(1)
                body = (
                    "<!doctype html><html><head><meta charset='utf-8'>"
                    f"<title>Real Page {n}</title></head><body>"
                    "<nav><a href='/page1.html'>p1</a><a href='/page2.html'>p2</a>"
                    "<a href='/page3.html'>p3</a></nav>"
                    f"<h1>Real Page {n}</h1><table><tr><td>data</td></tr></table>"
                    "<button id='auth'>auth:none</button>"
                    "<script>document.getElementById('auth').textContent="
                    "'LS:'+(localStorage.getItem('aat_ls')||'')+' SS:'+(sessionStorage.getItem('aat_ss')||'');"
                    "</script></body></html>").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def _stop_server(self):
        try:
            self.server.shutdown()
            self.server.server_close()
        except Exception:
            pass

    def _close_sessions(self):
        try:
            subprocess.run([self.node, str(self.cli_js), "close-all"], cwd=str(self.root),
                           capture_output=True, text=True, timeout=30)
        except Exception:
            pass

    def _log_files(self):
        log_dir = self.root / ".aat" / "logs"
        return sorted(log_dir.glob("*.jsonl")) if log_dir.is_dir() else []

    def _invoke(self, *args):
        before = set(self._log_files())
        rc, out, err = run_cli([*args, "--cwd", str(self.root)])
        new = set(self._log_files()) - before
        self.last_run_id = next(iter(new)).stem if new else None
        return rc, out, err

    def _events(self, run_id):
        path = self.root / ".aat" / "logs" / f"{run_id}.jsonl"
        return [json.loads(line) for line in
                path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _facts(self, name):
        return read_json(self.root / ".aat" / "facts" / f"{name}.json")

    def _fact_auth_names(self, name):
        return [a.get("name") or "" for a in self._facts(name).get("anchors") or []]

    def test_real_workers_two_auth_unchanged_and_auth_expiry(self):
        rc, out, err = self._invoke("recon", "--from-pages", "pages.json", "--workers", "2",
                                    "--auth-state", "auth.json", "--json")
        self.assertEqual(rc, 0, out + err)
        data = json.loads(out)
        self.assertEqual([p["status"] for p in data["pages"]], ["ok", "ok", "ok"], out + err)
        for name in ("page1", "page2", "page3"):
            # 逐页真实内容（标题来自真实页面）——不是只看 aatpy 自己写的标签
            self.assertEqual(self._facts(name)["title"], f"Real Page {name[-1]}",
                             f"{name} 的标题必须来自真实页面")
            names = self._fact_auth_names(name)
            self.assertTrue(any("LS:LSVAL SS:SSVAL" in n for n in names),
                            f"{name} 未带 auth 值：{names}")
        sessions = {self._facts(n)["browserSession"] for n in ("page1", "page2", "page3")}
        self.assertEqual(sessions, {"default", "default-aat-w2"},
                         "两个真实 worker 使用独立命名会话")
        # 真实 CLI（@playwright/cli）daemon 侧确有两条独立 session 记录（不只是 aatpy 标签）
        daemon_files = sorted((self.root / ".pwdaemon").rglob("*.session"))
        daemon_names = {p.stem for p in daemon_files}
        self.assertTrue({"default", "default-aat-w2"} <= daemon_names,
                        f"真实 CLI 未创建两个独立会话文件：{sorted(daemon_names)}")
        for path in daemon_files:
            info = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(info.get("name", path.stem), path.stem)
        actions = [e for e in self._events(self.last_run_id)
                   if e.get("event") == "browser.action"]
        collects = {}
        for action in actions:
            if action.get("action") == "collect":
                collects.setdefault(action["browserSession"], []).append(action["target"])
        self.assertEqual(collects["default"],
                         [f"{self.base_url}/page1.html", f"{self.base_url}/page3.html"])
        self.assertEqual(collects["default-aat-w2"], [f"{self.base_url}/page2.html"])
        events = self._events(self.last_run_id)
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))
        # 项目清单第二次运行：相同 auth → 全 unchanged，不启浏览器 / 无 browser.session
        rc, out, err = self._invoke("recon", "--from-pages", ".aat/pages.json", "--workers", "2",
                                    "--auth-state", "auth.json", "--json")
        self.assertEqual(rc, 0, out + err)
        data = json.loads(out)
        self.assertEqual([p["reason"] for p in data["pages"]], ["unchanged"] * 3, out)
        self.assertEqual([e["event"] for e in self._events(self.last_run_id)],
                         ["command.start", "command.end"],
                         "真实 unchanged 全跳过：无 browser.session / 无页面动作")
        # auth 内容变化 → 必须重探并读到新值
        self.write_json(self.root / "auth.json", self._auth_doc("LSVAL2"))
        rc, out, err = self._invoke("recon", "--from-pages", ".aat/pages.json", "--workers", "2",
                                    "--auth-state", "auth.json", "--json")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([p["status"] for p in json.loads(out)["pages"]], ["ok"] * 3,
                         "auth 内容变化必须重探")
        for name in ("page1", "page2", "page3"):
            names = self._fact_auth_names(name)
            self.assertTrue(any("LS:LSVAL2 SS:SSVAL" in n for n in names),
                            f"{name} 未读到新 auth：{names}")
        # 过期 JWT → 永不复用（每次重探）
        token = self._jwt(int(time.time()) - 60)
        self.write_json(self.root / "auth.json", self._auth_doc("LSVAL3", token))
        rc, out, err = self._invoke("recon", "--from-pages", ".aat/pages.json", "--workers", "2",
                                    "--auth-state", "auth.json", "--json")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([p["status"] for p in json.loads(out)["pages"]], ["ok"] * 3)
        rc, out, err = self._invoke("recon", "--from-pages", ".aat/pages.json", "--workers", "2",
                                    "--auth-state", "auth.json", "--json")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([p["status"] for p in json.loads(out)["pages"]], ["ok"] * 3,
                         "过期 auth 的 facts 不得复用")

    def test_real_failure_isolation_with_hanging_page(self):
        self.write_pages([
            {"name": "good1", "url": f"{self.base_url}/page1.html"},
            {"name": "hang", "url": f"{self.base_url}/hang"},
            {"name": "good2", "url": f"{self.base_url}/page2.html"},
        ], name="fail-pages.json")
        rc, out, err = self._invoke("recon", "--from-pages", "fail-pages.json", "--workers", "2",
                                    "--json")
        self.assertEqual(rc, 3, out + err)
        data = json.loads(out)
        self.assertEqual([p["page"] for p in data["pages"]], ["good1", "hang", "good2"])
        self.assertEqual([p["status"] for p in data["pages"]], ["ok", "failed", "ok"], out)
        self.assertEqual([e["page"] for e in data["errors"]], ["hang"])
        self.assertEqual(data["pages"][1]["error"]["code"], "env.cli-timeout",
                         "挂起页必须按真实超时隔离（不是任意快速失败）")
        self.assertTrue((self.root / ".aat/facts/good1.json").is_file())
        self.assertTrue((self.root / ".aat/facts/good2.json").is_file())
        self.assertFalse((self.root / ".aat/facts/hang.json").exists())
        self.assertEqual(self._facts("good1")["browserSession"], "default")
        self.assertEqual(self._facts("good2")["browserSession"], "default")
        failed_actions = [e for e in self._events(self.last_run_id)
                          if e.get("event") == "browser.action" and e.get("ok") is False]
        self.assertEqual({a["browserSession"] for a in failed_actions}, {"default-aat-w2"})
        self.assertEqual(data["summary"]["ok"], 2)
        self.assertEqual(data["summary"]["failed"], 1)
