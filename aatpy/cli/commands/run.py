"""run —— 调 Node 执行器，产出 .aat/runs/<run-id>/results.json。"""
import json
import random
import string
import sys
from datetime import datetime
from pathlib import Path

from aatpy.core.config import ensure_node_only_stack, load_config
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
    ensure_node_only_stack(config)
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
    trace = _storage_safe_trace(plan, trace)
    run_dir.mkdir(parents=True, exist_ok=True)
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


def render(d):
    s = d["summary"]
    head = f"跑完 {s['total']} 条：{s['passed']} 通过 / {s['failed']} 失败 / {s['skipped']} 跳过"
    tail = f"结果：{d['results']}"
    nxt = "" if not s["failed"] else "\n下一步：aatpy triage（或先看 results.json 的 error）"
    out = f"{head}\n{tail}{nxt}"
    for hint in d.get("hints") or []:
        out += f"\n提示：{hint.get('message', '')}"
    return out
