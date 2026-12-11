/**
 * aat triage —— 失败归因：规则给候选，模型定性质，--apply 合并。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：--apply 后仍有未定性 → exit 1。
 */
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { content } from '../../core/errors.mjs';
import { decisionsDir, ensureDir, runsDir, toRel } from '../../core/paths.mjs';
import { triageRun, applyDecisions } from '../../core/triage.mjs';
import { table } from '../render.mjs';

export const meta = {
  name: 'triage',
  summary: '规则初判失败原因',
  usage: 'aat triage [--run <run-id>] [--apply] [--json]',
};

function latestRun(root) {
  const dir = runsDir(root);
  if (!existsSync(dir)) return null;
  const ids = readdirSync(dir).filter((d) => existsSync(join(dir, d, 'results.json'))).sort();
  return ids.at(-1) ?? null;
}

export async function run(ctx) {
  const runId = ctx.flags.run ?? latestRun(ctx.root);
  if (!runId) {
    throw content('没有可归因的运行结果', { code: 'no-run', fix: '先跑 aat run' });
  }
  const file = join(runsDir(ctx.root), runId, 'results.json');
  const runDoc = JSON.parse(readFileSync(file, 'utf8'));
  let doc = triageRun(runDoc);

  if (ctx.flags.apply) {
    const dir = decisionsDir(ctx.root);
    const decisions = existsSync(dir)
      ? readdirSync(dir).filter((f) => f.endsWith('.json')).map((f) => JSON.parse(readFileSync(join(dir, f), 'utf8')))
      : [];
    doc = applyDecisions(doc, decisions);
    ensureDir(runsDir(ctx.root));
    const out = join(ctx.root, '.aat', 'triage.json');
    writeFileSync(out, `${JSON.stringify(doc, null, 2)}\n`, 'utf8');
    ctx.log?.event('triage.apply', { runId, undetermined: doc.stillUndetermined, ignored: doc.ignoredDecisions ?? 0 });
    const exitCode = doc.stillUndetermined.length ? 1 : 0;
    return { data: { ...doc, path: toRel(ctx.root, out) }, exitCode };
  }

  return { data: doc };
}

export function render(d) {
  if (d.path) {
    if (!d.stillUndetermined.length) return `归因完成：${d.items.length} 条失败全部定性（${d.path}）`;
    return `还有 ${d.stillUndetermined.length} 条未定性：${d.stillUndetermined.join(', ')}\n下一步：aat decide --kind triage --file <json>，再 aat triage --apply`;
  }
  if (!d.items.length) return `这次没有失败（run ${d.runId}）`;
  const rows = d.items.map((i) => [i.caseId, i.title ?? '', i.ruleHits.join(', ') || '-', i.candidates[0]?.class ?? '未定性', (i.errorSignature ?? '').slice(0, 40)]);
  return table(['用例', '标题', '规则命中', '初判', '错误指纹'], rows);
}
