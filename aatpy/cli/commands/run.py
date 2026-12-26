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
from aatpy.core.config import load_config, shot_env
from aatpy.core.decide import latest_scope_decision
from aatpy.core.errors import EXIT, content, env, usage
from aatpy.core.assets import compute_provenance
from aatpy.core.facts import load_facts
from aatpy.core.gen import check_run_freshness
from aatpy.core.plan import PlanError, load_plan, plan_has_storage
from aatpy.core.redact import redact_label, scrub_text, url_secrets
from aatpy.core.setup_refs import collect_setup
from aatpy.core.triage import safe_delete_hint
from aatpy.core.wait import RunTimeoutUsageError, parse_run_timeout_flag

meta = {"name": "run", "summary": "执行用例并归一结果", "usage": "aatpy run [--smoke] [--json]"}


def _storage_safe_trace(plan, trace):
    """M4：含 storage 的 plan 强制关闭 trace，避免 env 值随 addInitScript 参数写入 trace.zip。"""
    if plan_has_storage(plan) and trace != "off":
        print("warning: plan 含 cases[].storage，--trace 已强制降为 off"
              "（避免环境变量值写入 trace.zip；见 docs/09）", file=sys.stderr)
        return "off"
    return trace


def _warn_auth_expiry(root: Path, config: dict) -> None:
    """v0.9.18：browser.authState 指向的文件里 JWT 过期/临期 → stderr warning（不阻断）。"""
    from aatpy.core.auth_expiry import expiry_from_file, warning_for
    target = (config.get("browser") or {}).get("authState")
    if not isinstance(target, str) or not target.strip():
        return
    p = Path(target)
    if not p.is_absolute():
        p = root / p
    warn = warning_for(expiry_from_file(p))
    if warn:
        print(f"warning: {warn['message']}", file=sys.stderr)


def _with_provenance(doc: dict, provenance: dict) -> dict:
    """把 provenance 放在 summary 之后、cases 之前（Node 与 pytest 同键序；缺 summary 则追加尾部）。"""
    out: dict = {}
    for k, v in doc.items():
        out[k] = v
        if k == "summary":
            out["provenance"] = provenance
    if "provenance" not in out:
        out["provenance"] = provenance
    return out


def _run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + "".join(random.choices(string.hexdigits.lower()[:16], k=4))


def _scrub_run_doc(doc: dict, secrets: list[str]) -> dict:
    """写 results.json 前清洗执行期错误文本（R7/G8 扫尾）与 shotIndex[].label（N7-A）。

    - cases[].error / collectError：URL/已知凭据文本脱敏；
    - cases[].shotIndex[].label：按 `redact_label` 结构策略 + URL/已知凭据清洗（pytest/Node 统一）；
    - 其他字段不动；源 `.aat/runs/<id>/shots/index.jsonl` 保持 raw（N7-B）。
    """
    for case in doc.get("cases") or []:
        if not isinstance(case, dict):
            continue
        if isinstance(case.get("title"), str):
            case["title"] = scrub_text(case["title"], secrets)
        for shot in case.get("shotIndex") or []:
            if isinstance(shot, dict):
                if isinstance(shot.get("label"), str):
                    shot["label"] = redact_label(shot["label"], secrets)
                for key in ("url", "title"):
                    if isinstance(shot.get(key), str):
                        shot[key] = scrub_text(shot[key], secrets)
        err = case.get("error")
        if isinstance(err, str):
            case["error"] = scrub_text(err, secrets)
        elif isinstance(err, dict):
            for key, value in list(err.items()):
                if isinstance(value, str):
                    err[key] = scrub_text(value, secrets)
                elif isinstance(value, list):
                    err[key] = [scrub_text(item, secrets) if isinstance(item, str) else item
                                for item in value]
    fp = doc.get("fingerprint")
    if isinstance(fp, dict) and isinstance(fp.get("baseUrl"), str):
        fp["baseUrl"] = scrub_text(fp["baseUrl"], secrets)
    ce = doc.get("collectError")
    if isinstance(ce, dict):
        for key in ("message", "stderr"):
            if isinstance(ce.get(key), str):
                ce[key] = scrub_text(ce[key], secrets)
    return doc


