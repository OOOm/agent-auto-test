import { defineConfig, devices } from '@playwright/test';

// 只在没有指定 E2E_BASE_URL 时启动本地演示页（自检用）。
// 接真实系统时，在 .env 里写 E2E_BASE_URL，本地演示服务自动不启。
const baseURL = process.env.E2E_BASE_URL?.trim() || 'http://127.0.0.1:4173';

// 不下载浏览器：直接调用机器上已装的 Chrome，没有就 msedge。
// 公司电脑装不上 chromium 时，这一行是能跑起来的关键。
const channel = process.env.E2E_CHANNEL?.trim() || 'chrome';

export default defineConfig({
  testDir: './tests',
  outputDir: 'test-results',

  timeout: 30_000,
  expect: { timeout: 7_000 },

  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  // 本地不重试：重试会把"偶发真 bug"洗成绿。
  retries: process.env.CI ? 1 : 0,
  workers: process.env.CI ? 2 : undefined,

  reporter: [
    ['list'],
    ['html', { outputFolder: 'test-report', open: 'never' }],
    ['json', { outputFile: 'test-report/results.json' }],
  ],

  use: {
    baseURL,
    channel,
    // 失败才留证：trace 是归因的主要依据，不要关。
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // 不开 video：它依赖额外下载 ffmpeg，公司机器多半下不了；
    // trace 已经含网络/DOM 快照/控制台，够归因了。需要视频时再加。
    video: 'off',
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
    actionTimeout: 15_000,
    navigationTimeout: 60_000,
    acceptDownloads: true,
    ignoreHTTPSErrors: true,
  },

  projects: [
    {
      name: 'setup',
      testMatch: /auth\.setup\.ts/,
      // 登录态是 setup 的产物，这里必须从干净状态开始
      use: { storageState: { cookies: [], origins: [] } },
    },
    {
      name: 'e2e',
      testMatch: /.*\.spec\.ts/,
      dependencies: ['setup'],
      use: {
        ...devices['Desktop Chrome'],
        channel,
        storageState: '.auth/user.json',
      },
    },
  ],

  webServer: process.env.E2E_BASE_URL?.trim()
    ? undefined
    : {
        command: 'node fixtures/app/server.mjs',
        url: baseURL,
        reuseExistingServer: true,
        timeout: 20_000,
      },
});
