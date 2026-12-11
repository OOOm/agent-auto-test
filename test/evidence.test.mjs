/**
 * 证据归一化（离线）：adapter.evidence() 读 shots/index.jsonl 与 events/*.jsonl，
 * 旧格式（无 schemaVersion）按 v1 归一 —— 升级 skill 后老项目不会因此失败。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createRunner } from '../agent-auto-test/src/adapters/runner/index.mjs';
import { validate, loadSchema } from '../agent-auto-test/src/core/validate.mjs';

function runDir({ version }) {
  const root = mkdtempSync(join(tmpdir(), 'aat-ev-'));
  const runDir = join(root, '.aat/runs/20261211-100000-a3f1');
  mkdirSync(join(runDir, 'shots'), { recursive: true });
  mkdirSync(join(runDir, 'events'), { recursive: true });
  const rec = { caseId: 'CASE-01', step: 1, label: '完成：goto', file: 'CASE-01-01-001.png' };
  if (version !== undefined) rec.schemaVersion = version;
  writeFileSync(join(runDir, 'shots/index.jsonl'), `${JSON.stringify(rec)}\n`);
  writeFileSync(join(runDir, 'events/CASE-01.jsonl'), `${JSON.stringify({ kind: 'console', type: 'log', text: 'hi' })}\n`);
  return { root, runDir };
}

const ctx = (root) => ({ root, config: { runner: { kind: 'playwright-test' } } });

test('evidence()：新格式原样返回 schemaVersion', async () => {
  const { root, runDir: rd } = runDir({ version: 1 });
  try {
    const runner = createRunner(ctx(root));
    const ev = await runner.evidence(rd);
    assert.equal(ev.enabled, true);
    assert.equal(ev.byCase['CASE-01'].shots[0].schemaVersion, 1);
    assert.equal(ev.byCase['CASE-01'].shots[0].legacy, undefined);
    assert.ok(ev.byCase['CASE-01'].events.endsWith('events/CASE-01.jsonl'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('evidence()：旧格式（无 schemaVersion）按 v1 归一并标 legacy', async () => {
  const { root, runDir: rd } = runDir({});
  try {
    const runner = createRunner(ctx(root));
    const ev = await runner.evidence(rd);
    const shot = ev.byCase['CASE-01'].shots[0];
    assert.equal(shot.schemaVersion, 1);
    assert.equal(shot.legacy, true);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('归一后的 shotIndex 能过 run schema（升级不再炸）', async () => {
  const { root, runDir: rd } = runDir({});
  try {
    const runner = createRunner(ctx(root));
    const ev = await runner.evidence(rd);
    const doc = {
      schemaVersion: 1,
      runId: '20261211-100000-a3f1',
      startedAt: '2026-12-11T10:00:00+08:00',
      summary: { total: 1, passed: 1, failed: 0 },
      evidence: { enabled: true, source: 'runner' },
      cases: [{
        id: 'CASE-01',
        status: 'passed',
        shotIndex: ev.byCase['CASE-01'].shots.map((s) => ({ schemaVersion: s.schemaVersion, step: s.step, label: s.label, file: s.file })),
        artifacts: { shots: ev.byCase['CASE-01'].shots.map((s) => s.path) },
      }],
    };
    const r = validate(doc, loadSchema('run'));
    assert.equal(r.valid, true, JSON.stringify(r.errors));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('evidence()：没有证据时 enabled=false', async () => {
  const root = mkdtempSync(join(tmpdir(), 'aat-ev-'));
  try {
    const rd = join(root, '.aat/runs/x');
    mkdirSync(rd, { recursive: true });
    const runner = createRunner(ctx(root));
    const ev = await runner.evidence(rd);
    assert.equal(ev.enabled, false);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
