/**
 * aat recon —— 探查页面，产出事实卡（.aat/facts/<page>.json）。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：
 *   需要人工登录/扫码 → 退出码 4（硬停，模型不许硬闯）
 *   completeness < 0.8 时仍退出 0，但 next 提示"再探一轮"
 */
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { human, usage, content } from '../../core/errors.mjs';
import { factsDir, ensureDir, toRel } from '../../core/paths.mjs';
import { buildFacts } from '../../core/facts.mjs';
import { validate, loadSchema } from '../../core/validate.mjs';
import { createBrowser } from '../../adapters/browser/index.mjs';
import { table } from '../render.mjs';

export const meta = {
  name: 'recon',
  summary: '探查页面，产出事实卡',
  usage: 'aat recon --url <url> [--pages pages.json] [--depth 4] [--resume] [--json]',
};

const pageName = (url) => {
  try {
    const u = new URL(url);
    const last = u.pathname.split('/').filter(Boolean).pop() ?? 'index';
    return `${last.replace(/\.html?$/, '') || 'index'}`;
  } catch {
    return 'page';
  }
};

function loadPages(ctx, url) {
  if (!ctx.flags.pages) {
    if (!url) throw usage('缺 --url', { code: 'missing-arg', fix: 'aat recon --url <url>，或 --pages pages.json' });
    return [{ page: pageName(url), url }];
  }
  const file = resolve(ctx.root, ctx.flags.pages);
  if (!existsSync(file)) throw usage(`页面清单不存在：${ctx.flags.pages}`, { code: 'bad-path', fix: '检查 --pages 的路径' });
  const doc = JSON.parse(readFileSync(file, 'utf8'));
  const list = Array.isArray(doc) ? doc : doc.pages;
  if (!Array.isArray(list) || !list.length) {
    throw usage('pages.json 里没有页面', { code: 'empty-pages', fix: '写成 [{"page":"order-list","url":"..."}]' });
  }
  return list.map((p) => ({ page: p.page ?? pageName(p.url), url: p.url }));
}

export async function run(ctx) {
  const pages = loadPages(ctx, ctx.flags.url);
  const dir = ensureDir(factsDir(ctx.root));
  const browser = createBrowser(ctx);
  const results = [];

  try {
    for (const p of pages) {
      ctx.log?.event('notice', { page: p.page, url: p.url, driver: ctx.config.browser?.driver ?? 'lib' });
      try {
        if (p === pages[0]) await browser.open({ url: p.url, channel: ctx.config.browser?.channel, headed: Boolean(ctx.flags.headed) });
        else await browser.goto(p.url);
      } catch (e) {
        if (/login|登录|signin|auth/i.test(`${p.url} ${e.message}`) || (await isLoginPage(browser).catch(() => false))) {
          throw human(`页面要求登录：${p.url}`, {
            code: 'login-required',
            fix: '人工登录后保存登录态（playwright-cli state-save / scaffold 的 auth.setup），再跑 aat recon --resume',
          });
        }
        throw e;
      }

      const finalUrl = (await browser.url?.()) ?? p.url;
      if (finalUrl !== p.url) ctx.log?.event('notice', { redirected: { from: p.url, to: finalUrl } });

      const snap = await browser.snapshot({ file: join(dir, `${p.page}.snapshot.yml`) });

      // 被重定向到登录页 / 页面出现密码框：这是"需要人工介入"，硬停，不许把登录页当成目标页
      // 只有"发生了跳转"且落在登录页，才算需要人工介入；
      // 直接探查登录页本身是合法的（它就是目标页）。
      const looksLogin = /login|signin|sign-in|auth/i.test(finalUrl) || /password|密码/i.test(snap.yaml ?? '')
        || (snap.elements ?? []).some((e) => e.type === 'password');
      if (finalUrl !== p.url && looksLogin) {
        throw human(`需要先登录：${p.url} 被重定向到 ${finalUrl}`, {
          code: 'login-required',
          fix: '人工登录后把 storageState 存到 .aat/state.json，再跑 aat recon --resume；不要把登录页当成目标页',
          detail: { requested: p.url, landed: finalUrl },
        });
      }
      writeFileSync(join(dir, `${p.page}.snapshot.yml`), snap.yaml ?? '', 'utf8');

      const factsDoc = buildFacts({
        page: p.page,
        url: p.url,
        title: (snap.yaml ?? '').split('\n')[0]?.replace(/^[-\s]*/, '') ?? '',
        elements: snap.elements ?? [],
        snapshotFile: toRel(ctx.root, join(dir, `${p.page}.snapshot.yml`)),
        requests: await browser.requests(),
      });

      const { valid, errors } = validate(factsDoc, loadSchema('facts'));
      if (!valid) {
        throw content(`事实卡不符合 facts schema：${errors.map((e) => `${e.path} ${e.msg}`).join('；')}`, {
          code: 'facts-invalid',
          fix: '这是 recon 的 bug，请把 .aat/logs/ 下日志与页面快照一起提 issue',
        });
      }

      const file = join(dir, `${p.page}.json`);
      writeFileSync(file, `${JSON.stringify(factsDoc, null, 2)}\n`, 'utf8');
      ctx.log?.event('file.write', { path: toRel(ctx.root, file), anchors: factsDoc.anchors.length, completeness: factsDoc.completeness });
      results.push({ page: p.page, file: toRel(ctx.root, file), anchors: factsDoc.anchors.length, completeness: factsDoc.completeness, url: p.url });
    }
  } finally {
    await browser.close().catch(() => {});
  }

  const completeness = results.length
    ? Number((results.reduce((n, r) => n + r.completeness, 0) / results.length).toFixed(3))
    : 0;
  const data = { facts: results, completeness, driver: ctx.config.browser?.driver ?? 'lib' };
  if (completeness < 0.8) data.next = '再探一轮：给关键元素补 data-testid / aria-label，或用 --pages 拆分页面';
  return { data };
}

async function isLoginPage(browser) {
  const snap = await browser.snapshot();
  const yaml = String(snap.yaml ?? '');
  return /password|登录|sign in/i.test(yaml) && /textbox|button/i.test(yaml);
}

export function render(d) {
  const rows = d.facts.map((f) => [f.page, String(f.anchors), `${(f.completeness * 100).toFixed(0)}%`, f.file]);
  const head = `探查完成（driver=${d.driver}）· 平均完整度 ${(d.completeness * 100).toFixed(0)}%`;
  const tail = d.completeness < 0.8 ? `\n\n提示：${d.next}` : '';
  return `${head}\n\n${table(['页面', '锚点', '完整度', '事实卡'], rows)}${tail}`;
}
