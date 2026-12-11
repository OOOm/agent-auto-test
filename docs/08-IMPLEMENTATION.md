# 08 · 实现架构（v0.1）

> 本文是 `docs/00-ARCHITECTURE.md` 的**落地版**：00 讲"为什么要分层"，本文讲"文件放哪、谁能 import 谁、出错从哪出去"。
> 冲突时以本文为准；本文改了要同步 00 的框图。

## 一句话

> 三张架构图（分层 / 数据流 / 阶段）在 `docs/assets/architecture.html`，由 `node tools/render-arch.mjs` 生成。

`bin/aat.mjs` 只做三件事：读表、调命令、把错误翻成退出码。其余全部下沉到 `cli/`、`core/`、`adapters/`，并且**依赖方向只有向下**。

## 目录与归属

```text
agent-auto-test/
├── bin/aat.mjs                     # 入口：注册表查表 + 错误兜底 + 退出码收口（全仓唯一）
├── src/
│   ├── cli/
│   │   ├── registry.mjs            # 命令表：name → { meta, load }
│   │   ├── args.mjs                # argv 解析（全局 flag + 子命令 flag）
│   │   ├── render.mjs              # 人读表格/文本（--json 时完全不走这里）
│   │   └── commands/               # 一个子命令一个文件
│   │       ├── version.mjs  doctor.mjs  init.mjs  log.mjs  ingest.mjs   # version 是辅助命令，不计入 12 个契约命令
│   │       ├── recon.mjs    decide.mjs  plan.mjs   gen.mjs  verify.mjs
│   │       └── run.mjs      triage.mjs  report.mjs
│   ├── core/                       # 纯逻辑，无子进程、无浏览器
│   │   ├── errors.mjs              # AatError + EXIT 常量（退出码唯一映射处）
│   │   ├── paths.mjs               # 项目根、.aat/、run 目录、相对路径规范化
│   │   ├── config.mjs              # .aat/config.json 读写 + 默认值 + 环境变量覆盖
│   │   ├── audit.mjs               # run-id、seq、JSONL 追加、截断（不脱敏，见 04）
│   │   ├── validate.mjs            # JSON Schema 子集校验（零依赖）
│   │   ├── facts.mjs               # anchors 去重、stability、completeness
│   │   ├── plan.mjs                # lint 五条规则 + lock(sha256)
│   │   ├── gen.mjs                 # 模板渲染 + 幂等写盘 + 手改检测
│   │   ├── verify.mjs              # 静态检查（禁模式/断言数/标签/台账）
│   │   ├── triage.mjs              # 六条规则初判 + 合并 decide
│   │   ├── report-html.mjs         # HTML 报告渲染（纯函数，零 IO、零依赖）
│   │   └── report.mjs              # summary.md + --check 六项
│   ├── adapters/                   # 唯一接触外部技术栈的地方
│   │   ├── browser/playwright-cli.mjs
│   │   ├── runner/playwright-test.mjs
│   │   └── report/markdown.mjs
│   ├── ingest/                     # 已有（zip/xml/xlsx/docx/columns/index），只搬家不改契约
│   └── ...
├── schemas/                        # facts/plan/run/triage/decision/log 六份 JSON Schema
├── assets/scaffold/                # aat init 拷进项目的工程模板
（仓库级）test/contract/          # 契约测试：空壳 + 用例名（v0.2 填实现；与单测同在 test/）
（仓库根另有 `tools/`：check-layers / check-docs / check-scaffold-sync / check-labels / build-doc）
```

**为什么 ingest 不放进 adapters**：它不接触浏览器、不接触测试执行，是纯"字节进、结构出"，与 `adapters/` 的"外部技术栈隔离"定位不同。它属于 `core` 的输入侧，但代码量大，独立成目录。

## 依赖规则（可被 CI 检查）

