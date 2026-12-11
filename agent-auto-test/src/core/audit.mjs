/**
 * 审计日志（最小实现）：只追加的 JSONL，一次命令一个 run-id。
 *
 * 设计见 docs/04-AUDIT-LOG.md。这里只落地最要紧的三件事：
 *   1. 每条事件带 runId + seq，缺 seq 即"有事件没落盘"，视为损坏
 *   2. 脱敏在写入前做，不靠读的时候补救
 *   3. 环境指纹（node/平台/命令）随第一条事件写入，归因时才知道"在哪儿跑的"
 */
import { appendFileSync, mkdirSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { join } from 'node:path';

const REDACT_KEY = /token|password|passwd|secret|authorization|cookie|session/i;

export function createRunId(now = new Date()) {
  const p = (n, w = 2) => String(n).padStart(w, '0');
  const stamp = `${now.getFullYear()}${p(now.getMonth() + 1)}${p(now.getDate())}-${p(now.getHours())}${p(now.getMinutes())}${p(now.getSeconds())}`;
  const rand = Math.random().toString(16).slice(2, 6);
  return `${stamp}-${rand}`;
}

export function sha256(buf) {
  return createHash('sha256').update(buf).digest('hex');
}

/** 值脱敏：key 命中黑名单就整体替换，URL 只保留 path。 */
export function redact(value, key = '') {
  if (value === null || value === undefined) return value;
  if (REDACT_KEY.test(key)) return '***';
  if (typeof value === 'string') {
    if (/^https?:\/\//i.test(value)) {
      try {
        const u = new URL(value);
        const hasQuery = [...u.searchParams.keys()];
        return `${u.origin}${u.pathname}${hasQuery.length ? ` ?${hasQuery.map((k) => `${k}=***`).join('&')}` : ''}`;
      } catch {
        return '***';
      }
    }
    return value.length > 500 ? `${value.slice(0, 500)}…` : value;
  }
  if (Array.isArray(value)) return value.map((v) => redact(v, key));
  if (typeof value === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[k] = redact(v, k);
    return out;
  }
  return value;
}

export function createLogger({ cwd = process.cwd(), runId = createRunId(), dir = '.aat/logs' } = {}) {
  const logDir = join(cwd, dir);
  if (!existsSync(logDir)) mkdirSync(logDir, { recursive: true });
  const file = join(logDir, `${runId}.jsonl`);
  let seq = 0;

  const write = (event, data = {}) => {
    seq += 1;
    const record = {
      ts: new Date().toISOString(),
      runId,
      seq,
      event,
      ...redact(data),
    };
    appendFileSync(file, `${JSON.stringify(record)}\n`, 'utf8');
    return record;
  };

  write('command.start', {
    argv: process.argv.slice(2),
    cwd,
    actor: process.env.AAT_ACTOR ?? 'agent',
    fingerprint: { node: process.version, platform: `${process.platform}-${process.arch}` },
  });

  return {
    runId,
    file,
    event: write,
    end(exitCode, summary) {
      write('command.end', { exitCode, ...(summary ? { summary } : {}) });
    },
  };
}
