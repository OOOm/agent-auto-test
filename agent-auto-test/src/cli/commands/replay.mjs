/**
 * aat replay —— 回放某次运行的 trace（Playwright Trace Viewer）。
 *
 *   aat replay                  → 最近一轮，打开第一条 trace
 *   aat replay <run-id>         → 指定轮次
 *   aat replay --case CASE-02   → 指定用例
 *   aat replay --list           → 只列出这一轮有哪些 trace
 *   aat replay --print          → 只打印命令（CI / 无桌面环境）
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { spawn } from 'node:child_process';
import { content, usage } from '../../core/errors.mjs';
import { runsDir } from '../../core/paths.mjs';
import { table } from '../render.mjs';

export const meta = {
  name: 'replay',
  summary: '回放某次运行的 trace（Trace Viewer）',
  usage: 'aat replay [run-id] [--case CASE-01] [--list] [--print] [--json]',
};

function latestRunId(root) {
  const dir = runsDir(root);
  if (!existsSync(dir)) return null;
  return readdirSync(dir)
    .filter((d) => existsSync(join(dir, d, 'results.json')))
    .sort()
    .at(-1) ?? null;
}

function tracesOf(root, runId) {
  const file = join(runsDir(root), runId, 'results.json');
  if (!existsSync(file)) {
    throw content(`没有这一轮的结果：${runId}`, {
      code: 'run-not-found',
      fix: 'aat log list 看现有 run-id，或先跑 aat run',
    });
  }
  const doc = JSON.parse(readFileSync(file, 'utf8'));
  return (doc.cases ?? [])
    .filter((c) => c.artifacts?.trace)
    .map((c) => ({ caseId: c.id, title: c.title, status: c.status, trace: c.artifacts.trace }));
}

export async function run(ctx) {
  const runId = ctx.positional[1] ?? ctx.flags.run ?? latestRunId(ctx.root);
  if (!runId) {
    throw content('还没有可回放的运行', { code: 'no-run', fix: '先跑 aat run（runner.trace 不能是 off）' });
  }

  const traces = tracesOf(ctx.root, runId);
  if (!traces.length) {
    throw content(`run ${runId} 没有 trace`, {
      code: 'no-trace',
      fix: '确认 .aat/config.json 的 runner.trace 为 on 或 retain-on-failure，然后重跑 aat run',
    });
  }

  const picked = ctx.flags.case ? traces.filter((t) => t.caseId === ctx.flags.case) : traces;
  if (!picked.length) {
    throw usage(`这一轮没有用例 ${ctx.flags.case} 的 trace`, {
      code: 'case-no-trace',
      fix: `可回放的用例：${traces.map((t) => t.caseId).join(', ')}`,
    });
  }

  const list = picked.map((t) => ({ ...t, abs: resolve(ctx.root, t.trace) }));
  // --json 默认只列清单（不弹窗）；要命令加 --print，要打开就别加 --json
  if (ctx.flags.list || (ctx.flags.json && !ctx.flags.print)) return { data: { runId, traces: list } };

  const first = list[0];
  const localBin = join(ctx.root, 'node_modules/.bin/playwright');
  const cmd = existsSync(localBin) ? localBin : 'npx';
  const args = existsSync(localBin) ? ['show-trace', first.abs] : ['--yes', 'playwright', 'show-trace', first.abs];

  if (ctx.flags.print) {
    return { data: { runId, command: `${cmd} ${args.map((a) => (a.includes(' ') ? `"${a}"` : a)).join(' ')}`, trace: first.abs, total: list.length } };
  }

  const child = spawn(cmd, args, { detached: true, stdio: 'ignore' });
  child.unref();
  return { data: { runId, opened: first.caseId, trace: first.abs, total: list.length } };
}

export function render(d) {
  if (d.traces) {
    return [
      `run ${d.runId} 可回放 ${d.traces.length} 条：`,
      '',
      table(['用例', '状态', 'trace'], d.traces.map((t) => [t.caseId, t.status, t.trace])),
      '',
      '回放：aat replay --case <CASE-nn>',
    ].join('\n');
  }
  if (d.command) return `回放命令：\n  ${d.command}\n  trace：${d.trace}`;
  return `已打开 Trace Viewer：${d.opened}\n  trace：${d.trace}\n  这一轮共 ${d.total} 条，用 --case 换一条。`;
}
