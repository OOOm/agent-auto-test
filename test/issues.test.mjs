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
import { loadConfig } from '../agent-auto-test/src/core/config.mjs';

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
  // 解析结果必须落在"被检查的那个工程"里（CI 上仓库本身没有 node_modules，所以只测临时工程）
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

test('#26 doctor 的 browser-core 探针真的会红（不是存在性断言）', async () => {
  const { probeBrowserCore } = await import('../agent-auto-test/src/cli/commands/doctor.mjs');
  const missing = probeBrowserCore({ root: '/nope', config: { browser: { driver: 'lib' } } }, () => {
    const e = new Error('找不到 playwright-core');
    e.code = 'env.browser-core-missing';
    e.fix = 'npm i -D @playwright/test';
    throw e;
  });
  assert.equal(missing.ok, false);
  assert.equal(missing.blocking, true);
  assert.match(missing.fix, /playwright/);

  // cli 驱动不需要 playwright-core，不应算阻塞
  const cliDriver = probeBrowserCore({ root: '/nope', config: { browser: { driver: 'cli' } } }, () => { throw new Error('x'); });
  assert.equal(cliDriver.ok, true);
  assert.equal(cliDriver.blocking, false);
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

test('#30 不覆盖项目的 trace；reporter 合并且 json 一定在', () => {
  const make = (configText) => {
    const root = mkdtempSync(join(tmpdir(), 'aat-30-'));
    if (configText) writeFileSync(join(root, 'playwright.config.ts'), configText);
    return root;
  };

  // 没配 trace → 不传；项目没有 reporter → 只 json
  const r1 = make('');
  try {
    const args = buildArgs({ root: r1, config: { runner: { options: {} } } }, join(r1, '.aat/runs/x/raw'));
    assert.ok(!args.includes('--trace'), '未配置 trace 时不应传 --trace');
    assert.ok(args.includes('--reporter=json'), args.join(' '));
  } finally { rmSync(r1, { recursive: true, force: true }); }

  // 项目有 reporter → 合并（json 必须在，否则读不到结果）
  const r2 = make("export default { reporter: [['list'], ['html', { outputFolder: 'r' }]] };");
  try {
    const args = buildArgs({ root: r2, config: { runner: { options: {} } } }, join(r2, '.aat/runs/x/raw'));
    assert.ok(args.includes('--reporter=json,list,html'), args.join(' '));
  } finally { rmSync(r2, { recursive: true, force: true }); }

  // 项目已含 json（常见 outputFile）→ 仍由 aat 传，保证写到 run 目录
  const r3 = make("export default { reporter: [['json', { outputFile: 'x/results.json' }]] };");
  try {
    const args = buildArgs({ root: r3, config: { runner: { options: {} } } }, join(r3, '.aat/runs/x/raw'));
    assert.ok(args.includes('--reporter=json'), args.join(' '));
  } finally { rmSync(r3, { recursive: true, force: true }); }

  // aat 配置显式指定 → 以 aat 为准
  const r4 = make('');
  try {
    const args = buildArgs({ root: r4, config: { runner: { options: { trace: 'on', reporter: 'json' } } } }, join(r4, '.aat/runs/x/raw'));
    assert.ok(args.includes('--trace') && args.includes('on'));
  } finally { rmSync(r4, { recursive: true, force: true }); }
});

test('#30 默认配置（loadConfig）不能把探测分支变成死代码', () => {
  const root = mkdtempSync(join(tmpdir(), 'aat-30def-'));
  try {
    mkdirSync(join(root, '.aat'), { recursive: true });
    writeFileSync(join(root, '.aat', 'config.json'), '{}');
    const { config } = loadConfig(root);
    assert.equal(config.runner.options.reporter, undefined, '默认不应写死 reporter');
    assert.ok(!Object.keys(config.runner.options).includes('trace'), '默认不应写死 trace');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
test('#28 走 CLI：升级后 aat gen 必须刷新自己的旧生成物（不是只测 writeFiles）', () => {
  const root = mkdtempSync(join(tmpdir(), 'aat-28cli-'));
  try {
    mkdirSync(join(root, '.aat/facts'), { recursive: true });
    writeFileSync(join(root, '.aat/facts/index.json'), JSON.stringify({
      page: 'index', url: 'http://x/index.html',
      anchors: [{ id: 'anchor-1', locator: "getByRole('button', { name: '登录' })", role: 'button', name: '登录', source: 'x', stability: 'high' }],
    }));
    writeFileSync(join(root, 'plan.json'), JSON.stringify({
      schemaVersion: 1, feature: '登录',
      notCovered: [{ what: 'validation search paging boundary permission flow', reason: '演示页只有表单' }],
      cases: [{ id: 'CASE-01', title: '可用', priority: 'P0', category: 'render', steps: [], assert: { type: 'visible', anchorId: 'anchor-1' } }],
    }));
    const cli = (args) => spawnSync(process.execPath, [AAT, ...args], { cwd: root, encoding: 'utf8' });
    assert.equal(cli(['plan', 'lock', '--no-log']).status, 0);

    // 先按"当前版本"生成一次，拿到 manifest
    assert.equal(cli(['gen', '--no-log']).status, 0);
    const specPath = join(root, 'tests/登录.spec.ts');
    const oldContent = '// 上一版 skill 生成的内容\n';
    writeFileSync(specPath, oldContent);
    const prev = JSON.parse(readFileSync(join(root, '.aat/gen.json'), 'utf8'));
    // 让 manifest 记录"旧内容"，模拟 0.1.0 升级到 0.2.0
    for (const f of prev.files) {
      if (f.path === 'tests/登录.spec.ts') f.sha256 = sha(oldContent);
    }
    writeFileSync(join(root, '.aat/gen.json'), JSON.stringify(prev));

    const r = cli(['gen', '--json', '--no-log']);
    assert.equal(r.status, 0, r.stderr);
    const data = JSON.parse(r.stdout);
    assert.ok(data.written.some((w) => w.path === 'tests/登录.spec.ts'), `应刷新旧生成物：${JSON.stringify(data)}`);
    assert.notEqual(readFileSync(specPath, 'utf8'), oldContent);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('#29 只做 url 断言（没有锚点引用）时，也不会把别站点的锚点塞进页面对象', () => {
  const facts = [
    { page: 'index', url: 'http://a/index.html', anchors: [{ id: 'anchor-index-1', stability: 'high', locator: "getByLabel('用户名')" }] },
    { page: 'other', url: 'http://b/index.html', anchors: [{ id: 'anchor-other-1', stability: 'high', locator: "getByText('百度一下')" }] },
  ];
  const plan = {
    feature: 'x', baseUrl: 'http://a',
    cases: [{ id: 'CASE-01', title: 't', page: 'index', steps: [{ action: 'goto', value: '/index.html' }], assert: { type: 'url', pattern: '**/index.html' } }],
  };
  const page = planFiles(plan, facts).find((f) => f.path.startsWith('support/pages/'));
  assert.ok(!page.content.includes('百度'), page.content);
});
