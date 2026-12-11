/**
 * Runner 适配器：@playwright/test。
 *
 * 归一化是这层唯一的价值：Playwright 的 JSON 报告字段很多，core 只认 docs/03 的 run 结构。
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { env } from '../../core/errors.mjs';

const sha = (s) => `sha256:${createHash('sha256').update(s).digest('hex')}`;
const stripAnsi = (s = '') => String(s).replace(/\u001b\[[0-9;]*m/g, '');

/** 错误指纹：去掉数字、路径、耗时，用于"同一处反复挂"的聚类 */
export function signatureOf(message = '') {
  return String(message)
    .split('\n')[0]
    .replace(/\/[\w./-]+/g, '<path>')
    .replace(/\b\d+(\.\d+)?(ms|s)?\b/g, '<n>')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 160);
}

/** 拼 Playwright CLI 参数：只加 aat 需要的最小集，不覆盖项目 config（#30） */
export function buildArgs(ctx, rawDir) {
  const opts = ctx.config.runner?.options ?? {};
  const args = [`--reporter=${opts.reporter ?? 'json'}`];
  if (opts.trace) args.push('--trace', opts.trace);   // 只有 aat 配置显式指定才覆盖
  if (rawDir) args.push('--output', join(rawDir, '..', 'test-results'));
  return args;
}

