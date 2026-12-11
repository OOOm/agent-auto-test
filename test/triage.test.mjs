/**
 * 归因与交付（离线）：六条规则、合并定性、报告闸门。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { triageRun, applyDecisions } from '../agent-auto-test/src/core/triage.mjs';
import { renderSummary, check } from '../agent-auto-test/src/core/report.mjs';

const runDoc = (cases) => ({
  schemaVersion: 1,
  runId: '20261211-100000-a3f1',
  startedAt: '2026-12-11T10:00:00+08:00',
  durationMs: 1200,
  fingerprint: { node: 'v24', runner: '1.66.0', browser: 'chrome', gitCommit: 'abc1234', os: 'darwin-arm64' },
  summary: { total: cases.length, passed: 0, failed: cases.length, skipped: 0, flaky: 0 },
  cases,
});

const failed = (id, message) => ({
  id, title: `用例 ${id}`, status: 'failed', durationMs: 100, retries: 0,
  error: { message, stackFirstLine: message, signature: message.slice(0, 40) },
});

test('规则：网络错误 → C', () => {
  const t = triageRun(runDoc([failed('CASE-01', 'page.goto: net::ERR_CONNECTION_REFUSED')]));
  assert.equal(t.items[0].candidates[0].class, 'C');
  assert.ok(t.items[0].ruleHits.includes('net-error'));
});

test('规则：定位器找不到 → A', () => {
  const t = triageRun(runDoc([failed('CASE-02', "locator('x').click: waiting for locator")]));
  assert.equal(t.items[0].candidates[0].class, 'A');
});

test('规则：断言失败 → B（低置信度）', () => {
  const t = triageRun(runDoc([failed('CASE-03', 'expect(locator).toBeVisible() failed')]));
  assert.equal(t.items[0].candidates[0].class, 'B');
  assert.ok(t.items[0].candidates[0].confidence < 0.7);
});

test('规则：429 → C', () => {
  const t = triageRun(runDoc([failed('CASE-04', 'HTTP 429 Too Many Requests')]));
  assert.ok(t.items[0].ruleHits.includes('rate-limit'));
});

test('没有命中的规则 → 未定性，且不瞎猜', () => {
  const t = triageRun(runDoc([failed('CASE-05', 'something odd happened')]));
  assert.equal(t.items[0].candidates.length, 0);
  assert.deepEqual(t.stillUndetermined, ['CASE-05']);
});

test('通过/跳过不进归因表', () => {
  const t = triageRun(runDoc([
    { id: 'CASE-10', title: 'p', status: 'passed', durationMs: 1, retries: 0 },
    { id: 'CASE-11', title: 's', status: 'skipped', durationMs: 0, retries: 0 },
  ]));
  assert.equal(t.items.length, 0);
});

test('apply：模型定性与规则分歧要留痕', () => {
  const t = triageRun(runDoc([failed('CASE-07', 'expect(locator).toHaveText() failed')]));
  const applied = applyDecisions(t, [{
    kind: 'triage',
    payload: { caseId: 'CASE-07', class: 'A', action: '改用例', runId: t.runId },
    rationale: '手工复现能过，说明是定位器问题',
  }]);
  assert.equal(applied.items[0].class, 'A');
  assert.equal(applied.items[0].ruleAgreement, false);
  assert.deepEqual(applied.stillUndetermined, []);
});

test('apply：没定性的仍留在未定性里', () => {
  const t = triageRun(runDoc([failed('CASE-08', 'weird')]));
  const applied = applyDecisions(t, []);
  assert.deepEqual(applied.stillUndetermined, ['CASE-08']);
});

test('报告：三段结构 + run-id + 指纹', () => {
  const plan = { feature: '演示', notCovered: [{ what: '审批流', reason: '需人工' }] };
  const text = renderSummary({ run: runDoc([failed('CASE-01', 'x')]), triage: null, plan });
  assert.match(text, /这一轮没测什么/);
  assert.match(text, /20261211-100000-a3f1/);
  assert.match(text, /abc1234/);
  assert.match(text, /审批流/);
});

test('闸门：缺 notCovered / 未定性 → 拒绝', () => {
  const plan = { feature: 'x', notCovered: [] };
  const t = { items: [{ caseId: 'CASE-01', class: '未定性' }] };
  const problems = check({ run: runDoc([failed('CASE-01', 'x')]), triage: t, plan, reportText: 'x' });
  assert.ok(problems.some((p) => p.includes('未定性')));
  assert.ok(problems.some((p) => p.includes('notCovered')));
});

test('报告：证据一节按用例列出逐步截图', () => {
  const run = runDoc([failed('CASE-02', 'x')]);
  run.cases[0].shotIndex = [
    { step: 1, label: '完成：goto', file: 'CASE-02-01-001.png' },
    { step: 99, label: '断言前：text', file: 'CASE-02-99-002.png' },
  ];
  const text = renderSummary({ run, triage: null, plan: { feature: 'x', notCovered: [{ what: 'a', reason: 'b' }] } });
  assert.match(text, /## 证据/);
  assert.match(text, /shots\/CASE-02-01-001\.png/);
  assert.match(text, /断言前/);
});

test('闸门：有证据机制时，失败用例没截图 → 拒绝', () => {
  const run = runDoc([failed('CASE-01', 'x'), failed('CASE-02', 'y')]);
  run.evidence = { enabled: true, source: 'runner' };
  run.cases[0].shotIndex = [{ step: 1, label: 'x', file: 'a.png' }];
  const triage = { items: [{ caseId: 'CASE-01', class: 'B' }, { caseId: 'CASE-02', class: 'B' }] };
  const plan = { feature: 'x', notCovered: [{ what: 'a', reason: 'b' }] };
  const text = renderSummary({ run, triage, plan });
  const problems = check({ run, triage, plan, reportText: text });
  assert.ok(problems.some((p) => p.includes('没有截图')), JSON.stringify(problems));
});

test('闸门：全部定性且写了没测什么 → 通过', () => {
  const plan = { feature: 'x', notCovered: [{ what: 'a', reason: 'b' }] };
  const run = runDoc([failed('CASE-01', 'x')]);
  const triage = { items: [{ caseId: 'CASE-01', class: 'B' }] };
  const text = renderSummary({ run, triage, plan });
  assert.deepEqual(check({ run, triage, plan, reportText: text }), []);
});
