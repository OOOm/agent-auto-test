/**
 * aat replay：从 results.json 找到 trace 并给出回放入口（离线）。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const AAT = join(ROOT, 'agent-auto-test/bin/aat.mjs');
const run = (args, cwd) => {
  const r = spawnSync(process.execPath, [AAT, ...args], { cwd, encoding: 'utf8' });
  return { code: r.status, out: r.stdout.trim(), err: r.stderr.trim() };
};

function project({ withTrace = true } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'aat-replay-'));
  const runDir = join(root, '.aat/runs/20261211-100000-a3f1');
  mkdirSync(runDir, { recursive: true });
  writeFileSync(join(runDir, 'results.json'), JSON.stringify({
    schemaVersion: 1,
    runId: '20261211-100000-a3f1',
    startedAt: '2026-12-11T10:00:00+08:00',
    summary: { total: 2, passed: 1, failed: 1 },
    cases: [
      { id: 'CASE-01', title: '过', status: 'passed', artifacts: withTrace ? { trace: 'test-results/a/trace.zip' } : {} },
      { id: 'CASE-02', title: '挂', status: 'failed', artifacts: withTrace ? { trace: 'test-results/b/trace.zip' } : {} },
    ],
  }));
  return root;
}

test('replay --list：列出这一轮可回放的 trace', () => {
  const root = project();
  try {
    const { code, out } = run(['replay', '--list', '--json', '--no-log'], root);
    assert.equal(code, 0, out);
    const data = JSON.parse(out);
    assert.equal(data.runId, '20261211-100000-a3f1');
    assert.deepEqual(data.traces.map((t) => t.caseId), ['CASE-01', 'CASE-02']);
    assert.ok(data.traces[0].abs.endsWith('trace.zip'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('replay --case --print：给出可复制的 show-trace 命令', () => {
  const root = project();
  try {
    const { code, out } = run(['replay', '--case', 'CASE-02', '--print', '--json', '--no-log'], root);
    assert.equal(code, 0, out);
    const { command } = JSON.parse(out);
    assert.match(command, /show-trace/);
    assert.match(command, /test-results\/b\/trace\.zip/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('replay：没有 trace 时明确说原因（exit 1）', () => {
  const root = project({ withTrace: false });
  try {
    const { code, err } = run(['replay', '--list', '--no-log'], root);
    assert.equal(code, 1);
    assert.match(err, /content\.no-trace/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('replay：runner 不支持回放 → exit 2（不许猜别家的命令）', () => {
  const root = project();
  try {
    mkdirSync(join(root, '.aat'), { recursive: true });
    writeFileSync(join(root, '.aat/config.json'), JSON.stringify({ schemaVersion: 1, runner: { kind: 'pytest' } }));
    const { code, err } = run(['replay', '--print', '--json', '--no-log'], root);
    assert.equal(code, 2);
    assert.match(err, /runner-unsupported/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('replay：run-id 不存在 → exit 1', () => {
  const root = project();
  try {
    const { code, err } = run(['replay', 'nope-0000', '--list', '--no-log'], root);
    assert.equal(code, 1);
    assert.match(err, /run-not-found/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('replay --case 指定的用例没有 trace → exit 2 并列出可回放的', () => {
  const root = project();
  try {
    const { code, err } = run(['replay', '--case', 'CASE-99', '--list', '--no-log'], root);
    assert.equal(code, 2);
    assert.match(err, /CASE-01/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
