#!/usr/bin/env python3
"""测试用假 `@playwright/cli`：离线模拟 open/goto/close/dialog/run-code/screenshot/state-save。

- 每次调用是独立进程（和真 CLI 一样跨进程保持会话），状态放在 `AAT_FAKE_CLI_STATE` 指向的 JSON；
- 每次调用的 argv 追加到 `AAT_FAKE_CLI_ARGV`（JSONL），测试用它断言没有隐式 close / 参数正确；
- 所有行为都能用状态文件里的开关控制（`fail_dialog` / `login_on_fill` / `login_on_submit` / `captcha_present` 等）；
- 不联网、不启动浏览器、不依赖 Node。
"""
import json
import os
import re
import sys
import time
from pathlib import Path

PNG = b"\x89PNG\r\n\x1a\n"
_PATH_RE = re.compile(r'path["\']?\s*:\s*("(?:[^"\\]|\\.)*")')
# 真 CLI 原文（0.9.13 现场：站点「系统有新版本可用」alert 挡住 run-code）
ALERT_BLOCKED = ('run-code is blocked by an open "alert" dialog with message '
                 '"系统有新版本可用，点击确定刷新页面，获取最新功能和改进！"; '
                 'run dialog-accept or dialog-dismiss first.')


def _state_path() -> Path:
    raw = os.environ.get("AAT_FAKE_CLI_STATE")
    if not raw:
        print("AAT_FAKE_CLI_STATE not set", file=sys.stderr)
        raise SystemExit(2)
    return Path(raw)


