// 由 aat gen 复制进项目 —— 证据层：逐步截图 + 控制台/页面错误 + 网络（xhr/fetch）
//
// 三条原则：
//   1. 证据是记录，不是断言：写证据失败绝不让用例失败
//   2. 有上限：事件最多 3000 条，文本截断，避免把 trace 之外的产物撑爆
//   3. 只记 xhr/fetch：静态资源没有归因价值，量还大
import { appendFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { test as base, expect } from '@playwright/test';
import type { Page } from '@playwright/test';

export { expect };

// 证据格式版本：改了字段就 +1，并在 docs/03「证据」一节记迁移说明。
// aat gen 会把这个文件当生成物刷新；项目若要自定义，请复制成自己的 helper。
export const EVIDENCE_VERSION = 2;

const SHOT_DIR = process.env.AAT_SHOTS_DIR ?? 'test-results/evidence/shots';
const EVENT_DIR = process.env.AAT_EVIDENCE_DIR ?? 'test-results/evidence/events';
const MAX_EVENTS = 3000;

// 与 evidence.py 的 redact_url 同词表的最小 TS 实现（v0.9.18 / #184 R2-2）。
const SENSITIVE_PARAMS = new Set([
  'token', 'access_token', 'password', 'pwd', 'secret', 'key',
  'sessionid', 'cookie', 'authorization',
]);

function redactQuery(query: string): string {
  return query.split('&').map((seg) => {
    if (!seg) return seg;
    const i = seg.indexOf('=');
    if (i < 0) return seg;
    const rawKey = seg.slice(0, i);
    let key = rawKey;
    try {
      key = decodeURIComponent(rawKey.replace(/\+/g, ' '));
    } catch {
      // 保留原 key
    }
    return SENSITIVE_PARAMS.has(key.trim().toLowerCase()) ? `${rawKey}=***` : seg;
  }).join('&');
}

function redactFragment(fragment: string): string {
  if (!fragment) return fragment;
  const q = fragment.indexOf('?');
  if (q >= 0) return fragment.slice(0, q) + '?' + redactQuery(fragment.slice(q + 1));
  return redactQuery(fragment);
}

function redactUrl(input: string): string {
  if (!input) return '';
  let out = String(input);
  const m = /^([a-zA-Z][a-zA-Z0-9+.-]*:\/\/)([^/?#]*)(.*)$/.exec(out);
  if (m) {
    const netloc = m[2].includes('@') ? m[2].slice(m[2].lastIndexOf('@') + 1) : m[2];
    out = m[1] + netloc + m[3];
  }
  let hash = '';
  const hpos = out.indexOf('#');
  if (hpos >= 0) {
    hash = out.slice(hpos + 1);
    out = out.slice(0, hpos);
  }
  const qpos = out.indexOf('?');
  if (qpos >= 0) {
    out = out.slice(0, qpos) + '?' + redactQuery(out.slice(qpos + 1));
  }
  if (hpos >= 0) out += '#' + redactFragment(hash);
  return out;
}

let seq = 0;

const SHOT_WAIT_DEFAULT_MS = 3000;

/** 截图前等待预算（ms）：AAT_SHOT_WAIT_MS；缺省 3000，非法/<=0 → 0（跳过等待）。 */
function shotWaitMs(): number {
  const raw = process.env.AAT_SHOT_WAIT_MS;
  if (raw === undefined || raw.trim() === '') return SHOT_WAIT_DEFAULT_MS;
  const n = Number(raw);
  return Number.isFinite(n) ? Math.max(0, Math.trunc(n)) : 0;
}

/**
 * 截图前给页面一点时间：等 load → iframe load → DOM 稳定（总预算 budgetMs）。
 * 超时/异常一律吞掉（证据是记录不是断言）。SPA 首屏常常在 load 之后才渲染完，
 * 立刻截图会得到白屏（v0.9.3 实测 CASE-01「断言前」截图）。
 */
async function waitPageReady(page: Page, budgetMs: number): Promise<void> {
  const stabilize = process.env.AAT_SHOT_STABILIZE ?? 'load+frames';
  if (budgetMs <= 0 || stabilize === 'off') return;
  const deadline = Date.now() + budgetMs;
  const left = (): number => Math.max(0, deadline - Date.now());
  try {
    await page.waitForLoadState('load', { timeout: Math.max(1, left()) });
  } catch {
    // 等不到就算了
  }
  if (stabilize === 'load') return;
  try {
    for (const frame of page.frames()) {
      if (frame === page.mainFrame()) continue;
      const ms = Math.min(500, left());
      if (ms <= 0) break;
      try {
        await frame.waitForLoadState('load', { timeout: ms });
      } catch {
        // 单个 iframe 超时不影响
      }
    }
  } catch {
    // 取 frames 失败也不影响截图
  }
  // DOM 稳定：等 body 有文本、且「文本长度 + 节点数」连续几次不变（SPA 首屏异步渲染）。
  // 不用网络空闲等待（verify 有禁用写法）；这里只是证据截图前的就绪等待。
  let last: string | null = null;
  let same = 0;
  while (left() > 0) {
    let sig: number[] = [];
    try {
      sig = await page.evaluate(() => [
        document.body ? document.body.innerText.trim().length : 0,
        document.querySelectorAll('*').length,
      ]);
    } catch {
      break;
    }
    const textLen = sig && sig.length ? sig[0] : 0;
    const key = JSON.stringify(sig);
    if (key === last && textLen > 0) same += 1;
    else {
      same = 0;
      last = key;
    }
    if (same >= 3) break;
    await new Promise((r) => setTimeout(r, 100));
  }
}

/** 每一步动作后调用；索引写到 shots/index.jsonl，report 靠它把图挂到用例上 */
export async function shot(page: Page, caseId: string, step: number, label: string): Promise<void> {
  try {
    mkdirSync(SHOT_DIR, { recursive: true });
    seq += 1;
    const file = `${caseId}-${String(step).padStart(2, '0')}-${String(seq).padStart(3, '0')}.png`;
    await waitPageReady(page, shotWaitMs());
    let meta: any = {};
    let metaFailed = false;
    try {
      meta = await page.evaluate(() => {
        const body = document.body;
        let visible = 0;
        if (body) {
          for (const el of body.querySelectorAll('*')) {
            if (visible >= 9999) break;
            const r = el.getBoundingClientRect();
            if (!(r.width > 0 && r.height > 0)) continue;
            const cs = window.getComputedStyle(el);
            if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') continue;
            visible += 1;
          }
        }
        return { url: location.href, title: document.title || '',
          textLength: body ? (body.innerText || '').trim().length : 0,
          visibleElements: visible };
      });
    } catch {
      metaFailed = true;
      meta = {};
    }
    const url = metaFailed ? '' : redactUrl(String(meta.url || '')).slice(0, 500);
    const title = metaFailed ? '' : String(meta.title || '').slice(0, 200);
    const textLength = metaFailed || typeof meta.textLength !== 'number' ? null : meta.textLength;
    const visibleElements = metaFailed || typeof meta.visibleElements !== 'number'
      ? null : meta.visibleElements;
    const blank = textLength === 0 && visibleElements === 0;
    await page.screenshot({ path: join(SHOT_DIR, file),
      fullPage: process.env.AAT_SHOT_FULL_PAGE !== 'false' });
    const row: Record<string, unknown> = { schemaVersion: EVIDENCE_VERSION, caseId, step, label, file,
      ts: new Date().toISOString(), url, title, textLength, visibleElements, blank };
    if (blank) row.warnings = ['shot-blank'];
    appendFileSync(join(SHOT_DIR, 'index.jsonl'), JSON.stringify(row) + '\n');
  } catch {
    // 截图失败不打断用例
  }
}

type Ev = Record<string, unknown>;

/**
 * 自动 fixture：每个 test 都会装上控制台/页面错误/网络监听，
 * 结束后写 `<caseId>.jsonl`，并把 console 错误作为附件推进 Playwright 报告。
 */
export const test = base.extend<{ evidence: void }>({
  evidence: [async ({ page }, use, testInfo) => {
    const m = /CASE-\d+/.exec(testInfo.title);
    // 非 CASE-nn 的用例（手写 spec / setup）用 testId 保证不互相覆盖
    const caseId = m ? m[0] : `T-${testInfo.testId.slice(0, 8)}`;
    const events: Ev[] = [];
    const t0 = Date.now();
    const at = (): number => Date.now() - t0;

    page.on('console', (msg) => {
      if (events.length >= MAX_EVENTS) return;
      events.push({ schemaVersion: EVIDENCE_VERSION, t: at(), kind: 'console', type: msg.type(), text: msg.text().slice(0, 500) });
    });
    page.on('pageerror', (err) => {
      if (events.length >= MAX_EVENTS) return;
      events.push({ schemaVersion: EVIDENCE_VERSION, t: at(), kind: 'pageerror', text: String(err).slice(0, 1000) });
    });
    page.on('request', (req) => {
      const rt = req.resourceType();
      if (rt !== 'xhr' && rt !== 'fetch') return;
      if (events.length >= MAX_EVENTS) return;
      events.push({ schemaVersion: EVIDENCE_VERSION, t: at(), kind: 'request', method: req.method(), url: req.url() });
    });
    page.on('response', (res) => {
      const rt = res.request().resourceType();
      if (rt !== 'xhr' && rt !== 'fetch') return;
      if (events.length >= MAX_EVENTS) return;
      events.push({ schemaVersion: EVIDENCE_VERSION, t: at(), kind: 'response', status: res.status(), url: res.url() });
    });

    await use();

    try {
      if (!events.length) return;           // 没有事件就不落空文件
      mkdirSync(EVENT_DIR, { recursive: true });
      const file = join(EVENT_DIR, `${caseId}.jsonl`);
      writeFileSync(file, events.map((e) => JSON.stringify(e)).join('\n') + '\n');
      const bad = events.filter((e) => e.kind === 'pageerror' || (e.kind === 'console' && e.type === 'error'));
      if (bad.length) {
        await testInfo.attach('console-errors', {
          body: bad.map((e) => JSON.stringify(e)).join('\n'),
          contentType: 'application/x-ndjson',
        });
      }
    } catch {
      // 证据写失败不打断用例
    }
  }, { auto: true }],
});
