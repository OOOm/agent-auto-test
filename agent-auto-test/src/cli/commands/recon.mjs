/**
 * aat recon —— 探查页面，产出事实卡（.aat/facts/<page>.json）。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：
 *   需要人工登录/扫码 → 退出码 4（硬停，模型不许硬闯）
 *   completeness < 0.8 时仍退出 0，但 next 提示"再探一轮"
 *
 * 生成的 locator 会用浏览器回读一次命中数：命中不等于 1 的锚点降级为 low，
 * 免得"看起来 high、实际 0 命中"（这正是猜选择器的变种）。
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

const LOGIN_PATH = /(^|\/)(login|signin|sign-in|auth|sso)(\/|$|\.|\?)/i;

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
  let doc;
  try {
    doc = JSON.parse(readFileSync(file, 'utf8'));
  } catch (e) {
    throw usage(`pages.json 不是合法 JSON：${e.message}`, { code: 'bad-json', fix: '检查引号与逗号' });
  }
  const list = Array.isArray(doc) ? doc : doc.pages;
  if (!Array.isArray(list) || !list.length) {
    throw usage('pages.json 里没有页面', { code: 'empty-pages', fix: '写成 [{"page":"order-list","url":"..."}]' });
  }
  return list.map((p) => ({ page: p.page ?? pageName(p.url), url: p.url }));
}

/** 用浏览器回读 locator：命中 1 个才算 high，否则降级 */
async function verifyAnchors(browser, doc) {
  const unstable = [];
  for (const a of doc.anchors) {
    let count = null;
    try {
      const r = await browser.locator(a.locator);
      count = r.count ?? null;
    } catch {
      count = null;
    }
    if (count !== 1 && a.stability !== 'low') {
      a.stability = 'low';
      a.note = `回读命中 ${count ?? '未知'} 个，定位不稳定；plan 阶段需要人看`;
      unstable.push({ what: a.locator, why: `命中 ${count ?? '未知'} 个`, source: a.source });
    }
  }
  if (unstable.length) doc.unstable = [...(doc.unstable ?? []), ...unstable];
  const good = doc.anchors.filter((a) => a.stability !== 'low').length;
  doc.completeness = Number((good / (doc.anchors.length || 1)).toFixed(3));
  return doc;
}

