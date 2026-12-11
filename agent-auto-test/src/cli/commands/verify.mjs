/**
 * aat verify —— 用例规范检查（静态、离线）。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：有违规 → exit 1。
 */
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { verify as runVerify } from '../../core/verify.mjs';

export const meta = {
  name: 'verify',
  summary: '用例规范检查（禁模式、断言数、标签）',
  usage: 'aat verify [--dir tests] [--json]',
};

export async function run(ctx) {
  const planFile = join(ctx.root, 'plan.json');
  const plan = existsSync(planFile) ? JSON.parse(readFileSync(planFile, 'utf8')) : undefined;
  const genFile = join(ctx.root, '.aat/gen.json');
  const genManifest = existsSync(genFile) ? JSON.parse(readFileSync(genFile, 'utf8')) : undefined;

  const { violations, stats } = runVerify({ root: ctx.root, plan, config: ctx.config, genManifest });
  return { data: { violations, stats }, exitCode: violations.length ? 1 : 0 };
}

export function render(d) {
  if (!d.violations.length) return `规范检查通过（${d.stats.files} 个文件 / ${d.stats.tests} 条 test）`;
  return [`${d.violations.length} 条违规：`, ...d.violations.map((v, i) => `${i + 1}. [${v.rule}] ${v.file} ${v.message}\n   改法：${v.fixHint}`)].join('\n');
}
