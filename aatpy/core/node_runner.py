"""Node 执行器：跑 `npx playwright test`，把 JSON 报告归一成 docs/03 的 run 结构。

用它的场景：Python 的 Playwright 装不上（greenlet 被应用控制拦），但 Node 可用。
"""
import json
import os
import platform
import shutil
import re
import subprocess
import sys
import time
from pathlib import Path

from aatpy.core.config import shot_env
from aatpy.core.errors import env
from aatpy.core.runner import collect_traces
from aatpy.core.triage import strip_ansi

CASE_RE = re.compile(r"CASE[-_]?(\d+)", re.I)


def _error_doc(message: str) -> dict:
    """把 Playwright 的 error.message 归一成 docs/03 的 cases[].error。

    Node 执行器曾经把它写成裸字符串（带 ANSI 颜色码）：docs 说是
    {message, stackFirstLine, signature}，triage 也按 dict 读 → 崩。
    """
    text = strip_ansi(message).replace("\r\n", "\n").strip()
    first = text.splitlines()[0][:800] if text else ""
    doc = {"message": first[:500], "stackFirstLine": first,
           "signature": re.sub(r"\d+", "N", first)[:200]}
    lines = text.splitlines()
    idx = next((i for i, line in enumerate(lines) if line.strip() == "Call log:"), None)
    if idx is not None:
        doc["detail"] = text[:2000]
        call_log: list[str] = []
        for raw in lines[idx + 1:]:
            if not raw.strip() or raw.lstrip().startswith("# "):
                break
            line = raw.rstrip()
            if len(call_log) >= 30:
                break
            joined = "\n".join(call_log + [line])
            if len(joined) > 1500:
                room = 1500 - (len("\n".join(call_log)) + 1 if call_log else 0)
                if room > 0:
                    call_log.append(line[:room])
                break
            call_log.append(line)
        doc["callLog"] = call_log
    return doc


def _cases_from_report(report: dict) -> list[dict]:
    """把 Playwright JSON 报告摊平成 {id,title,status,durationMs,retries,error}。"""
    out: list[dict] = []

    def walk(suites):
        for suite in suites or []:
            walk(suite.get("suites"))
            for spec in suite.get("specs") or []:
                title = spec.get("title") or ""
                m = CASE_RE.search(title)
                case_id = f"CASE-{int(m.group(1)):02d}" if m else title
                tests = spec.get("tests") or []
                results = [r for t in tests for r in (t.get("results") or [])]
                statuses = [r.get("status") for r in results]
                if not statuses or all(s == "skipped" for s in statuses):
                    status = "skipped"
                elif "passed" in statuses:
                    status = "passed"
                else:
                    status = "failed"
                error = None
                for r in results:
                    err = r.get("error") or {}
                    if err.get("message"):
                        error = _error_doc(str(err["message"]))
                        break
                out.append({
                    "id": case_id,
                    "title": title,
                    "status": status,
                    "durationMs": sum(int(r.get("duration") or 0) for r in results),
                    "retries": max(len(t.get("results") or []) - 1 for t in tests) if tests else 0,
                    "error": error,
                })

    walk(report.get("suites"))
    return out


def _shot_index(shots_dir: Path) -> dict[str, list[dict]]:
    idx = shots_dir / "index.jsonl"
    by_case: dict[str, list[dict]] = {}
    if not idx.is_file():
        return by_case
    for line in idx.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            row = json.loads(line)
        except Exception:
            continue
        case = str(row.get("caseId") or "")
        if not case:
            continue
        entry = {
            "step": row.get("step"), "label": row.get("label"),
            "file": row.get("file"), "schemaVersion": row.get("schemaVersion", 1),
        }
        for key in ("url", "title", "textLength", "visibleElements", "blank", "warnings"):
            if key in row:
                entry[key] = row[key]
        by_case.setdefault(case, []).append(entry)
    return by_case


def _clear_node_modules(dst: Path) -> None:
    """删掉项目 node_modules；Windows 的目录联接要 rmdir（不能递归删到随包源）。"""
    try:
        is_junction = os.name == "nt" and bool(getattr(os.path, "isjunction", lambda _: False)(dst))
        if dst.is_symlink() or is_junction:
            os.rmdir(dst)
        else:
            shutil.rmtree(dst)
    except FileNotFoundError:
        pass


def _ensure_node_modules(root: Path, *, _windows: bool | None = None) -> None:
    """项目里没有可用的 @playwright/test 时，接上随包 node/（真离线可用）。

    0.10.1：Windows 不再建目录联接。目录联接后 `cli.js.is_file()` 会穿透过
    junction 触发 WinError 448「不受信任的装入点」，导致 run 首个 internal.unexpected；
    Windows 直接 copytree（一次性，之后复用）。POSIX 继续软链。
    """
    dst = root / "node_modules"
    windows = (os.name == "nt") if _windows is None else _windows
    probe = dst / "@playwright" / "test" / "cli.js"
    try:
        if probe.is_file():
            return
    except OSError:
        # 旧版本留下的坏 junction：不能让它把 run 打崩，下面会清掉重做。
        pass
    vendored = os.environ.get("AATPY_NODE") or ""
    src = Path(vendored) if vendored else None
    if src and (src / "@playwright" / "test").is_dir():
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            if dst.exists() or dst.is_symlink():
                _clear_node_modules(dst)
            if windows:
                shutil.copytree(src, dst)
            else:
                dst.symlink_to(src, target_is_directory=True)
            if probe.is_file():
                return
        except Exception:
            pass
    print("提示：项目里没有 @playwright/test，先装一次：npm i -D @playwright/test", file=sys.stderr)


