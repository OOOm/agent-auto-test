# 卡点排查

按"现象 → 先查什么 → 修法"查。每条都对应真实会遇到的报错。

## 登录态

| 现象 | 先查 | 修法 |
|---|---|---|
| 每条用例都跳回登录页 | `.auth/user.json` 是否存在、是否过期 | 重跑 `auth.setup`；setup 的登录判据是不是太宽（比如只断言 URL） |
| 偶发跳登录 | 会话被服务端踢（另一个上下文并发登录同一账号） | 用独立测试账号；或改 `--workers=1` 跑该 project |
| storageState 里没有 localStorage | 登录态存在 localStorage 而非 cookie | Playwright 的 storageState 支持 localStorage，确认保存时机在登录**之后** |
| SSO 跳转拿不到态 | 跳转发生在不同域 | 在 setup 里等最终业务页出现再 `storageState()` |

## 元素：找得到/点不到

| 现象 | 原因 | 修法 |
|---|---|---|
| `strict mode violation: resolved to N elements` | locator 太宽 | 加 `.filter()` 或 `getByRole(..., { name })` 收窄；**不要用 `.first()` 蒙** |
| `element is not visible` 但页面上有 | 在折叠区/懒加载/`display:none` 的 tab 里 | 先执行让它可见的动作，再断言 |
| `element is outside of viewport` | 虚拟滚动、固定定位遮挡 | `scrollIntoViewIfNeeded()`；或先关闭遮罩/引导弹窗 |
| `intercepts pointer events` | 动画、loading 遮罩、toast 还没消失 | 等遮罩消失：`expect(loader).toBeHidden()`，别 sleep |
| 下拉框选不中 | 不是原生 `<select>` | 原生用 `selectOption`；自定义组件用 `click` 展开 + `getByRole('option', { name })` |
| 日期控件填不进 | `readonly` 且受控 | 有时可以直接 `fill`；不行就点日历格；再不行对 input 用 `evaluate` 设值并触发 `input` 事件（最后手段，且注释原因） |

## 弹窗与对话框

```ts
page.on('dialog', d => d.accept());        // 原生 confirm/alert
```

- `dialog` 必须在触发前挂监听，否则会挂住
- 页面内的 Modal 不是 dialog，照常用 `getByRole('dialog')` 定位
- 新窗口：`const [popup] = await Promise.all([page.waitForEvent('popup'), page.click(...)])`

## iframe / shadow DOM

```ts
const frame = page.frameLocator('#iframe-report');
await frame.getByRole('button', { name: '导出' }).click();
```

- Playwright 的 `getByRole` 会穿透 **open** shadow root，不穿透 iframe
- 跨域 iframe 里的元素只能通过 `frameLocator`，且要确认能访问
- iframe 加载慢：先 `expect(frame.locator('body')).toBeVisible()` 再操作

## 上传与下载

```ts
await page.getByRole('button', { name: '选择文件' }).setInputFiles('fixtures/sample.xlsx');

const [download] = await Promise.all([
  page.waitForEvent('download'),
  page.getByRole('button', { name: '导出' }).click(),
]);
await download.saveAs('test-results/export.xlsx');
```

- 上传优先 `setInputFiles`，不要点开系统文件选择框（那是原生对话框，Playwright 点不了）
- 下载断言：文件名 + 文件大小 > 0 + 表头（用 CSV 时可直接解析首行）

## 接口与超时

| 现象 | 先查 | 修法 |
|---|---|---|
| 断言超时但不是元素问题 | 接口没返回 / 返回慢 | `page.waitForResponse(r => r.url().includes('/api/'))` 先等接口，再断言页面 |
| 偶发 502/429 | 后端限流、被并行打爆 | 降 `workers`；这些用例单独 project 串行；确认为环境问题后按 `flaky-and-quarantine.md` 处理 |
| 请求带了错误的参数 | 前端取值时机 | 用 `page.waitForRequest` 抓真实请求体断言，别猜 |
| 时区/日期差一天 | 容器 UTC、本机 CST | 配置 `timezoneId: 'Asia/Shanghai'`；跨零点时段跑测试要显式构造固定日期数据 |

## 运行期

- **`--list` 显示 0 条用例**：`testDir`/`testMatch` 不匹配，或文件名不是 `*.spec.ts`。先修这个再谈通过。
- **改了用例没生效**：看是不是改在 `gen` 产物上（下次 `gen` 会覆盖）。改 plan，重新 `gen`。
- **报告里全是"skipped"**：`test.fixme`/`skip` 太多，或 project 的 `dependencies` 没跑 setup。
- **CI 与本地不一致**：先比 `fingerprint`（node/runner/browser/commit/baseUrl hash），八成是其中一项不同。

## 硬停的三种情况

1. 需要扫码/短信验证码/审批人手机确认 → 退出码 4，给人明确指令，别绕
2. 没有写权限/权限申请中 → 退出码 4，别用别人的账号
3. 环境缺件（node、Chrome、内网源） → 退出码 3，别自己装

这三种的唯一正确处理是**停下来转述给人**。
