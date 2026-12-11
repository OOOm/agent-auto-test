/**
 * aat log —— 审计日志的三个人真实需求（docs/04-AUDIT-LOG.md）：
 *   1. 这条用例哪来的？     → log decisions --kind case
 *   2. 这次为什么绿/红？     → log show <run-id>
 *   3. 有哪些命令跑过？      → log list
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { content, usage } from '../../core/errors.mjs';
import { decisionsDir, logsDir } from '../../core/paths.mjs';
import { table } from '../render.mjs';

export const meta = {
  name: 'log',
  summary: '查审计日志',
  usage: 'aat log [list|show <run-id>|decisions] [--kind <k>] [--json]',
};

const readJsonl = (file) =>
  readFileSync(file, 'utf8').split('\n').filter(Boolean).map((l) => {
    try { return JSON.parse(l); } catch { return { event: 'parse.error', raw: l }; }
  });

function listRuns(root) {
  const dir = logsDir(root);
  if (!existsSync(dir)) return [];
  return readdirSync(dir)
    .filter((f) => f.endsWith('.jsonl') && f !== 'decisions.jsonl')
    .sort()
    .map((f) => {
      const events = readJsonl(join(dir, f));
      const start = events.find((e) => e.event === 'command.start');
      const end = [...events].reverse().find((e) => e.event === 'command.end');
      return {
        runId: f.replace(/\.jsonl$/, ''),
        command: start?.cmd ?? start?.argv?.[0] ?? '?',
        startedAt: start?.ts ?? '',
        exitCode: end?.exitCode ?? null,
        events: events.length,
        incomplete: !end,
      };
    });
}

export async function run(ctx) {
  const sub = ctx.sub ?? 'list';

  if (sub === 'list') {
    return { data: { runs: listRuns(ctx.root) } };
  }

  if (sub === 'show') {
    const id = ctx.positional[2];
    if (!id) throw usage('缺 run-id', { code: 'missing-arg', fix: 'aat log show <run-id>（run-id 用 aat log list 查）' });
    const file = join(logsDir(ctx.root), `${id}.jsonl`);
    if (!existsSync(file)) {
      throw content(`没有这个 run-id：${id}`, {
        code: 'run-not-found',
        fix: '用 aat log list 看现有 run-id；日志默认存在 .aat/logs/',
      });
    }
    return { data: { runId: id, events: readJsonl(file) } };
  }

  if (sub === 'decisions') {
    const dir = decisionsDir(ctx.root);
    const kind = ctx.flags.kind;
    const items = existsSync(dir)
      ? readdirSync(dir).filter((f) => f.endsWith('.json'))
        .sort()
        .map((f) => JSON.parse(readFileSync(join(dir, f), 'utf8')))
        .filter((d) => !kind || d.kind === kind)
      : [];
    return { data: { decisions: items } };
  }

  throw usage(`未知的 log 子命令：${sub}`, {
    code: 'unknown-subcommand',
    fix: '可用：list / show <run-id> / decisions',
  });
}

export function render(d) {
  if (d.runs) {
    if (!d.runs.length) return '还没有日志（先跑一条命令，日志写在 .aat/logs/）';
    return table(
      ['run-id', '命令', '退出码', '事件数', '开始时间'],
      d.runs.map((r) => [r.runId, r.command, r.exitCode ?? '未结束', r.events, r.startedAt]),
    );
  }
  if (d.events) {
    return d.events
      .map((e) => `${e.seq ?? '-'}  ${e.ts ?? ''}  ${e.event}  ${JSON.stringify(
        Object.fromEntries(Object.entries(e).filter(([k]) => !['seq', 'ts', 'event', 'runId'].includes(k))),
      )}`)
      .join('\n');
  }
  if (d.decisions) {
    if (!d.decisions.length) return '还没有决策记录（aat decide 写 .aat/decisions/）';
    return table(
      ['decisionId', 'kind', '生成时间', '理由'],
      d.decisions.map((x) => [x.decisionId, x.kind, x.createdAt, String(x.rationale ?? '').slice(0, 40)]),
    );
  }
  return '';
}