export function createRunner(ctx) {
  const root = ctx.root;
  const bin = [
    join(root, 'node_modules/.bin/playwright'),
    join(root, 'node_modules/@playwright/test/cli.js'),
  ].find((p) => existsSync(p));

  const version = (() => {
    try {
      return JSON.parse(readFileSync(join(root, 'node_modules/@playwright/test/package.json'), 'utf8')).version;
    } catch {
      return 'unknown';
    }
  })();

  const ensure = () => {
    if (!bin) {
      throw env('项目里没有 @playwright/test', {
        code: 'runner-missing',
        fix: '在项目里 npm i -D @playwright/test（公司机器走内网源）',
      });
    }
  };

  const spawnRun = (args, env2 = {}) => {
    ensure();
    const r = spawnSync(process.execPath, [bin, 'test', ...args], {
      cwd: root,
      encoding: 'utf8',
      timeout: 10 * 60 * 1000,
      env: { ...process.env, ...env2 },
    });
    return { code: r.status ?? 1, out: r.stdout ?? '', err: r.stderr ?? '' };
  };

  return {
    capability: { grep: true, repeat: true, shard: true, html: true, junit: false, trace: true, evidence: true },
    version,

    async list() {
      const { out } = spawnRun(['--list', '--reporter=line']);
      return out.split('\n')
        .map((l) => stripAnsi(l).trim())
        .filter((l) => /›/.test(l))
        .map((l) => {
          const title = l.split('›').pop().trim();
          const id = /CASE-\d+/.exec(title)?.[0] ?? '';
          return { id, title, file: '', line: 0 };
        });
    },

    async run({ smoke, tag, case: caseId, repeat = 1, workers, dryRun, rawDir: given, shotsDir } = {}) {
      const rawDir = given ?? join(root, '.aat/runs/_raw');
      const args = buildArgs(ctx, rawDir);
      const grep = [smoke ? '@smoke' : '', tag ?? '', caseId ?? ''].filter(Boolean).join('|');
      if (grep) args.push('--grep', grep);
      if (workers) args.push('--workers', String(workers));
      if (dryRun) args.push('--list');

      const results = [];
      let exitCode = 0;
      const rounds = Math.max(1, Number(repeat) || 1);
      for (let i = 0; i < rounds; i += 1) {
        const r = spawnRun(args, {
          PLAYWRIGHT_JSON_OUTPUT_NAME: join(rawDir, `report-${i}.json`),
          PLAYWRIGHT_JSON_OUTPUT_DIR: rawDir,
          ...(shotsDir ? { AAT_SHOTS_DIR: shotsDir, AAT_EVIDENCE_DIR: join(shotsDir, '..', 'events') } : {}),
        });
        results.push(r);
        if (r.code !== 0) exitCode = r.code === 1 ? 1 : r.code;
        if (dryRun) break;
      }
      return { exitCode, rawDir, rounds: results.length, outputs: results };
    },

    async readResults(rawDir) {
      const files = [];
      for (let i = 0; ; i += 1) {
        const f = join(rawDir, `report-${i}.json`);
        if (!existsSync(f)) break;
        files.push(f);
      }
      if (!files.length) return { cases: [], summary: { total: 0, passed: 0, failed: 0, skipped: 0, flaky: 0 }, stats: null };

      const cases = [];
      let stats = null;
      const artifacts = [];
      for (const f of files) {
        const doc = JSON.parse(readFileSync(f, 'utf8'));
        stats = doc.stats ?? stats;
        const specs = [];
        const walk = (suites) => {
          for (const s2 of suites ?? []) {
            specs.push(...(s2.specs ?? []));
            walk(s2.suites);
          }
        };
        walk(doc.suites);
        for (const spec of specs) {
          {
            const id = /CASE-\d+/.exec(spec.title)?.[0] ?? `TEST-${cases.length + 1}`;
            for (const t of spec.tests ?? []) {
              const last = (t.results ?? []).at(-1) ?? {};
              const failed = t.status === 'unexpected' || t.outcome === 'unexpected';
              const entry = {
                id,
                title: spec.title,
                status: failed ? 'failed' : (t.status === 'skipped' ? 'skipped' : 'passed'),
                durationMs: (t.results ?? []).reduce((n, r) => n + (r.duration ?? 0), 0),
                retries: Math.max(0, (t.results ?? []).length - 1),
                file: spec.file ?? '',
                line: spec.line ?? 0,
              };
              for (const a of t.results?.at(-1)?.attachments ?? []) {
                if (a.path) artifacts.push({ caseId: id, name: a.name, contentType: a.contentType, path: a.path });
              }
              if (failed) {
                const msg = stripAnsi(last.error?.message ?? 'unknown error');
                entry.error = { message: msg.split('\n')[0], stackFirstLine: stripAnsi((last.error?.stack ?? '').split('\n')[0]), signature: signatureOf(msg) };
              }
              cases.push(entry);
            }
          }
        }
      }

      const summary = {
        total: cases.length,
        passed: cases.filter((c) => c.status === 'passed').length,
        failed: cases.filter((c) => c.status === 'failed').length,
        skipped: cases.filter((c) => c.status === 'skipped').length,
        flaky: cases.filter((c) => c.retries > 0 && c.status === 'passed').length,
      };
      return { cases, summary, stats, artifacts };
    },

    /**
     * 证据归一化：本栈的产物格式只有 adapter 知道。
     * 返回 { enabled, byCase: { CASE-01: { shots: [...], events: '相对路径' } } }
     */
    async evidence(runDir) {
      const byCase = {};
      const shotsIdx = join(runDir, 'shots', 'index.jsonl');
      if (existsSync(shotsIdx)) {
        for (const line of readFileSync(shotsIdx, 'utf8').split('\n').filter(Boolean)) {
          try {
            const rec = JSON.parse(line);
            byCase[rec.caseId] ??= { shots: [] };
            // v0 记录（旧版 helper 写的）没有 schemaVersion，字段集与 v1 相同 → 按 1 归一
            const v = rec.schemaVersion;
            byCase[rec.caseId].shots.push({
              step: rec.step,
              label: rec.label,
              file: rec.file,
              path: join(runDir, 'shots', rec.file),
              schemaVersion: v ?? 1,
              ...(v === undefined ? { legacy: true } : {}),
            });
          } catch { /* 坏行跳过 */ }
        }
      }
      const eventsDir = join(runDir, 'events');
      if (existsSync(eventsDir)) {
        for (const f of readdirSync(eventsDir)) {
          if (!f.endsWith('.jsonl')) continue;
          const caseId = f.replace(/\.jsonl$/, '');
          byCase[caseId] ??= { shots: [] };
          byCase[caseId].events = join(eventsDir, f);
        }
      }
      return { enabled: Object.keys(byCase).length > 0, byCase };
    },

    /** 回放：打开本栈的 trace 查看器；不认识的能力直接拒绝，不猜命令 */
    async openTrace(path, { print = false } = {}) {
      const localBin = join(root, 'node_modules/.bin/playwright');
      const cmd = existsSync(localBin) ? localBin : 'npx';
      const args = existsSync(localBin) ? ['show-trace', path] : ['--yes', 'playwright', 'show-trace', path];
      if (print) return { command: [cmd, ...args].join(' '), opened: false };
      const child = spawn(cmd, args, { detached: true, stdio: 'ignore' });
      child.unref();
      return { command: [cmd, ...args].join(' '), opened: true };
    },
  };
}
