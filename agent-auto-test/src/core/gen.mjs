/**
 * 渲染层：由 plan + facts 生成 spec。模型在这一步没有任何创作空间。
 *
 * - locator 直接取 facts 里的表达式，不重新拼
 * - assert.type → matcher 的映射只在这一个文件里
 * - 写入是幂等的；写过的路径与 sha256 记进 .aat/gen.json，verify 据此发现手改
 */
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { content } from './errors.mjs';
import { planHash } from './plan.mjs';

const sha = (s) => `sha256:${createHash('sha256').update(s).digest('hex')}`;

const HERE = dirname(fileURLToPath(import.meta.url));
/** 证据助手模板：独立文件，避免在生成器里转义 TS 代码 */
const EVIDENCE_HELPER = readFileSync(join(HERE, '..', 'templates', 'evidence.ts'), 'utf8');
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

/**
 * 把 plan 里的 url pattern 编译成正则。
 *
 * - `re:^/a/.*$` 或 `^/a/.*$` → 原样当正则（匹配对象是 page.url() 的**绝对** URL）
 * - 其它按 glob：`*` 不吃斜杠，`**` 跨段，`?` 等正则元字符一律转义
 * - 相对路径（以 / 开头）自动允许任意 origin：`/login.html` 能匹配 `http://host/login.html`
 *
 * 为什么不直接把字符串交给 toHaveURL：Playwright 会把字符串按 baseURL 解析成字面量，
 * 双星号开头的 glob（如 ** 加 /index.html）永远匹配不上（旧 bug）。
 */
export function urlPatternToRegExp(pattern) {
  const p = String(pattern ?? '').trim();
  if (!p) throw new Error('url 断言缺少 pattern');
  if (p.startsWith('re:')) return new RegExp(p.slice(3));
  if (p.startsWith('^')) return new RegExp(p);

  const body = p
    .replace(/[.+?^${}()|[\]\\]/g, '\\$&')
    .replace(/\*\*/g, '\u0000')
    .replace(/\*/g, '[^/]*')
    .replace(/\u0000/g, '.*');

  const absolute = /^https?:\/\//i.test(p);
  // 相对 pattern：只放宽 origin，不放宽路径（否则 "/" 会匹配 "/admin/"）
  return new RegExp(absolute ? `^${body}$` : `^[a-z][a-z0-9+.-]*://[^/]+${body}$`);
}

function assertToCode(a, anchors, caseId) {
  const loc = a.anchorId ? locatorOf(a.anchorId, anchors, caseId) : null;
  switch (a.type) {
    case 'text': return `  await expect(${loc}).toHaveText(${q(a.expected)});`;
    case 'visible': return `  await expect(${loc}).toBeVisible();`;
    case 'count': return `  await expect(${loc}).toHaveCount(${Number(a.expected)});`;
    case 'rowCount': return `  await expect(page.getByRole('row')).toHaveCount(${Number(a.expected)});`;
    case 'url': {
      const raw = a.pattern ?? a.expected;
      if (!raw) throw content(`用例 ${caseId} 的 url 断言缺 pattern`, { code: 'url-pattern-missing', fix: '写 pattern，如 "**/list.html" 或 "re:^/order/.*$"' });
      let re;
      try {
        re = urlPatternToRegExp(raw);
      } catch (e) {
        throw content(`用例 ${caseId} 的 url pattern 不合法：${raw}（${e.message}）`, { code: 'url-pattern-invalid', fix: '改用 glob（**/list.html）或 re: 前缀的正则' });
      }
      return `  await expect(page).toHaveURL(${re});`;
    }
    case 'value': return `  await expect(${loc}).toHaveValue(${q(a.expected)});`;
    case 'api': return `  const resp = await page.waitForResponse(${q(a.urlPattern ?? '**/*')});\n  await expect(resp.status()).toBe(${Number(a.expected ?? 200)});`;
    case 'poll': return `  await expect.poll(async () => page.${a.fn ?? "locator('body')"}.count(), { timeout: ${Number(a.timeout ?? 5000)} }).toBe(${Number(a.expected)});`;
    case 'custom': return `  ${String(a.code ?? '').split('\n').join('\n  ')}`;
    default: throw content(`用例 ${caseId} 的断言类型 ${a.type} 无法渲染`, { code: 'assert-unknown', fix: '用 assert 词表里的类型' });
  }
}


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
    "import { test, expect, shot } from '../support/evidence';",
    '',
    `const FEATURE = ${q(plan.feature ?? 'feature')};`,
    '',
  ].join('\n');
  const cases = (plan.cases ?? []).map((c) => renderCase(c, anchors)).join('\n\n');
  const spec = `${header}\n${cases}\n`;

  const name = slug(plan.feature);
  const files = [
    { path: `tests/${name}.spec.ts`, content: spec },
    { path: 'support/evidence.ts', content: EVIDENCE_HELPER, generated: true },
  ];

  // 页面对象：只放**本 plan 用到的靶子**的常用锚点，避免切靶子后混入别站点的锚点（#29）
  const usedPages = new Set((plan.cases ?? []).map((c) => c.page).filter(Boolean));
  const usedAnchors = new Set((plan.cases ?? []).flatMap((c) => [
    ...(c.steps ?? []).map((s) => s.anchorId),
    c.assert?.anchorId,
  ]).filter(Boolean));
  const sameOrigin = (url) => {
    if (!plan.baseUrl) return true;
    try { return new URL(url).origin === new URL(plan.baseUrl).origin; } catch { return false; }
  };
  const relevantFacts = factsList.filter((f) => {
    if (usedPages.size) return usedPages.has(f.page);
    // 没有 page 字段的老清单：按 baseUrl 同源过滤；连 baseUrl 都没有才全收
    return plan.baseUrl ? sameOrigin(f.url ?? f.baseUrl ?? '') : true;
  });
  const pageAnchors = [];
  for (const f of relevantFacts) {
    const pool = (f.anchors ?? []).filter((x) => x.stability === 'high');
    const picked = usedAnchors.size
      ? pool.filter((x) => usedAnchors.has(x.id)).slice(0, 8)
      : pool.slice(0, 8);
    for (const a of picked) pageAnchors.push({ page: f.page, a });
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
export function writeFiles(root, files, { dryRun = false, force = false, previous = {} } = {}) {
  const written = [];
  const skipped = [];
  for (const f of files) {
    const abs = join(root, f.path);
    if (existsSync(abs) && !force) {
      const prev = readFileSync(abs, 'utf8');
      if (prev === f.content) {
        skipped.push({ path: f.path, reason: '已存在且内容一致' });
        continue;
      }
      // 内容不同时判断是谁改的：与上次生成记录的 sha 相同 = 我们的旧版本生成物，
      // 升级后应当刷新；不同 = 用户改过，跳过并要求 --force（#28）
      const recorded = previous[f.path];
      const isOurOldOutput = Boolean(recorded) && sha(prev) === recorded;
      if (!f.generated && !isOurOldOutput) {
        skipped.push({ path: f.path, reason: '已存在且内容不同（可能是手改；确认可覆盖就加 --force）' });
        continue;
      }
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