| 从 \ 到 | `core` | `adapters` | `cli` | Node 内置 | 外部库 |
|---|---|---|---|---|---|
| `core` | ✅ | ❌ | ❌ | ✅ | ❌ |
| `adapters` | ✅（仅 `errors` / `paths`） | ✅（同层：index → 具体驱动） | ❌ | ✅（含 `child_process`） | ✅（仅测试执行与报告解析所需，如 `@playwright/test` 产物） |
| `cli` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `bin` | ✅（仅 `errors` / `audit` / `config` / `paths`） | ❌ | ✅（仅 `registry` / `render` / `args`） | ✅ | ❌ |
| `ingest` | ✅ | ❌ | ❌ | ✅ | ❌ |

两条硬规则：

1. **`core` 里出现 `child_process` / `playwright` 就是违规**——那说明有东西该进 adapter。
2. **`process.exit()` 只能出现在 `bin/aat.mjs`**——命令通过**返回值**表达退出码，通过抛 `AatError` 表达错误。

> `tools/check-layers.mjs`（#5 一起交付）用静态 import 扫描守住这两条，违规即 CI 红。

## 错误模型

```js
// core/errors.mjs
export const EXIT = { OK: 0, CONTENT: 1, USAGE: 2, ENV: 3, HUMAN: 4 };

const EXIT_BY_PREFIX = { usage: EXIT.USAGE, content: EXIT.CONTENT, env: EXIT.ENV, human: EXIT.HUMAN, internal: EXIT.CONTENT };

export class AatError extends Error {
  // detail：可选的机器可读载荷（例如 doctor 的 probes），bin 会把它作为 data 输出
  constructor(code, message, { detail, fix } = {}) {
    super(message);
    this.code = code;
    this.exitCode = EXIT_BY_PREFIX[code.split('.')[0]] ?? EXIT.CONTENT;   // 唯一映射
    this.detail = detail ?? null;
    this.fix = fix ?? '';
  }
}
```

`code` 是**字符串前缀 + 细节**，`exitCode` 由前缀推导，调用方不用记数字：

| code 前缀 | exitCode | 典型 |
|---|---|---|
| `usage.*` | 2 | 未知子命令、缺参数、`--repeat` 不被当前 runner 支持 |
| `content.*` | 1 | 用例失败、lint 不过、`report --check` 不过 |
| `env.*` | 3 | 没 node、没浏览器、`@playwright/cli` 缺失、基地址不通、`schemaVersion` 过新 |
| `human.*` | 4 | 扫码、验证码、权限不足、需审批人 |
| `internal.*` | 1 | 未预期异常（带 `fix="这是 bug，请附日志提 issue"`）；与 `content.*` 同为 1，靠 `code` 区分，报告里要单列 |

`fix` 必须是**一句可执行的话**（"把 `.aat/config.json` 的 `browser.channel` 改成 `msedge`"），不许写"请检查环境"。

## CLI 注册表与命令契约

```js
// src/cli/commands/doctor.mjs
export const meta = {
  name: 'doctor',
  summary: '环境自检，逐项 probe',
  usage: 'aat doctor [--json]',
  since: '0.1.0',
};

export async function run(ctx) {
  // ctx = { flags, cwd, config, log, out }
  const probes = await probeAll(ctx);
  return { data: { ok, blocking, probes }, exitCode: blocking.length ? EXIT.ENV : EXIT.OK };
}

// 返回值契约：{ data: any, exitCode?: number }，exitCode 缺省 0。
// 非 0 退出码**不丢数据**：--json 时 data 照常输出到 stdout，
// 这样 `aat run --json | jq .summary` 在有用例失败（exit 1）时仍然能解析。
```

`bin/aat.mjs`：

```js
let payload = null;
let exitCode = EXIT.OK;
try {
  const { run } = await registry.load(command);        // 未知命令在这里抛 usage.*
  const result = await withLog(ctx, command, () => run(ctx));   // withLog 来自 core/audit
  payload = result.data;
  exitCode = result.exitCode ?? EXIT.OK;
} catch (err) {
  const e = err instanceof AatError
    ? err
    : new AatError('internal.unexpected', String(err?.message ?? err));   // 未预期异常也走同一个出口
  payload = e.detail ?? null;      // detail 可携带机器可读的部分结果
  exitCode = e.exitCode;
  console.error(`${e.code}: ${e.message}`);
  if (e.fix) console.error(`修复：${e.fix}`);
}
render(ctx, payload);                  // --json → JSON.stringify(payload)；否则人读
process.exitCode = exitCode;
```

