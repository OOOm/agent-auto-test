/**
 * aat report —— 渲染交付物 + 交付闸门。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：--check 不过 → exit 1，并列出缺什么。
 */
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync, copyFileSync, rmSync } from 'node:fs';
import { dirname } from 'node:path';
import { join } from 'node:path';
import { content } from '../../core/errors.mjs';
import { runsDir, toRel } from '../../core/paths.mjs';
import { renderSummary, check } from '../../core/report.mjs';
import { loadPlan } from './plan.mjs';

export const meta = {
  name: 'report',
  summary: '渲染交付物 + --check',
  usage: 'aat report [--run <run-id>] [--check] [--json]',
};

const latest = (root) => {
  const dir = runsDir(root);
  if (!existsSync(dir)) return null;
  const ids = readdirSyncSafe(dir).filter((d) => existsSync(join(dir, d, 'results.json'))).sort();
  return ids.at(-1) ?? null;
};
const readdirSyncSafe = (d) => { try { return readdirSync(d); } catch { return []; } };

export async function run(ctx) {
  const runId = ctx.flags.run ?? latest(ctx.root);
  if (!runId) throw content('没有可交付的运行结果', { code: 'no-run', fix: '先跑 aat run' });
  const runDoc = JSON.parse(readFileSync(join(runsDir(ctx.root), runId, 'results.json'), 'utf8'));
  const triageFile = join(ctx.root, '.aat/triage.json');
  const triageDoc = existsSync(triageFile) ? JSON.parse(readFileSync(triageFile, 'utf8')) : null;
  const plan = (() => { try { return loadPlan(ctx.root); } catch { return undefined; } })();

  const text = renderSummary({ run: runDoc, triage: triageDoc, plan });
  const outDir = join(ctx.root, ctx.config.report?.outDir ?? 'test-report');
  mkdirSync(outDir, { recursive: true });
  // 证据跟着报告走：截图、事件流、trace 全部复制进 test-report/evidence/，
  // 报告被单独归档时链接也不会断。
  const evDst = join(outDir, 'evidence');
  // 每轮重建，避免上一轮的截图/trace 混进来（报告要能对得上 run-id）
  rmSync(evDst, { recursive: true, force: true });
  rmSync(join(outDir, 'shots'), { recursive: true, force: true });
  const copyInto = (srcDir, sub) => {
    if (!existsSync(srcDir)) return;
    const dst = join(evDst, sub);
    mkdirSync(dst, { recursive: true });
    for (const f of readdirSync(srcDir)) {
      const abs = join(srcDir, f);
      if (!existsSync(abs)) continue;
      copyFileSync(abs, join(dst, f));
    }
  };
  copyInto(join(runsDir(ctx.root), runId, 'shots'), 'shots');
  copyInto(join(runsDir(ctx.root), runId, 'events'), 'events');
  for (const c of runDoc.cases ?? []) {
    if (c.artifacts?.trace) copyInto(dirname(join(ctx.root, c.artifacts.trace)), join('traces', c.id));
  }

  const out = join(outDir, 'summary.md');
  writeFileSync(out, text, 'utf8');

  const problems = check({ run: runDoc, triage: triageDoc, plan, reportText: text });
  return {
    data: { runId, path: toRel(ctx.root, out), problems, ok: problems.length === 0 },
    exitCode: ctx.flags.check && problems.length ? 1 : 0,
  };
}

export function render(d) {
  if (d.ok) return `报告已生成：${d.path}（交付闸门通过）`;
  return [`报告已生成：${d.path}`, '', '交付闸门未通过，缺这些：', ...d.problems.map((p, i) => `  ${i + 1}. ${p}`)].join('\n');
}
