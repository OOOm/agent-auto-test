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
  assert.deepEqual(data.implemented.sort(), ['decide', 'doctor', 'gen', 'ingest', 'init', 'install', 'log', 'plan', 'recon', 'replay', 'report', 'run', 'triage', 'verify', 'version']);
  assert.deepEqual(data.planned, []);   // v0.1 的 12 个命令已全部实现
});

test('未知子命令 → exit 2，且给出可用命令', () => {
  const { code, err } = run(['nope']);
  assert.equal(code, 2);
  assert.match(err, /usage\.unknown-command/);
});

test('未实现的命令（若将来有）必须 exit 2，不许假装成功', () => {
  // 现在 12 个命令全部实现；这条守卫的是注册表的语义，不是当前状态
  const { out } = run(['version', '--json']);
  const { planned } = JSON.parse(out);
  for (const cmd of planned) {
    const r = run([cmd]);
    assert.equal(r.code, 2, `${cmd} 应该 exit 2`);
    assert.match(r.err, /usage\.not-implemented/);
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

test('doctor：在没有任何依赖的目录里也不能崩（缺件 = exit 3 + 可读 JSON）', () => {
  const dir = tmp();
  try {
    const { code, out } = run(['doctor', '--json', '--no-log'], { cwd: dir });
    const data = JSON.parse(out);            // 崩了这里就 parse 失败
    assert.equal(code, 3);
    assert.ok(data.blocking.includes('playwright-test'), JSON.stringify(data.blocking));
    assert.ok(data.probes.length >= 8);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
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

test('--json 失败时 stdout 是结构化错误，stderr 也有人读诊断', () => {
  const { out, err } = run(['nope', '--json']);
  const { error } = JSON.parse(out);
  assert.equal(error.code, 'usage.unknown-command');
  assert.match(err, /usage\.unknown-command/);
});

test('log show / decisions 真的按子命令走（不是永远 list）', () => {
  const dir = tmp();
  try {
    run(['version', '--json'], { cwd: dir });
    const list = JSON.parse(run(['log', 'list', '--json', '--no-log'], { cwd: dir }).out);
    const runId = list.runs[0].runId;

    const show = run(['log', 'show', runId, '--json', '--no-log'], { cwd: dir });
    assert.equal(show.code, 0);
    assert.equal(JSON.parse(show.out).events[0].event, 'command.start');

    const missing = run(['log', 'show', 'nope-0000', '--json', '--no-log'], { cwd: dir });
    assert.equal(missing.code, 1);

    const bad = run(['log', 'bogus', '--json', '--no-log'], { cwd: dir });
    assert.equal(bad.code, 2);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
