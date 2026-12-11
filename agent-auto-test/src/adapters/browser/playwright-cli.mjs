/**
 * Browser 适配器（CLI 形态）：调 @playwright/cli 的 `playwright-cli` 子进程。
 *
 * 这是 DECISION-001 选定的形态；本机沙箱里 daemon 起浏览器即 "Target crashed"
 * （DECISION-005 记录了复现方式），所以 v0.1 默认走 lib 形态，CLI 形态留作
 * 目标机（Windows）上的首选。接口与 lib 完全一致，切换只改 .aat/config.json。
 */
import { execFile } from 'node:child_process';
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { env } from '../../core/errors.mjs';

const run = (bin, args, opts) => new Promise((resolve, reject) => {
  execFile(bin, args, { timeout: opts.timeout ?? 30000, maxBuffer: 10 * 1024 * 1024 }, (err, stdout, stderr) => {
    if (err) reject(Object.assign(err, { stdout, stderr }));
    else resolve({ stdout, stderr });
  });
});

export function createBrowserCli(ctx) {
  const session = `aat-${process.pid}`;
  const bin = ctx.config.browser?.cli || join(ctx.root, 'node_modules/.bin/playwright-cli');
  let opened = false;

  const call = async (args) => {
    if (!existsSync(bin)) {
      throw env(`找不到 playwright-cli：${bin}`, {
        code: 'cli-missing',
        fix: 'npm i -D @playwright/cli（注意不是已废弃的 playwright-cli），或把 browser.driver 改成 lib',
      });
    }
    try {
      const { stdout } = await run(bin, [`-s=${session}`, ...args]);
      if (/Target crashed|Error/.test(stdout)) {
        throw env(`playwright-cli 报错：${stdout.trim().split('\n').slice(0, 3).join(' / ')}`, {
          code: 'cli-crashed',
          fix: '本机 daemon 起浏览器失败时，把 .aat/config.json 的 browser.driver 改成 lib',
        });
      }
      return stdout;
    } catch (e) {
      if (e.code?.startsWith?.('env.')) throw e;
      const detail = `${e.stderr ?? ''} ${e.stdout ?? ''} ${e.message ?? ''}`.trim().split('\n')[0];
      throw env(`playwright-cli 调用失败：${detail}`, {
        code: 'cli-failed',
        fix: '先手工跑一次 playwright-cli open 看真实报错；公司机器见 references/company-env.md',
      });
    }
  };

  return {
    capability: { snapshot: true, ariaSnapshot: true, storageState: true, network: false },

    async open({ url, channel, headed = false } = {}) {
      const args = ['open', ...(url ? [url] : [])];
      if (channel) args.push('--browser', channel);
      if (headed) args.push('--headed');
      await call(args);
      opened = true;
      return this;
    },

    async goto(url) { await call(['goto', url]); },

    async title() { return (await call(['eval', 'document.title'])).trim(); },

    async url() { return (await call(['eval', 'location.href'])).trim(); },

    async snapshot({ depth } = {}) {
      void depth;
      const yaml = await call(['snapshot']);
      const refs = [...yaml.matchAll(/\[ref=([a-z0-9]+)\]\s*([a-z]+)\s*"([^"]*)"/gi)]
        .map((m) => ({ ref: m[1], role: m[2], name: m[3] }));
      return { file: null, yaml, refs, elements: [] };
    },

    async locator(ref) {
      const out = await call(['generate-locator', ref, '--raw']);
      return { expr: out.trim(), found: true };
    },

    async eval(target, fn) {
      const out = await call(['eval', String(fn), target]);
      try { return JSON.parse(out); } catch { return out.trim(); }
    },

    async requests() { return []; },

    async saveState(path) { await call(['state-save', path]); return path; },

    async loadState(path) { await call(['state-load', path]); return path; },

    async close() {
      if (opened) await call(['close']).catch(() => {});
      opened = false;
    },
  };
}
