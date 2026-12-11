/**
 * --html 的 CLI 行为（离线）：
 * 默认不产出、--html 才产出、--json 多一个 htmlPath、闸门不过也出 HTML、幂等。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, existsSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const AAT = join(ROOT, 'agent-auto-test/bin/aat.mjs');
const run = (args, cwd) => {
  const r = spawnSync(process.execPath, [AAT, ...args], { cwd, encoding: 'utf8' });
  return { code: r.status, out: r.stdout.trim(), err: r.stderr.trim() };
};

/** 造一个带证据的最小项目 */
function project({ withShots = true } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'aat-html-'));
  const runId = '20261211-100000-a3f1';
  const runDir = join(root, '.aat/runs', runId);
  mkdirSync(join(runDir, 'shots'), { recursive: true });
  mkdirSync(join(runDir, 'events'), { recursive: true });
  const shots = withShots ? [{ schemaVersion: 1, step: 1, label: '完成：goto', file: 'CASE-01-01-001.png' }] : [];
  if (withShots) {
    writeFileSync(join(runDir, 'shots/CASE-01-01-001.png'), Buffer.from('89504e470d0a1a0a', 'hex'));
    writeFileSync(join(runDir, 'shots/index.jsonl'), `${JSON.stringify(shots[0])}\n`);
    writeFileSync(join(runDir, 'events/CASE-01.jsonl'), `${JSON.stringify({ kind: 'console', type: 'error', text: 'boom' })}\n`);
  }
  writeFileSync(join(runDir, 'results.json'), JSON.stringify({
    schemaVersion: 1, runId, startedAt: '2026-12-11T10:00:00+08:00', durationMs: 1000,
    evidence: { enabled: withShots, source: 'runner' },
    fingerprint: { node: 'v24', runner: '1.66.0', browser: 'chrome', gitCommit: '', os: 'darwin-arm64' },
    summary: { total: 1, passed: 1, failed: 0, skipped: 0, flaky: 0 },
    cases: [{ id: 'CASE-01', title: 'CASE-01 正常', status: 'passed', durationMs: 10, retries: 0, shotIndex: shots, artifacts: { shots: shots.map((s) => `.aat/runs/${runId}/shots/${s.file}`) } }],
  }));
  writeFileSync(join(root, 'plan.json'), JSON.stringify({
    schemaVersion: 1, feature: '演示', notCovered: [{ what: '审批流', reason: '需人工' }],
    cases: [{ id: 'CASE-01', title: 'CASE-01 正常', priority: 'P0', tags: ['@smoke'], category: 'render', steps: [], assert: { type: 'visible', anchorId: 'a1' } }],
  }));
  return root;
}

test('不带 --html：不产出 report.html（行为与以前一致）', () => {
  const root = project();
  try {
    const { code } = run(['report', '--json', '--no-log'], root);
    assert.equal(code, 0);
    assert.equal(existsSync(join(root, 'test-report/report.html')), false);
    assert.ok(existsSync(join(root, 'test-report/summary.md')));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('--html：产出 report.html，截图与证据被引用', () => {
  const root = project();
  try {
    const { code, out } = run(['report', '--html', '--json', '--no-log'], root);
    assert.equal(code, 0, out);
    const data = JSON.parse(out);
    assert.ok(data.htmlPath.endsWith('test-report/report.html'));
    const html = readFileSync(join(root, 'test-report/report.html'), 'utf8');
    assert.match(html, /evidence\/shots\/CASE-01-01-001\.png/);
    assert.match(html, /事件流/);
    assert.ok(!/<script/i.test(html), '不应有脚本');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('--html --json：stdout 仍是单行 JSON（HTML 不进 stdout）', () => {
  const root = project();
  try {
    const { out } = run(['report', '--html', '--json', '--no-log'], root);
    assert.equal(out.split('\n').length, 1, 'stdout 应为单行');
    assert.ok(JSON.parse(out).htmlPath);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('闸门不过时仍然产出 HTML（页面标注未通过，退出码 1）', () => {
  const root = project({ withShots: false });
  try {
    // 没有 notCovered → 闸门拒绝
    writeFileSync(join(root, 'plan.json'), JSON.stringify({ schemaVersion: 1, feature: '演示', notCovered: [], cases: [] }));
    const { code } = run(['report', '--html', '--check', '--json', '--no-log'], root);
    assert.equal(code, 1);
    const html = readFileSync(join(root, 'test-report/report.html'), 'utf8');
    assert.match(html, /交付闸门：未通过/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('--html 之后再跑不带 --html：旧 report.html 必须清理（不能指向新证据）', () => {
  const root = project();
  try {
    run(['report', '--html', '--json', '--no-log'], root);
    assert.ok(existsSync(join(root, 'test-report/report.html')));
    run(['report', '--json', '--no-log'], root);
    assert.equal(existsSync(join(root, 'test-report/report.html')), false);
    const data = JSON.parse(run(['report', '--json', '--no-log'], root).out);
    assert.equal('htmlPath' in data, false, '未请求 HTML 时不应出现 htmlPath');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('幂等：同输入两次生成，HTML 字节一致', () => {
  const root = project();
  try {
    run(['report', '--html', '--json', '--no-log'], root);
    const a = readFileSync(join(root, 'test-report/report.html'), 'utf8');
    run(['report', '--html', '--json', '--no-log'], root);
    const b = readFileSync(join(root, 'test-report/report.html'), 'utf8');
    assert.equal(a, b);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
