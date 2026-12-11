/**
 * 审计日志：只追加的 JSONL，一次命令一个 run-id。
 *
 * 设计见 docs/04-AUDIT-LOG.md：
 *   1. 每条事件带 runId + seq，缺 seq 即"有事件没落盘"，视为损坏
 *   2. 默认写原样（DECISION-003，测试环境）；redact 为 true 时才裁剪
 *   3. 无论是否 redact，都不内联页面正文 / 二进制 / storageState 内容
 */
import { appendFileSync, mkdirSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { join } from 'node:path';
import { logsDir } from './paths.mjs';

const REDACT_KEY = /token|password|passwd|secret|authorization|cookie|session/i;
const MAX_STR = 2048;

export function createRunId(now = new Date()) {
  const p = (n, w = 2) => String(n).padStart(w, '0');
  const stamp = `${now.getFullYear()}${p(now.getMonth() + 1)}${p(now.getDate())}-${p(now.getHours())}${p(now.getMinutes())}${p(now.getSeconds())}`;
  return `${stamp}-${Math.random().toString(16).slice(2, 6)}`;
}

export function sha256(buf) {
  return createHash('sha256').update(buf).digest('hex');
}

/** 截断：单条字符串最多 2KB，超出留前缀（防一次事件把日志撑爆） */
export function truncate(value) {
  if (typeof value === 'string' && value.length > MAX_STR) return `${value.slice(0, MAX_STR)}…[+${value.length - MAX_STR} chars]`;
  if (Array.isArray(value)) return value.map(truncate);
  if (value && typeof value === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[k] = truncate(v);
    return out;
  }
  return value;
}

/** 可选的裁剪：--redact / guards.redactLogs。默认不启用（测试环境，DECISION-003） */
export function redact(value, key = '') {
  if (value === null || value === undefined) return value;
  if (REDACT_KEY.test(key)) return '***';
  if (typeof value === 'string') {
    if (/^https?:\/\//i.test(value)) {
      try {
        const u = new URL(value);
        const keys = [...u.searchParams.keys()];
        return `${u.origin}${u.pathname}${keys.length ? ` ?${keys.map((k) => `${k}=***`).join('&')}` : ''}`;
      } catch {
        return '***';
      }
    }
    return value;
  }
  if (Array.isArray(value)) return value.map((v) => redact(v, key));
  if (typeof value === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[k] = redact(v, k);
    return out;
  }
  return value;
}

export function createLogger({ root = process.cwd(), command = '?', argv = [], redact: doRedact = false } = {}) {
  const dir = logsDir(root);
  if (!existsSync(dir)) mkdirSync(dir, { recursive: true });

  const runId = createRunId();
  const file = join(dir, `${runId}.jsonl`);
  let seq = 0;

  const write = (event, data = {}) => {
    seq += 1;
    const clean = doRedact ? redact(data) : truncate(data);
    const record = { ts: new Date().toISOString(), runId, seq, event, ...clean };
    appendFileSync(file, `${JSON.stringify(record)}\n`, 'utf8');
    return record;
  };

  write('command.start', {
    cmd: command,
    argv,
    cwd: root,
    actor: process.env.AAT_ACTOR ?? 'agent',
    redacted: doRedact,
    fingerprint: {
      node: process.version,
      platform: `${process.platform}-${process.arch}`,
      runner: '@playwright/test',
    },
  });

  return {
    runId,
    file,
    event: write,
    end(exitCode, summary) {
      write('command.end', { cmd: command, exitCode, ...(summary ? { summary } : {}) });
    },
  };
}