def _load(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        doc = {}
    return doc if isinstance(doc, dict) else {}


def _save(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def _emit(value) -> None:
    # 真 CLI 把 run-code 的返回值打成 JSON 字符串；CliDriver 会再解一层
    print(json.dumps(json.dumps(value, ensure_ascii=False), ensure_ascii=False))


def _fail(message: str, code: int = 1):
    print(message, file=sys.stderr)
    raise SystemExit(code)


def _origin(url: str) -> str:
    m = re.match(r"^(https?://)([^/]+)", url or "")
    if not m:
        return "http://fake"
    scheme, netloc = m.groups()
    return scheme + netloc.rpartition("@")[2]   # 真实 storageState 的 origin 不含 userinfo


def _go_home(state: dict) -> None:
    state["url"] = state.get("home_url") or "http://fake/#/home"
    state["keys"] = int(state.get("logged_in_keys") or 2)
    state["pwd"] = 0
    state["logged_in"] = True


def _run_code(state: dict, js: str, state_path: Path | None = None) -> None:
    save_path = state_path or _state_path()
    if not state.get("open"):
        _fail("Error: browser is not open. Run open first.")
    if state.get("dialog_open"):
        # 与真 CLI 一致：弹窗只挡 run-code（open/goto/dialog-dismiss 不受影响）
        _fail(ALERT_BLOCKED)
    if state.get("fail_run_code"):
        _fail("Error: injected run-code failure")
    if "__aatFormProbe" in js:
        # 登录表单自动识别探测：测试用 fixture 放在 state["login_form"]（没配就空 → 识别不出）
        _emit(state.get("login_form") or {})
        return
    if "Object.keys(localStorage)" in js:
        _emit({"url": state.get("url", ""), "keys": int(state.get("keys") or 0),
               "pwd": int(state.get("pwd") or 0)})
        return
    if "Object.entries(sessionStorage)" in js:
        _emit({"origin": _origin(state.get("url") or ""),
               "session": [{"name": "token", "value": "fake-session-token"}]})
        return
    if "querySelectorAll" in js:
        url_now = str(state.get("url") or "")
        sticky = state.get("sticky_collect_urls") or []
        if any(u and u in url_now for u in sticky):
            _fail(ALERT_BLOCKED)      # 持续弹窗：dismiss 也清不掉 → 重试一次后仍失败
        alert_urls = state.get("alert_on_collect_urls") or []
        triggered = state.get("alert_collect_triggered") or []
        hit = next((u for u in alert_urls if u and u in url_now and u not in triggered), None)
        if hit is not None:
            triggered.append(hit)
            state["alert_collect_triggered"] = triggered
            state["dialog_open"] = True
            _save(save_path, state)
            _fail(ALERT_BLOCKED)      # 模拟弹窗挡 collect（每 URL 只触发一次）
        repeat = state.get("alert_collect_times")
        if isinstance(repeat, int) and repeat > 0:
            state["alert_collect_times"] = repeat - 1
            state["dialog_open"] = True
            _save(save_path, state)
            _fail(ALERT_BLOCKED)      # 模拟加载数据后连续/再次弹窗（每次 dismiss 后再弹）
        fail_urls = state.get("fail_collect_urls") or []
        if any(u and u in str(state.get("url") or "") for u in fail_urls):
            _fail("Error: injected collect failure on " + str(state.get("url") or ""))
        if state.get("fail_collect_echo"):
            _fail("Error: collect failed on " + str(state.get("url") or "") + " code=" + js)
        if state.get("collect_fail_message"):
            _fail(str(state["collect_fail_message"]))
        seq = state.get("nodes_sequence")
        if isinstance(seq, list) and seq:
            # 测试用：每次 collect 依次弹出一份 nodes（模拟慢首屏：第一次 0 节点，重试后才有）
            nodes = seq.pop(0)
            state["nodes_sequence"] = seq
            _save(save_path, state)
            _emit(nodes)
            return
        _emit(state.get("nodes") or [])
        return
    if "await page.url()" in js:
        if state.get("fail_current_url_echo"):
            _fail("Error: CLI failed on " + str(state.get("url") or "") + " while reading current URL")
        if state.get("current_url_fail_message"):
            _fail(str(state["current_url_fail_message"]))
        _emit(state.get("url", ""))
        return
    if "page.title()" in js:
        _emit(state.get("title", "假页面"))
        return
    if ".screenshot(" in js and "locator" in js:
        if not state.get("captcha_present", True):
            _emit(False)
            return
        m = _PATH_RE.search(js)
        if m:
            target = Path(json.loads(m.group(1)))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(PNG)
        _emit(True)
        return
    if ".fill(" in js:
        # 失败注入：回显 run-code 的 JS（模拟真实 CLI 把整段代码抄进 stderr，R1/R2 回归用）
        fail_fill = state.get("fail_fill")
        fail_contains = state.get("fail_fill_contains")
        if fail_fill or (fail_contains and fail_contains in js):
            _fail("Error: fill failed while evaluating code: " + js)
        state.setdefault("fills", []).append(js)
        if state.get("login_on_fill"):
            _go_home(state)
        if "fill_actual" in state:
            _emit({"filled": 0, "actual": state["fill_actual"]})
        else:
            _emit(1)
        return
    if ".click(" in js:
        fail_click = state.get("fail_click_contains")
        if fail_click and fail_click in js:
            _fail("Error: click failed while evaluating code: " + js)
        state.setdefault("clicks", []).append(js)
        if state.get("login_on_submit") or state.get("login_on_fill"):
            _go_home(state)
        _emit(1)
        return
    if "keyboard.press" in js:
        _emit(1)
        return
    if "addCookies" in js:
        # R4：state-apply 的 addCookies；可注入超时或“回显整个 JS”的失败
        if state.get("sleep_add_cookies"):
            time.sleep(float(state["sleep_add_cookies"]))
        if state.get("fail_add_cookies"):
            _fail("Error: addCookies failed while evaluating code: " + js)
        _emit(1)
        return
    if "addInitScript" in js:
        if state.get("sleep_add_init_script"):
            time.sleep(float(state["sleep_add_init_script"]))
        if state.get("fail_add_init_script"):
            _fail("Error: addInitScript failed while evaluating code: " + js)
        _emit(1)
        return
    if "page.reload()" in js:
        # #215 3b：同 URL goto 不触发导航时，apply_storage_state 显式 reload。
        # 测试可用 nodes_after_reload 模拟「initScript 执行后恢复成登录后的页面」。
        state["reload_count"] = int(state.get("reload_count") or 0) + 1
        if "nodes_after_reload" in state:
            state["nodes"] = state.pop("nodes_after_reload")
        _emit(True)
        return
    _emit(1)


def main(argv) -> int:
    raw_argv = list(argv)
    session = None
    # 真 CLI 会把 `-s=<name>` 插在子命令之前；假 CLI 同样接受并剥掉
    if argv and argv[0].startswith("-s="):
        session = argv[0][3:]
        argv = argv[1:]
    state_path = _state_path()
    if session and os.environ.get("AAT_FAKE_CLI_PER_SESSION"):
        # #238 C：并行测试用——每个 CLI 会话一份独立状态文件，模拟真实独立 page/session。
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", session)
        state_path = state_path.with_name(f"{state_path.stem}.{safe}{state_path.suffix}")
    state = _load(state_path)
    ledger = os.environ.get("AAT_FAKE_CLI_ARGV")
    if ledger:
        record = json.dumps({"argv": raw_argv, "session": session}, ensure_ascii=False)
        ledger_dir = os.environ.get("AAT_FAKE_CLI_LEDGER_DIR")
        if ledger_dir:
            # #238 C：并行 worker 多进程同时写；Windows 追加同一文件会交错损坏 JSON。
            # 测试可给 ledger 目录：每次调用写一个唯一文件，读取端按名字排序（时间序）。
            target_dir = Path(ledger_dir)
            target_dir.mkdir(parents=True, exist_ok=True)
            base = f"{time.time_ns():020d}-{os.getpid()}"
            target = target_dir / f"{base}.json"
            n = 0
            while True:
                try:
                    with open(target, "x", encoding="utf-8") as fh:
                        fh.write(record)
                    break
                except FileExistsError:
                    n += 1
                    target = target_dir / f"{base}-{n}.json"
        else:
            with open(ledger, "a", encoding="utf-8") as fh:
                fh.write(record + "\n")
    if not argv:
        _fail("fake-cli: missing subcommand", 2)
    cmd, rest = argv[0], argv[1:]

    if cmd == "--version":
        print("0.1.26-fake")
        return 0
    if cmd in ("-v", "-V"):
        print("0.1.26-fake")
        return 0

    if cmd == "open":
        url = next((a for a in rest if not a.startswith("-")), "")
        if state.get("fail_open"):
            _fail("Error: browser failed to launch")
        if state.get("fail_open_echo"):
            _fail("Error: open failed for " + url)
        if state.get("open_fail_message"):
            _fail(str(state["open_fail_message"]))
        state["open"] = True
        state["closed"] = False
        state["url"] = url
        state["open_count"] = int(state.get("open_count") or 0) + 1
        if state.get("alert_on_open"):
            state["dialog_open"] = True
        _save(state_path, state)
        print(f"opened {url}")
        return 0
    if cmd == "goto":
        if not state.get("open"):
            _fail("Error: browser is not open. Run open first.")
        url = next((a for a in rest if not a.startswith("-")), "")
        fail_urls = state.get("fail_goto_urls") or []
        if any(u and u in url for u in fail_urls):
            _fail("Error: injected goto failure for " + url)
        if state.get("fail_goto_echo"):
            _fail("Error: goto failed for " + url)
        if state.get("goto_fail_message"):
            _fail(str(state["goto_fail_message"]))
        state["url"] = url
        state["goto_count"] = int(state.get("goto_count") or 0) + 1
        alert_urls = state.get("alert_on_goto_urls") or []
        if any(u and u in url for u in alert_urls):
            state["dialog_open"] = True
        _save(state_path, state)
        print(f"navigated {url}")
        return 0
    if cmd == "close":
        state["open"] = False
        state["closed"] = True
        state["url"] = ""
        state["close_count"] = int(state.get("close_count") or 0) + 1
        _save(state_path, state)
        print("closed")
        return 0
    if cmd in ("dialog-dismiss", "dialog-accept"):
        if state.get("fail_dialog"):
            _fail("Error: injected dialog failure")
        if state.get("no_dialog"):
            _fail("Error: no dialog is open (requires an open dialog)")
        remaining = state.get("dialog_remaining")
        if isinstance(remaining, int):
            if remaining <= 0:
                _fail("Error: no dialog is open (requires an open dialog)")
            state["dialog_remaining"] = remaining - 1
        state["dialog"] = cmd
        state["dialog_count"] = int(state.get("dialog_count") or 0) + 1
        state["dialog_open"] = False
        _save(state_path, state)
        print(cmd)
        return 0
    if cmd == "run-code":
        js = rest[0] if rest else ""
        filename = None
        if js.startswith("--filename="):
            # 真 CLI：从文件读 run-code 的 JS（长 JS 走文件，避开 Windows 命令行上限）
            filename = js.split("=", 1)[1]
            try:
                js = Path(filename).read_text(encoding="utf-8")
            except OSError as e:
                _fail(f"Error: cannot read run-code filename: {e}", 2)
        runcode_log = os.environ.get("AAT_FAKE_CLI_RUNCODE")
        if runcode_log:
            # 测试用：argv 只留下 --filename= 路径时，断言仍要能看到 JS 内容。
            record = {"js": js}
            if filename:
                record["filename"] = filename
            with open(runcode_log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        _run_code(state, js, state_path)
        _save(state_path, state)
        return 0
    if cmd == "screenshot":
        path = next((a.split("=", 1)[1] for a in rest if a.startswith("--filename=")), "")
        if path:
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(PNG)
        print(f"saved {path}")
        return 0
    if cmd == "state-save":
        if not state.get("open"):
            _fail("Error: browser is not open. Run open first.")
        path = next((a for a in rest if not a.startswith("-")), "")
        if not path:
            _fail("state-save: missing path", 2)
        origin = _origin(state.get("url") or state.get("home_url") or "http://fake")
        doc = {
            "cookies": [{"name": "sid", "value": "fake-cookie", "domain": "fake", "path": "/"}],
            "origins": [{"origin": origin,
                         "localStorage": [{"name": "token", "value": "fake-token"}],
                         "sessionStorage": [{"name": "token", "value": "fake-session-token"}]}],
        }
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        state["state_saves"] = int(state.get("state_saves") or 0) + 1
        _save(state_path, state)
        print(f"saved state {path}")
        return 0
    _fail(f"fake-cli: unknown command {cmd}", 2)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
