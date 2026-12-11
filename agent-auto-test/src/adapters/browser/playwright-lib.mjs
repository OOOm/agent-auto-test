/**
 * Browser 适配器（lib 形态）：直接用 playwright-core 的 API。
 *
 * 为什么有这个实现：`@playwright/cli` 的 daemon 在本机沙箱里启动浏览器即
 * "Target crashed"（DECISION-005）。接口完全一致，配置 `browser.driver` 切换，
 * 谁的机器能用 CLI 就换成 cli，不需要改 core。
 */
import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { env } from '../../core/errors.mjs';

const SKILL_ROOT = fileURLToPath(new URL('../../..', import.meta.url));

/**
 * 解析 playwright-core：先目标工程，再 skill 自己。
 * 静态 import 不行的原因：skill 目录不能依赖工程的 node_modules（#26）。
 */
let chromiumCache = null;
export function resolvePlaywrightCore(root) {
  const bases = [join(root, 'package.json'), join(SKILL_ROOT, 'package.json')];
  for (const base of bases) {
    try {
      return createRequire(base).resolve('playwright-core');
    } catch { /* 试下一个 */ }
  }
  throw env('找不到 playwright-core（recon 用它开浏览器）', {
    code: 'browser-core-missing',
    fix: '在项目里 npm i -D @playwright/test（它带 playwright-core），或把 .aat/config.json 的 browser.driver 改成 cli',
  });
}

async function loadChromium(root) {
  if (!chromiumCache) {
    const entry = resolvePlaywrightCore(root);
    chromiumCache = import(pathToFileURL(entry).href).then((m) => m.chromium ?? m.default?.chromium);
  }
  const chromium = await chromiumCache;
  if (!chromium) throw env('playwright-core 里没有 chromium 导出', { code: 'browser-core-broken', fix: '升级 playwright-core' });
  return chromium;
}

const COLLECT = () => {
  const nodes = [...document.querySelectorAll(
    'a[href], button, input, select, textarea, [role], [data-testid], h1, h2, h3, table, img[alt]',
  )];
  return nodes.map((el) => {
    const label = el.labels?.[0]?.innerText ?? el.closest('label')?.innerText ?? '';
    return {
      tag: el.tagName.toLowerCase(),
      id: el.id || '',
      testid: el.getAttribute('data-testid') || '',
      role: el.getAttribute('role') || '',
      type: (el.getAttribute('type') || '').toLowerCase(),
      nameAttr: el.getAttribute('name') || '',
      ariaLabel: el.getAttribute('aria-label') || '',
      placeholder: el.getAttribute('placeholder') || '',
      label: label.trim(),
      text: (el.innerText || '').trim(),
      visible: !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length),
    };
  }).filter((e) => e.visible);
};

export function createBrowserLib(ctx) {
  let browser = null;
  let context = null;
  let page = null;
  let pendingState = null;   // loadState 记下来，下一次 open 时生效
  const requests = [];

  const ensure = () => {
    if (!page) throw env('浏览器还没打开', { code: 'browser-closed', fix: '先调用 open(url)' });
    return page;
  };

  return {
    capability: { snapshot: true, ariaSnapshot: true, storageState: true, network: true },

    async open({ url, channel, headed = false, storageState } = {}) {
      const ch = channel ?? ctx.config.browser?.channel ?? 'chrome';
      try {
        browser = await (await loadChromium(ctx.root)).launch({ headless: !headed, channel: ch });
      } catch (e) {
        // 缺 playwright-core 是环境问题，别被"打不开浏览器"盖掉（#26）
        if (e?.code === 'env.browser-core-missing' || e?.code === 'env.browser-core-broken') throw e;
        throw env(`打不开浏览器（channel=${ch}）：${String(e.message).split('\n')[0]}`, {
          code: 'browser-launch',
          fix: '确认本机装了 Chrome 或 Edge；或把 .aat/config.json 的 browser.channel 改成 msedge',
        });
      }
      const stateFile = storageState ?? pendingState;
      context = await browser.newContext(stateFile && existsSync(stateFile) ? { storageState: stateFile } : {});
      page = await context.newPage();
      page.on('request', (r) => requests.push({ method: r.method(), url: r.url(), type: r.resourceType() }));
      if (url) await page.goto(url, { waitUntil: 'domcontentloaded' });
      return this;
    },

    async goto(url) {
      await ensure().goto(url, { waitUntil: 'domcontentloaded' });
    },

    async url() {
      return page ? page.url() : '';
    },

    async title() {
      return page ? page.title() : '';
    },

    async snapshot({ file, depth } = {}) {
      // lib 形态没有 CLI 的 --depth 语义，这里记录但忽略（capability 里已声明）
      void depth;
      const p = ensure();
      const elements = await p.evaluate(COLLECT);
      let yaml = '';
      try {
        yaml = await p.locator('body').ariaSnapshot();
      } catch {
        yaml = '';
      }
      return { file: file ?? null, elements, yaml };
    },

    async locator(expr) {
      // facts 里存的是「page. 之后的表达式」（如 getByRole('button', {name:'登录'})），
      // 不是 CSS 选择器——直接丢给 page.locator() 会解析失败。
      const p = ensure();
      try {
        const loc = Function('page', `return page.${expr}`)(p);
        const count = await loc.count();
        return { expr, found: count > 0, count };
      } catch (e) {
        return { expr, found: false, count: 0, error: String(e.message).split('\n')[0] };
      }
    },

    async eval(target, fn) {
      const p = ensure();
      return p.evaluate(fn, target);
    },

    async requests() {
      return requests.slice();
    },

    async saveState(path) {
      await context.storageState({ path });
      return path;
    },

    async loadState(path) {
      if (!existsSync(path)) throw env(`登录态文件不存在：${path}`, { code: 'state-missing', fix: '先手工登录一次并保存 storageState' });
      // playwright 的 storageState 只能在建 context 时传入，所以记下来，下一次 open 生效
      pendingState = path;
      return path;
    },

    async close() {
      if (browser) await browser.close();
      browser = null; context = null; page = null;
    },
  };
}