> 因此 `bin` 允许 import `core/{errors,audit,config,paths}` 与 `cli/{registry,render,args}`，不允许 import 领域模块（facts/plan/gen/…）。

**`implemented` 由注册表算出**：`Object.keys(registry)` 减去显式标 `stub: true` 的项。`doctor --json` 直接输出它，不再手写常量（修 R7）。

### browser 驱动：两个形态，一个接口

`browser.driver` ∈ `lib` | `cli`（默认 `lib`）：

| driver | 实现 | 说明 |
|---|---|---|
| `lib` | `playwright-core` API | v0.1 的验收路径（DECISION-005：CLI daemon 在本机起浏览器即 crash） |
| `cli` | `@playwright/cli` 子进程 | 打包分发形态；目标机能跑时切一行配置即可 |

切换只改 `.aat/config.json` 的 `browser.driver`，`core` 一行不动。`doctor` 会报 driver 与 CLI 探针，
`recon --json` 也带 `driver` 字段——**降级必须可见**。

### 全局 flag

| flag | 作用 |
|---|---|
| `--json` | stdout 只输出单行 JSON；诊断一律 stderr |
| `--cwd <dir>` | 项目根，默认 `process.cwd()` |
| `--dry-run` | 只打印将要做的事与文件清单，不写盘 |
| `--no-log` | 不写审计日志（仅测试用） |
| `--help` / `-h` | 子命令帮助 |

## 四组接口（换栈的落点）

```ts
interface Browser {
  readonly capability: { snapshot: boolean; ariaSnapshot: boolean; storageState: boolean; network: boolean };
  open(o: { url?: string; channel?: 'chrome'|'msedge'; headed?: boolean; session?: string }): Promise<void>;
  goto(url: string): Promise<void>;
  snapshot(o?: { file?: string; elementRef?: string; depth?: number }): Promise<{ file?: string; refs: Ref[]; yaml: string }>;
  locator(ref: string): Promise<{ expr: string; role?: string; name?: string }>;
  eval(target: string, fn: string): Promise<unknown>;
  requests(): Promise<{ method: string; url: string; status?: number }[]>;   // capability.network=false 时返回 []
  saveState(path: string): Promise<void>;
  loadState(path: string): Promise<void>;
  close(): Promise<void>;
}

type Ref = { ref: string; role: string; name: string; tag?: string };

interface Runner {
  readonly capability: {
    grep: boolean; repeat: boolean; shard: boolean; html: boolean; junit: boolean;
    trace: boolean;      // 能否回放
    evidence: boolean;   // 能否产出证据（逐步截图 / 事件流）
  };
  list(): Promise<{ id: string; title: string; file: string }[]>;
  run(o: { smoke?: boolean; tag?: string; case?: string; repeat?: number; workers?: number; dryRun?: boolean; rawDir?: string; shotsDir?: string }): Promise<{ exitCode: number; rawDir: string }>;
  /** 归一到 docs/03 的 run 结构；attachments 是这一轮的原生附件（trace/失败截图/…） */
  readResults(rawDir: string): Promise<{ cases: RunCase[]; summary: RunSummary; stats: unknown; artifacts: Attachment[] }>;
  /** 证据归一化：本栈产物的格式只有 adapter 知道 */
  evidence(runDir: string): Promise<{ enabled: boolean; byCase: Record<string, { shots: Shot[]; events?: string }> }>;
  /** 回放：打开本栈的 trace 查看器；print 时只返回命令 */
  openTrace(path: string, o?: { print?: boolean }): Promise<{ command: string; opened: boolean }>;
}

interface Reporter {
  render(input: { run: RunResults; triage?: Triage; plan?: Plan; outDir: string }): Promise<{ files: string[] }>;
}

interface Parser {
  readonly kind: 'xlsx' | 'docx';
  parse(buf: Buffer): Promise<{ kind: string; data: unknown; warnings: Warning[] }>;
}
```

**能力降级原则**：不支持 → `capability` 置 false 且命令 `throw usage.*`（exit 2）并打印可选项；部分支持 → 降级执行，日志记 `notice`，报告单列"降级项"。**不许静默降级**。