PYTEST_EXIT_WHY = {2: "被中断", 3: "内部错误", 4: "用法错误", 5: "没有收集到用例"}


def _collect_error(rc: int, smoke: bool, stderr: str) -> dict | None:
    """pytest 退出码 != 0/1（0 正常、1 有用例失败）都是"这一轮没跑成"。"""
    if rc in (0, 1):
        return None
    why = PYTEST_EXIT_WHY.get(rc, "非预期退出码")
    message = f"pytest 退出码 {rc}（{why}）"
    if rc == 5 and smoke:
        message += "：-m smoke 没有匹配到用例，先确认 plan 的 tags 含 @smoke 并重跑 aatpy gen"
    return {"exitCode": rc, "message": message, "stderr": (stderr or "")[-800:]}


def _no_tests_error(rc: int, smoke: bool, stderr: str) -> dict:
    """退出码 0/1 但收集到 0 条用例：同样是空跑，不能算成功。"""
    message = "pytest 收集到 0 条用例（一条都没跑）"
    if smoke:
        message += "：-m smoke 没有匹配到用例，先确认 plan 的 tags 含 @smoke 并重跑 aatpy gen"
    return {"exitCode": rc, "message": message, "stderr": (stderr or "")[-800:]}


def _case_key(name: str) -> str:
    """events/shots 里的名字统一成 CASE-01（老 run 里可能写成 test_case_01）。"""
    m = runner.CASE_RE.search(str(name or ""))
    return f"CASE-{m.group(1)}" if m else str(name)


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
            entry = by_case.setdefault(_case_key(rec.get("caseId", "?")), {"shots": []})
            shot = {"step": rec.get("step"), "label": rec.get("label"),
                    "file": rec.get("file"), "schemaVersion": rec.get("schemaVersion", 1)}
            for key in ("url", "title", "textLength", "visibleElements", "blank", "warnings"):
                if key in rec:
                    shot[key] = rec[key]
            entry["shots"].append(shot)
    events_dir = run_dir / "events"
    if events_dir.is_dir():
        for f in sorted(events_dir.glob("*.jsonl")):
            entry = by_case.setdefault(_case_key(f.stem), {"shots": []})
            entry["events"] = str(f)
    return {"enabled": bool(by_case), "byCase": by_case}


