/**
 * 清单层：lint（五条硬规则）+ lock（sha256 冻结）。
 *
 * 设计见 docs/01-WORKFLOW.md 阶段 2 与 docs/03-DATA-MODEL.md 的 plan 一节。
 * 规则全部由脚本判，不靠模型自觉——这是"测什么"唯一的硬约束。
 */
import { createHash } from 'node:crypto';

export const ASSERT_TYPES = ['text', 'visible', 'count', 'rowCount', 'url', 'value', 'api', 'poll', 'custom'];
export const CATEGORIES = ['render', 'search', 'paging', 'boundary', 'validation', 'permission', 'flow'];
export const ACTIONS = ['goto', 'fill', 'click', 'select', 'check', 'press', 'upload', 'waitForResponse', 'hover'];
const NEEDS_EXPECTED = new Set(['text', 'count', 'rowCount', 'value', 'api', 'poll']);

const hash = (obj) => createHash('sha256').update(JSON.stringify(obj)).digest('hex');

/** 计算 plan 的稳定哈希（lock 与 gen 校验都用它） */
export const planHash = (plan) => `sha256:${hash(plan)}`;

const anchorIdsOf = (caseItem) => {
  const ids = [];
  for (const s of caseItem.steps ?? []) if (s.anchorId) ids.push(s.anchorId);
  if (caseItem.assert?.anchorId) ids.push(caseItem.assert.anchorId);
  return ids;
};

/**
 * @returns {{rule:string, caseId:string|null, message:string, fixHint:string}[]}
 */
export function lint(plan, { facts = [], config } = {}) {
  const violations = [];
  const push = (rule, caseId, message, fixHint) => violations.push({ rule, caseId, message, fixHint });
  const known = new Set(facts.flatMap((f) => (f.anchors ?? []).map((a) => a.id)));
  const maxP0 = config?.guards?.maxP0 ?? 8;

  if (!plan || typeof plan !== 'object') return [{ rule: 'plan.shape', caseId: null, message: 'plan 不是对象', fixHint: '检查 plan.json 的 JSON 结构' }];
  if (!Array.isArray(plan.cases) || plan.cases.length === 0) {
    push('plan.empty', null, '清单里没有用例', '至少写一条：case 要有步骤与期望');
    return violations;
  }

  for (const c of plan.cases) {
    const id = c.id ?? '(无 id)';
    if (!c.id || !/^CASE-\d+$/.test(c.id)) push('case.id', id, '用例 id 必须形如 CASE-01', '改成 CASE-01、CASE-02…');

    // 1. 期望非空且类型在词表里
    const a = c.assert;
    if (!a || !a.type) {
      push('assert.missing', id, '没有断言（没有断言的用例不算用例）', '加 assert: { type: "text", anchorId: "anchor-3", expected: "…" }');
    } else if (!ASSERT_TYPES.includes(a.type)) {
      push('assert.type', id, `断言类型 ${a.type} 不在词表：${ASSERT_TYPES.join('|')}`, '换一个词表内的类型，或走 custom + needsHumanReview');
    } else if (NEEDS_EXPECTED.has(a.type) && (a.expected === undefined || a.expected === '')) {
      push('assert.expected', id, `${a.type} 断言必须有 expected`, '写预期值；不确定就说明还没想清楚');
    } else if (a.type === 'url' && !a.pattern && !a.expected) {
      push('assert.expected', id, 'url 断言必须有 pattern', '写 pattern，如 "**/list.html" 或 "re:^/order/.*$"');
    }

    // 2. 锚点必须来自事实卡
    for (const anchorId of anchorIdsOf(c)) {
      if (known.size && !known.has(anchorId)) {
        push('anchor.unknown', id, `引用了不存在的锚点 ${anchorId}`, '只引用 .aat/facts/*.json 里的 anchor.id，先跑 aat recon');
      }
    }

    // 3. 优先级
    if (!['P0', 'P1', 'P2', 'P3'].includes(c.priority)) {
      push('case.priority', id, `优先级 ${c.priority ?? '(空)'} 不在 P0–P3`, '补 priority，冒烟集只放 P0');
    }

    // 5. custom 断言必须人审
    if (a?.type === 'custom' && c.needsHumanReview !== true) {
      push('assert.custom', id, 'custom 断言必须标 needsHumanReview: true', '标上，并在评审时由人看代码片段');
    }

    // 步骤动作在词表内
    for (const [i, s] of (c.steps ?? []).entries()) {
      if (!ACTIONS.includes(s.action)) {
        push('step.action', id, `第 ${i + 1} 步的 action=${s.action} 不在词表`, `用 ${ACTIONS.join('|')}`);
      }
    }
  }

  // 4. 覆盖类别：每类要么有用例、要么写进 notCovered
  const covered = new Set(plan.cases.map((c) => c.category).filter(Boolean));
  const declared = new Set((plan.notCovered ?? []).map((n) => (n.what ?? '').trim()));
  for (const cat of CATEGORIES) {
    if (!covered.has(cat)) {
      const declaredThis = [...declared].some((d) => d.includes(cat));
      if (!declaredThis) {
        push('coverage.category', null, `覆盖类别 ${cat} 既没有用例也没写进 notCovered`, `补一条 ${cat} 用例，或在 notCovered 里写清为什么不测`);
      }
    }
  }

  // 3'. P0 数量上限
  const p0 = plan.cases.filter((c) => c.priority === 'P0').length;
  if (p0 > maxP0) {
    push('smoke.too-many', null, `P0 用例 ${p0} 条，超过冒烟上限 ${maxP0}`, '把次要的降成 P1；冒烟集要能 5 分钟内跑完');
  }

  return violations;
}

/** 冻结：返回 {hash, lockedAt, cases}，gen 会校验 hash 一致 */
export function lock(plan) {
  return { schemaVersion: 1, hash: planHash(plan), lockedAt: new Date().toISOString(), cases: plan.cases.length };
}
