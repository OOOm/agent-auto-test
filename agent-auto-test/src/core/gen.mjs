/**
 * 渲染层：由 plan + facts 生成 spec。模型在这一步没有任何创作空间。
 *
 * - locator 直接取 facts 里的表达式，不重新拼
 * - assert.type → matcher 的映射只在这一个文件里
 * - 写入是幂等的；写过的路径与 sha256 记进 .aat/gen.json，verify 据此发现手改
 */
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { content } from './errors.mjs';
import { planHash } from './plan.mjs';

const sha = (s) => `sha256:${createHash('sha256').update(s).digest('hex')}`;
const slug = (s) => String(s ?? 'feature').toLowerCase().replace(/[^a-z0-9\u4e00-\u9fa5]+/g, '-').replace(/^-|-$/g, '') || 'feature';

const anchorMap = (factsList) => {
  const map = new Map();
  for (const f of factsList) for (const a of f.anchors ?? []) map.set(a.id, a);
  return map;
};

function locatorOf(anchorId, anchors, caseId) {
  const a = anchors.get(anchorId);
  if (!a) {
    throw content(`用例 ${caseId} 引用了不存在的锚点 ${anchorId}`, {
      code: 'anchor-missing',
      fix: '先跑 aat recon 生成事实卡；plan 只许引用事实卡里的 anchor.id',
    });
  }
  return `page.${a.locator}`;
}

const q = (s) => `'${String(s).replace(/\\/g, '\\\\').replace(/'/g, "\\'").replace(/\n/g, '\\n')}'`;

function stepToCode(step, anchors, caseId) {
  const target = step.anchorId ? locatorOf(step.anchorId, anchors, caseId) : null;
  switch (step.action) {
    case 'goto': return `  await page.goto(${q(step.value ?? '/')});`;
    case 'fill': return `  await ${target}.fill(${q(step.value ?? '')});`;
    case 'click': return `  await ${target}.click();`;
    case 'select': return `  await ${target}.selectOption(${q(step.value ?? '')});`;
    case 'check': return `  await ${target}.check();`;
    case 'press': return `  await ${target}.press(${q(step.value ?? 'Enter')});`;
    case 'upload': return `  await ${target}.setInputFiles(${q(step.value ?? '')});`;
    case 'hover': return `  await ${target}.hover();`;
    case 'waitForResponse': return `  await page.waitForResponse(${q(step.value ?? '')});`;
    default: throw content(`用例 ${caseId} 的步骤动作 ${step.action} 无法渲染`, { code: 'step-unknown', fix: '用 plan 词表里的 action' });
  }
}

function assertToCode(a, anchors, caseId) {
  const loc = a.anchorId ? locatorOf(a.anchorId, anchors, caseId) : null;
  switch (a.type) {
    case 'text': return `  await expect(${loc}).toHaveText(${q(a.expected)});`;
    case 'visible': return `  await expect(${loc}).toBeVisible();`;
    case 'count': return `  await expect(${loc}).toHaveCount(${Number(a.expected)});`;
    case 'rowCount': return `  await expect(page.getByRole('row')).toHaveCount(${Number(a.expected)});`;
    case 'url': return `  await expect(page).toHaveURL(${q(a.pattern ?? a.expected)});`;
    case 'value': return `  await expect(${loc}).toHaveValue(${q(a.expected)});`;
    case 'api': return `  const resp = await page.waitForResponse(${q(a.urlPattern ?? '**/*')});\n  await expect(resp.status()).toBe(${Number(a.expected ?? 200)});`;
    case 'poll': return `  await expect.poll(async () => page.${a.fn ?? "locator('body')"}.count(), { timeout: ${Number(a.timeout ?? 5000)} }).toBe(${Number(a.expected)});`;
    case 'custom': return `  ${String(a.code ?? '').split('\n').join('\n  ')}`;
    default: throw content(`用例 ${caseId} 的断言类型 ${a.type} 无法渲染`, { code: 'assert-unknown', fix: '用 assert 词表里的类型' });
  }
}

const EVIDENCE_HELPER = `// 由 aat gen 生成 —— 证据助手：每一步截一张图，索引写到 shots/index.jsonl
import { appendFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import type { Page } from '@playwright/test';

const DIR = process.env.AAT_SHOTS_DIR ?? 'test-results/evidence';
let seq = 0;

export async function shot(page: Page, caseId: string, step: number, label: string): Promise<void> {
  try {
    mkdirSync(DIR, { recursive: true });
    seq += 1;
    const file = \`\${caseId}-\${String(step).padStart(2, '0')}-\${String(seq).padStart(3, '0')}.png\`;
    await page.screenshot({ path: join(DIR, file), fullPage: true });
    appendFileSync(join(DIR, 'index.jsonl'),
      JSON.stringify({ caseId, step, label, file, ts: new Date().toISOString() }) + '\\n');
  } catch {
    // 截图失败不该让用例失败：证据是加分项，不是断言
  }
}
`;

