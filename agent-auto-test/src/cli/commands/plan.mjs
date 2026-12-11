/**
 * aat plan —— lint（五条硬规则）/ lock（冻结基线）。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：lint 不过 → exit 1；lock 之后 gen 会校验 hash。
 */
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { content, usage } from '../../core/errors.mjs';
import { ensureDir, factsDir, aatDir } from '../../core/paths.mjs';
import { lint, lock } from '../../core/plan.mjs';
import { validate, loadSchema, checkVersion } from '../../core/validate.mjs';

export const meta = {
  name: 'plan',
  summary: 'plan lint / plan lock',
  usage: 'aat plan <lint|lock> [--json]',
};

export function loadPlan(root) {
  const p = join(root, 'plan.json');
  if (!existsSync(p)) {
    throw content('没有 plan.json', {
      code: 'plan-missing',
      fix: '在项目根写 plan.json（结构见 docs/03-DATA-MODEL.md），或按 references/test-design-checklist.md 先设计清单',
    });
  }
  let doc;
  try {
    doc = JSON.parse(readFileSync(p, 'utf8'));
  } catch (e) {
    throw content(`plan.json 不是合法 JSON：${e.message}`, { code: 'plan-bad-json', fix: '检查引号与逗号' });
  }
  return checkVersion(doc);   // 版本过新 → env.*（exit 3），不要包成内容错误
}

export function loadFacts(root) {
  const dir = factsDir(root);
  if (!existsSync(dir)) return [];
  return readdirSync(dir).filter((f) => f.endsWith('.json'))
    .map((f) => checkVersion(JSON.parse(readFileSync(join(dir, f), 'utf8'))));
}

export async function run(ctx) {
  const sub = ctx.sub ?? 'lint';
  const plan = loadPlan(ctx.root);
  const facts = loadFacts(ctx.root);

  if (sub === 'lint') {
    const { valid, errors } = validate(plan, loadSchema('plan'));
    const violations = lint(plan, { facts, config: ctx.config });
    if (!valid) {
      for (const e of errors) violations.push({ rule: 'schema', caseId: null, message: `${e.path} ${e.msg}`, fixHint: '按 docs/03 的 plan 结构改' });
    }
    return { data: { violations, cases: plan.cases?.length ?? 0 }, exitCode: violations.length ? 1 : 0 };
  }

  if (sub === 'lock') {
    const violations = lint(plan, { facts, config: ctx.config });
    if (violations.length) {
      return { data: { locked: false, violations }, exitCode: 1 };
    }
    const doc = lock(plan);
    ensureDir(aatDir(ctx.root));
    const out = join(aatDir(ctx.root), 'plan.lock.json');
    writeFileSync(out, `${JSON.stringify(doc, null, 2)}\n`, 'utf8');
    ctx.log?.event('plan.lock', { hash: doc.hash, cases: doc.cases });
    return { data: { locked: true, ...doc, path: '.aat/plan.lock.json' } };
  }

  throw usage(`未知的 plan 子命令：${sub}`, { code: 'unknown-subcommand', fix: '可用：lint / lock' });
}

export function render(d) {
  if (d.locked) return `已冻结：${d.path}\n  hash：${d.hash}\n  用例：${d.cases} 条\n下一步：aat gen`;
  if (d.violations?.length) {
    return [`${d.violations.length} 条第违规：`, ...d.violations.map((v, i) => `${i + 1}. [${v.rule}] ${v.caseId ?? '-'} ${v.message}\n   改法：${v.fixHint}`)].join('\n');
  }
  return `清单通过：${d.cases} 条用例，0 违规`;
}
