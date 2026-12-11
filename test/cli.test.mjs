/**
 * CLI 骨架测试（离线，不需要浏览器）。
 *
 * 覆盖 docs/02 的退出码契约与 docs/08 的注册表约定：
 *   0 成功 / 1 内容不达标 / 2 用法错误 / 3 环境不满足 / 4 需人工介入
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, existsSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const AAT = join(ROOT, 'agent-auto-test/bin/aat.mjs');

function run(args, opts = {}) {
  const r = spawnSync(process.execPath, [AAT, ...args], {
    encoding: 'utf8',
    cwd: opts.cwd ?? ROOT,
    env: { ...process.env, ...(opts.env ?? {}) },
  });
  return { code: r.status, out: r.stdout.trim(), err: r.stderr.trim() };
}

const tmp = () => mkdtempSync(join(tmpdir(), 'aat-'));

test('version --json：implemented 由注册表算出', () => {
  const { code, out } = run(['version', '--json']);
  assert.equal(code, 0);
  const data = JSON.parse(out);
  assert.deepEqual(data.implemented.sort(), ['decide', 'doctor', 'gen', 'ingest', 'init', 'log', 'plan', 'recon', 'verify', 'version']);
  assert.ok(data.planned.includes('run'));
});

test('未知子命令 → exit 2，且给出可用命令', () => {
  const { code, err } = run(['nope']);
  assert.equal(code, 2);
  assert.match(err, /usage\.unknown-command/);
});

test('已规划但未实现 → exit 2，不许假装成功', () => {
  for (const cmd of ['run', 'triage', 'report']) {
    const { code, err } = run([cmd]);
    assert.equal(code, 2, `${cmd} 应该 exit 2`);
    assert.match(err, /usage\.not-implemented/);
  }
});

test('doctor --json：至少 8 项探针，且输出 implemented', () => {
  const { code, out } = run(['doctor', '--json', '--no-log']);
  const data = JSON.parse(out);
  assert.ok(data.probes.length >= 8, `探针只有 ${data.probes.length} 项`);
  assert.ok(Array.isArray(data.implemented));
  assert.ok('blocking' in data);
  // 本机装了依赖 → 0；没装 → 3。只允许这两种
  assert.ok([0, 3].includes(code), `doctor 退出码异常：${code}`);
});

test('init：拷入脚手架；重复 init 必须拒绝（exit 1）', () => {
  const dir = tmp();
  try {
    const first = run(['init', '--json', '--no-log'], { cwd: dir });
    assert.equal(first.code, 0, first.err);
    const data = JSON.parse(first.out);
    assert.ok(data.copied.includes('playwright.config.ts'));
    assert.ok(existsSync(join(dir, 'playwright.config.ts')));
    assert.ok(existsSync(join(dir, 'fixtures/app/index.html')));

    const second = run(['init', '--json', '--no-log'], { cwd: dir });
    assert.equal(second.code, 1);
    assert.match(second.err, /content\.already-initialized/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('init --dry-run 不写盘', () => {
  const dir = tmp();
  try {
    const { code, out } = run(['init', '--dry-run', '--json', '--no-log'], { cwd: dir });
    assert.equal(code, 0);
    const data = JSON.parse(out);
    assert.ok(data.copied.length > 0);
    assert.equal(data.dryRun, true);
    assert.equal(existsSync(join(dir, 'playwright.config.ts')), false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('日志：每次命令写一条 JSONL，seq 从 1 连续，command.end 在最后', () => {
  const dir = tmp();
  try {
    run(['version', '--json'], { cwd: dir });
    const logs = readdirSync(join(dir, '.aat/logs')).filter((f) => f.endsWith('.jsonl'));
    assert.equal(logs.length, 1);
    const events = readFileSync(join(dir, '.aat/logs', logs[0]), 'utf8')
      .split('\n').filter(Boolean).map((l) => JSON.parse(l));
    assert.equal(events[0].event, 'command.start');
    assert.equal(events[0].cmd, 'version');
    assert.deepEqual(events.map((e) => e.seq), events.map((_, i) => i + 1));
    assert.equal(events.at(-1).event, 'command.end');
    assert.equal(events.at(-1).exitCode, 0);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('log list --json 能读到刚才那次运行', () => {
  const dir = tmp();
  try {
    run(['version', '--json'], { cwd: dir });
    const { code, out } = run(['log', 'list', '--json', '--no-log'], { cwd: dir });
    assert.equal(code, 0);
    const data = JSON.parse(out);
    assert.equal(data.runs.length, 1);
    assert.equal(data.runs[0].command, 'version');
    assert.equal(data.runs[0].exitCode, 0);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('ingest --probe：对 fixture 目录能认出 sheet 与列（不落盘）', () => {
  const dir = tmp();
  try {
    const { code, out } = run(
      ['ingest', '--source', join(ROOT, 'test/fixtures/svn-repo'), '--probe', '--json', '--no-log'],
      { cwd: dir },
    );
    assert.equal(code, 0);
    const data = JSON.parse(out);
    assert.ok(data.probe);
    assert.ok(data.files.length >= 2);
    assert.equal(existsSync(join(dir, '.aat/sources/cases.json')), false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('--json 失败时 stdout 仍是单行 JSON（消费方能解析）', () => {
  const { out } = run(['nope', '--json']);
  const data = JSON.parse(out);
  assert.ok(Array.isArray(data.implemented));
  assert.equal(data.command, 'nope');
});
