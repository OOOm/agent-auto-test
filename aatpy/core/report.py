"""报告渲染与交付闸门（Python 版，与 Node 版同结构）。"""
from aatpy.core.plan import PlanError, case_asserts  # noqa: F401


def _join_setup_tail(parts: list[str]) -> str:
    return f"（{'，'.join(parts)}）" if parts else ""


def render_setup_markdown(run: dict) -> list[str]:
    """准备步骤（`results.json.setup`）：只引用 runId/browserSessionId，不含凭据。"""
    setup = run.get("setup")
    if not isinstance(setup, dict) or not setup:
        return []
    lines = ["", "## 准备步骤（setup）", ""]
    login = setup.get("login")
    if isinstance(login, dict) and login.get("runId"):
        extra = []
        if login.get("browserSessionId"):
            extra.append(f"browserSessionId `{login['browserSessionId']}`")
        if login.get("save"):
            extra.append(f"保存到 `{login['save']}`")
        lines.append(f"- 登录：run-id `{login['runId']}`{_join_setup_tail(extra)}")
    for item in setup.get("recon") or []:
        if not isinstance(item, dict) or not item.get("runId"):
            continue
        extra = []
        if item.get("browserSessionId"):
            extra.append(f"browserSessionId `{item['browserSessionId']}`")
        lines.append(f"- 页面事实卡 `{item.get('page', '-')}`：run-id `{item['runId']}`"
                     f"{_join_setup_tail(extra)}")
    if len(lines) == 3:
        return []
    return lines


def render_markdown(run: dict, triage: dict | None, plan: dict | None, trace_ids=None) -> str:
    """trace_ids：report 实际归档到 evidence/traces/<CASE>/trace.zip 的用例。

    不传（None）时沿用旧行为（看 artifacts.trace）；传了就只给真归档过的用例出链接，
    避免 summary.md 里出现 404 链接。
    """
    archived = None if trace_ids is None else set(trace_ids)
    s = run.get("summary") or {}
    f = run.get("fingerprint") or {}
    lines = [
        f"# 测试报告 · {(plan or {}).get('feature', run.get('runId', ''))}",
        "",
        f"- run-id：`{run.get('runId')}`",
        f"- 环境：{f.get('os', '-')} · {f.get('browser', '-')} · {f.get('runner', '-')} · Python {f.get('node', '-')}",
        f"- 开始时间：{run.get('startedAt', '-')}",
        f"- 结果：{s.get('total', 0)} 条，{s.get('passed', 0)} 通过 / {s.get('failed', 0)} 失败 / {s.get('skipped', 0)} 跳过",
        "",
        "## 结果",
        "",
        "| 用例 | 标题 | 状态 | 耗时 | 证据 |",
        "|---|---|---|---|---|",
    ]
    for c in run.get("cases") or []:
        ev = []
        if c.get("artifacts", {}).get("shots"):
            ev.append(f"{len(c['artifacts']['shots'])} 张截图")
        if c.get("artifacts", {}).get("events"):
            ev.append("事件流")
        lines.append(f"| `{c['id']}` | {c.get('title', '')} | {c.get('status')} | {c.get('durationMs', 0)} ms | {'、'.join(ev) or '—'} |")

    lines += render_setup_markdown(run)

    lines += ["", "## 失败归因", ""]
    failed = [c for c in run.get("cases") or [] if c.get("status") == "failed"]
    if not failed:
        lines.append("无失败用例。")
    elif not triage:
        lines.append("有失败用例但没有归因（交付闸门会拒绝）：先跑 aatpy triage --apply。")
    else:
        lines += ["| 用例 | 定性 | 依据 | 建议动作 |", "|---|---|---|---|"]
        for it in triage.get("items") or []:
            lines.append(f"| `{it.get('caseId')}` | {it.get('class', '未定性')} | {it.get('rationale', '-')} | {it.get('action', '-')} |")

    lines += ["", "## 这一轮没测什么", ""]
    nc = (plan or {}).get("notCovered") or []
    lines += [f"- **{n.get('what')}**：{n.get('reason')}" for n in nc] if nc else ["（空 —— 交付闸门会拒绝这样的报告）"]

    lines += ["", "## 证据", ""]
    lines += ["| 用例 | 步骤截图 | 事件流 | trace |", "|---|---|---|---|"]
    for c in run.get("cases") or []:
        a = c.get("artifacts") or {}
        shots = f"{len(a['shots'])} 张（见下）" if a.get("shots") else "—"
        events = "[事件流](evidence/events/%s.jsonl)" % c["id"] if a.get("events") else "—"
        has_trace = (c["id"] in archived) if archived is not None else bool(a.get("trace"))
        trace = "[trace](evidence/traces/%s/trace.zip)" % c["id"] if has_trace else "—"
        lines.append(f"| `{c['id']}` | {shots} | {events} | {trace} |")
    for c in run.get("cases") or []:
        shots = (c.get("artifacts") or {}).get("shots") or []
        if not shots:
            continue
        lines += ["", f"### {c['id']}", ""]
        for s in c.get("shotIndex") or []:
            where = "断言前" if s.get("step") == 99 else f"第 {s.get('step')} 步"
            lines.append(f"- {where} · {s.get('label', '')} · [看截图](evidence/shots/{s.get('file')})")
    return "\n".join(lines) + "\n"


def check(run: dict, triage: dict | None, plan: dict | None, report_text: str) -> list[str]:
    problems = []
    total = int((run.get("summary") or {}).get("total") or 0)
    if total == 0:
        problems.append("这一轮没有用例（total=0，一条用例都没跑）：先确认 tests/ 下有用例、--smoke 的选择器能匹配到")

    failed = [c for c in run.get("cases") or [] if c.get("status") == "failed"]

    if triage and triage.get("runId") and triage.get("runId") != run.get("runId"):
        problems.append(f"归因不是这一轮的（triage.runId={triage.get('runId')}，本轮 {run.get('runId')}）")

    undetermined = [i for i in (triage or {}).get("items") or [] if not i.get("class") or i.get("class") == "未定性"]
    if undetermined:
        problems.append(f"有 {len(undetermined)} 条失败未定性：{', '.join(i['caseId'] for i in undetermined)}")

    missing = [c for c in failed if not any(i.get("caseId") == c["id"] for i in (triage or {}).get("items") or [])]
    if missing:
        problems.append(f"有失败用例没进归因表：{', '.join(c['id'] for c in missing)}")

    if not ((plan or {}).get("notCovered") or []):
        problems.append('notCovered 为空：必须写清"这一轮没测什么"')

    if run.get("runId") not in (report_text or ""):
        problems.append("报告里没有 run-id（无法回溯）")
    if "这一轮没测什么" not in (report_text or ""):
        problems.append('报告缺少"这一轮没测什么"一节')

    custom_unreviewed = [c for c in (plan or {}).get("cases") or []
                         if isinstance(c, dict)
                         and any(a.get("type") == "custom" for a in case_asserts(c))
                         and c.get("needsHumanReview") is not True]
    if custom_unreviewed:
        problems.append(f"custom 断言未人审：{', '.join(c['id'] for c in custom_unreviewed)}")

    # 失败用例必须有证据：不看 evidence.enabled，关掉采集也不能让闸门放行
    no_shots = [c for c in failed if not (c.get("artifacts") or {}).get("shots")]
    if no_shots:
        tail = "" if run.get("evidence", {}).get("enabled") else "（本轮 evidence.enabled=false，完全没采证据）"
        problems.append(f"有失败用例没有截图：{', '.join(c['id'] for c in no_shots)}（必须给证据）{tail}")
    return problems
