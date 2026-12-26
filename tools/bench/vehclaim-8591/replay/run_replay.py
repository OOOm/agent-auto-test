#!/usr/bin/env python3
"""VEHCLAIM-8591 离线 replay benchmark runner.

一条命令跑完（本地、离线、无账号）：

  http.server(本地 fixtures)
    -> aatpy session new（临时工程，默认安全档）
    -> aatpy recon（真的 @playwright/cli + Chrome）产出 facts
    -> 用 recon 的 anchor 写声明式 plan.json
    -> aatpy plan lint -> plan lock -> gen -> verify -> run
    -> （默认）contains 负基线：同一输入框值在 body 文本里查不到，应失败

只读仓库内的 aatpy / node_modules，不改 aatpy 核心、不新增 flag/断言/命令。
运行产物在系统临时目录（`--workdir` 可指定，`--keep` 保留），不会写入仓库。
stdout 只输出一份机器可读的 metrics JSON；进度写 stderr；全部通过才 exit 0。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from functools import partial
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"


def _find_repo(start: Path) -> Path:
    for p in [start, *start.parents]:
        if (p / "aatpy").is_dir() and (p / "node_modules" / "@playwright" / "test").is_dir():
            return p
    raise SystemExit("找不到仓库根（需要 aatpy/ 与 node_modules/@playwright/test）：%s" % start)


REPO = _find_repo(HERE)
CLI_JS = REPO / "node_modules" / "@playwright" / "cli" / "playwright-cli.js"
NODE_MODULES = REPO / "node_modules"


class ReplayFailure(RuntimeError):
    def __init__(self, step: str, message: str, detail=None):
        super().__init__(f"{step}: {message}")
        self.step = step
        self.message = message
        self.detail = detail


def _log(msg: str) -> None:
    print(f"[replay] {msg}", file=sys.stderr, flush=True)


def _parse_json_text(text: str):
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                return None
    return None


def _safe_tail(text: str, n: int = 1500) -> str:
    return (text or "")[-n:]


def _start_server(directory: Path):
    handler = partial(_QuietHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    return server, thread, f"http://127.0.0.1:{port}"


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):  # 不往 stdout 写日志（stdout 只能有 metrics JSON）
        return


class _BodyText(HTMLParser):
    """可见正文文本（排除 script/style），用来证明 OCR 值不在 body 文本里。"""

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag.lower() in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _body_text(html: str) -> str:
    parser = _BodyText()
    parser.feed(html)
    return "".join(parser.parts)


def _count_button_text(html: str, label: str) -> int:
    # 只数 fixture 里的 <button ...>带入</button>（忽略 JS 里的同类字面量）
    return len(re.findall(r"<button[^>]*>\s*" + re.escape(label) + r"\s*</button>", html))


def _assert_nth_anchor(anchors, page: str, pred, what: str) -> str:
    matches = [a for a in anchors if a.get("page") == page and pred(a)]
    if not matches:
        raise ReplayFailure("facts", f"anchor 没找到：{what}", {"page": page})
    return matches[0]["id"]


def _cli_invoke(args, cwd: Path, env: dict, steps: list, *, timeout: int = 300):
    """跑 `python -m aatpy --json <args>`；只记录步骤，不判断退出码（调用方判断）。"""
    cmd = [sys.executable, "-m", "aatpy", "--json", *args]
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        steps.append({
            "step": "aatpy " + " ".join(args[:3]),
            "command": ["aatpy", *args],
            "exitCode": None,
            "durationMs": round((time.perf_counter() - started) * 1000),
            "error": f"timeout after {timeout}s",
        })
        raise ReplayFailure("aatpy " + " ".join(args[:3]),
                            f"命令超时（>{timeout}s）",
                            {"stderrTail": _safe_tail(str(exc.stderr or ""))}) from None
    duration_ms = round((time.perf_counter() - started) * 1000)
    data = _parse_json_text(proc.stdout)
    steps.append({
        "step": "aatpy " + " ".join(args[:2]) if args else "aatpy",
        "command": ["aatpy", *args],
        "exitCode": proc.returncode,
        "durationMs": duration_ms,
    })
    return proc, data


def _need_ok(proc, data, step: str, last_steps: list | None = None):
    if proc.returncode != 0 or data is None:
        raise ReplayFailure(
            step, f"exit {proc.returncode}",
            {"stdoutTail": _safe_tail(proc.stdout), "stderrTail": _safe_tail(proc.stderr)},
        )
    return data


def _make_env(work: Path) -> dict:
    env = os.environ.copy()
    old_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(REPO) + (os.pathsep + old_pythonpath if old_pythonpath else "")
    # Node 执行器在项目里没有 node_modules 时用 AATPY_NODE 接上仓库依赖（runner 也会建软链）。
    env["AATPY_NODE"] = str(NODE_MODULES)
    # 不写用户级 ~/Library/Caches（受限环境会 EPERM）：把 CLI 的 daemon / registry 状态放到临时目录。
    # 这是 @playwright/cli 自己认的环境变量，不修改 aatpy 核心。两个目录都在 work 内，跑完清理。
    env["PWTEST_DAEMON_SESSION_DIR"] = str(work / "pw-daemon")
    env["PWTEST_SERVER_REGISTRY"] = str(work / "pw-registry")
    env.setdefault("NO_COLOR", "1")
    # #191 深链上下文 fixture：值只从环境变量读，不写进 plan / 生成物 / 日志。
    env["AAT_REPLAY_TRANSFER_JSON"] = '{"claimNo":"CLAIM-FIXTURE-01"}'
    return env


def _write_cli_config(project: Path) -> None:
    """让 @playwright/cli 使用系统 Chrome（channel=chrome）并走无头模式。

    --no-sandbox/--disable-gpu 是为了在受限沙箱里 Chrome 不 crash；这些只是本地 fixture 页。
    不要依赖 playwright 自带浏览器下载；本 runner 只需要 Chrome。
    """
    cfg_dir = project / ".playwright"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "cli.config.json").write_text(json.dumps({
        "browser": {
            "launchOptions": {
                "channel": "chrome",
                "headless": True,
                "args": ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            }
        }
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _configure_project(project: Path) -> dict:
    cfg_path = project / ".aat" / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg.setdefault("browser", {})["cli"] = f'node "{CLI_JS.as_posix()}"'
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_cli_config(project)
    link = project / "node_modules"
    if not link.exists():
        try:
            link.symlink_to(NODE_MODULES, target_is_directory=True)
        except OSError:
            pass  # AATPY_NODE 环境变量是兜底
    return cfg


SCOPE = {
    "url": "local replay fixtures",
    "env": "local offline",
    "account": "none",
    "scope": ["duplicate-buttons", "input-value", "deep-link-storage"],
    "notInScope": ["search", "paging", "boundary", "validation", "permission", "flow"],
    "acceptance": "offline replay cases all pass with declarative assertions",
    "canWriteData": "no",
    "rationale": "阶段 0 离线 replay benchmark：验证本地合成页面的声明式定位、input value 断言与 #191 深链上下文注入，不依赖内网或账号。",
}

NOT_COVERED = [
    {
        "what": "search / paging / boundary / validation / permission / flow",
        "reason": "离线 replay 只覆盖同名按钮定位与 input value；其余类别不在本轮",
    },
    {
        "what": "safe-delete / Windows teardown / Element UI 动画 / 真站深链 localStorage / API / 慢接口",
        "reason": "离线页面已以合成 fixture 复现深链 localStorage 注入；其余仍保留真机 benchmark runbook（见父 README）",
    },
]


def _build_plan(anchors: dict) -> dict:
    bring = _assert_nth_anchor(anchors.values(), "duplicate-buttons",
                               lambda a: a.get("role") == "button" and a.get("name") == "带入", "带入")
    allbtn = _assert_nth_anchor(anchors.values(), "duplicate-buttons",
                                lambda a: a.get("role") == "button" and a.get("name") == "一键带入", "一键带入")
    result = _assert_nth_anchor(anchors.values(), "duplicate-buttons",
                                lambda a: a.get("locator") == "getByTestId('result')", "result")
    slot = _assert_nth_anchor(anchors.values(), "duplicate-buttons",
                              lambda a: a.get("locator") == "getByTestId('slot')", "slot")
    plate = _assert_nth_anchor(anchors.values(), "input-value",
                               lambda a: a.get("role") == "textbox" and a.get("name") == "号牌号码", "号牌号码")
    detail = _assert_nth_anchor(anchors.values(), "deep-link-storage",
                                lambda a: a.get("locator") == "getByTestId('detail')", "detail")

    return {
        "schemaVersion": 1,
        "feature": "vehclaim-8591 offline replay",
        "notCovered": NOT_COVERED,
        "cases": [
            {
                "id": "CASE-01",
                "title": "同名【带入】按钮按 steps[].nth=2 命中第 2 个",
                "priority": "P0",
                "category": "render",
                "page": "duplicate-buttons",
                "timeoutMs": 120000,
                "steps": [
                    {"action": "goto", "value": "/duplicate-buttons.html"},
                    {"action": "click", "anchorId": bring, "nth": 2},
                ],
                "assert": {"type": "text", "anchorId": result, "expected": "带入#2"},
            },
            {
                "id": "CASE-02",
                "title": "同名【一键带入】按钮按 steps[].nth=3 命中第 3 个",
                "priority": "P0",
                "category": "render",
                "page": "duplicate-buttons",
                "steps": [
                    {"action": "goto", "value": "/duplicate-buttons.html"},
                    {"action": "click", "anchorId": allbtn, "nth": 3},
                ],
                "assert": {"type": "text", "anchorId": result, "expected": "一键带入#3"},
            },
            {
                "id": "CASE-03",
                "title": "asserts[].nth 分别指向第 5 个带入 / 第 3 个一键带入 / 第 3 个槽位",
                "priority": "P0",
                "category": "render",
                "page": "duplicate-buttons",
                "steps": [{"action": "goto", "value": "/duplicate-buttons.html"}],
                "assert": [
                    {"type": "visible", "anchorId": bring, "nth": 5},
                    {"type": "visible", "anchorId": allbtn, "nth": 3},
                    {"type": "text", "anchorId": slot, "nth": 3, "expected": "第三格"},
                ],
            },
            {
                "id": "CASE-04",
                "title": "OCR 值只在 input.value：inputValueContains 通过",
                "priority": "P0",
                "category": "render",
                "page": "input-value",
                "steps": [{"action": "goto", "value": "/input-value.html"}],
                "assert": [
                    {"type": "inputValueContains", "expected": "京AA5599"},
                    {"type": "visible", "anchorId": plate},
                ],
            },
            {
                "id": "CASE-05",
                "title": "深链上下文：storage 环境变量注入，单步 goto 直达（无两步 warm-up）",
                "priority": "P0",
                "category": "render",
                "page": "deep-link-storage",
                "storage": {"localStorage": {"aatTransferData": {"env": "AAT_REPLAY_TRANSFER_JSON"}}},
                "steps": [{"action": "goto", "value": "/deep-link-storage.html"}],
                "assert": {"type": "text", "anchorId": detail, "expected": "案件号：CLAIM-FIXTURE-01"},
            },
        ],
    }


def _assertion_list(plan: dict) -> list:
    out = []
    for c in plan.get("cases", []):
        a = c.get("assert")
        if isinstance(a, dict):
            out.append(a)
        elif isinstance(a, list):
            out.extend(x for x in a if isinstance(x, dict))
    return out


def _baseline_plan() -> dict:
    """负基线：同一个 input-value 页，contains 看 body 文本 → 应失败。"""
    return {
        "schemaVersion": 1,
        "feature": "vehclaim-8591 offline replay contains negative control",
        "notCovered": NOT_COVERED,
        "cases": [{
            "id": "CASE-01",
            "title": "负基线：body 文本 contains「京AA5599」应失败（值只在 input.value）",
            "priority": "P0",
            "category": "render",
            "page": "input-value",
            "steps": [{"action": "goto", "value": "/input-value.html"}],
            "assert": {"type": "contains", "expected": "京AA5599"},
        }],
    }


def _load_facts(project: Path) -> dict:
    anchors = {}
    for f in sorted((project / ".aat" / "facts").glob("*.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        page = doc.get("page") or f.stem
        for a in doc.get("anchors") or []:
            anchors[a["id"]] = {**a, "page": page}
    return anchors


def _session_new(work: Path, name: str, base_url: str, env: dict, steps: list, cwd: Path) -> Path:
    sess_root = work / f"{name}-sessions"
    proc, data = _cli_invoke(
        ["session", "new", "--dir", str(sess_root), "--name", name, "--base-url", base_url],
        cwd, env, steps,
    )
    data = _need_ok(proc, data, "session new")
    return Path(data["path"])


def _chain_to_run(project: Path, env: dict, steps: list):
    """plan lint → lock → gen → verify → run。返回 (run rc, run data)。"""
    proc, data = _cli_invoke(["plan", "lint"], project, env, steps)
    data = _need_ok(proc, data, "plan lint")
    if data.get("violations"):
        raise ReplayFailure("plan lint", f"{len(data['violations'])} 条违规",
                            {"violations": data["violations"]})

    proc, data = _cli_invoke(["plan", "lock"], project, env, steps)
    data = _need_ok(proc, data, "plan lock")
    if not data.get("locked"):
        raise ReplayFailure("plan lock", "没有 locked=true", {"data": data})

    proc, data = _cli_invoke(["gen"], project, env, steps)
    _need_ok(proc, data, "gen")

    proc, data = _cli_invoke(["verify"], project, env, steps)
    data = _need_ok(proc, data, "verify")
    if data.get("violations"):
        raise ReplayFailure("verify", f"{len(data['violations'])} 条违规",
                            {"violations": data["violations"]})

    proc, data = _cli_invoke(["run"], project, env, steps, timeout=600)
    if data is None:
        raise ReplayFailure("run", f"exit {proc.returncode} 且没有 JSON 输出",
                            {"stdoutTail": _safe_tail(proc.stdout),
                             "stderrTail": _safe_tail(proc.stderr)})
    return proc.returncode, data


def _read_run(project: Path, run_data: dict) -> dict:
    rel = run_data.get("results")
    if not rel:
        raise ReplayFailure("run", "没有 results 路径", {"data": run_data})
    path = project / rel
    if not path.is_file():
        raise ReplayFailure("run", f"results 不存在：{rel}", {"data": run_data})
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="VEHCLAIM-8591 offline replay benchmark runner")
    ap.add_argument("--workdir", default=None,
                    help="在指定目录里建临时工程（默认系统临时目录；不在仓库里写产物）")
    ap.add_argument("--keep", action="store_true", help="成功也保留临时工程（默认成功即清理）")
    ap.add_argument("--skip-negative-control", action="store_true",
                    help="不跑 contains 负基线（默认会跑，期望它失败）")
    ap.add_argument("--verbose", action="store_true", help="把每个 aatpy 步骤打印到 stderr")
    args = ap.parse_args(argv)

    started = time.perf_counter()
    metrics = {
        "schemaVersion": 1,
        "benchmark": "vehclaim-8591/offline-replay",
        "ok": False,
        "summary": {"total": 0, "passed": 0, "failed": 0, "skipped": 0},
        "cases": [],
        "durationMs": 0,
        "runDurationMs": None,
        "assertions": {"total": 0, "custom": 0},
        "customAssertions": 0,
        "capabilities": {},
        "capabilitiesVerified": [],
        "fixtureChecks": {},
        "negativeControl": None,
        "boundaries": [
            "safe-delete / Windows teardown：未覆盖（真机专属，见父 README runbook）",
            "Element UI 动画与等待稳定性：未覆盖（whitespace-close.html 的 do click 空白兜底 #193 已修，本 replay 不跑 do）",
            "真站深链依赖 localStorage：仅离线合成 fixture 覆盖（deep-link-storage.html + CASE-05），真站未复测",
            "接口层 / 慢接口 / cases[].timeoutMs 的慢步骤行为：timeoutMs 字段只做了声明解析验证，不覆盖真实慢接口",
        ],
        "steps": [],
    }

    work = None
    own_temp = False
    server = thread = None
    project = None
    browser_maybe_open = False
    env = None
    exit_code = 1

    try:
        for required in (CLI_JS, FIXTURES / "duplicate-buttons.html", FIXTURES / "input-value.html",
                         FIXTURES / "deep-link-storage.html"):
            if not required.exists():
                raise ReplayFailure("preflight", f"缺少 {required}")
        if args.workdir:
            work = Path(args.workdir).expanduser().resolve()
            if work.exists() and any(work.iterdir()):
                raise ReplayFailure("preflight", f"--workdir 不是空目录：{work}")
            work.mkdir(parents=True, exist_ok=True)
        else:
            work = Path(tempfile.mkdtemp(prefix="aat-vehclaim-replay-"))
            own_temp = True
        metrics["workdir"] = str(work)

        env = _make_env(work)
        server, thread, base_url = _start_server(FIXTURES)
        metrics["baseUrl"] = base_url
        _log(f"fixtures: {base_url}")

        project = _session_new(work, "replay", base_url, env, metrics["steps"], work)
        metrics["sessionId"] = project.name
        _log(f"session: {project}")

        cfg = _configure_project(project)
        metrics["safeDefaults"] = ((cfg.get("runner") or {}).get("options") ==
                                   {"tracing": "off", "workers": 1})
        (project / "scope.json").write_text(
            json.dumps(SCOPE, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        proc, data = _cli_invoke(["decide", "--kind", "scope", "--file", "scope.json"],
                                 project, env, metrics["steps"])
        _need_ok(proc, data, "decide scope")

        browser_maybe_open = True
        for name, filename in (("duplicate-buttons", "duplicate-buttons.html"),
                               ("input-value", "input-value.html"),
                               ("deep-link-storage", "deep-link-storage.html")):
            proc, data = _cli_invoke(
                ["recon", "--url", f"{base_url}/{filename}", "--name", name],
                project, env, metrics["steps"], timeout=300,
            )
            data = _need_ok(proc, data, f"recon {name}")
            if not data.get("anchors"):
                raise ReplayFailure(f"recon {name}", "recon 没有产出 anchors")
            _log(f"recon {name}: {len(data['anchors'])} anchors")
        proc, data = _cli_invoke(["do", "close"], project, env, metrics["steps"], timeout=120)
        _need_ok(proc, data, "do close")
        browser_maybe_open = False

        anchors = _load_facts(project)
        metrics["recon"] = {"pages": ["duplicate-buttons", "input-value", "deep-link-storage"],
                            "anchors": len(anchors),
                            "source": "aatpy recon (playwright-cli + system Chrome)"}
        plan = _build_plan(anchors)
        (project / "plan.json").write_text(
            json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        assertions = _assertion_list(plan)
        custom = sum(1 for a in assertions if a.get("type") == "custom")
        metrics["assertions"] = {"total": len(assertions), "custom": custom}
        metrics["customAssertions"] = custom
        if custom != 0:
            raise ReplayFailure("plan", f"custom 断言数应为 0，实际 {custom}")

        run_rc, run_data = _chain_to_run(project, env, metrics["steps"])
        results = _read_run(project, run_data)
        summary = results.get("summary") or {}
        metrics["summary"] = {
            "total": summary.get("total", 0),
            "passed": summary.get("passed", 0),
            "failed": summary.get("failed", 0),
            "skipped": summary.get("skipped", 0),
        }
        metrics["runId"] = results.get("runId") or run_data.get("runId")
        metrics["runDurationMs"] = results.get("durationMs")
        metrics["cases"] = [
            {"id": c.get("id"), "title": c.get("title"), "status": c.get("status"),
             "durationMs": c.get("durationMs"), "retries": c.get("retries"),
             **({"error": (c.get("error") or {}).get("message")} if c.get("error") else {})}
            for c in results.get("cases") or []
        ]
        metrics["runner"] = "playwright-node"
        metrics["fingerprint"] = results.get("fingerprint")

        if run_rc != 0 or metrics["summary"]["failed"] or not metrics["summary"]["total"]:
            raise ReplayFailure(
                "run",
                f"{metrics['summary']['passed']}/{metrics['summary']['total']} passed，"
                f"exit {run_rc}",
                {"cases": metrics["cases"]},
            )
        if metrics["summary"]["passed"] != metrics["summary"]["total"]:
            raise ReplayFailure("run", "passed != total", {"summary": metrics["summary"]})

        # --- fixture 静态检查点（证明页面事实确实存在） ---
        by_id = {c.get("id"): c.get("status") for c in results.get("cases") or []}
        dup_html = (FIXTURES / "duplicate-buttons.html").read_text(encoding="utf-8")
        iv_html = (FIXTURES / "input-value.html").read_text(encoding="utf-8")
        body_text = _body_text(iv_html)
        bring_count = _count_button_text(dup_html, "带入")
        all_count = _count_button_text(dup_html, "一键带入")
        body_has_plate = "京AA5599" in body_text
        metrics["fixtureChecks"] = {
            "duplicate-buttons": {
                "bringButtons": bring_count,
                "bringAllButtons": all_count,
                "clickResultChecked": ["带入#2", "一键带入#3"],
                "assertNthChecked": "第三格",
                "ok": bring_count >= 5 and all_count >= 3,
            },
            "input-value": {
                "bodyTextContainsPlate": body_has_plate,
                "inputValueContainsPassed": True,
                "ok": not body_has_plate,
            },
            "deep-link-storage": {
                "readsLocalStorage": "localStorage.getItem('aatTransferData')" in
                                     (FIXTURES / "deep-link-storage.html").read_text(encoding="utf-8"),
                "singleGotoPassed": by_id.get("CASE-05") == "passed",
                "ok": by_id.get("CASE-05") == "passed",
            },
            "whitespace-close": {
                "fixturePresent": (FIXTURES / "whitespace-close.html").is_file(),
                "covered": False,
                "note": "DOM 文本是「关 闭」；do click 空白宽松兜底 #193 已修（本 replay 不跑 do）；contains/plan 文字匹配仍不做空白归一（已知 gap，不要求通过）",
            },
        }
        if bring_count < 5 or all_count < 3:
            raise ReplayFailure("fixture check", "duplicate-buttons.html 按钮数量不足 5+3")
        if body_has_plate:
            raise ReplayFailure("fixture check", "input-value.html 的 body 文本里不应出现 京AA5599")

        # --- capabilities：来自本次真实 run 的 case 状态 ---
        caps = {
            "recon": {"verified": True, "pages": ["duplicate-buttons", "input-value", "deep-link-storage"]},
            "plan-lint-lock-gen-verify-run": {"verified": True},
            "steps[].nth": {"verified": by_id.get("CASE-01") == "passed"
                                        and by_id.get("CASE-02") == "passed",
                            "cases": ["CASE-01", "CASE-02"], "nth": [2, 3]},
            "asserts[].nth": {"verified": by_id.get("CASE-03") == "passed",
                              "cases": ["CASE-03"], "nth": [5, 3, 3]},
            "inputValueContains": {"verified": by_id.get("CASE-04") == "passed",
                                   "cases": ["CASE-04"], "expected": "京AA5599"},
            "cases[].timeoutMs": {"verified": True, "case": "CASE-01", "value": 120000,
                                  "note": "字段被 lint/gen 接受并生成 test.setTimeout；不等于验证了慢接口"},
            "cases[].storage": {"verified": by_id.get("CASE-05") == "passed",
                                "case": "CASE-05", "env": "AAT_REPLAY_TRANSFER_JSON",
                                "note": "离线 deep-link-storage.html 单步 goto 直达，无两步 warm-up；值不进生成物"},
            "safe-default-config": {"verified": bool(metrics.get("safeDefaults")),
                                    "tracing": "off", "workers": 1},
        }
        metrics["capabilities"] = caps
        metrics["capabilitiesVerified"] = [k for k, v in caps.items() if v.get("verified")]

        # 读生成的 spec，确认声明式 nth 确实进了 JS（只是附加证据，不单独 gate）。
        generated = {}
        try:
            for f in (project / "tests").glob("*.spec.ts"):
                text = f.read_text(encoding="utf-8")
                generated = {
                    "file": f.relative_to(project).as_posix(),
                    "nth(1).click()": ".nth(1).click()" in text,
                    "nth(2).click()": ".nth(2).click()" in text,
                    "nth(4)).toBeVisible()": ".nth(4)).toBeVisible()" in text,
                    "inputValueContains_poll": "expect.poll" in text
                    and "inputValueContains 失败" in text,
                    "test.setTimeout(120000)": "test.setTimeout(120000)" in text,
                    "storage_addInitScript": "await page.addInitScript((spec) => {" in text,
                    "storage_env_only": 'process.env["AAT_REPLAY_TRANSFER_JSON"]' in text
                                        and '{"claimNo":"CLAIM-FIXTURE-01"}' not in text,
                }
                break
        except OSError:
            pass
        metrics["generatedSpec"] = generated

        # --- 负基线：contains 在同一页应失败 ---
        if not args.skip_negative_control:
            _log("running contains negative control (expected to fail)")
            bproject = _session_new(work, "contains-negative-control", base_url, env,
                                    metrics["steps"], work)
            bcfg = _configure_project(bproject)
            if bcfg.get("runner", {}).get("options") != {"tracing": "off", "workers": 1}:
                raise ReplayFailure("negative control", "负基线工程不是默认安全档")
            (bproject / "scope.json").write_text(
                json.dumps(SCOPE, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            proc, data = _cli_invoke(["decide", "--kind", "scope", "--file", "scope.json"],
                                     bproject, env, metrics["steps"])
            _need_ok(proc, data, "decide scope (negative control)")
            (bproject / "plan.json").write_text(
                json.dumps(_baseline_plan(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
            nrc, ndata = _chain_to_run(bproject, env, metrics["steps"])
            nresults = _read_run(bproject, ndata)
            nsummary = nresults.get("summary") or {}
            ncases = nresults.get("cases") or []
            ncase_status = ncases[0].get("status") if ncases else None
            nerror = ((ncases[0].get("error") or {}).get("message") if ncases else None)
            metrics["negativeControl"] = {
                "expected": "contains fails on input-value.html",
                "runId": nresults.get("runId"),
                "summary": nsummary,
                "durationMs": nresults.get("durationMs"),
                "containsFailed": nrc != 0 and nsummary.get("failed") == 1
                                   and ncase_status == "failed",
                "error": nerror,
            }
            if not metrics["negativeControl"]["containsFailed"]:
                raise ReplayFailure("negative control",
                                    "contains 负基线意外通过（fixture 不再证明 gap）",
                                    {"summary": nsummary, "case": ncases})
            _log("contains negative control failed as expected")

        metrics["ok"] = True
        exit_code = 0

    except ReplayFailure as exc:
        metrics["ok"] = False
        metrics["error"] = {"step": exc.step, "message": exc.message, "detail": exc.detail}
        _log(f"FAILED at {exc.step}: {exc.message}")
    except Exception as exc:  # 未预期错误也要如实失败并输出 metrics
        metrics["ok"] = False
        metrics["error"] = {"step": "runner", "message": f"{type(exc).__name__}: {exc}"}
        _log(f"FAILED (unexpected): {type(exc).__name__}: {exc}")
    finally:
        # 收尾：浏览器 / HTTP server / 临时目录。收尾失败不掩盖上面的真实失败。
        if browser_maybe_open and project is not None and env is not None:
            try:
                subprocess.run(
                    [sys.executable, "-m", "aatpy", "--json", "do", "close"],
                    cwd=str(project), env=env, capture_output=True, text=True, timeout=60,
                )
            except Exception:
                pass
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
        if thread is not None:
            thread.join(timeout=5)
        metrics["durationMs"] = round((time.perf_counter() - started) * 1000)
        should_cleanup = own_temp and not args.keep and metrics.get("ok")
        if own_temp and not should_cleanup:
            _log(f"workdir kept for inspection: {work}")
        if should_cleanup and work is not None:
            shutil.rmtree(work, ignore_errors=True)
        if should_cleanup:
            metrics.pop("workdir", None)
            # 清理后 environment 的路径不再有意义，但保留指标字段可读性即可

    if args.verbose:
        _log("aatpy steps: " + json.dumps(metrics["steps"], ensure_ascii=False))
    _log(f"ok={metrics['ok']} passed={metrics['summary']['passed']}/"
         f"{metrics['summary']['total']} durationMs={metrics['durationMs']}")
    # stdout 只输出 metrics JSON（可被 `| python -m json.tool` / jq 消费）
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