def _ask_headed(flags: dict, config: dict, root: Path | None = None) -> bool:
    """开跑前问一次"要不要看过程"。

    优先级（0.10.1 / #215 P1）：--headed > 最新 scope 决策的 payload.headed（bool）
    > --no-ask > runner.options.headed > 交互询问 > False。

    - scope 决策就是开工第 7 问的答案（问一次记一整个任务），所以它压过
      `--no-ask` 与 config；`--no-ask` 仍压过 runner.options.headed（旧合同不变），
      只是不再打印询问；
    - 只在**交互终端**里问：AI 客户端/CI 没有 TTY，问会挂住流程；`--json` 也不问；
    - 非 TTY / --json 下若 scope 或 config 已有决定，仍直接采用该决定，不询问。
    """
    if flags.get("headed"):
        return True
    if root is not None:
        scope = latest_scope_decision(root)
        payload = scope.get("payload") if isinstance(scope, dict) else None
        if isinstance(payload, dict) and isinstance(payload.get("headed"), bool):
            return payload["headed"]
    if flags.get("no-ask"):
        return False
    options = (config.get("runner") or {}).get("options") or {}
    if "headed" in options:
        return bool(options["headed"])
    if flags.get("json") or not sys.stdin.isatty():
        return False
    try:
        answer = input("要不要显示浏览器窗口（看得见它在操作）？[y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in ("y", "yes", "是")


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    config = load_config(root)
    _warn_auth_expiry(root, config)
    try:
        plan = load_plan(root)
    except PlanError:
        plan = None

    # `--run` 不带值时解析器会给 True；Path / True 是 TypeError → 必须先当用法错误拦下
    requested = flags.get("run")
    if requested is not None and (not isinstance(requested, str) or not requested.strip()):
        raise usage("--run 需要一个运行 id 字符串", code="usage.bad-value",
                    fix="省略 --run 让工具自动生成；确要指定就写 aatpy run --run 20261214-101010-abcd")
    # `--driver` 显式覆盖 runner.kind：pytest 走 Python 执行器、node 强制 Node、省略按 runner.kind
    driver_flag = flags.get("driver")
    if driver_flag is not None and driver_flag not in ("node", "pytest"):
        raise usage(f"--driver 只支持 node 或 pytest，实际 {driver_flag!r}", code="usage.bad-value",
                    fix="aatpy run --driver node（Node 执行器）或 --driver pytest（Python 执行器）；"
                        "省略则按 .aat/config.json 的 runner.kind")
    # v0.9.10（0.9.6 反馈 1.1）：--workers / --trace 覆盖本轮执行参数（不改 config / 生成物）
    workers_flag = flags.get("workers")
    workers = None
    if workers_flag is not None:
        if (isinstance(workers_flag, bool) or not isinstance(workers_flag, str)
                or not workers_flag.strip().isdigit()):
            raise usage(f"--workers 需要一个正整数：{workers_flag!r}", code="usage.bad-value",
                        fix="aatpy run --workers 1（1 = 串行；省略 = Playwright 默认）")
        workers = int(workers_flag.strip())
        if workers < 1:
            raise usage(f"--workers 必须 ≥ 1：{workers_flag}", code="usage.bad-value",
                        fix="aatpy run --workers 1")
    trace_flag = flags.get("trace")
    trace = None
    if trace_flag is not None:
        from aatpy.core.gen_node import TRACE_MODES
        if isinstance(trace_flag, bool) or str(trace_flag) not in TRACE_MODES:
            raise usage(f"--trace 只支持 {' / '.join(TRACE_MODES)}：{trace_flag!r}", code="usage.bad-value",
                        fix="aatpy run --trace off")
        trace = str(trace_flag)
    # v0.9.18 / #184：run --timeout <秒>（Node-only，覆盖 test 级 timeout）
    timeout_flag = flags.get("timeout")
    try:
        test_timeout = parse_run_timeout_flag(timeout_flag)
    except RunTimeoutUsageError as e:
        raise usage(str(e), code="usage.bad-value", fix=e.fix) from None
    # 资产来源（additive provenance）：先算并校验；meta 坏/缺/不一致 → content 1，不跑/不写结果
    provenance = compute_provenance(root)
    early_node = (driver_flag == "node" or (
        driver_flag is None and (config.get("runner") or {}).get("kind", "playwright-node") == "playwright-node"))
    if workers is not None and not early_node:
        raise usage("--workers 只对 Node 执行器生效（pytest 栈没装 pytest-xdist）", code="usage.bad-value",
                    fix="去掉 --workers，或改用 Node 执行器（runner.kind=playwright-node / --driver node）")
    if test_timeout is not None and not early_node:
        raise usage("--timeout 只对 Node 执行器生效（pytest 栈用 steps[].timeout，step 级）",
                    code="usage.bad-value",
                    fix="去掉 --timeout 改用 plan 的 steps[].timeout；或改用 Node 执行器"
                        "（runner.kind=playwright-node / --driver node）")

    # 0.10.1 / #215：开跑前校验 lock 与生成物新鲜度（--smoke 同样拦；失败不建 run 目录、不启动执行器）。
    # lock / gen.json 都不存在时 no-op，保持旧 fixture 直接 run 的兼容行为。
    check_run_freshness(root, plan)

    # runId 与本次命令的审计 runId 对齐（docs/04：一次命令调用一个 runId）：
    # 否则 results.json 里的 runId 在 .aat/logs/ 下没有同名日志，`log show <runId>` 报
    # content.run-not-found（0.9.6 实测）。--no-log（无 logger）时仍自己生成。
    log = ctx.get("log")
    logger_run_id = getattr(log, "run_id", None) if log is not None else None
    if (requested or "").strip():
        run_id = requested.strip()
    elif isinstance(logger_run_id, str) and logger_run_id.strip():
        run_id = logger_run_id.strip()
    else:
        run_id = _run_id()
    run_dir = root / ".aat" / "runs" / run_id
    if not requested:
        # 已有同名 run 目录（同一秒撞号 / 旧 run）：换一个，别覆盖上一轮结果
        for _ in range(100):
            if not run_dir.exists():
                break
            run_id = (logger_run_id.strip() + "-" + _run_id()[-4:]
                      if isinstance(logger_run_id, str) and logger_run_id.strip() else _run_id())
            run_dir = root / ".aat" / "runs" / run_id
    raw = run_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)

    base_url = config.get("baseUrl")
    base_secrets = url_secrets(base_url) if isinstance(base_url, str) else []
    if base_url:
        from aatpy.core.net import reachable
        ok, why = reachable(base_url)
        if not ok:
            raise env(scrub_text(f"目标站点连不上：{base_url}（{why}）", base_secrets),
                      code="env.site-unreachable",
                      fix="确认地址/端口、是否要走 VPN、服务是否已启动；改好后重跑（本轮没有执行任何用例）")

    tests_dir = (config.get("runner") or {}).get("testDir", "tests")
    if not (root / tests_dir).exists():
        raise env(f"没有测试目录 {tests_dir}", code="env.tests-missing", fix="先跑 aat gen")

    headed = _ask_headed(flags, config, root)
    # 执行器选择：--driver 显式覆盖 runner.kind（docs/02 的承诺）；省略时按 runner.kind。
    # Node 执行器不依赖 greenlet（公司机被应用控制拦时用）。
    runner_kind = (config.get("runner") or {}).get("kind", "playwright-node")
    if driver_flag == "pytest":
        use_node = False
    elif driver_flag == "node":
        use_node = True
    else:
        use_node = runner_kind == "playwright-node"
    if use_node:
        trace = _storage_safe_trace(plan, trace)
        from aatpy.core.node_runner import run_node
        results, code = run_node(root, run_dir, config, headed=headed, workers=workers, trace=trace,
                                 test_timeout=test_timeout)
        results = _scrub_run_doc(results, base_secrets)
        results = _with_provenance(results, provenance)
        setup = collect_setup(root, plan)
        if setup:
            results["setup"] = setup
        hint = safe_delete_hint(results)
        if hint is not None:
            results["hints"] = [hint]
        (run_dir / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n",
                                              encoding="utf-8")
        summary = results["summary"]
        data = {"runId": run_id, "results": str((run_dir / "results.json").relative_to(root).as_posix()),
                "summary": summary, "runner": "playwright-node"}
        if hint is not None:
            data["hints"] = [hint]
        return {"data": data, "exitCode": code}

    report_path = raw / "report.json"
    opts = (config.get("runner") or {}).get("options") or {}
    # 统一读 runner.options.tracing；旧键 trace（docs/02 曾这么写）仍生效，但提醒迁移
    tracing = opts.get("tracing")
    if "tracing" not in opts and "trace" in opts:
        tracing = opts.get("trace")
        print("warning: runner.options.trace 已弃用，请改用 runner.options.tracing"
              "（本次已按旧键执行）", file=sys.stderr)
    if trace is not None:
        tracing = trace
    artifacts = run_dir / "test-results"
    cmd = runner.build_command(tests_dir, report_path, smoke=bool(flags.get("smoke")),
                               output_dir=artifacts, tracing=tracing,
                               channel=(config.get("browser") or {}).get("channel", "chrome"),
                               base_url=config.get("baseUrl"), headed=headed)
    started = time.time()
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ,
                               "AAT_SHOTS_DIR": str(run_dir / "shots"),
                               "AAT_EVIDENCE_DIR": str(run_dir / "events"),
                               **shot_env(config)})
    duration_ms = int((time.time() - started) * 1000)
    # R7：pytest 的 stderr 可能回显 URL/凭据片段；先清洗，再写 results / detail / 报错
    safe_stderr = scrub_text(proc.stderr or "", base_secrets)

    collect_error = _collect_error(proc.returncode, bool(flags.get("smoke")), safe_stderr)
    if not report_path.exists():
        if collect_error is None:
            raise env("pytest 没有产出 JSON 报告（没装 pytest-json-report？）",
                      code="env.run-report-missing",
                      fix="Python 执行器需要 pytest-json-report：pip install -r requirements-pytest.txt"
                          "（离线包默认 Node 栈（runner.kind=playwright-node）；离线包随带 13 个 win_amd64 wheels，"
                          "需离线 Python 栈时运行包根 install-python.cmd；联网环境也可 pip install），"
                          "确认 pytest 参数没被 conftest 改掉",
                      detail={"exitCode": proc.returncode, "stderr": safe_stderr[-800:]})
        parts = {"cases": [], "summary": {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "flaky": 0}}
    else:
        parts = runner.parse_parts(report_path, plan)
    if collect_error is None and parts["summary"]["total"] == 0:
        collect_error = _no_tests_error(proc.returncode, bool(flags.get("smoke")), safe_stderr)
    runner.collect_traces(artifacts, parts["cases"])
    evidence = _evidence(run_dir)
    for c in parts["cases"]:
        ev = evidence["byCase"].get(c["id"])
        arts = c.setdefault("artifacts", {})
        if ev:
            arts["shots"] = [f".aat/runs/{run_id}/shots/{s['file']}" for s in ev["shots"]]
            if "events" in ev:
                # 记真实文件名（老 run 的 events 可能叫 test_case_01.jsonl）
                arts["events"] = Path(ev["events"]).resolve().relative_to(Path(root).resolve()).as_posix()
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
        "provenance": provenance,
        "cases": parts["cases"],
    }
    if collect_error is not None:
        doc["collectError"] = collect_error
    _scrub_run_doc(doc, base_secrets)
    setup = collect_setup(root, plan)
    if setup:
        doc["setup"] = setup
    hint = safe_delete_hint(doc)
    if hint is not None:
        doc["hints"] = [hint]
    (run_dir / "results.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if collect_error is not None:
        raise content(f"pytest 没有跑出结果：{collect_error['message']}", code="content.run-failed",
                      fix="检查 tests/ 下是否有用例；用 --smoke 时确认 plan 的 tags 含 @smoke 且已重跑 aatpy gen",
                      detail={"runId": run_id, "exitCode": proc.returncode,
                              "results": f".aat/runs/{run_id}/results.json"})

    failed = doc["summary"]["failed"]
    data = {"runId": run_id, "summary": doc["summary"],
            "results": f".aat/runs/{run_id}/results.json",
            "exitCode": 1 if failed else 0}
    if hint is not None:
        data["hints"] = [hint]
    return {"data": data, "exitCode": EXIT["CONTENT"] if failed else EXIT["OK"]}


def render(d):
    s = d["summary"]
    head = f"跑完 {s['total']} 条：{s['passed']} 通过 / {s['failed']} 失败 / {s['skipped']} 跳过"
    tail = f"结果：{d['results']}"
    nxt = "" if not s["failed"] else "\n下一步：aatpy triage（或先看 results.json 的 error）"
    out = f"{head}\n{tail}{nxt}"
    for hint in d.get("hints") or []:
        out += f"\n提示：{hint.get('message', '')}"
    return out