export function renderCase(c, anchors) {
  const tags = (c.tags ?? []).length ? ` ${(c.tags ?? []).join(' ')}` : '';
  // 截图放在动作**之后**：看到的是这一步的效果，这才是"过程证据"
  const steps = (c.steps ?? []).map((s, i) => [
    stepToCode(s, anchors, c.id),
    `  await shot(page, ${q(c.id)}, ${i + 1}, ${q(`完成：${s.action} ${s.anchorId ?? s.value ?? ''}`.trim())});`,
  ].join('\n'));
  const body = [
    ...(c.precondition ?? []).map((p) => `  // 前置：${p}`),
    ...steps,
    `  await shot(page, ${q(c.id)}, 99, ${q(`断言前：${c.assert?.type ?? 'assert'}`)});`,
    assertToCode(c.assert, anchors, c.id),
  ].join('\n');
  return `test(${q(`${c.id} ${c.title}${tags}`)}, async ({ page }) => {\n${body}\n});`;
}

/**
 * @returns {{path:string, content:string}[]}
 */
export function planFiles(plan, factsList) {
  const anchors = anchorMap(factsList);
  const header = [
    '// 由 aat gen 生成 —— 不要手改。改了 aat verify 会报"与 plan 不一致"。',
    "import { test, expect } from '@playwright/test';",
    "import { shot } from '../support/evidence';",
    '',
    `const FEATURE = ${q(plan.feature ?? 'feature')};`,
    '',
  ].join('\n');
  const cases = (plan.cases ?? []).map((c) => renderCase(c, anchors)).join('\n\n');
  const spec = `${header}\n${cases}\n`;

  const name = slug(plan.feature);
  const files = [
    { path: `tests/${name}.spec.ts`, content: spec },
    { path: 'support/evidence.ts', content: EVIDENCE_HELPER },
  ];

  // 页面对象：只放真正常用的锚点，避免生成的 POM 变成第二份 facts
  const pageAnchors = [];
  for (const f of factsList) {
    for (const a of (f.anchors ?? []).filter((x) => x.stability === 'high').slice(0, 8)) pageAnchors.push({ page: f.page, a });
  }
  if (pageAnchors.length) {
    const lines = [
      '// 由 aat gen 生成 —— 不要手改。',
      "import { type Page, expect } from '@playwright/test';",
      '',
      `export class ${name.replace(/(^|-)([a-z])/g, (_, __, c2) => c2.toUpperCase())}Page {`,
      '  constructor(private readonly page: Page) {}',
      '',
      ...pageAnchors.map(({ a }) => `  get ${a.id.replace(/-([a-z0-9])/g, (_, c2) => c2.toUpperCase())}() { return this.page.${a.locator}; }`),
      '}',
      '',
    ];
    files.push({ path: `support/pages/${name}.ts`, content: lines.join('\n') });
  }
  return files;
}

/** 幂等写盘；返回本次写入与实际内容哈希 */
export function writeFiles(root, files, { dryRun = false, force = false } = {}) {
  const written = [];
  const skipped = [];
  for (const f of files) {
    const abs = join(root, f.path);
    if (existsSync(abs) && !force) {
      const prev = readFileSync(abs, 'utf8');
      if (prev !== f.content) skipped.push({ path: f.path, reason: '已存在且内容不同（加 --force 覆盖）' });
      else skipped.push({ path: f.path, reason: '已存在且内容一致' });
      continue;
    }
    if (!dryRun) {
      mkdirSync(dirname(abs), { recursive: true });
      writeFileSync(abs, f.content, 'utf8');
    }
    written.push({ path: f.path, sha256: sha(f.content), bytes: f.content.length });
  }
  return { written, skipped };
}

export function readLock(root) {
  const p = join(root, '.aat/plan.lock.json');
  return existsSync(p) ? JSON.parse(readFileSync(p, 'utf8')) : null;
}

export function assertLockMatches(root, plan) {
  const lockDoc = readLock(root);
  if (!lockDoc) {
    throw content('清单还没冻结（没有 .aat/plan.lock.json）', {
      code: 'plan-not-locked',
      fix: '先跑 aat plan lock —— 生成前必须有人确认过清单',
    });
  }
  const now = planHash(plan);
  if (lockDoc.hash !== now) {
    throw content('plan 在 lock 之后被改过（hash 不一致）', {
      code: 'plan-changed',
      fix: '确认改动后重新 aat plan lock；不要手改生成物绕过它',
      detail: { locked: lockDoc.hash, current: now },
    });
  }
  return lockDoc;
}