def run_node(root: Path, run_dir: Path, config: dict, timeout: int = 1800,
             headed: bool = False, workers: int | None = None,
             trace: str | None = None,
             test_timeout: int | None = None) -> tuple[dict, int]:
    root = Path(root)
    run_dir = Path(run_dir)
    shots = run_dir / "shots"
    events = run_dir / "events"
    raw = run_dir / "raw"
    for d in (shots, events, raw, run_dir / "test-results"):
        d.mkdir(parents=True, exist_ok=True)

    env_vars = {
        **os.environ,
        "AAT_AUTH_STATE": str((config.get("browser") or {}).get("authState") or "auth-state.json"),
        "AAT_WORKSPACE": str(root),
        "AAT_SHOTS_DIR": str(shots),
        "AAT_EVIDENCE_DIR": str(events),
        "AAT_BROWSER_CHANNEL": (config.get("browser") or {}).get("channel", "chrome"),
        **shot_env(config),
    }
    _ensure_node_modules(root)
    test_cli = root / "node_modules" / "@playwright" / "test" / "cli.js"
    try:
        cli_ok = test_cli.is_file()
    except OSError:
        cli_ok = False
    base = (["node", str(test_cli), "test"] if cli_ok
            else ["npx", "playwright", "test"])
    if headed:
        base.append("--headed")
    if isinstance(workers, int) and not isinstance(workers, bool) and workers >= 1:
        base.append(f"--workers={workers}")
    if trace:
        base.append(f"--trace={trace}")
    if isinstance(test_timeout, int) and not isinstance(test_timeout, bool) and test_timeout > 0:
        base.append(f"--timeout={test_timeout}")
    # 每轮输出到自己的目录：项目根的 test-results 会积累几千个旧文件，
    # 被 IDE 的 safe-delete 保护拦住后 Playwright 清理失败 → 收集到 0 条
    test_results = run_dir / "test-results"
    base += [f"--output={test_results}"]
    cmd = base + ["--reporter=json"]
    started = time.time()
    try:
        proc = subprocess.run(cmd, cwd=root, env=env_vars, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError:
        raise env("找不到 npx：Node 执行器需要 Node.js", code="env.node-missing",
                  fix="装 Node（公司机通常已有）；pytest 执行器栈已移除")
    except subprocess.TimeoutExpired:
        raise env(f"Node 执行器超时（>{timeout}s）", code="env.node-timeout", fix="缩小用例集或用 --smoke")

    # --reporter=json 会往 stdout 打一整段（可能多行）JSON；从第一个 { 读到最后一个 }
    report = {}
    out = proc.stdout or ""
    start, end = out.find("{"), out.rfind("}")
    if start >= 0 and end > start:
        try:
            report = json.loads(out[start:end + 1])
        except Exception:
            report = {}

    cases = _cases_from_report(report)
    shots_by_case = _shot_index(shots)
    for c in cases:
        entries = shots_by_case.get(c["id"], [])
        if entries:
            c["artifacts"] = {"shots": [f".aat/runs/{run_dir.name}/shots/{e['file']}" for e in entries]}
            c["shotIndex"] = entries
    # trace 也要挂回 cases[].artifacts.trace：以前只有 pytest 路径收 trace，Node 的
    # trace.zip 落在 run 目录里却没人认领 → 报告 trace 列全是 —，失败用例「没截图」
    # 时闸门也无证据可认（案例：CASE-01 goto 抛错，没截图但有 trace）。
    collect_traces(test_results, cases)
    for c in cases:
        trace = (c.get("artifacts") or {}).get("trace")
        if trace:
            try:
                c["artifacts"]["trace"] = Path(trace).resolve().relative_to(root.resolve()).as_posix()
            except ValueError:
                pass
    summary = {
        "total": len(cases),
        "passed": sum(1 for c in cases if c["status"] == "passed"),
        "failed": sum(1 for c in cases if c["status"] == "failed"),
        "skipped": sum(1 for c in cases if c["status"] == "skipped"),
        "flaky": 0,
    }
    results = {
        "schemaVersion": 1,
        "runId": run_dir.name,
        "startedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(started)),
        "durationMs": int((time.time() - started) * 1000),
        "command": {"kind": "playwright-node", "argv": cmd},
        "fingerprint": {"runner": "playwright-node", "browser": env_vars["AAT_BROWSER_CHANNEL"],
                        "os": f"{platform.system().lower()}-{platform.machine()}",
                        **({"baseUrl": config["baseUrl"]} if isinstance(config.get("baseUrl"), str)
                           and config["baseUrl"].strip() else {})},
        "evidence": {"enabled": True, "source": "runner"},
        "summary": summary,
        "cases": [{"id": c["id"], "title": c["title"], "status": c["status"],
                   "durationMs": c["durationMs"], "retries": c["retries"],
                   "artifacts": c.get("artifacts", {}),
                   **({"shotIndex": c["shotIndex"]} if c.get("shotIndex") else {}),
                   **({"error": c["error"]} if c.get("error") else {})} for c in cases],
    }
    (raw / "playwright-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    exit_code = 0 if summary["failed"] == 0 and summary["total"] > 0 else 1
    return results, exit_code
