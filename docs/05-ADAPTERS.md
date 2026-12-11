# 05 · 适配器与换栈

三条缝隙，三个接口。**`core` 不认识任何具体技术**，只认识接口与 JSON。

## 接口（伪代码，TypeScript 风格）

```ts
// adapters/browser/index.ts
interface Browser {
  readonly capability: { snapshot: boolean; ariaSnapshot: boolean; storageState: boolean };
  open(opts: { url: string; channel?: 'chrome' | 'msedge'; headed?: boolean }): Promise<void>;
  goto(url: string): Promise<void>;
  snapshot(opts?: { elementRef?: string; depth?: number }): Promise<Snapshot>;
  /** 产生正式 locator 表达式；不允许调用方自己拼 */
  locator(ref: string): Promise<{ expr: string; role?: string; name?: string }>;
  eval(ref: string, fn: string): Promise<unknown>;
  requests(): Promise<HttpRecord[]>;
  saveState(path: string): Promise<void>;
  loadState(path: string): Promise<void>;
  close(): Promise<void>;
}

// adapters/runner/index.ts
interface Runner {
  readonly capability: { grep: boolean; repeat: boolean; shard: boolean; html: boolean; junit: boolean };
  list(): Promise<{ id: string; title: string; file: string }[]>;
  run(opts: { smoke?: boolean; tag?: string; case?: string; repeat?: number; workers?: number }):
    Promise<{ exitCode: number; rawDir: string }>;
  /** 把 runner 原生报告转成 03-DATA-MODEL 的 run 结构 */
  readResults(rawDir: string): Promise<RunResults>;
  artifacts(caseId: string): Promise<Artifact[]>;
}

// adapters/report/index.ts
interface Reporter {
  render(run: RunResults, triage: Triage, plan: Plan, outDir: string): Promise<{ files: string[] }>;
}
```

## 现在的实现

| 缝隙 | 实现 | 位置 | 依赖 |
|---|---|---|---|
| Browser | `@playwright/cli`（提供 `playwright-cli` 二进制；支持 Windows 便携包） | `adapters/browser/playwright-cli.mjs` | `npm i -D @playwright/cli`，或便携包内置 node |
| Runner | `@playwright/test` | `adapters/runner/playwright-test.mjs` | 项目内 devDependency |
| Reporter | markdown（`summary.md`）+ 直通 runner 的 html | `adapters/report/markdown.mjs` | 无 |
| Parser | 内置 zip + XML（零依赖） | `ingest/{zip,xml,xlsx,docx}.mjs` | Node 自带 `zlib` |

> **包名陷阱**：npm 上的 `playwright-cli` 已废弃（`package.json` 明写 "use @playwright/cli instead"，且**没有 bin**），装了也跑不起来。真包是 **`@playwright/cli`**，安装后提供 `playwright-cli` 命令。

选 `playwright-cli` 而不是直接用 `page.*` 的原因：它把每次动作的等价 Playwright 代码和 a11y 快照都吐出来了，正好是 `recon` 和 `gen` 的原料——**官方已经写好的东西不再重写**，`references/vendor/playwright-cli/` 就是它的手册。

## 输入解析这条缝隙的特别之处

`ingest` 与其余三条不同：它**完全不碰浏览器与测试执行**，是纯字节进、结构出。所以它更容易替换，也更容易被替换错。

替换时必须守住三件事：

1. **产物 schema 不变**（`03-DATA-MODEL.md` 的 sources 一节）。换成 pandoc、企业文档中台、LLM 抽取都行，但 `cases.json` / `manual.json` 的字段与语义不能变。
2. **sha256 与 mtime 照旧写进 `index.json`**。这是"解析的是哪一版"的唯一凭据，丢了审计就断了。
3. **未识别的东西必须进 warning，不许静默丢弃**。解析器的价值在于"如实转录 + 明确说出没懂什么"，悄悄补全比解析失败更危险。

不选 npm 包（`xlsx`、`mammoth`）的原因：公司机器常常装不上依赖；而 xlsx/docx 本质是 zip+XML，Node 自带 `zlib` 就够，约 300 行换掉两个包，也让"离线可用"这条约束成立。

## 换栈手册

### 换成 Playwright MCP / CDP 直连

1. 新增 `adapters/browser/mcp.mjs`，实现上面 10 个方法
2. `capability.ariaSnapshot` 若为 false，`recon` 自动退回"DOM 抽取 + role 推断"，并在 facts 里标 `locatorSource: "inferred"`（`plan lint` 会据此要求人审）
3. 改 `.aat/config.json` → `"browser": { "kind": "mcp" }`
4. 跑契约测试：`npm run test:contract -- --adapter browser`

### 换成 pytest-playwright

1. 新增 `adapters/runner/pytest.mjs`：`run()` 调 `python -m pytest --json-report`；`readResults()` 把 `report.json` 映射成统一 `run` 结构
2. `gen` 加一个 `templates/spec.py.hbs`，plan 的 `assert.type` 词表映射到 `assert`/`pytest.raises`
3. `capability.repeat` 用 `--count`（pytest-repeat）实现；不支持就在 `capability` 里置 false，`aat run --repeat` 直接退出码 2 说明不支持，**而不是静默忽略**
4. 改配置 `"runner": { "kind": "pytest" }`

`core` 一行不改，这是分层的验收标准。

### 换成 Cypress / Jest

同上，只多一条：它们的"自动等待"语义与 Playwright 不同，`templates/` 与 `references/playwright-conventions.md` 需要一份对应版本（`references/` 是知识层，本来就允许按栈分叉）。

## 契约测试（换栈的前置条件）

每个 adapter 必须通过同一组测试，放在 `tests/contract/`：

| 测试 | 断言什么 |
|---|---|
| `browser.contract` | 对着 `fixtures/app` 起本地页：open/goto/snapshot/locator/eval 结果结构正确；`saveState` 后 `loadState` 能免登录 |
| `runner.contract` | 跑一个必过 spec 得 `exitCode 0` + `summary.passed=1`；跑一个必挂 spec 得 `exitCode 1` + `cases[0].error.signature` 非空 |
| `report.contract` | 给定固定 run+triage 样本，输出文件内容与 `tests/fixtures/expected/` 快照一致 |

`browser` 与 `runner` 的契约测试用本地演示页，**不依赖公司内网**；`report` 完全离线。这样换栈的人在公司外也能验证。

## 能力降级原则

任何 adapter 都不得"假装支持"：

- 不支持 → `capability` 置 false，命令退出码 2 并打印"该适配器不支持 X，可选：改用 A 或省略该参数"
- 部分支持 → 降级执行但**在日志里记 `notice` 事件**，且报告里单列"降级项"

静默降级是审计的天敌：日志里看不出差别，结论就没法信。

## 版本

adapter 各自带 `apiVersion`（整数）。`core` 启动时检查，不匹配直接退出码 3。这样 skill 升级后老 adapter 不会以错误的方式继续跑。