`capability.trace=false` 时 `aat replay` 必须 exit 2（不许猜一条别家的命令）；`capability.evidence=false` 时报告要写明"本轮无证据"，交付闸门不把它当通过。

## 一次命令的数据流

```text
argv
 └─ cli/args        → { command, flags }
     └─ core/config → config（.aat/config.json + AAT_* 环境变量 + 默认值）
         └─ core/audit → runId, log.command.start
             └─ cli/commands/<cmd> → core/*  或  adapters/*
                 └─ core/validate（产物落盘前校验）
                     └─ core/audit → log.file.write / command.end
                         └─ cli/render → stdout（--json 或人读）
                             └─ bin → exitCode
```

## 产物与路径

| 路径 | 谁写 | 进版本库 |
|---|---|---|
| `.aat/config.json` | 人 / `aat init` | 否（`.aat/` 全忽略） |
| `.aat/facts/<page>.json` | `recon` | 否 |
| `.aat/decisions/<kind>-<id>.json` | `decide` | 导出后可选留存 |
| `.aat/runs/<run-id>/` | `run` | 否（trace/截图体积大） |
| `.aat/logs/<run-id>.jsonl` | 所有命令 | 否 |
| `plan.json` | 模型写、`plan lock` 冻结 | **是**（"测什么"的唯一真相） |
| `tests/**`、`support/**` | `gen` | 是 |
| `test-report/**` | `report` | 视项目而定 |

路径规则：一律相对项目根、正斜杠；日志里的绝对路径在写入前转相对（`paths.toRel`）。

## 测试策略

| 层 | 怎么测 | 是否需要浏览器 |
|---|---|---|
| `core/*` | 单测（node:test），输入输出都是纯数据 | 否 |
| `cli/*` | 用 fixture 项目目录跑 `bin/aat.mjs`，断言退出码与 stdout JSON | 否（除 recon/run） |
| `adapters/browser` | 本地演示页 `scaffold/fixtures/app` | 是 |
| `adapters/runner` | 对演示工程跑冒烟 | 是 |
| `test/contract/`（仓库级） | 空壳 + 用例名（v0.2 填） | 视情况 |
| `test/integration/` | 需要浏览器的用例，`AAT_E2E=1` 才跑；默认 `npm test` 不碰 | 是 |

**离线可跑是硬约束**：`npm test` 不许依赖网络与浏览器；需要浏览器的测试放 `test/integration/`，用 `AAT_E2E=1` 显式开启。

## 与 00–07 的差异（本版修正）

| 项 | 修正前（v0 文档） | 本版（已同步到 00/04/05） |
|---|---|---|
| browser 驱动 | `playwright-cli`（npm 包名） | **`@playwright/cli`**（提供 `playwright-cli` 二进制）。`playwright-cli@0.262` 已废弃且无 bin |
| 脱敏 | 硬规则，`--redacted` 默认 | **默认不脱敏**，`--redact` 可选（DECISION-003，测试环境） |
| `implemented` | 手写常量 | 由注册表算出 |

> 这张表是**变更记录**，不是"当前文档还没改"的意思；三行都已落到 00/04/05。

## v0.1 实现顺序

| 批次 | issue | 产出 |
|---|---|---|
| PR-B | #5 | `bin` + `cli/` + `core/{errors,config,audit,paths}` + `doctor/init/log/version` + ingest 迁移 |
| PR-B | #6 | `schemas/*.json` + `core/validate.mjs` |
| PR-B | #7 | `adapters/browser/playwright-cli` + `core/facts` + `recon` + `decide` |
| PR-C | #8 | `core/{plan,gen,verify}` + `cli/commands/{plan,gen,verify}`（spec 由 `core/gen` 直接拼，不用模板引擎） |
| PR-C | #9 | `adapters/runner/playwright-test` + `core/run` + `cli/commands/run` |
| PR-C | #10 | `core/{triage,report}` + `adapters/report/markdown` + 两个命令 |
| PR-C | #11 | 黄金路径复跑 + 文档同步 + tag |
