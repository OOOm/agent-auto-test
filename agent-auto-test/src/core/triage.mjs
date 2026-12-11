/**
 * 归因：规则先给候选，模型只做修正。
 *
 * 六条规则（docs/06-ROADMAP.md M3），命中即给出 A/B/C 初判与置信度；
 * 规则判不了的写「未定性」——编一个原因比说不知道更糟。
 */
const RULES = [
  { id: 'net-error', re: /net::ERR_|ECONNRESET|ECONNREFUSED|ENOTFOUND|socket hang up/i, class: 'C', confidence: 0.85,
    why: '网络层错误，通常是环境/网络抖动' },
  { id: 'rate-limit', re: /\b(429|502|503)\b|rate limit|too many requests/i, class: 'C', confidence: 0.8,
    why: '被限流或网关错误，不是产品逻辑问题' },
  { id: 'locator-missing', re: /strict mode violation|located? [^\n]*not found|waiting for (locator|selector)|resolved to 0 elements|element\(s\) not found/i, class: 'A', confidence: 0.7,
    why: '定位器失效，多半是用例/锚点问题，先手工过一遍再定性' },
  { id: 'assertion-failed', re: /expect\([^)]*\)\.(toBe|toHave|toContain|toMatch)[A-Za-z]*\(/i, class: 'B', confidence: 0.55,
    why: '断言不通过；若手工复现同样失败，按产品缺陷处理' },
  { id: 'api-business-error', re: /code:\s*(?!0\b)\d+|business error|业务异常|data\s*=\s*null/i, class: 'B', confidence: 0.6,
    why: '接口返回业务错误码或空数据，可能是产品缺陷' },
  { id: 'timeout-no-network', re: /Timeout \d+ms exceeded|timed out/i, class: 'C', confidence: 0.5,
    why: '超时但证据里没有请求记录，先怀疑环境' },
  { id: 'assertion-value-mismatch', re: /Expected (?:string|value|to have)|toHaveText|toHaveValue|toBe\(/i, class: 'B', confidence: 0.6,
    why: '断言值与实际不一致，若接口返回同样值则可能是产品缺陷' },
];

export function triageRun(runDoc) {
  const items = [];
  for (const c of runDoc.cases ?? []) {
    if (c.status !== 'failed') continue;
    const msg = `${c.error?.message ?? ''} ${c.error?.stackFirstLine ?? ''}`;
    const hits = RULES.filter((r) => r.re.test(msg));
    const ruleHits = hits.map((h) => h.id);
    const candidates = hits.map((h) => ({ class: h.class, rule: h.id, confidence: h.confidence, why: h.why }));
    items.push({
      caseId: c.id,
      title: c.title,
      errorSignature: c.error?.signature ?? '',
      ruleHits,
      candidates,
      evidence: [],
    });
  }
  return {
    schemaVersion: 1,
    runId: runDoc.runId,
    items,
    stillUndetermined: items.map((i) => i.caseId),
  };
}

/** 合并模型 decide 的定性；没有定性的留在 stillUndetermined */
export function applyDecisions(triageDoc, decisions = []) {
  const byCase = new Map();
  let ignored = 0;
  for (const d of decisions) {
    if (d.kind !== 'triage') continue;
    // 只认本轮的决策：没标 runId 的历史决策也不应用（宁可留未定性，也不跨轮污染 #27）
    if (d.payload?.runId !== triageDoc.runId) { ignored += 1; continue; }
    const caseId = d.payload?.caseId;
    if (caseId) byCase.set(caseId, d);
  }
  const items = triageDoc.items.map((it) => {
    const d = byCase.get(it.caseId);
    if (!d) return { ...it, class: '未定性' };
    return {
      ...it,
      class: d.payload?.class ?? '未定性',
      rationale: d.rationale,
      action: d.payload?.action ?? '',
      ruleHits: it.ruleHits,
      ruleAgreement: (it.candidates[0]?.class ?? '未定性') === (d.payload?.class ?? '未定性'),
    };
  });
  const stillUndetermined = items.filter((i) => !i.class || i.class === '未定性').map((i) => i.caseId);
  return { ...triageDoc, items, stillUndetermined, ignoredDecisions: ignored };
}
