/**
 * aat run —— 调 runner 执行，把结果归一化成 docs/03 的 run 结构。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：
 *   1 = 有用例失败、3 = 环境缺件、4 = 需人工介入
 * 环境指纹要能回答"这次跑的是哪个提交、哪个环境、哪台机器"。
 */
import { writeFileSync, mkdirSync, existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { platform, arch } from 'node:os';
import { EXIT, content, env } from '../../core/errors.mjs';
import { createRunId } from '../../core/audit.mjs';
import { ensureDir, runsDir, toRel } from '../../core/paths.mjs';
import { validate, loadSchema } from '../../core/validate.mjs';
import { createRunner } from '../../adapters/runner/index.mjs';
import { gitInfo } from '../../adapters/system/probe.mjs';
import { table } from '../render.mjs';

export const meta = {
  name: 'run',
  summary: '调 runner 执行',
  usage: 'aat run [--smoke] [--tag <t>] [--case <id>] [--repeat <n>] [--workers <n>] [--json]',
};

function fingerprint(ctx, runner) {
  const git = gitInfo(ctx.root);
  return {
    node: process.version,
    runner: runner.version,
    browser: ctx.config.browser?.channel ?? 'chrome',
    gitCommit: git.commit,
    gitDirty: git.dirty,
    baseUrlHash: `sha256:${createHash('sha256').update(ctx.config.baseUrl ?? '').digest('hex').slice(0, 8)}`,
    os: `${platform()}-${arch()}`,
  };
}

/** 把 adapter 归一化好的证据挂到用例上（cli 不认识具体格式） */
function attachEvidence(cases, evidence, root) {
  for (const c of cases) {
    const e = evidence?.byCase?.[c.id];
    if (!e) continue;
    c.artifacts = { ...(c.artifacts ?? {}) };
    if (e.shots?.length) {
      c.artifacts.shots = e.shots.map((x) => toRel(root, x.path));
      c.shotIndex = e.shots.map((x) => ({ schemaVersion: x.schemaVersion ?? 0, step: x.step, label: x.label, file: x.file }));
    }
    if (e.events) c.artifacts.events = toRel(root, e.events);
  }
}

/** Playwright 的附件（trace / 失败截图 / error-context）挂到用例 */
function attachArtifacts(cases, attachments, root) {
  const byCase = new Map();
  for (const a of attachments) {
    if (!byCase.has(a.caseId)) byCase.set(a.caseId, []);
    byCase.get(a.caseId).push({ kind: a.name, path: toRel(root, a.path) });
  }
  for (const c of cases) {
    const arts = byCase.get(c.id) ?? [];
    const trace = arts.find((x) => x.kind === 'trace');
    const shot = arts.find((x) => x.kind === 'screenshot');
    c.artifacts = { ...(c.artifacts ?? {}) };
    if (trace) c.artifacts.trace = trace.path;
    if (shot) c.artifacts.failureShot = shot.path;
  }
}

export async function run(ctx) {
  const runner = createRunner(ctx);
  const runId = createRunId();
  const runDir = join(runsDir(ctx.root), runId);
  const dir = ensureDir(join(runDir, 'raw'));
  const shotsDir = join(runDir, 'shots');
  const started = Date.now();

  const repeat = ctx.flags.repeat ? Number(ctx.flags.repeat) : 1;
  const result = await runner.run({
    smoke: Boolean(ctx.flags.smoke),
    tag: ctx.flags.tag,
    case: ctx.flags.case,
    repeat,
    workers: ctx.flags.workers ? Number(ctx.flags.workers) : undefined,
    dryRun: Boolean(ctx.flags.dryRun),
    rawDir: dir,
    shotsDir,
  });

  if (ctx.flags.dryRun) {
    return { data: { dryRun: true, output: result.outputs?.[0]?.out ?? '' } };
  }

  // runner 自身起不来（找不到浏览器/配置错） → 环境缺件，硬停
  if (result.exitCode !== 0 && result.outputs.every((o) => /Error:.*(Executable|browserType|Cannot find module)/i.test(`${o.err}${o.out}`))) {
    throw env(`runner 起不来：${(result.outputs[0]?.err ?? '').split('\n')[0]}`, {
      code: 'runner-broken',
      fix: '先单独跑一次 npx playwright test 看真实报错；缺浏览器时 channel 改 msedge',
    });
  }

  const normalized = await runner.readResults(join(dir));
  const evidence = await runner.evidence(runDir);
  attachArtifacts(normalized.cases, normalized.artifacts ?? [], ctx.root);
  attachEvidence(normalized.cases, evidence, ctx.root);
  const summary = normalized.summary;
  const exitCode = summary.failed > 0 ? EXIT.CONTENT : EXIT.OK;

  const doc = {
    schemaVersion: 1,
    runId,
    startedAt: new Date(started).toISOString(),
    durationMs: Date.now() - started,
    command: `aat run${ctx.flags.smoke ? ' --smoke' : ''}`,
    evidence: { enabled: Boolean(evidence?.enabled), source: 'runner' },
    exitCode,
    fingerprint: fingerprint(ctx, runner),
    summary,
    cases: normalized.cases,
  };

  const { valid, errors } = validate(doc, loadSchema('run'));
  if (!valid) {
    throw content(`results 不符合 run schema：${errors.map((e) => `${e.path} ${e.msg}`).join('；')}`, {
      code: 'run-invalid',
      fix: '先跑 aat gen 刷新 support/evidence.ts（证据格式随 skill 升级）；仍失败请附 .aat/runs/ 下的报告提 issue',
    });
  }

  const out = join(runsDir(ctx.root), runId, 'results.json');
  mkdirSync(join(runsDir(ctx.root), runId), { recursive: true });
  writeFileSync(out, `${JSON.stringify(doc, null, 2)}\n`, 'utf8');
  ctx.log?.event('artifact', { runId, path: toRel(ctx.root, out), summary });

  return { data: { runId, summary, exitCode, results: toRel(ctx.root, out), fingerprint: doc.fingerprint }, exitCode };
}

export function render(d) {
  if (d.dryRun) return d.output;
  const s = d.summary;
  const rows = [`run ${d.runId}（${d.fingerprint.gitCommit || 'no-git'} · ${d.fingerprint.browser}）`, '',
    table(['总数', '通过', '失败', '跳过', '抖动'], [[s.total, s.passed, s.failed, s.skipped, s.flaky]])];
  rows.push('', `结果：${d.results}`);
  if (s.failed > 0) rows.push('', '下一步：aat triage（先归因，再动手改）');
  return rows.join('\n');
}
