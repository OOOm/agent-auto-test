/**
 * aat run —— 调 runner 执行，把结果归一化成 docs/03 的 run 结构。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：
 *   1 = 有用例失败、3 = 环境缺件、4 = 需人工介入
 * 环境指纹要能回答"这次跑的是哪个提交、哪个环境、哪台机器"。
 */
import { writeFileSync, mkdirSync, existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { platform, arch } from 'node:os';
import { EXIT, content, env } from '../../core/errors.mjs';
import { createRunId } from '../../core/audit.mjs';
import { ensureDir, runsDir, toRel } from '../../core/paths.mjs';
import { validate, loadSchema } from '../../core/validate.mjs';
import { createRunner } from '../../adapters/runner/playwright-test.mjs';
import { table } from '../render.mjs';

export const meta = {
  name: 'run',
  summary: '调 runner 执行',
  usage: 'aat run [--smoke] [--tag <t>] [--case <id>] [--repeat <n>] [--workers <n>] [--json]',
};

function fingerprint(ctx, runner) {
  let gitCommit = '';
  let gitDirty = null;
  try {
    gitCommit = execFileSync('git', ['rev-parse', '--short', 'HEAD'], { cwd: ctx.root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    gitDirty = execFileSync('git', ['status', '--porcelain'], { cwd: ctx.root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim().length > 0;
  } catch { /* 不是 git 仓库也没关系 */ }
  return {
    node: process.version,
    runner: runner.version,
    browser: ctx.config.browser?.channel ?? 'chrome',
    gitCommit,
    gitDirty,
    baseUrlHash: `sha256:${createHash('sha256').update(ctx.config.baseUrl ?? '').digest('hex').slice(0, 8)}`,
    os: `${platform()}-${arch()}`,
  };
}

/** 把逐步截图挂到对应用例上（证据链：case → 截图文件） */
function attachShots(cases, shotsDir) {
  const idx = join(shotsDir, 'index.jsonl');
  if (!existsSync(idx)) return;
  const byCase = new Map();
  for (const line of readFileSync(idx, 'utf8').split('\n').filter(Boolean)) {
    try {
      const rec = JSON.parse(line);
      if (!byCase.has(rec.caseId)) byCase.set(rec.caseId, []);
      byCase.get(rec.caseId).push(rec);
    } catch { /* 坏行跳过 */ }
  }
  for (const c of cases) {
    const shots = byCase.get(c.id);
    if (shots?.length) {
      c.artifacts = { ...(c.artifacts ?? {}), shots: shots.map((x) => toRel(process.cwd(), join(shotsDir, x.file))) };
      c.shotIndex = shots;
    }
  }
}

/** Playwright 的附件（trace/screenshot/error-context）挂到用例；事件文件也一并挂上 */
function attachArtifacts(cases, attachments, root, shotsDir) {
  const byCase = new Map();
  for (const a of attachments) {
    if (!byCase.has(a.caseId)) byCase.set(a.caseId, []);
    byCase.get(a.caseId).push({ kind: a.name, contentType: a.contentType, path: toRel(root, a.path) });
  }
  const eventsDir = join(shotsDir, '..', 'events');
  for (const c of cases) {
    const arts = byCase.get(c.id) ?? [];
    const trace = arts.find((x) => x.kind === 'trace');
    const shot = arts.find((x) => x.kind === 'screenshot');
    const evFile = join(eventsDir, `${c.id}.jsonl`);
    c.artifacts = {
      ...(c.artifacts ?? {}),
      ...(trace ? { trace: trace.path } : {}),
      ...(shot ? { failureShot: shot.path } : {}),
      ...(existsSync(evFile) ? { events: toRel(root, evFile) } : {}),
    };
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
  attachShots(normalized.cases, shotsDir);
  attachArtifacts(normalized.cases, normalized.artifacts ?? [], ctx.root, shotsDir);
  const summary = normalized.summary;
  const exitCode = summary.failed > 0 ? EXIT.CONTENT : EXIT.OK;

  const doc = {
    schemaVersion: 1,
    runId,
    startedAt: new Date(started).toISOString(),
    durationMs: Date.now() - started,
    command: `aat run${ctx.flags.smoke ? ' --smoke' : ''}`,
    exitCode,
    fingerprint: fingerprint(ctx, runner),
    summary,
    cases: normalized.cases,
  };

  const { valid, errors } = validate(doc, loadSchema('run'));
  if (!valid) {
    throw content(`results 不符合 run schema：${errors.map((e) => `${e.path} ${e.msg}`).join('；')}`, {
      code: 'run-invalid',
      fix: '这是 runner 适配器的 bug，请附 .aat/runs/ 下的报告提 issue',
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
