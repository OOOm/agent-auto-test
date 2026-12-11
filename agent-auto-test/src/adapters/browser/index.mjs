/**
 * Browser 适配器工厂：`browser.driver` ∈ cli | lib。
 *
 * 默认 lib：本机沙箱里 CLI 形态起不来（DECISION-005）；能在目标机跑通 CLI 的，
 * 把 .aat/config.json 的 browser.driver 改成 cli 即可，core 不用动。
 */
import { usage } from '../../core/errors.mjs';
import { createBrowserCli } from './playwright-cli.mjs';
import { createBrowserLib } from './playwright-lib.mjs';

export const DRIVERS = ['lib', 'cli'];

export function createBrowser(ctx) {
  const driver = ctx.config.browser?.driver ?? 'lib';
  if (!DRIVERS.includes(driver)) {
    throw usage(`未知的 browser.driver：${driver}`, {
      code: 'bad-driver',
      fix: `可选：${DRIVERS.join(' | ')}（lib = playwright-core API，cli = @playwright/cli 子进程）`,
    });
  }
  return driver === 'cli' ? createBrowserCli(ctx) : createBrowserLib(ctx);
}
