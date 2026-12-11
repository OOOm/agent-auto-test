/**
 * 交付物：summary.md + 交付闸门 --check。
 *
 * 闸门强制两件事：每条失败有定性；notCovered 非空（"这轮没测什么"必须写）。
 */
const pct = (n, d) => (d ? `${((n / d) * 100).toFixed(0)}%` : '0%');

export function renderSummary({ run, triage, plan }) {
  const s = run.summary ?? {};
  const lines = [];
  lines.push(`# 测试报告 · ${plan?.feature ?? run.runId}`);
  lines.push('');
  lines.push(`- run-id：\`${run.runId}\``);
  lines.push(`- 提交：\`${run.fingerprint?.gitCommit ?? '-'}\`${run.fingerprint?.gitDirty ? '（工作区有未提交改动）' : ''}`);
  lines.push(`- 环境：${run.fingerprint?.os ?? '-'} · ${run.fingerprint?.browser ?? '-'} · node ${run.fingerprint?.node ?? '-'} · runner ${run.fingerprint?.runner ?? '-'}`);
  lines.push(`- 耗时：${((run.durationMs ?? 0) / 1000).toFixed(1)} s`);
  lines.push('');
  lines.push('## 结果');
  lines.push('');
  lines.push('| 总数 | 通过 | 失败 | 跳过 | 抖动 |');
  lines.push('|---|---|---|---|---|');
  lines.push(`| ${s.total ?? 0} | ${s.passed ?? 0} | ${s.failed ?? 0} | ${s.skipped ?? 0} | ${s.flaky ?? 0} |`);
  lines.push('');
  lines.push(`通过率 ${pct(s.passed ?? 0, s.total ?? 0)}。`);
  lines.push('');

  lines.push('## 失败归因');
  lines.push('');
  const failed = (triage?.items ?? []);
  if (!failed.length) {
    lines.push('无失败用例。');
  } else {
    lines.push('| 用例 | 定性 | 依据 | 规则命中 | 建议动作 |');
    lines.push('|---|---|---|---|---|');
    for (const it of failed) {
      lines.push(`| ${it.caseId} ${it.title ?? ''} | ${it.class ?? '未定性'} | ${(it.rationale ?? '').slice(0, 80)} | ${(it.ruleHits ?? []).join(', ') || '-'} | ${it.action ?? '-'} |`);
    }
  }
  lines.push('');

  lines.push('## 证据');
  lines.push('');
  const withShots = (run.cases ?? []).filter((c) => c.shotIndex?.length);
  const withArtifacts = (run.cases ?? []).filter((c) => c.artifacts && Object.keys(c.artifacts).length);
  if (!withShots.length && !withArtifacts.length) {
    lines.push('本轮没有证据。生成物里带 `shot()` 与证据 fixture 才会采集；手工写的用例需要自己调用。');
  } else {
    lines.push('| 用例 | 步骤截图 | 网络/控制台 | Trace | 失败截图 |');
    lines.push('|---|---|---|---|---|');
    for (const c of run.cases ?? []) {
      const shots = c.shotIndex?.length ? `${c.shotIndex.length} 张（见下）` : '—';
      const ev = c.artifacts?.events ? `[事件流](evidence/events/${c.id}.jsonl)` : '—';
      const tr = c.artifacts?.trace ? `[trace](evidence/traces/${c.id}/trace.zip)` : '—';
      const fs = c.artifacts?.failureShot ? `[截图](evidence/traces/${c.id}/${c.artifacts.failureShot.split('/').pop()})` : '—';
      if (shots === '—' && ev === '—' && tr === '—' && fs === '—') continue;
      lines.push(`| ${c.id} | ${shots} | ${ev} | ${tr} | ${fs} |`);
    }
    lines.push('');
    if ((run.cases ?? []).some((c) => c.artifacts?.trace)) {
      lines.push(`回放：\`aat replay ${run.runId}\`（或 \`npx playwright show-trace <trace 路径>\`，含每步 DOM 快照、网络、控制台）。`);
      lines.push('');
    }

    for (const c of withShots) {
      lines.push(`#### ${c.id} 截图`);
      lines.push('');
      for (const s of c.shotIndex) {
        lines.push(`- ${s.step === 99 ? '断言前' : `第 ${s.step} 步`} · ${s.label} · [看截图](evidence/shots/${s.file})`);
      }
      lines.push('');
    }
  }

  lines.push('## 这一轮没测什么');
  lines.push('');
  if ((plan?.notCovered ?? []).length) {
    for (const n of plan.notCovered) lines.push(`- **${n.what}**：${n.reason}`);
  } else {
    lines.push('（空 —— 交付闸门会拒绝这样的报告）');
  }
  lines.push('');
  return lines.join('\n');
}

/** 六条交付校验 */
export function check({ run, triage, plan, reportText }) {
  const problems = [];
  const failedCases = (run.cases ?? []).filter((c) => c.status === 'failed');

  if (triage?.runId && triage.runId !== run.runId) {
    problems.push(`归因不是这一轮的（triage.runId=${triage.runId}，本轮 ${run.runId}）：先 aat triage --run ${run.runId} --apply`);
  }
  const undetermined = (triage?.items ?? []).filter((i) => !i.class || i.class === '未定性');
  if (undetermined.length) problems.push(`有 ${undetermined.length} 条失败未定性：${undetermined.map((i) => i.caseId).join(', ')}`);

  const missing = failedCases.filter((c) => !(triage?.items ?? []).some((i) => i.caseId === c.id));
  if (missing.length) problems.push(`有失败用例没进归因表：${missing.map((c) => c.id).join(', ')}`);

  if (!(plan?.notCovered ?? []).length) problems.push('notCovered 为空：必须写清"这一轮没测什么"');

  if (!reportText?.includes(run.runId)) problems.push('报告里没有 run-id（无法回溯）');
  if (!reportText?.includes('这一轮没测什么')) problems.push('报告缺少"这一轮没测什么"一节');

  const customUnreviewed = (plan?.cases ?? []).filter((c) => c.assert?.type === 'custom' && c.needsHumanReview !== true);
  if (customUnreviewed.length) problems.push(`custom 断言未人审：${customUnreviewed.map((c) => c.id).join(', ')}`);

  // 有证据机制时，失败用例必须有截图（否则"红了但没证据"）
  const evidenceEnabled = Boolean(run.evidence?.enabled);
  if (evidenceEnabled) {
    const noShot = failedCases.filter((c) => !c.shotIndex?.length);
    if (noShot.length) problems.push(`失败用例没有截图：${noShot.map((c) => c.id).join(', ')}`);
  }

  return problems;
}
