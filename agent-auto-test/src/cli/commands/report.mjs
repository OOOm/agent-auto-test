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
import { renderHtml } from '../../core/report-html.mjs';
import { loadPlan } from './plan.mjs';

export const meta = {
  name: 'report',
  summary: '渲染交付物 + --check',
  usage: 'aat report [--run <run-id>] [--check] [--html] [--json]',
};

const latest = (root) => {
  const dir = runsDir(root);
  if (!existsSync(dir)) return null;
  const ids = readdirSyncSafe(dir).filter((d) => existsSync(join(dir, d, 'results.json'))).sort();
  return ids.at(-1) ?? null;
};
const readdirSyncSafe = (d) => { try { return readdirSync(d); } catch { return []; } };

/** 把复制到 test-report/evidence/ 的文件组装成渲染器要的视图模型 */
function buildEvidenceModel({ runDoc, outDir }) {
  const evRoot = join(outDir, 'evidence');
  const byCase = {};
  const readEvents = (caseId) => {
    const src = join(evRoot, 'events', `${caseId}.jsonl`);
    if (!existsSync(src)) return undefined;
    let items = [];
    try {
      items = readFileSync(src, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
    } catch {
      items = [];
    }
    const errors = items.filter((e) => e.kind === 'pageerror' || (e.kind === 'console' && e.type === 'error')).length;
    return { src: `evidence/events/${encodeURIComponent(caseId)}.jsonl`, total: items.length, errors, items };
  };
  for (const c of runDoc.cases ?? []) {
    const entry = {};
    const shotIdx = c.shotIndex ?? [];
    const shots = shotIdx
      .map((s) => ({ step: s.step, label: s.label, file: s.file, src: `evidence/shots/${encodeURIComponent(s.file)}` }))
      .filter((s) => existsSync(join(evRoot, 'shots', s.file)));
    if (shots.length) entry.shots = shots;

    const events = readEvents(c.id);
    if (events) entry.events = events;

    if (c.artifacts?.trace) {
      const base = String(c.artifacts.trace).split('/').pop();
      const src = `evidence/traces/${encodeURIComponent(c.id)}/${encodeURIComponent(base)}`;
      entry.trace = { src, exists: existsSync(join(outDir, src)) };
    }
    if (c.artifacts?.failureShot) {
      const base = String(c.artifacts.failureShot).split('/').pop();
      const src = `evidence/traces/${encodeURIComponent(c.id)}/${encodeURIComponent(base)}`;
      entry.failureShot = { src, exists: existsSync(join(outDir, src)) };
    }
    if (Object.keys(entry).length) byCase[c.id] = entry;
  }
  return { enabled: Boolean(runDoc.evidence?.enabled) || Object.keys(byCase).length > 0, byCase };
}

export async function run(ctx) {
  const runId = ctx.flags.run ?? latest(ctx.root);
  if (!runId) throw content('没有可交付的运行结果', { code: 'no-run', fix: '先跑 aat run' });
  const runDoc = JSON.parse(readFileSync(join(runsDir(ctx.root), runId, 'results.json'), 'utf8'));
  const triageFile = join(ctx.root, '.aat/triage.json');
  let triageDoc = existsSync(triageFile) ? JSON.parse(readFileSync(triageFile, 'utf8')) : null;
  // 归因必须属于这一轮：别次的 triage 混进来会让"全绿"的报告带出别处的失败（#27）
  let triageNotice = null;
  if (triageDoc?.runId && triageDoc.runId !== runId) {
    triageNotice = `归因来自另一次运行（${triageDoc.runId}），已忽略；先跑 aat triage --run ${runId} --apply`;
    triageDoc = null;
  }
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
  // 旧 HTML 与本轮证据不再匹配（evidence/ 已重建）；本轮不生成就移除，但必须说出来（#31）
  const htmlTarget = join(outDir, 'report.html');
  const hadHtml = existsSync(htmlTarget);
  rmSync(htmlTarget, { force: true });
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

  // HTML 报告：只在 --html 时生成；闸门不过也照出（页面显著标注），失败不出报告是 markdown 时代的老口径
  let htmlPath;
  let htmlNotice;
  if (!ctx.flags.html && hadHtml) {
    htmlNotice = '上一轮的 HTML 报告已移除（本轮证据已重建）。要网页版请加 --html。';
  }
  if (ctx.flags.html) {
    const evidence = buildEvidenceModel({ runDoc, outDir });
    const html = renderHtml({ run: runDoc, triage: triageDoc, plan, problems, checkRequested: Boolean(ctx.flags.check), evidence });
    writeFileSync(join(outDir, 'report.html'), html, 'utf8');
    htmlPath = toRel(ctx.root, join(outDir, 'report.html'));
    ctx.log?.event('file.write', { path: htmlPath, bytes: Buffer.byteLength(html), kind: 'report-html' });
  }

  return {
    data: {
      runId,
      path: toRel(ctx.root, out),
      ...(htmlPath ? { htmlPath } : {}),
      problems,
      ok: problems.length === 0,
      ...(triageNotice ? { triageNotice } : {}),
      ...(htmlNotice ? { htmlNotice } : {}),
    },
    exitCode: ctx.flags.check && problems.length ? 1 : 0,
  };
}

export function render(d) {
  const note = `${d.triageNotice ? `\n注意：${d.triageNotice}` : ''}${d.htmlNotice ? `\n提示：${d.htmlNotice}` : ''}`;
  const extra = (d.htmlPath ? `\nHTML 报告：${d.htmlPath}` : '') + note;
  if (d.ok) return `报告已生成：${d.path}（交付闸门通过）${extra}`;
  return [`报告已生成：${d.path}`, '交付闸门未通过，缺这些：', ...d.problems.map((p, i) => `  ${i + 1}. ${p}`)].join('\n') + extra;
}
