/**
 * 格式合同（schemas/*.schema.json）与零依赖校验器。
 *
 * 每份 schema：1 个正例 + 2 个反例；校验器另有边界用例。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { validate, loadSchema, schemaNames, checkVersion, SUPPORTED_SCHEMA_VERSION } from '../agent-auto-test/src/core/validate.mjs';

const facts = {
  schemaVersion: 1,
  generatedAt: '2026-12-11T10:00:00+08:00',
  page: 'order-list',
  url: 'http://127.0.0.1:4173/list.html',
  title: '任务列表',
  anchors: [{ id: 'anchor-1', locator: "getByRole('button', { name: '新建' })", role: 'button', name: '新建', source: 'snapshot r1', stability: 'high' }],
  completeness: 0.86,
};
const plan = {
  schemaVersion: 1,
  feature: '任务列表',
  notCovered: [{ what: '审批流', reason: '依赖人工' }],
  cases: [{ id: 'CASE-01', title: '空标题被拦', priority: 'P0', steps: [{ action: 'click', anchorId: 'anchor-1' }], assert: { type: 'text', anchorId: 'anchor-2', expected: '标题不能为空' } }],
};
const run = {
  schemaVersion: 1,
  runId: '20261211-100000-a3f1',
  startedAt: '2026-12-11T10:00:00+08:00',
  summary: { total: 7, passed: 7, failed: 0, skipped: 0 },
  cases: [{ id: 'CASE-01', status: 'passed', durationMs: 1200 }],
};
const triage = {
  schemaVersion: 1,
  runId: '20261211-100000-a3f1',
  items: [{ caseId: 'CASE-07', class: 'B', confidence: 0.8, ruleHits: ['api-business-error'], evidence: [{ kind: 'trace' }] }],
};
const decision = {
  schemaVersion: 1,
  decisionId: 'triage-CASE-07-2f81',
  kind: 'triage',
  createdAt: '2026-12-11T10:00:00+08:00',
  rationale: '接口返回 200 但 data=null，手工复现同样失败，判断为产品缺陷。',
  evidence: ['trace'],
};
const log = { ts: '2026-12-11T10:00:00.123+08:00', runId: '20261211-100000-a3f1', seq: 1, event: 'command.start', actor: 'agent', cmd: 'run' };

test('六份 schema 都在', () => {
  assert.deepEqual(schemaNames(), ['decision', 'facts', 'log', 'plan', 'run', 'triage']);
});

const cases = [['facts', facts], ['plan', plan], ['run', run], ['triage', triage], ['decision', decision], ['log', log]];
for (const [name, sample] of cases) {
  test(`${name}：正例通过`, () => {
    const r = validate(sample, loadSchema(name));
    assert.equal(r.valid, true, JSON.stringify(r.errors));
  });
}

test('facts：锚点 id 不合规 → 报错并指到具体下标', () => {
  const bad = JSON.parse(JSON.stringify(facts));
  bad.anchors[0].id = 'x1';
  const r = validate(bad, loadSchema('facts'));
  assert.equal(r.valid, false);
  assert.ok(r.errors.some((e) => e.path === 'anchors[0].id'));
});

test('facts：completeness 超出 0..1 → 报错', () => {
  const bad = { ...facts, completeness: 1.4 };
  const r = validate(bad, loadSchema('facts'));
  assert.ok(r.errors.some((e) => e.path === 'completeness'));
});

test('plan：缺 assert → 必填字段报错', () => {
  const bad = JSON.parse(JSON.stringify(plan));
  delete bad.cases[0].assert;
  assert.ok(validate(bad, loadSchema('plan')).errors.some((e) => /assert/.test(e.path)));
});

test('plan：priority 不在词表 → 报错', () => {
  const bad = JSON.parse(JSON.stringify(plan));
  bad.cases[0].priority = 'P9';
  assert.ok(validate(bad, loadSchema('plan')).errors.some((e) => e.path === 'cases[0].priority'));
});

test('run：summary 缺 passed → 报错', () => {
  const bad = JSON.parse(JSON.stringify(run));
  delete bad.summary.passed;
  assert.ok(validate(bad, loadSchema('run')).errors.some((e) => e.path === 'summary.passed'));
});

test('triage：class 用汉字「未定性」合法，' + 'D 不合法', () => {
  const ok = JSON.parse(JSON.stringify(triage));
  ok.items[0].class = '未定性';
  assert.equal(validate(ok, loadSchema('triage')).valid, true);
  ok.items[0].class = 'D';
  assert.equal(validate(ok, loadSchema('triage')).valid, false);
});

test('decision：kind 不在词表 → 报错', () => {
  const bad = { ...decision, kind: 'guess' };
  assert.ok(validate(bad, loadSchema('decision')).errors.some((e) => e.path === 'kind'));
});

test('log：seq 必须 ≥ 1', () => {
  assert.ok(validate({ ...log, seq: 0 }, loadSchema('log')).errors.some((e) => e.path === 'seq'));
});

test('校验器边界：integer 与 number 区分、字符串长度不校验、未知字段放过', () => {
  assert.equal(validate(3, { type: 'integer' }).valid, true);
  assert.equal(validate(3.5, { type: 'integer' }).valid, false);
  assert.equal(validate(3, { type: 'number' }).valid, true);
  assert.equal(validate({ a: 1, extra: 'ok' }, { type: 'object', required: ['a'], properties: { a: { type: 'integer' } } }).valid, true);
  assert.equal(validate(null, { type: 'string' }).valid, false);
});

test('schemaVersion 比工具新 → checkVersion 抛 env.schema-too-new', () => {
  assert.equal(checkVersion({ schemaVersion: SUPPORTED_SCHEMA_VERSION }).schemaVersion, SUPPORTED_SCHEMA_VERSION);
  assert.throws(() => checkVersion({ schemaVersion: SUPPORTED_SCHEMA_VERSION + 1 }), /比当前工具支持/);
});
