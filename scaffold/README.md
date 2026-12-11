# 测试工程（由 agent-auto-test 的 `aat init` 或手工拷贝生成）

## 三步跑起来

```bash
npm i -D @playwright/test     # 公司机器装不上 → 见 skill 的 references/company-env.md
cp .env.example .env          # 填 E2E_BASE_URL / E2E_USER / E2E_PASS
npx playwright test
```

开箱即绿：默认对着 `fixtures/app` 里的本地演示页跑 7 条自检用例（含登录态复用、搜索、分页、空态、必填校验、新建回显），不需要外网、不下载浏览器（用系统 Chrome）。

## 接自己的系统

1. `.env` 里填 `E2E_BASE_URL` 和账号 —— 填了之后本地演示服务自动不启动
2. 改 `tests/auth.setup.ts`：登录路径、账号密码框、登录成功判据
3. 删掉 `tests/selftest.spec.ts` 和 `fixtures/app/`（演示页留着会污染报告）
4. 加用例到 `tests/`，文件名 `*.spec.ts`

## 命令

| 命令 | 用途 |
|---|---|
| `npx playwright test` | 全量 |
| `npx playwright test --grep @smoke` | 冒烟集 |
| `npx playwright test --headed` | 看着它跑 |
| `npx playwright test --ui` | 交互调试 |
| `node scripts/summarize.mjs` | 生成 `test-report/summary.md` |
| `npx playwright show-report test-report` | 打开 html 报告 |

## 三条配置约定（改之前先想清楚）

- `channel: 'chrome'`：用系统 Chrome，不下载 chromium。没 Chrome 就改 `E2E_CHANNEL=msedge`。
- `video: 'off'`：录屏要额外下载 ffmpeg，公司机器下不了。证据用 `trace` + 失败截图。
- `retries: 0`（本地）：重试会把偶发真 bug 洗成绿。CI 才开 1。

## 目录

```
tests/auth.setup.ts      登录一次，存 .auth/user.json
tests/selftest.spec.ts   演示用例（接真实系统后删掉）
support/env.ts           .env 读取；缺必填项直接抛错，不用空值假跑
support/data.ts          唯一命名（并发安全）
support/pages/           页面对象（同一页面被 3+ 用例操作时才抽）
scripts/summarize.mjs    结果压成 summary.md
fixtures/app/            本地演示页（接真实系统后删掉）
```

`.auth/`、`.env`、`.aat/`、`test-report/` 已在 `.gitignore` 里，不要提交——前两个等于可直接冒用的凭据。