export async function run(ctx) {
  const pages = loadPages(ctx, ctx.flags.url);
  const dir = factsDir(ctx.root);
  if (!ctx.flags.dryRun) ensureDir(dir);
  const browser = createBrowser(ctx);
  const results = [];
  const stateFile = join(ctx.root, '.aat/state.json');
  if (ctx.flags.resume && !existsSync(stateFile)) {
    throw usage(`--resume 需要 .aat/state.json（登录态）`, {
      code: 'state-missing',
      fix: '先人工登录并把 storageState 存成 .aat/state.json，或去掉 --resume 重新探查',
    });
  }

  try {
    for (const [i, p] of pages.entries()) {
      ctx.log?.event('notice', { page: p.page, url: p.url, driver: ctx.config.browser?.driver ?? 'lib' });
      try {
        if (i === 0) {
          await browser.open({
            url: p.url,
            channel: ctx.config.browser?.channel,
            headed: Boolean(ctx.flags.headed),
            storageState: existsSync(stateFile) ? stateFile : undefined,
          });
        } else {
          await browser.goto(p.url);
        }
      } catch (e) {
        throw e;
      }

      const finalUrl = (await browser.url?.()) ?? p.url;
      if (finalUrl !== p.url) ctx.log?.event('notice', { redirected: { from: p.url, to: finalUrl } });

      const snap = await browser.snapshot({ file: join(dir, `${p.page}.snapshot.yml`), depth: ctx.flags.depth ? Number(ctx.flags.depth) : undefined });

      // 登录判定：只有"发生了跳转"且落在登录页（URL 段 或 有密码框）才算需要人工介入。
      // 直接探查登录页本身是合法的，不算硬停。
      const landedPath = (() => { try { return new URL(finalUrl).pathname; } catch { return finalUrl; } })();
      const hasPassword = (snap.elements ?? []).some((e) => e.type === 'password') || /textbox "密码"|\[type="password"\]/i.test(snap.yaml ?? '');
      const redirected = finalUrl !== p.url;
      if (redirected && (hasPassword || LOGIN_PATH.test(landedPath))) {
        throw human(`需要先登录：${p.url} 被重定向到 ${finalUrl}`, {
          code: 'login-required',
          fix: '人工登录后把 storageState 存到 .aat/state.json，再跑 aat recon --resume；不要把登录页当成目标页',
          detail: { requested: p.url, landed: finalUrl },
        });
      }
      if (!redirected && hasPassword) {
        ctx.log?.event('notice', { page: p.page, hint: '页面含密码框，按登录页处理（如非预期，检查是否需要登录态）' });
      }

      // 有些驱动（cli 形态）不返回 DOM 元素列表；写 0 锚点的 facts 比报错更危险
      if (!(snap.elements ?? []).length) {
        throw content(`没有抽取到任何可操作元素（driver=${ctx.config.browser?.driver ?? 'lib'}）`, {
          code: 'no-elements',
          fix: '把 .aat/config.json 的 browser.driver 改成 lib；或确认页面不是纯 iframe/Canvas 渲染',
          detail: { page: p.page, url: finalUrl },
        });
      }

      const title = (await browser.title?.()) || '';
      const factsDoc = buildFacts({
        page: p.page,
        url: finalUrl,
        title,
        elements: snap.elements ?? [],
        snapshotFile: toRel(ctx.root, join(dir, `${p.page}.snapshot.yml`)),
        requests: await browser.requests(),
      });

      await verifyAnchors(browser, factsDoc);

      const { valid, errors } = validate(factsDoc, loadSchema('facts'));
      if (!valid) {
        throw content(`事实卡不符合 facts schema：${errors.map((e) => `${e.path} ${e.msg}`).join('；')}`, {
          code: 'facts-invalid',
          fix: '这是 recon 的 bug，请把 .aat/logs/ 下日志与页面快照一起提 issue',
        });
      }

      if (!ctx.flags.dryRun) {
        writeFileSync(join(dir, `${p.page}.snapshot.yml`), snap.yaml ?? '', 'utf8');
        const file = join(dir, `${p.page}.json`);
        writeFileSync(file, `${JSON.stringify(factsDoc, null, 2)}\n`, 'utf8');
        ctx.log?.event('file.write', { path: toRel(ctx.root, file), anchors: factsDoc.anchors.length, completeness: factsDoc.completeness });
        results.push({ page: p.page, file: toRel(ctx.root, file), anchors: factsDoc.anchors.length, completeness: factsDoc.completeness, url: finalUrl });
      } else {
        results.push({ page: p.page, file: null, anchors: factsDoc.anchors.length, completeness: factsDoc.completeness, url: finalUrl });
      }
    }
  } finally {
    await browser.close().catch(() => {});
  }

  const completeness = results.length
    ? Number((results.reduce((n, r) => n + r.completeness, 0) / results.length).toFixed(3))
    : 0;
  const data = { facts: results, completeness, driver: ctx.config.browser?.driver ?? 'lib', dryRun: Boolean(ctx.flags.dryRun) };
  if (completeness < 0.8) data.next = '再探一轮：给关键元素补 data-testid / aria-label，或用 --pages 拆分页面';
  return { data };
}

export function render(d) {
  const rows = d.facts.map((f) => [f.page, String(f.anchors), `${(f.completeness * 100).toFixed(0)}%`, f.file ?? '(dry-run)']);
  const head = `探查完成（driver=${d.driver}${d.dryRun ? '，dry-run 未落盘' : ''}）· 平均完整度 ${(d.completeness * 100).toFixed(0)}%`;
  const tail = d.completeness < 0.8 ? `\n\n提示：${d.next}` : '';
  return `${head}\n\n${table(['页面', '锚点', '完整度', '事实卡'], rows)}${tail}`;
}
