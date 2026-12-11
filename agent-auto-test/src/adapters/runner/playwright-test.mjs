/**
 * Runner 适配器：@playwright/test。
 *
 * 归一化是这层唯一的价值：Playwright 的 JSON 报告字段很多，core 只认 docs/03 的 run 结构。
 */
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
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

/** 从项目 playwright.config 里读出 reporter 名单（用于"合并"而不是"覆盖"，#30） */
export function detectReporters(configText) {
  const src = String(configText ?? '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
  const KNOWN = new Set(['list', 'line', 'dot', 'json', 'junit', 'html', 'github', 'blob', 'null', 'markdown']);

  const at = src.search(/reporter\s*:/);
  if (at < 0) return [];
  const after = src.slice(at);
  const open = after.indexOf('[');
  let body = after;
  if (open >= 0) {
    // 括号配对取出整个数组（`[['html', { outputFolder: 'r' }]]` 要整段吞下）
    let depth = 0;
    for (let i = open; i < after.length; i++) {
      if (after[i] === '[') depth++;
      else if (after[i] === ']') {
        depth--;
        if (depth === 0) { body = after.slice(open, i + 1); break; }
      }
    }
  }
  return [...body.matchAll(/'([^']+)'|"([^"]+)"/g)]
    .map((x) => x[1] ?? x[2])
    .filter((n) => KNOWN.has(n));
}

function readProjectConfig(root) {
  for (const f of ['playwright.config.ts', 'playwright.config.mts', 'playwright.config.js', 'playwright.config.mjs']) {
    const abs = join(root, f);
    if (existsSync(abs)) return readFileSync(abs, 'utf8');
  }
  return '';
}

/**
 * 拼 Playwright CLI 参数（#30）
 * - reporter：永远显式带 json（项目 config 的 json 可能带 outputFile，我们就读不到报告了），
 *   再按名字合并项目的其它 reporter（options 会丢，docs/02 已说明）
 * - trace：只有 .aat/config.json 显式写了才传，否则完全跟随项目 config
 */
export function buildArgs(ctx, rawDir) {
  const opts = ctx.config.runner?.options ?? {};
  const args = [];
  // json 必须显式带上：项目 config 里的 json 可能带 outputFile，那样我们读不到报告（#30）。
  // 其余 reporter 按名字合并进来（会丢失它们的 options，如 html 的 outputFolder，docs 已说明）。
  const projectReporters = detectReporters(readProjectConfig(ctx.root));
  const reporters = opts.reporter
    ? [opts.reporter]
    : [...new Set(['json', ...projectReporters])];
  args.push(`--reporter=${reporters.join(',')}`);
  if (opts.trace) args.push('--trace', opts.trace);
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
      const first = join(rawDir, 'report-0.json');
      if (!existsSync(first) || statSync(first).size === 0) {
        throw env('这一轮没有拿到 Playwright 的 JSON 报告（无法判断结果）', {
          code: 'run-report-missing',
          fix: '通常是 reporter 被项目 config 改写到了别处：把 playwright.config 的 reporter 里保留 json，' +
            '或删掉 json 的 outputFile；也可以在 .aat/config.json 设 runner.options.reporter=json',
        });
      }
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
