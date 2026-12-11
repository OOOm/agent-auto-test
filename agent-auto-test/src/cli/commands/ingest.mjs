/**
 * aat ingest —— 解析 SVN 工作副本里的 Excel/Word，产出 .aat/sources/*.json。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：
 *   --probe 只探测不落盘（流程要求：先看它认到了什么，再决定要不要落盘）
 *   退出码 1 只用于"一条用例都没解析出来"；部分 sheet 失败记 warning 仍退 0
 */
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { content, usage } from '../../core/errors.mjs';
import { ingest as runIngest, probe as runProbe, loadConfig } from '../../ingest/index.mjs';
import { table } from '../render.mjs';

export const meta = {
  name: 'ingest',
  summary: '解析 SVN 工作副本里的 Excel/Word',
  usage: 'aat ingest --source <目录> [--probe] [--out .aat/sources] [--json]',
};

export async function run(ctx) {
  const source = ctx.flags.source;
  if (!source) {
    throw usage('缺 --source', {
      code: 'missing-arg',
      fix: 'aat ingest --source <svn 工作副本下的用例/手册目录>',
    });
  }
  const dir = resolve(ctx.root, source);
  if (!existsSync(dir)) {
    throw usage(`目录不存在：${dir}`, { code: 'bad-path', fix: '确认路径；svn update 由人做，命令不碰凭据' });
  }

  loadConfig(ctx.root);   // 让 .aat/config.json 里的同义词生效

  if (ctx.flags.probe) {
    const report = runProbe({ source: dir, cwd: ctx.root });
    return { data: { probe: true, ...report } };
  }

  const out = ctx.flags.out ?? '.aat/sources';
  const result = runIngest({ source: dir, out, cwd: ctx.root });
  return {
    data: { probe: false, ...result },
    exitCode: (result.totals?.cases ?? 0) === 0 ? 1 : 0,
  };
}

export function render(d) {
  if (d.probe) {
    const lines = [`扫描目录：${d.source}`, ''];
    for (const f of d.files ?? []) {
      const size = f.bytes ? `(${(f.bytes / 1024).toFixed(1)} KB, sha256 ${String(f.sha256 ?? '').slice(0, 8)}…)` : '';
      lines.push(`■ ${f.path}  ${size}`);
      if (f.kind === 'cases') {
        lines.push(`  sheet 共 ${f.sheets?.length ?? 0} 个，识别为用例表 ${f.caseSheets ?? 0} 个`);
        for (const s of f.sheets ?? []) {
          lines.push(`  · ${s.name}：${s.ok ? `表头在第 ${s.headerRow} 行，${s.rowCount} 条用例；认到的列：${(s.fields ?? []).join(', ')}` : '未识别表头，跳过'}`);
        }
      } else {
        lines.push(`  标题：${f.title ?? ''}`);
        lines.push(`  章节：${f.stats?.sections ?? 0}，步骤：${f.stats?.steps ?? 0}，表格：${f.stats?.tables ?? 0}，图片：${f.stats?.images ?? 0}`);
        if (f.quotedTexts?.length) lines.push(`  可能的文案（断言期望值候选）：${f.quotedTexts.slice(0, 6).map((q) => q.text ?? q).join(' / ')}`);
      }
      lines.push('');
    }
    if (d.skipped?.length) lines.push(`跳过：${d.skipped.map((s) => s.path).join(', ')}`);
    return lines.join('\n');
  }
  const t = d.totals ?? d.cases?.totals ?? {};
  return [
    `已落盘：${d.outDir}`,
    `  用例 ${t.cases ?? 0} 条 / sheet ${t.sheets ?? 0} 个 / 文件 ${t.files ?? 0} 个`,
    t.manualFiles ? `  手册 ${t.manualFiles} 份` : '',
    (d.warnings ?? []).length ? `  警告 ${d.warnings.length} 条（见 index.json）` : '',
  ].filter(Boolean).join('\n');
}
