"""执行与归一：跑 pytest，把结果变成 docs/03 里的 run 结构。

只做两件事：拼命令、解析报告。判断留给调用方。
"""
import json
import platform
import re
import subprocess
import sys

# pytest 的 nodeid 里是 test_case_01（下划线、小写），归一时统一成 CASE-01；
# 与 templates/evidence.py 的 CASE_RE 同语义（gen 生成的函数名也是 test_case_01）
CASE_RE = re.compile(r"CASE[-_]?(\d+)", re.IGNORECASE)
STATUS = {"passed": "passed", "failed": "failed", "error": "failed", "skipped": "skipped", "xfailed": "skipped", "xpassed": "passed"}


def build_command(tests_dir: str, report_path, smoke: bool, output_dir=None, tracing=None, channel=None, base_url=None, extra=None, headed=False) -> list[str]:
    cmd = [sys.executable, "-m", "pytest", tests_dir,
           "-q", "--json-report", f"--json-report-file={report_path}",
           "-p", "no:cacheprovider"]
    if output_dir:
        cmd += [f"--output={output_dir}"]
    if tracing:
        cmd += [f"--tracing={tracing}"]
    if channel:
        # 用系统已装的 Chrome：离线机器上不可能 playwright install
        cmd += [f"--browser-channel={channel}"]
    if base_url:
        cmd += [f"--base-url={base_url}"]
    if smoke:
        cmd += ["-m", "smoke"]
    if extra:
        cmd += list(extra)
    # O5：pytest 下 --headed 同样传给 pytest-playwright；默认/headed=False 时命令逐字节不变
    if headed:
        cmd += ["--headed"]
    return cmd


def collect_traces(output_dir, cases: list[dict]) -> None:
    """pytest-playwright 把 trace 落在 <output>/<test-name>/trace.zip；按 CASE 号挂回去。"""
    from pathlib import Path as _P
    base = _P(output_dir)
    if not base.is_dir():
        return
    by_id = {c["id"]: c for c in cases}
    for zip_path in base.rglob("trace.zip"):
        # pytest-playwright 会把目录名 slug 成小写（test-case-01-chromium），用同一个正则归一
        m = CASE_RE.search(str(zip_path))
        if not m:
            continue
        case = by_id.get(f"CASE-{m.group(1)}")
        if not case:
            continue
        case.setdefault("artifacts", {})["trace"] = str(zip_path)


def fingerprint(config: dict) -> dict:
    try:
        from importlib.metadata import version
        pw = version("playwright")
    except Exception:
        pw = "unknown"
    fp = {
        "python": sys.version.split()[0],
        "runner": f"pytest-playwright/{pw}",
        "browser": (config.get("browser") or {}).get("channel", "chrome"),
        "os": f"{platform.system().lower()}-{platform.machine()}",
    }
    if isinstance(config.get("baseUrl"), str) and config["baseUrl"].strip():
        fp["baseUrl"] = config["baseUrl"].strip()
    return fp


def parse_report(report: dict, plan: dict | None = None) -> dict:
    """pytest-json-report → 我们的 cases/summary。"""
    titles = {}
    for c in (plan or {}).get("cases", []) or []:
        titles[c.get("id")] = c.get("title") or c.get("id")

    cases = []
    for t in report.get("tests", []) or []:
        nodeid = t.get("nodeid", "")
        m = CASE_RE.search(nodeid)
        case_id = f"CASE-{m.group(1)}" if m else nodeid.rsplit("::", 1)[-1]
        raw = t.get("outcome", "failed")
        status = STATUS.get(raw, "failed")
        call = t.get("call") or {}
        setup = t.get("setup") or {}
        longrepr = (call.get("longrepr") or setup.get("longrepr") or "") if status == "failed" else ""
        first = str(longrepr).strip().splitlines()[0] if longrepr else ""
        case = {
            "id": case_id,
            "title": titles.get(case_id) or nodeid.rsplit("::", 1)[-1],
            "status": status,
            "durationMs": int(round((t.get("duration") or 0) * 1000)),
            "retries": 0,
        }
        if status == "failed":
            case["error"] = {
                "message": first[:500] or "pytest 失败（无 longrepr）",
                "stackFirstLine": first[:800],
                "signature": re.sub(r"\d+", "N", first)[:200],
            }
        cases.append(case)

    summary = {
        "total": len(cases),
        "passed": sum(1 for c in cases if c["status"] == "passed"),
        "failed": sum(1 for c in cases if c["status"] == "failed"),
        "skipped": sum(1 for c in cases if c["status"] == "skipped"),
        "flaky": 0,
    }
    return {"cases": cases, "summary": summary}


def parse_parts(report_path, plan: dict | None = None) -> dict:
    with open(report_path, encoding="utf-8") as fh:
        return parse_report(json.load(fh), plan)
