/**
 * aat gen —— 由已冻结的 plan + facts 渲染用例。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：只读已 lock 的 plan；幂等；--dry-run 只列文件。
 */
import { readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { join } from 'node:path';
import { content } from '../../core/errors.mjs';
import { ensureDir, aatDir } from '../../core/paths.mjs';
import { planFiles, writeFiles, assertLockMatches } from '../../core/gen.mjs';
import { loadPlan, loadFacts } from './plan.mjs';
import { checkVersion } from '../../core/validate.mjs';

export const meta = {
  name: 'gen',
  summary: '由 plan + facts 渲染用例',
  usage: 'aat gen [--out tests] [--force] [--dry-run] [--json]',
};

export async function run(ctx) {
  const plan = checkVersion(loadPlan(ctx.root));
  const facts = loadFacts(ctx.root);
  if (!facts.length) {
    throw content('没有事实卡，无法渲染 locator', { code: 'facts-missing', fix: '先跑 aat recon --url <url>' });
  }
  assertLockMatches(ctx.root, plan);

  const files = planFiles(plan, facts);
  const manifestPath = join(aatDir(ctx.root), 'gen.json');
  const previous = (() => {
    try {
      const prev = JSON.parse(readFileSync(manifestPath, 'utf8'));
      return Object.fromEntries((prev.files ?? []).map((f) => [f.path, f.sha256]));
    } catch {
      return {};
    }
  })();
  const { written, skipped } = writeFiles(ctx.root, files, {
    dryRun: Boolean(ctx.flags.dryRun),
    force: Boolean(ctx.flags.force),
    previous,
  });

  if (!ctx.flags.dryRun) {
    // manifest 始终按"将生成的内容"写，verify 据此发现手改
    const manifest = { schemaVersion: 1, generatedAt: new Date().toISOString(), files: files.map((f) => ({ path: f.path, sha256: `sha256:${createHash('sha256').update(f.content).digest('hex')}` })) };
    ensureDir(aatDir(ctx.root));
    writeFileSync(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`, 'utf8');
    ctx.log?.event('gen.write', { files: manifest.files.map((f) => f.path) });
  }

  return { data: { written, skipped, dryRun: Boolean(ctx.flags.dryRun), files: files.map((f) => f.path) } };
}

export function render(d) {
  const head = d.dryRun ? '试运行：将写这些文件' : `已生成 ${d.written.length} 个文件`;
  const lines = [head];
  for (const w of d.written) lines.push(`  + ${w.path}  (${w.bytes} B)`);
  for (const s of d.skipped) lines.push(`  = ${s.path}  ${s.reason}`);
  if (!d.dryRun) lines.push('下一步：aat verify');
  return lines.join('\n');
}
