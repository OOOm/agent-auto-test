/**
 * 清单层（离线）：lint 五条规则、lock 冻结、gen 渲染、verify 手改检测。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync, appendFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { lint, planHash } from '../agent-auto-test/src/core/plan.mjs';
import { planFiles, writeFiles, assertLockMatches } from '../agent-auto-test/src/core/gen.mjs';
import { verify } from '../agent-auto-test/src/core/verify.mjs';

const facts = [{
  page: 'index',
  url: 'http://x/index.html',
  anchors: [
    { id: 'anchor-1', locator: "getByRole('button', { name: '登录' })", role: 'button', name: '登录', source: 'x', stability: 'high' },
    { id: 'anchor-2', locator: "getByRole('textbox', { name: '用户名' })", role: 'textbox', name: '用户名', source: 'x', stability: 'high' },
  ],
}];

const basePlan = () => ({
  schemaVersion: 1,
  feature: '登录',
  notCovered: [{ what: 'validation search paging boundary permission flow', reason: '演示页只有表单' }],
  cases: [
    { id: 'CASE-01', title: '登录页可用', priority: 'P0', tags: ['@smoke'], category: 'render', steps: [{ action: 'click', anchorId: 'anchor-1' }], assert: { type: 'visible', anchorId: 'anchor-2' } },
  ],
});

const project = () => {
  const root = mkdtempSync(join(tmpdir(), 'aat-plan-'));
  mkdirSync(join(root, '.aat/facts'), { recursive: true });
  writeFileSync(join(root, '.aat/facts/index.json'), JSON.stringify(facts[0]));
  writeFileSync(join(root, '.gitignore'), '.auth/\n');
  writeFileSync(join(root, 'plan.json'), JSON.stringify(basePlan(), null, 2));
  return root;
};

test('lint：干净清单 0 违规', () => {
  assert.deepEqual(lint(basePlan(), { facts }), []);
});

test('lint：没有断言 → assert.missing', () => {
  const p = basePlan(); delete p.cases[0].assert;
  const rules = lint(p, { facts }).map((v) => v.rule);
  assert.ok(rules.includes('assert.missing'));
});

test('lint：引用不存在的锚点 → anchor.unknown', () => {
  const p = basePlan(); p.cases[0].steps[0].anchorId = 'anchor-99';
  assert.ok(lint(p, { facts }).some((v) => v.rule === 'anchor.unknown'));
});

test('lint：priority 不合法 → case.priority', () => {
  const p = basePlan(); p.cases[0].priority = 'P9';
  assert.ok(lint(p, { facts }).some((v) => v.rule === 'case.priority'));
});

test('lint：custom 断言没标人审 → assert.custom', () => {
  const p = basePlan(); p.cases[0].assert = { type: 'custom', code: 'await expect(1).toBe(1)' };
  assert.ok(lint(p, { facts }).some((v) => v.rule === 'assert.custom'));
});

test('lint：P0 超过冒烟上限 → smoke.too-many', () => {
  const p = basePlan();
  p.cases = Array.from({ length: 9 }, (_, i) => ({ ...basePlan().cases[0], id: `CASE-${i + 1}` }));
  assert.ok(lint(p, { facts, config: { guards: { maxP0: 8 } } }).some((v) => v.rule === 'smoke.too-many'));
});

test('lint：类别既没用例也没写 notCovered → coverage.category', () => {
  const p = basePlan(); p.notCovered = [];
  const hits = lint(p, { facts }).filter((v) => v.rule === 'coverage.category');
  assert.ok(hits.length >= 1);
});

test('gen + verify：生成、通过校验，手改后被抓住', () => {
  const root = project();
  try {
    const plan = JSON.parse(readFileSync(join(root, 'plan.json'), 'utf8'));
    const files = planFiles(plan, facts);
    assert.ok(files.some((f) => f.path.endsWith('.spec.ts')));
    // 证据助手：每个动作后截图，生成物里必须带 shot 调用与 helper
    assert.ok(files.some((f) => f.path === 'support/evidence.ts'), '缺少 evidence 助手');
    const spec = files.find((f) => f.path.endsWith('.spec.ts')).content;
    assert.ok(spec.includes("import { test, expect, shot } from '../support/evidence'"));
    assert.ok(spec.includes("await shot(page, 'CASE-01', 1,"), '每一步后应有截图调用');
    assert.ok(spec.includes("await shot(page, 'CASE-01', 99,"), '断言前应有截图调用');
    const { written } = writeFiles(root, files);
    assert.equal(written.length, files.length);

    const genManifest = { schemaVersion: 1, files: files.map((f) => ({ path: f.path, sha256: written.find((w) => w.path === f.path).sha256 })) };
    writeFileSync(join(root, '.aat/gen.json'), JSON.stringify(genManifest));
    assert.deepEqual(verify({ root, plan, config: { guards: { forbidPatterns: ['waitForTimeout'] } }, genManifest }).violations, []);

    appendFileSync(join(root, files[0].path), '\n// hack\n');
    const v = verify({ root, plan, config: {}, genManifest }).violations;
    assert.ok(v.some((x) => x.rule === 'gen.hand-edited'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('verify：禁用写法与无断言都能被抓住', () => {
  const root = project();
  try {
    mkdirSync(join(root, 'tests'), { recursive: true });
    writeFileSync(join(root, 'tests/a.spec.ts'),
      "import { test } from '@playwright/test';\ntest('x', async ({ page }) => {\n  await page.waitForTimeout(500);\n});\n");
    const rules = verify({ root, plan: undefined, config: { guards: { forbidPatterns: ['waitForTimeout'] } } }).violations.map((v) => v.rule);
    assert.ok(rules.includes('guard.forbidden'));
    assert.ok(rules.includes('test.no-expect'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('gen：url 断言编译成正则，且能匹配真实绝对 URL', async () => {
  const { urlPatternToRegExp } = await import('../agent-auto-test/src/core/gen.mjs');
  const hit = (p, u) => urlPatternToRegExp(p).test(u);

  // glob：双星跨段
  assert.ok(hit('**/index.html', 'http://127.0.0.1:4173/index.html'));
  assert.ok(hit('**/list.html', 'https://uat.example.com/order/list.html'));
  // 相对路径：必须能匹配带 origin 的绝对 URL（这是上一版的回归点）
  assert.ok(hit('/login.html', 'http://host:8080/login.html'));
  assert.ok(hit('/order/list*', 'http://host/order/list?page=2'));
  // 只放宽 origin，不放宽路径：'/' 不能匹配 /admin/
  assert.ok(hit('/', 'http://host/'));
  assert.ok(!hit('/', 'http://host/admin/'));
  // query 里的 ? 必须转义，不能当量词
  assert.ok(hit('**/index.html?id=1', 'http://host/index.html?id=1'));
  assert.ok(!hit('**/index.html?id=1', 'http://host/index.htmlXid=1'));
  // re: 前缀或 ^ 开头 → 原样正则（对绝对 URL）
  assert.ok(hit('re:^https?://host/a', 'http://host/a/b'));
  assert.ok(hit('^http://host/a$', 'http://host/a'));
  // 正则元字符当字面量
  assert.ok(hit('/a.b', 'http://host/a.b'));
  assert.ok(!hit('/a.b', 'http://host/axb'));
  // 绝对 URL 精确
  assert.ok(hit('https://x/a.html', 'https://x/a.html'));
  assert.ok(!hit('https://x/a.html', 'https://y/a.html'));

  const files = planFiles({
    feature: 'x',
    cases: [{ id: 'CASE-01', title: 't', priority: 'P0', steps: [], assert: { type: 'url', pattern: '**/index.html' } }],
  }, []);
  const spec = files.find((f) => f.path.endsWith('.spec.ts')).content;
  assert.ok(/toHaveURL\(\/\^/.test(spec), spec);
  assert.ok(!spec.includes("toHaveURL('"), 'url 断言不能生成字符串字面量');
});

