"""run —— 调 pytest 执行，产出 .aat/runs/<run-id>/results.json。"""
import json
import os
import random
import string
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from aatpy.core import runner
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, env
from aatpy.core.facts import load_facts
from aatpy.core.plan import PlanError, load_plan

meta = {"name": "run", "summary": "执行用例并归一结果", "usage": "aatpy run [--smoke] [--json]"}


def _run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + "".join(random.choices(string.hexdigits.lower()[:16], k=4))


def _evidence(run_dir: Path) -> dict:
    """读 shots/index.jsonl 与 events/*.jsonl，按用例聚合。"""
    by_case: dict[str, dict] = {}
    idx = run_dir / "shots" / "index.jsonl"
    if idx.exists():
        for line in idx.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            entry = by_case.setdefault(rec.get("caseId", "?"), {"shots": []})
            entry["shots"].append({"step": rec.get("step"), "label": rec.get("label"),
                                   "file": rec.get("file"), "schemaVersion": rec.get("schemaVersion", 1)})
    events_dir = run_dir / "events"
    if events_dir.is_dir():
        for f in sorted(events_dir.glob("*.jsonl")):
            entry = by_case.setdefault(f.stem, {"shots": []})
            entry["events"] = str(f)
    return {"enabled": bool(by_case), "byCase": by_case}


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    config = load_config(root)
    try:
        plan = load_plan(root)
    except PlanError:
        plan = None

    run_id = flags.get("run") or _run_id()
    run_dir = root / ".aat" / "runs" / run_id
    raw = run_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)

    base_url = config.get("baseUrl")
    if base_url:
        from aatpy.core.net import reachable
        ok, why = reachable(base_url)
        if not ok:
            raise env(f"目标站点连不上：{base_url}（{why}）", code="env.site-unreachable",
                      fix="确认地址/端口、是否要走 VPN、服务是否已启动；改好后重跑（本轮没有执行任何用例）")

    tests_dir = (config.get("runner") or {}).get("testDir", "tests")
    if not (root / tests_dir).exists():
        raise env(f"没有测试目录 {tests_dir}", code="env.tests-missing", fix="先跑 aat gen")

    report_path = raw / "report.json"
    opts = (config.get("runner") or {}).get("options") or {}
    artifacts = run_dir / "test-results"
    cmd = runner.build_command(tests_dir, report_path, smoke=bool(flags.get("smoke")),
                               output_dir=artifacts, tracing=opts.get("tracing"),
                               channel=(config.get("browser") or {}).get("channel", "chrome"),
                               base_url=config.get("baseUrl"))
    started = time.time()
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True,
                          env={**os.environ,
                               "AAT_SHOTS_DIR": str(run_dir / "shots"),
                               "AAT_EVIDENCE_DIR": str(run_dir / "events")})
    duration_ms = int((time.time() - started) * 1000)

    if not report_path.exists():
        raise env("pytest 没有产出 JSON 报告（没装 pytest-json-report？）",
                  code="env.run-report-missing",
                  fix="离线包应含 pytest-json-report；确认 pytest 参数没被 conftest 改掉",
                  detail={"stderr": proc.stderr[-800:]})

    parts = runner.parse_parts(report_path, plan)
    runner.collect_traces(artifacts, parts["cases"])
    evidence = _evidence(run_dir)
    for c in parts["cases"]:
        ev = evidence["byCase"].get(c["id"])
        arts = c.setdefault("artifacts", {})
        if ev:
            arts["shots"] = [f".aat/runs/{run_id}/shots/{s['file']}" for s in ev["shots"]]
            if "events" in ev:
                arts["events"] = f".aat/runs/{run_id}/events/{c['id']}.jsonl"
            c["shotIndex"] = ev["shots"]
        if arts.get("trace"):
            arts["trace"] = str(Path(arts["trace"]).resolve().relative_to(root).as_posix())

    doc = {
        "schemaVersion": 1,
        "runId": run_id,
        "startedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "durationMs": duration_ms,
        "command": f"aatpy run{' --smoke' if flags.get('smoke') else ''}",
        "fingerprint": runner.fingerprint(config),
        "evidence": {"enabled": evidence["enabled"], "source": "runner"},
        "summary": parts["summary"],
        "cases": parts["cases"],
    }
    (run_dir / "results.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    failed = doc["summary"]["failed"]
    return {"data": {"runId": run_id, "summary": doc["summary"],
                     "results": f".aat/runs/{run_id}/results.json",
                     "exitCode": 1 if failed else 0},
            "exitCode": EXIT["CONTENT"] if failed else EXIT["OK"]}


def render(d):
    s = d["summary"]
    head = f"跑完 {s['total']} 条：{s['passed']} 通过 / {s['failed']} 失败 / {s['skipped']} 跳过"
    tail = f"结果：{d['results']}"
    nxt = "" if not s["failed"] else "\n下一步：aatpy triage（或先看 results.json 的 error）"
    return f"{head}\n{tail}{nxt}"
