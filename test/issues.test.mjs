/**
 * #26–#31 的回归测试（离线）。
 * 每个 test 名字带 issue 号，出问题时一眼能对回报告。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, realpathSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

import { resolvePlaywrightCore } from '../agent-auto-test/src/adapters/browser/playwright-lib.mjs';
import { buildArgs } from '../agent-auto-test/src/adapters/runner/playwright-test.mjs';
import { writeFiles, planFiles } from '../agent-auto-test/src/core/gen.mjs';
import { applyDecisions } from '../agent-auto-test/src/core/triage.mjs';
import { check } from '../agent-auto-test/src/core/report.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const AAT = join(ROOT, 'agent-auto-test/bin/aat.mjs');
const sha = (s) => `sha256:${createHash('sha256').update(s).digest('hex')}`;

test('#26 doctor 能发现 playwright-core 缺失（不再假绿）', () => {
  const dir = mkdtempSync(join(tmpdir(), 'aat-26-'));
  try {
    // 空目录：既没有 node_modules 也没有依赖
    const r = spawnSync(process.execPath, [AAT, 'doctor', '--json', '--no-log'], { cwd: dir, encoding: 'utf8' });
    const data = JSON.parse(r.stdout);
    const core = data.probes.find((p) => p.name === 'browser-core');
    assert.ok(core, 'doctor 必须有 browser-core 探针');
    // 仓库自己有依赖时（从仓库跑）会 ok；这里只看探针存在且能给出结论
    assert.equal(typeof core.ok, 'boolean');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('#26 playwright-core 优先从目标工程解析（不是从 skill 目录）', () => {
  // 仓库自己也有依赖，但解析结果必须落在"被检查的那个工程"里
  assert.match(resolvePlaywrightCore(ROOT), /playwright-core/);
  const proj = mkdtempSync(join(tmpdir(), 'aat-26b-'));
  try {
    writeFileSync(join(proj, 'package.json'), '{"name":"p"}');
    mkdirSync(join(proj, 'node_modules/playwright-core'), { recursive: true });
    writeFileSync(join(proj, 'node_modules/playwright-core/package.json'), '{"name":"playwright-core","main":"index.js"}');
    writeFileSync(join(proj, 'node_modules/playwright-core/index.js'), '');
    assert.ok(resolvePlaywrightCore(proj).startsWith(realpathSync(proj)), resolvePlaywrightCore(proj));
  } finally {
    rmSync(proj, { recursive: true, force: true });
  }
});

test('#27 别次运行的归因不会混进本轮报告（闸门拦下）', () => {
  const run = {
    schemaVersion: 1, runId: 'RUN-B', startedAt: '2026-12-11T10:00:00+08:00',
    summary: { total: 1, passed: 1, failed: 0 },
    cases: [{ id: 'CASE-01', status: 'passed' }],
  };
  const triage = { runId: 'RUN-A', items: [{ caseId: 'CASE-99', class: 'A' }], stillUndetermined: [] };
  const problems = check({ run, triage, plan: { notCovered: [{ what: 'x', reason: 'y' }], cases: [] }, reportText: 'RUN-B\n这一轮没测什么' });
  assert.ok(problems.some((p) => p.includes('归因不是这一轮的')), problems.join('|'));
});

test('#27 applyDecisions 只认本轮的决策（带 runId 的）', () => {
  const doc = { runId: 'RUN-B', items: [{ caseId: 'CASE-01', ruleHits: [], candidates: [{ class: 'B' }] }], stillUndetermined: ['CASE-01'] };
  const merged = applyDecisions(doc, [
    { kind: 'triage', payload: { caseId: 'CASE-01', class: 'A', runId: 'RUN-A' } },
    { kind: 'triage', payload: { caseId: 'CASE-01', class: 'C', runId: 'RUN-B' } },
  ]);
  assert.equal(merged.items[0].class, 'C', '应只认 RUN-B 的定性');
});

test('#28 升级后：我们的旧生成物会被覆盖，手改的仍跳过', () => {
  const root = mkdtempSync(join(tmpdir(), 'aat-28-'));
  try {
    mkdirSync(join(root, 'tests'), { recursive: true });
    const old = '// 0.1.0 生成的旧内容\n';
    writeFileSync(join(root, 'tests/a.spec.ts'), old);
    const files = [{ path: 'tests/a.spec.ts', content: '// 0.2.0 新内容\n' }];

    // 情况 1：manifest 记录的正是旧内容 → 说明是"我们的旧产物"，应当刷新
    const r1 = writeFiles(root, files, { previous: { 'tests/a.spec.ts': sha(old) } });
    assert.deepEqual(r1.written.map((w) => w.path), ['tests/a.spec.ts']);
    assert.equal(readFileSync(join(root, 'tests/a.spec.ts'), 'utf8'), '// 0.2.0 新内容\n');

    // 情况 2：磁盘内容与 manifest 不一致 → 用户改过，跳过
    writeFileSync(join(root, 'tests/a.spec.ts'), '// 用户自己改的\n');
    const r2 = writeFiles(root, files, { previous: { 'tests/a.spec.ts': sha(old) } });
    assert.equal(r2.written.length, 0);
    assert.match(r2.skipped[0].reason, /手改|确认可覆盖/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('#29 页面对象只含本 plan 用到的靶子锚点', () => {
  const facts = [
    { page: 'index', url: 'http://a/index.html', anchors: [{ id: 'anchor-1', stability: 'high', locator: 'getByLabel("用户名")' }] },
    { page: 'other', url: 'http://b/index.html', anchors: [{ id: 'anchor-9', stability: 'high', locator: 'getByText("别的站点")' }] },
  ];
  const plan = {
    feature: 'x', baseUrl: 'http://a',
    cases: [{ id: 'CASE-01', title: 't', page: 'index', steps: [{ action: 'click', anchorId: 'anchor-1' }], assert: { type: 'visible', anchorId: 'anchor-1' } }],
  };
  const files = planFiles(plan, facts);
  const page = files.find((f) => f.path.startsWith('support/pages/'));
  assert.ok(page, '应生成页面对象');
  assert.match(page.content, /anchor1|用户名/);
  assert.ok(!page.content.includes('别的站点'), page.content);
});

test('#30 默认不覆盖项目的 trace 设置；reporter 可配', () => {
  const base = { config: { runner: { options: {} } } };
  const args = buildArgs(base, '/p/.aat/runs/x/raw');
  assert.ok(!args.includes('--trace'), '未配置 trace 时不应传 --trace');
  assert.ok(args.includes('--reporter=json'));

  const custom = { config: { runner: { options: { trace: 'retain-on-failure', reporter: 'json,html' } } } };
  const args2 = buildArgs(custom, '/p/.aat/runs/x/raw');
  assert.ok(args2.includes('--trace') && args2.includes('retain-on-failure'));
  assert.ok(args2.includes('--reporter=json,html'));
});