test('gen：生成的 evidence 助手在版本变化时被刷新，不算手改', () => {
  const root = project();
  try {
    const plan = JSON.parse(readFileSync(join(root, 'plan.json'), 'utf8'));
    const files = planFiles(plan, facts);
    writeFiles(root, files);
    const helper = files.find((f) => f.path === 'support/evidence.ts');
    assert.ok(helper, '缺少 evidence 助手');
    assert.ok(helper.generated, '证据助手应标记为 generated');

    // 模拟"上一版 skill 生成的旧 helper"
    writeFileSync(join(root, 'support/evidence.ts'), '// 旧版本\n');
    const again = writeFiles(root, files);
    assert.ok(again.written.some((w) => w.path === 'support/evidence.ts'), '旧版本应被刷新');
    assert.equal(readFileSync(join(root, 'support/evidence.ts'), 'utf8'), helper.content);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('lock 校验：没冻结或改过都要拒绝', () => {
  const root = project();
  try {
    const plan = JSON.parse(readFileSync(join(root, 'plan.json'), 'utf8'));
    assert.throws(() => assertLockMatches(root, plan), /还没冻结/);
    writeFileSync(join(root, '.aat/plan.lock.json'), JSON.stringify({ hash: planHash(plan) }));
    assert.doesNotThrow(() => assertLockMatches(root, plan));
    const changed = { ...plan, feature: '改了' };
    assert.throws(() => assertLockMatches(root, changed), /被改过/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
