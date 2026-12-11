/**
 * aat replay —— 回放某次运行的 trace。
 *
 * 这个命令**不认识任何具体技术**：找 trace 是读 docs/03 的 run 结构，
 * 打开它走 `Runner.openTrace()`。runner 不支持回放时明确 exit 2，不猜命令。
 *
 *   aat replay                  → 最近一轮，打开第一条
 *   aat replay <run-id>         → 指定轮次
 *   aat replay --case CASE-02   → 指定用例
 *   aat replay --list           → 只列清单（--json 同义，不弹窗）
 *   aat replay --print          → 只打印命令（由 adapter 给出）
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { content, usage } from '../../core/errors.mjs';
import { runsDir } from '../../core/paths.mjs';
import { createRunner } from '../../adapters/runner/index.mjs';
import { table } from '../render.mjs';

export const meta = {
  name: 'replay',
  summary: '回放某次运行的 trace',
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
  const runner = createRunner(ctx);
  if (!runner.capability?.trace || typeof runner.openTrace !== 'function') {
    throw usage('当前 runner 不支持回放（没有 trace 能力）', {
      code: 'trace-unsupported',
      fix: 'runner.capability.trace=false 的栈不产出 trace；换回支持 trace 的 runner，或直接看报告里的截图/事件流',
      detail: { runner: ctx.config.runner?.kind ?? 'playwright-test' },
    });
  }

  const runId = ctx.positional[1] ?? ctx.flags.run ?? latestRunId(ctx.root);
  if (!runId) {
    throw content('还没有可回放的运行', { code: 'no-run', fix: '先跑 aat run（runner.options.trace 不能是 off）' });
  }

  const traces = tracesOf(ctx.root, runId);
  if (!traces.length) {
    throw content(`run ${runId} 没有 trace`, {
      code: 'no-trace',
      fix: '确认 .aat/config.json 的 runner.options.trace 为 on 或 retain-on-failure，然后重跑 aat run',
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
  if (ctx.flags.list || (ctx.flags.json && !ctx.flags.print)) return { data: { runId, traces: list } };

  const first = list[0];
  const opened = await runner.openTrace(first.abs, { print: Boolean(ctx.flags.print) });
  return { data: { runId, opened: first.caseId, trace: first.abs, total: list.length, command: opened.command, launched: opened.opened } };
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
  if (!d.launched) return `回放命令：\n  ${d.command}\n  trace：${d.trace}`;
  return `已打开回放：${d.opened}\n  trace：${d.trace}\n  这一轮共 ${d.total} 条，用 --case 换一条。`;
}
