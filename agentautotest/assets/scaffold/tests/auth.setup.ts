import { expect, test as setup } from '@playwright/test';
import { credentials } from '../support/env';

/**
 * 登录态只在这里产生一次，写进 .auth/user.json，后面所有用例复用。
 *
 * 接真实系统时改三处：
 *   1. goto 的路径 / 是否是 SSO 跳转；
 *   2. 用户名/密码框的选择器（先用 playwright-cli snapshot 拿到 role+name，不许猜）；
 *   3. 登录成功的判据（URL 变化、还是某个导航区出现）。
 */
setup('登录并保存会话', async ({ page }) => {
  await page.goto('/index.html');

  await page.getByLabel('用户名').fill(credentials.user);
  await page.getByLabel('密码').fill(credentials.pass);
  await page.getByRole('button', { name: '登录' }).click();

  // 判据必须是"只有登录成功才会出现"的东西
  await expect(page.getByRole('heading', { name: '任务列表' })).toBeVisible();

  await page.context().storageState({ path: '.auth/user.json' });
});
