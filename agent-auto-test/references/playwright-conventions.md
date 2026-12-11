# Playwright 编码规约

写用例时按这份走。目的只有一个：**用例挂的时候，原因一眼可见**。

## 一、locator：按优先级取

| 优先级 | 写法 | 什么时候用 |
|---|---|---|
| 1 | `getByRole('button', { name: '提交' })` | 首选。按用户在屏幕上看到的东西定位 |
| 2 | `getByLabel('标题')` | 表单字段 |
| 3 | `getByPlaceholder('请输入订单号')` | 没有 label 的输入框 |
| 4 | `getByTestId('order-row')` | 前端加了稳定测试 id 时；比 CSS 好 |
| 5 | `getByText('暂无数据')` | 只用于静态文案断言 |
| 6 | `locator('.el-table__row')` | 最后手段，且必须配 `.filter()` |
| ✗ | `xpath=//div[3]/span`、`.nth(7)` | 不要用。结构一变就错，且错得不像错 |

**链式 + 过滤，不要拼长字符串：**

```ts
// 好：语义清楚，行顺序变了也不怕
await page.getByRole('row').filter({ hasText: 'DD2026110801' })
  .getByRole('button', { name: '查看' }).click();

// 差：第 4 行第 2 个单元格
await page.locator('table tr:nth-child(4) td:nth-child(2)').click();
```

**拿不准 locator 时**：`playwright-cli generate-locator e5 --raw`，别自己编。

## 二、等待：只用 web-first 断言

Playwright 的 `expect(locator)` 会**自动重试**到超时，这就是等待。所以：

| 想干什么 | 写法 |
|---|---|
| 等元素出现 | `await expect(locator).toBeVisible()` |
| 等元素消失 | `await expect(locator).toBeHidden()` |
| 等文本变成某个值 | `await expect(locator).toHaveText('已提交')` |
| 等 URL 跳转 | `await expect(page).toHaveURL(/detail\?id=\d+/)` |
| 等表格行数 | `await expect(page.getByRole('row')).toHaveCount(11)` |
| 等输入框值 | `await expect(input).toHaveValue('DD2026110801')` |
| 等按钮可点 | `await expect(button).toBeEnabled()` |
| 等接口返回 | `await page.waitForResponse(r => r.url().includes('/api/order/'));` |
| 等轮询条件（数据落库） | `await expect.poll(() => api.getStatus(id)).toBe('APPROVED')` |

**禁用清单**（出现即返工）：

```ts
await page.waitForTimeout(3000);          // 唯一真正有害的等待
await page.waitForLoadState('networkidle'); // SPA 里有长连接/轮询时永远不 idle
await page.waitForSelector('.loading', { state: 'detached' }).catch(() => {}); // 吞错
```

`networkidle` 为什么不能用：页面有埋点心跳、WebSocket、轮询时它永远等不到；反过来在快机器上它又"刚好"返回，把竞态藏起来。改断言具体元素。

## 三、断言：必须外部可观测

好的期望：URL 变了、某段文案出现、表格行数变了、某个单元格的值等于预期、接口响应字段等于预期、刷新后数据还在。

坏的期望：`toBeTruthy()`、`expect(true).toBe(true)`、"没有抛异常"、只断言 `page.url()` 包含 dashboard。

```ts
// 差：页面白屏也能过
await expect(page.locator('body')).toBeVisible();

// 好：只有真登录成功才会有的东西
await expect(page.getByRole('heading', { name: '采购订单' })).toBeVisible();
await expect(page.getByRole('row')).toHaveCount(11);
```

一条用例里断言不要超过 5 个；超过就说明该拆。**每个用例至少有一个断言能证明"这个业务动作真的生效了"**，而不只是"页面没崩"。

## 四、fixture 与登录态

登录态只产生一次（`tests/auth.setup.ts`），写进 `.auth/user.json`，其余用例复用：

```ts
// playwright.config.ts
projects: [
  { name: 'setup', testMatch: /auth\.setup\.ts/, use: { storageState: { cookies: [], origins: [] } } },
  { name: 'e2e', testMatch: /.*\.spec\.ts/, dependencies: ['setup'],
    use: { ...devices['Desktop Chrome'], channel: 'chrome', storageState: '.auth/user.json' } },
]
```

- `.auth/` 必须进 `.gitignore`。里面是可直接冒用的会话凭据。
- 需要**未登录**场景的用例，单独建一个 project 或在该用例里显式 `test.use({ storageState: { cookies: [], origins: [] } })`。
- 需要**双角色**（发起人/审批人）时，存两份 `.auth/initiator.json`、`.auth/approver.json`，用两个 project 或 `browser.newContext({ storageState })`。

## 五、测试数据

```ts
const title = uniqueName('任务');   // 任务-RUN-m3k2-a1b4
```

- 唯一命名 = 跑一百次也不撞，失败时能在页面上直接搜到。
- **不依赖库里已有数据**：别写"点第一行"，写"点我刚造的那一行"。
- **写操作要有边界**：造了删不掉就记进 `cleanup` 清单，交给接口或人工，并在交付时说明。
- 时间相关断言固定环境：`locale: 'zh-CN'`、`timezoneId: 'Asia/Shanghai'`，否则 CI 与本地差一天。

## 六、POM（页面对象）用不用

规则：**同一个页面被 3 个以上用例操作，才抽 POM**；否则直接在用例里写 locator 更好读。

抽的时候：

- POM 里只放 **locator 和动作**，不放断言（断言留在用例里，看标题就知道验什么）；
- 方法用业务动作命名（`openCreateForm()`），不用技术动作（`clickButton3()`）；
- 返回页面对象支持链式（`await list.search('x')`），不要返回裸 locator。

## 七、命名与分组

```ts
test.describe('采购订单 · 新建', () => {
  test('必填项为空时拦住提交并提示 @smoke', async ({ page }) => { ... });
});
```

- 标题用中文，写清"**在什么条件下、做了什么、期望什么**"。
- 读数即可判断：挂的时候不用看代码就知道意味着什么。
- 标签：`@smoke`（冒烟集）、`@slow`（超过 30 秒）、`@quarantine`（已隔离，见 `flaky-and-quarantine.md`）。

## 八、网络：只在边界打桩

```ts
// 允许：mock 第三方依赖、注入异常响应、屏蔽埋点
await page.route('**/analytics/**', route => route.abort());
await page.route('**/api/rate', route => route.fulfill({ json: { rate: 7.12 } }));
```

- **不许 mock 被测接口本身**。把 `/api/order/list` mock 掉再断言列表渲染，那是测 mock，不是测系统。
- 需要证明"前端把参数传对了"时，不要 mock，用 `page.waitForRequest` 抓真实请求再断言。
- `playwright-cli route` 适合探查阶段试错，写进用例时改回 `page.route`。

## 九、小规矩

- 单条用例控制在 30 行内；超了就抽 POM 或拆用例。
- 不在测试里 `console.log` 当证据——用断言。
- 不用 `any`；页面对象上的 locator 显式声明类型 `Locator`。
- 断言失败信息里带上上下文：`await expect(row, `新建的任务 ${title} 应出现在列表`).toBeVisible()`。
