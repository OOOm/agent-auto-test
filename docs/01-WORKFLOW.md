# 01 · 工作流

> **可选：源码辅助探索**（草案）——开工先问「是否启用源码辅助探索？」；是→再要前端源码本地路径+分支/commit，读同目录 `source-explore` 的辅助说明，只读扫描生成 `.aat/source-hints.md`，用来缩小 `pages.json` / `recon --only-text` 候选。**源码只是候选，必须以 recon 为准**；否→按原流程。详见主 SKILL「开工前」段。

八个阶段（外加阶段 0 建目录）。每阶段固定五件事：**模型决策什么、跑哪条命令、产出什么文件、日志记什么、失败从哪退回**。
模型不执行副作用动作，只产出决策再调命令；命令不判断对错，只判断"格式与完整性"。

**执行器支持矩阵**：只有 Node 栈（`runner.kind=playwright-node` + `browser.driver=cli`）。pytest 执行器栈已彻底移除，不再支持；`runner.kind=pytest` / `browser.driver=pytest` 会被拒绝。

```
阶段 0     1        2(可选)   2.5(需要时)  3       4              5          6      7       8
session → doctor → ingest → login → recon → plan           → gen+verify → run → triage → report
  │         │        │        │        │      draft/fill/lint/lock  │        │      │        │
建会话目录  环境体检  Excel/Word 登录/验证码 事实卡  人确认的清单          用例     结果  定性   交付物+闸门
          (exit 3)          (exit 4) (exit 3) (人确认/待问)            (exit 3) (停问) (--check)
```

上图为阶段链路；括号标出可能触发硬停或人工关的阶段（`doctor` / `login` / `recon` / `plan` / `run` / `triage` / `report`；`ingest` / `gen` 不标）。4 类硬停见下文。

`pipeline` 一条命令覆盖阶段 5→8：`gen → verify → run → [triage] → report --html`，任何一步非 0 就停在那一步。

## 阶段 0 · 建目录（准备）

| 项 | 内容 |
|---|---|
| 模型决策 | 无。决定的是"要不要开新会话"——多任务并行时各开一个 |
| 命令 | `aatpy session new --name <任务>`（或单任务 `aatpy init --dir <目录>`） |
| 产物 | 目标目录 + 模板文件（`pytest.ini`、`conftest.py`、`tests/test_example.py`、`support/evidence.py`、`.aat/config.json`、`plan.example.json`、`scope.example.json`、`.gitignore`）；`session` 额外写 `.aat/session.json` |
| 日志 | 一条 `command.start` + 一条 `command.end`（不记写入文件清单） |
| 失败退回 | 目录已存在 → `content.session-exists`；目标已有 `pytest.ini` → `content.already-initialized`（加 `--force` 覆盖） |

会话目录名是 `<YYYYMMDD-HHMMSS>-<任务名>`，详见 [`docs/archive/10-PARALLEL.md`](archive/10-PARALLEL.md)。

## 阶段 1 · 环境体检

| 项 | 内容 |
|---|---|
| 模型决策 | 无。环境不合格就停 |
| 命令 | `aatpy doctor` |
| 产物 | 无（只读） |
| 日志 | 只记命令本身；探针结果不进日志 |
| 失败退回 | 有阻塞项 → **exit 3 硬停**，把 `doctor` 原文转述给人 |

探针按 `runner.kind` × `browser.driver` 组装（`aatpy/cli/commands/doctor.py`，顺序固定；缺任一阻塞项 → exit 3 + 可执行 `fix`）：

| 探针 | 何时出现 | 阻塞？ | 看什么 |
|---|---|---|---|
| `python` | 总是 | 是 | ≥ 3.10 |
| `browser` | 总是 | 是 | 系统 Chrome（macOS 路径 / Linux 命令）→ 退到 Edge |
| `browser-driver` | 总是 | 是 | `driver=cli` → `@playwright/cli --version`；`driver=pytest` → Playwright Python；未知 driver 阻塞 |
| `node` | `runner.kind=playwright-node` | 是 | `node --version` |
| `playwright-test` | `runner.kind=playwright-node` | 是 | `@playwright/test`（项目 `node_modules` 或随包 `AATPY_NODE`） |
| `pytest` | `runner.kind=pytest` | 是 | `pytest` 已装 |
| `pytest-json-report` | `runner.kind=pytest` | 是 | `run` 归一结果需要它（#92 一-2 的直接修复） |
| `pytest-playwright` | `runner.kind=pytest` | 是 | page fixture 来自它 |
| `playwright-python` | `runner.kind=pytest` 且 `browser.driver=cli` | 是 | Python 执行器仍需要 Playwright Python |
| `runner` | 未知 `runner.kind` | 是 | 只支持 `playwright-node` / `pytest` |
| `target` | 总是 | 否 | 配了 `baseUrl` 才探连通性；401/403/500 都算可达 |

默认配置（`playwright-node` × `cli`）是 6 探针：`python`、`browser`、`browser-driver`、`node`、`playwright-test`、`target`。

> ⚠️ **坏 `.aat/config.json` 会让所有命令硬失败**（`content.config-bad`，exit 1，含 `version` / `log`）：配置在建日志之前读，读失败就没有日志可查。修好 JSON 或删掉它再用默认值。

## 阶段 2 · 导入已有资产（可选，有 Excel/Word 时）

| 项 | 内容 |
|---|---|
| 模型决策 | 只看 `--probe` 结果确认列没认错；认错了让人补同义词，**不许手改 cases.json** |
| 命令 | `aatpy ingest --source <目录> --probe` → 确认 → `aatpy ingest --source <目录>`；**只导/只探一个文件**：`aatpy ingest --source <单个文件> [--probe]`（不扫兄弟文件；不提供 `--file`） |
| 产物 | `.aat/sources/cases.json`（未识别列的值在 `cases[].unmappedValues`）、`manual.json`、`index.json`；`--probe` 的 sheet 带 `unmappedSamples`（每列最多 3 个非空样本） |
| 日志 | 每个落盘文件一条 `file.write`（path/bytes/sha256）——这是目前唯一会写 `file.write` 的命令 |
| 失败退回 | 一条用例都没解析出来 → `content.no-cases`（exit 1，带三步 `fix`；此时三份 JSON 已写出，`cases.json` 里 0 条）；输入源读不出来 → `content.source-bad`；`.xls`/`.doc` 记入 `skipped` 但不报错；旧 `index` 记录的 sha 与当前源文件不一致 → stderr `warning: Excel 已变更，请重新 ingest` + JSON `staleInputs`（**非阻断**，本次 ingest 会刷新 index；`--probe` 不检测） |

解析规则与限制见 [`docs/archive/07-INPUTS.md`](archive/07-INPUTS.md)。

## 阶段 3 · 探查页面，产出事实卡

| 项 | 内容 |
|---|---|
| 模型决策 | 探哪些页面、页面名（`--name`）怎么取；探完觉得锚点不够就再探；要不要复用登录会话 |
| 命令 | `aatpy recon (--url <url> [--name <page>] \| --from-pages <file>) [--only-text <文案,...>] [--session <名>] [--auth-state <文件>] [--headed] [--workers <n>]`（`--from-pages` 批量；`--only-text`/页面 `targets` 按文案过滤；#238 项目清单 `.aat/pages.json` 增量复用 + `--workers` 并行；无锚点快路径见 docs/09）；跨会话复用资产见 `assets export/import/verify` / `session new --from-assets`（docs/09） |
| 产物 | `.aat/facts/<page>.json`（锚点 + 截图 + `collectedAt`/`anchorDigest` + `driver`/`runId`/`browserSessionId`/`browserSession`）、`.aat/facts/<page>.png`、`.aat/pages.json`（项目级探索清单；`--from-pages` 自动 upsert） |
| 日志 | `browser.session` + 按实际动作写 `browser.action`（`open`/`goto`/`state-apply`/`collect`/`shot`/`close`）；有 auth-state 时 CLI 为 `state-apply`→`collect`→`shot`、pytest 为 `state-apply`→`collect`→`shot`→`close`（无 `open`）；锚点明细不在日志里 |
| 失败退回 | CLI 驱动失败 → `env.cli-failed`（exit 3）；`--auth-state` / `browser.authState` 缺失 → `env.auth-state-missing`、存在但坏/不可读/非法 → `env.auth-state-bad`（均 exit 3，写 `state-apply` `ok:false`、不写任何 facts（JSON/PNG））；`--auth-state` 无值/空 → `usage.bad-value`（exit 2）；`browser.authState` 非字符串 → `content.config-bad`（exit 1）；pytest 驱动缺依赖/打不开浏览器 → `env.playwright-missing`/`env.browser-launch`；**需要登录的页面**：CLI 驱动可用已登录 `--session` 或 `--auth-state`，pytest 驱动用 `--auth-state` / `browser.authState`（`--session` 仅 CLI） |

事实卡同时带 `collectedAt`（ISO8601 带本地时区偏移、秒精度）与 `anchorDigest`（写入 anchors 的 `{id: locator}` 规范 JSON sha256；与 `_meta.pages` 同算法；`--only-text` 按保留锚点算、0 锚点也写；旧 facts 可缺字段照常）。`anchorDigest` 只记录采集时快照，**不**是「页面没变」的证明。

事实卡的锚点 id 是 `anchor-<page>-<n>`，`locator` 形如 `getByRole('button', { name: '查询' })`。
**后续 `plan` 只能引用 `anchor.id`，不能自己写 locator**——这是杜绝"猜选择器"的结构性手段。

**探索提速 v2（#238）+ 残差收口（ATO-2026-029）**：`recon --from-pages <file>` 把页面行沉淀到 `.aat/pages.json`（按 `name` upsert；稀疏文件只更新/运行列出的行）；下次 `--from-pages .aat/pages.json` 默认增量——未变页且行指纹 + facts 摘要校验通过 → `skipped/unchanged`（不启浏览器/不访问该页，带 `reusedFrom`/`anchorDigest`/`collectedAt`），url/targets/`--only-text`/aria 变化、**auth 文件内容/增删 auth/session 名变化、auth `expired`/`unreadable`（永不复用）**、facts 缺失/旧字段/摘要不符、`needsRecon:true` 必重探；`needsRecon:false` 仍跳过。指纹为项目密钥 HMAC-SHA256（`.aat/pages.key` 0600；旧 `sha256:` 指纹一次重探）；清单/密钥/锁 0600（保留更严 mode）、原子写、`.aat` 目录/清单/密钥/锁符号链接拒绝、`.aat/pages.lock` 跨进程锁串行化清单事务（项目清单输入的读取也在锁内）；含疑似凭据 URL/targets 的行不落清单（warning 不回显值；按最终生效行判定；项目清单凭据行强制运行并移除）。`--workers <n>`（默认 1；仅 `--from-pages`）并行：>1 时按输入顺序轮询 slot，**同 slot 页面串行、不同 slot 并行**，worker0=base、其余 `base-aat-wN`，各自独立 CLI session/page，单页失败隔离，`pages[]`/`errors[]` 按输入顺序；并行鉴权推荐 `--auth-state`；`browser.cli` 字符串/数组都注入 `-s=`，CLI 以项目根为 cwd（`.playwright/cli.config.json` 对齐）。真实 Chrome 已在 macOS 本机验证 workers=2/auth-state/unchanged/失败隔离（Windows/Edge/真实公司站点仍 T14）。口径边界：`unchanged` 是本地清单 + facts 摘要自洽，不是线上 DOM 改版检测（强制重探用行内 `needsRecon:true`）。plan 仍是唯一必须人确认的关，不自动改 plan/lock，不改 `plan_hash`/lock/`anchorDigest`。

**ARIA 语义适配层（v0.9.17 / #180 R1，opt-in）**：`.aat/config.json` 配了 `browser.aria`（`{"enabled": true, "presets": ["gwt"]}`；缺省/`null`/`enabled:false` = 关；严格校验，非法 → `content.config-bad`）时，`recon` 在页面脚本执行前注入**同一份组合脚本**（preset(s) 文本在前、core 在后，一次 `addInitScript`；Context/Page 级、全帧）——CLI 在既有 open/auth 动作成功后注册并**再 goto 一次**（已有 page 也重载），pytest 无 auth 在 `new_page` 后、`goto` 前 `page.add_init_script`，有 auth 在 `context.add_init_script(sessionStorage)` 后、`new_page`/`goto` 前 `context.add_init_script`（不依赖 auth 与 aria 两个 init script 的执行先后）。核心只给原本没有 role 的可见控件加 `role`（button/listbox/option）与 `data-aat-aria-patched="1"`，不写 `aria-label`、不改文字/class/style/事件/结构；gwt preset 仅 3 条 selector（`.gwt-FilterPopupPanel`→listbox、其 `.gwt-Label`→option、`.gwt-StackPanelItem`→button）。启用时 anchor 才会在 `stability` 之后多 `semanticSource: "native" | "patched"`（按元素 marker 判定；additive）；`anchor.id` / `anchorDigest` / lock 摘要算法不变。`COLLECT_JS` 仍只读主文档（全帧注入 ≠ frame anchors；R4 不做）。关闭时旧 config/facts/生成物/行为逐字节不变。

**v0.9.18 / #184**：`--from-pages` 页面清单按 `utf-8-sig` 读（带 BOM 也可）；解析出 auth 目标后、任何浏览器/CLI 动作前，若 auth-state 里的 JWT exp 已过期/24h 内临期 → stderr `warning:`（`auth-state-expired`/`auth-state-expiring`；无 JWT/无 exp 静默；不阻断、不改 exit code/facts）。

CLI 驱动默认**保持会话打开**（成功与失败都不 close）：已开用 `goto` 复用当前页（保留 `sessionStorage`），未开才 `open`；收尾用 `aatpy do close --session <名>`。需要登录的流程先 `login`（见 [`docs/09-USAGE.md`](09-USAGE.md)），再 `recon --session <名>` 复用已登录会话。

## 阶段 4 · 设计清单（唯一必须人确认的关）

| 项 | 内容 |
|---|---|
| 模型决策 | 测什么：场景、步骤、期望、优先级、覆盖类别；哪些不测并写进 `notCovered` |
| 命令 | 有 Excel：`aatpy plan draft` → 补 → `aatpy plan fill`；然后 `aatpy plan lint` → 改 → `aatpy plan lock` |
| 产物 | `plan.draft.json`（草稿）、`plan.json`（清单，进版本库）、`.aat/plan.lock.json`（冻结 hash + 被引用锚点摘要 `anchorDigest`/`anchorCount`）、`.aat/questions/questions.json` + `<CASE>-NN.png`（问人清单） |
| 日志 | 只记命令本身；`lock` 的 hash 落在 `.aat/plan.lock.json`，不在日志里 |
| 失败退回 | lint 违规 → 改 plan；同类违规两次不过 → 停下来问人；`plan lock` 报 `content.scope-missing` → 先补一条 `scope` 决策；`anchor.stale` → 先核对新 facts 是否还对得上 plan（必要时改锚点/断言），确认无误后 `plan lock` 重新冻结刷新摘要（lock 不会被这条卡死） |

`plan lint` 的硬规则（`aatpy/core/plan.py`，脚本判、不靠自觉）：

- 用例 id 必须 `^CASE-\d+$`；`priority` ∈ `P0–P3`；`steps[].action` ∈ `goto|fill|click|select|check|press|upload|waitForResponse|hover`
- `assert` 可为**单对象**或**非空对象数组**（数组为空 / 元素不是对象 / 元素缺 `type` → `schema`）；旧 plan 单对象与 `plan_hash` 不变
- 断言 `type` ∈ `visible|hidden|text|count|rowCount|minRows|value|url|contains|notContains|custom|inputValueContains`（v0.9.19 新）
- 有锚点：`visible`/`hidden`/`text`/`count`/`rowCount`/`value` 必须有 `anchorId`；`text`/`count`/`rowCount`/`value`/`minRows`/`contains`/`notContains` 必须有 `expected`（`minRows` 是 ≥1 的整数：表格至少 N 行），`contains`/`notContains` 的 `expected` 必须是非空**字符串**（页面正文文本）；`url` 必须有 `pattern`（或 `expected`）
- 无锚点：`contains`、`notContains`、`url`、`custom`、`minRows`（`custom` 不再强制 `anchorId`）
- 断言按数组顺序执行：**等待型断言放最前**（`minRows` / 轮询型 `custom`），`notContains「暂无数据」` 这类放后面，否则页面还在加载时会先失败（v0.9.11 R4）
- **`minRows` 只数数据行（v0.9.16 / #176 B）**：排除已知空态/占位/测量行（`.ant-table-placeholder` / `.ant-table-measure-row` / `.el-table__empty-row` / `.v-data-table__empty-wrapper`）与单格 `td[colspan]` 行；`rowCount` 不变；未覆盖的组件或单格 colspan 合法数据行用 `custom`（边界见 [`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)）
- **`plan draft` 的 minRows 默认补空态防护（v0.9.16 / #176 C）**：从「至少 N 条数据行」抽到 `minRows` 且 `expected` 原文没提「暂无数据」→ 紧跟 `minRows` 自动补 `notContains「暂无数据」`（仍 `draft:true`，空态文案不同就改/删；原文提到时不补；`plan lint` 不加规则、`plan fill` 不改）；空态算通过的用例别写「至少 N 条数据行」
- `custom` 必须有非空 `snippet`；`language` 省略/空= `python`，只允许 `python` 或 `js`（否则 `assert.language`）；**同一 plan 的 `custom` 不能用两种语言**（`assert.custom-language`，`caseId=null`）；case 必须标 `needsHumanReview: true`（`assert.custom`，case 级，数组内任一 `custom` 都算）
- `api`/`poll` **显式拒绝**（`assert.unsupported`）：词表外，lint 放行只会让 gen 生成必红的占位代码
- Python 渲染器只渲染 `python` custom、Node 渲染器只渲染 `js` custom；不匹配时 `gen` 报 `content.assert-unsupported` 并给可执行 fix
- 覆盖类别（`render|search|paging|boundary|validation|permission|flow`）每类要么有用例，要么写进 `notCovered`
  - **探查型 / 单条 plan 也一样**（0.10.1 / #215 P1）：门禁不放松；单条 `render` 用例时也要把剩下 6 类（`search` `paging` `boundary` `validation` `permission` `flow`）逐条写进 `notCovered`（`what` 用类别词或中文同义词，`reason` 写「探查」）；最小示例见 [`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)
- `P0` 数量 ≤ `guards.maxP0`（默认 8；批量冒烟全 P0 时在 `.aat/config.json` 把它调到 ≥ 条数，`smoke.too-many` 的 fix 会提示）
- 带 `draft: true` 的用例一律拦（草稿不能冻结）
- **`anchor.stale`（v0.9.15 / #168，plan 级、`caseId=null`）**：lock 之后 facts 被重采且被引用锚点的 `{id: locator}` 摘要变了 → plan lint 报 `anchor.stale`（消息带锁定/当前摘要短前缀与数量，不回显 locator）；`anchor.unknown` 优先、`lock.hash != plan_hash(plan)` 不判、旧/畸形 lock 跳过、旧 facts 照常现算、未引用锚点变化不报
- **`plan lock` 绑锚点摘要**：有可解析的被引用锚点时写 `anchorDigest`/`anchorCount`（去重；无锚点或 facts 为空 → 不写、不绑定）；`hash` 仍只算 plan（语义不变）；`plan lock` 不传 lock → 不会被 `anchor.stale` 卡死，可重新 lock 刷新摘要
- **`steps[].waitUntil` / `steps[].timeout`（v0.9.18 / #184；additive、schemaVersion 1）**：`waitUntil` 只允许 goto 的 `domcontentloaded|load|networkidle`；`timeout` 是 1–600000 的整数毫秒，仅 goto/fill/click/select/check/upload/hover/waitForResponse（press 不支持）。lint 规则 `step.waitUntil` / `step.timeout`；旧 plan（无这两个键）lint 输出不变、plan_hash 不变。
- **v0.9.19 / #189（additive、schemaVersion 1）**：`steps[].nth` / `asserts[].nth` 为 1-based 整数——steps 只限带 `anchorId` 的 fill/click/select/check/upload/hover，asserts 只限 visible/hidden/text/value（count/rowCount 不接受）；lint 规则 `step.nth` / `assert.nth`。`cases[].timeoutMs` 是 1–3600000 整数毫秒（Node-only；`case.timeoutMs`）。`inputValueContains` 无锚点、expected 非空字符串、整页 `input/textarea/select` 的 DOM `.value` 任一 includes（`assert.expected` / 给了 anchorId → `assert.inputValueContains`；nth 不接受）。旧 plan（无新字段）lint 输出与 `plan_hash` 不变；加了 nth/timeoutMs 后 `plan_hash` 自然变化 → 需 `plan lock`（`anchor.id`/`anchorDigest` 不变）。

断言/动作/事件/参数的**事实源**是代码与 [`docs/02-CLI-CONTRACT.md`](02-CLI-CONTRACT.md)、[`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)、[`docs/archive/04-AUDIT-LOG.md`](archive/04-AUDIT-LOG.md)；`python3 tools/check_docs.py`（向内调用 `tools/check_drift.py`）会核对文档与词表/表头/计数/版本是否漂移。

`plan lock` 之前必须已落一条 `scope` 决策——记的就是开工 6 问（见 [`docs/09-USAGE.md`](09-USAGE.md)）。

## 阶段 5 · 生成用例

| 项 | 内容 |
|---|---|
| 模型决策 | 无（不创作）。只决定是否接受 `gen` 的产物 |
| 命令 | `aatpy gen` → `aatpy verify`（`gen --dry-run` 只看清单不写盘） |
| 产物 | 按 `runner.kind`：Node 栈 `tests/<slug>.spec.ts`、`support/evidence.ts`（+ `support/auth.ts`）、`playwright.config.ts`；pytest 栈 `tests/test_<slug>.py`、`support/evidence.py`、`support/pages/<slug>.py`；都写 `.aat/gen.json`（path + sha256 清单）。**`browser.aria` 启用时**（v0.9.17 / #180 R1）Node 多 `support/aria.ts`、spec 改从 `../support/aria` 导入；pytest 多 `support/aria.py`、测试模块多 `from support.aria import aat_aria_patch`；两栈内嵌同一份 `aria_init_script(config)` 原文（Node auto fixture `page.addInitScript({content: ARIA_SCRIPT})` / pytest autouse fixture `page.add_init_script(script=ARIA_SCRIPT)`）；默认关不新增文件/import、旧输出逐字节不变 |
| 日志 | 只记命令本身（写入清单在 `.aat/gen.json`） |
| 失败退回 | `content.plan-missing` / `content.facts-missing` / `content.plan-changed`（改过 plan 没重新 lock）/ `content.anchor-stale`（facts 被引用锚点摘要与 `plan.lock.anchorDigest` 不一致；写生成物前拦，`--dry-run` 同样；不写 `tests/` 与 `.aat/gen.json`）/ `content.assert-unsupported` / `content.config-bad`（`browser.aria` 非法；写生成物前拦、`--dry-run` 同样）/ `content.not-generated`（verify 没有清单）→ 回阶段 3/4/5，**不许直接手改生成物** |

有 `.aat/assets-meta.json` 的会话（import / `session new --from-assets`）里，若当前 `.aat/sources/index.json` 的 sha 与 `meta.sources` 不一致，`gen` 仍 exit 0 照常生成，但 stderr/render 提示 `资产/plan 可能过期…重新导出资产`、JSON additive `warnings:[{code:"sources-stale",paths}]`（**非阻断**；无 assets-meta 不提示；不读源 Excel）。

**改配置后重跑 `gen`**：`gen` 在 `load_config` 后读取并严格校验 `browser.aria`（校验先于构建/写任何生成物）；`run` / `verify` / `doctor` **不读**该字段，只是执行已生成的文件。因此改 `browser.aria` 后要重新 `aatpy gen`；旧 plan / 旧 lock 无需改、无需重新 lock（`semanticSource` 不进 plan_hash / lock / anchorDigest）。关闭 aria 后已生成的 `support/aria.*` 与注入 import 需重跑 `gen` 才会去掉；默认关的旧生成物不变。

**v0.9.19 / #189**：新工程默认安全档（`init`/`session new` 模板写 `runner.options.tracing="off"` + `workers=1`；`DEFAULTS`/`config_ts` 缺省不变，旧 config 输出同旧）。`steps[].nth`/`asserts[].nth` 两栈渲染 `.nth(n-1)`（在 options 之前）；`inputValueContains` Node 用 `expect.poll(..., { timeout: 5000 })`、pytest 用 `page.wait_for_function(..., arg=expected, timeout=5000)`（固定 5s；含隐藏 input）；`cases[].timeoutMs` 在 Node 的 test 函数体 `try {` 前生成 `test.setTimeout(ms);`，pytest 的 gen 直接报 `content.assert-unsupported`（不再 warning 后忽略；慢步骤用 `steps[].timeout`）。`verify` 的 `EXPECT_RE` 认 `expect.poll(`/`wait_for_function(`。

**v0.9.18 / #184**：两栈渲染 `steps[].waitUntil`/`steps[].timeout`（Node `/x` + `{ waitUntil: "…", timeout: 15000 }`；pytest `wait_until="…"`/`timeout=15000`；无字段则旧输出逐字节不变）。Node 栈把 `runner.options.{timeout,actionTimeout,navigationTimeout}`（秒）经 `runner_timeout_ms` 校验转毫秒写进 `playwright.config.ts`（顶层 `timeout` / `use.actionTimeout` / `use.navigationTimeout`；缺省不写、非法 `content.config-bad` 不写文件）；pytest 只校验不消费（Node-only）。`verify` 仅对 goto 的 `waitUntil:"networkidle"` / `wait_until="networkidle"` 两种写法豁免 `spec.forbidden`。

`gen` 已生成的用例打 `@pytest.mark.smoke` 的条件是 plan 的 `tags` 里含 `@smoke`。`run --smoke` 传的是 `-m smoke`：**没打标签的用例在冒烟里一条都不会跑**（那时 `run` 会以 `content.run-failed` 退出，不会假装成功）。

`verify` 查五类问题：生成物不见了（`gen.missing`）、被手改（`gen.hand-edited`）、出现禁用写法（`spec.forbidden`：`wait_for_timeout` / `networkidle` / `.catch(`，以及 `.aat/config.json` 的 `guards.forbidPatterns`）、`tests/` 下没有 `expect(` / `expect.poll(` / `wait_for_function(`（`spec.no-assert`，v0.9.19 起后两者也算断言）、`custom` 断言没写 `snippet`（`spec.custom-snippet`，`assert` 数组逐条检查）。

`verify` **不会在空工程上放行**：没有 / 空的 / 坏掉的 `.aat/gen.json` → `content.not-generated`（exit 1）。

## 阶段 6 · 执行

| 项 | 内容 |
|---|---|
| 模型决策 | 跑全量还是冒烟（`--smoke`）；红了以后要不要重跑（重跑必须记理由） |
| 命令 | `aatpy run` / `aatpy run --smoke`（或整条 `aatpy pipeline`）；`--run` 只接受字符串 run-id；`--headed`、`--no-ask` |
| 产物 | `.aat/runs/<run-id>/results.json`（可选 `setup`：最近准备步骤引用；不校验本轮 `browser.authState`）、`raw/`、`shots/`（每步 `1..N`、断言前 `99`、失败 `100`、断言后 `101`，见阶段 8）、`events/`、`test-results/`（trace）；Node 栈另有 `raw/playwright-report.json` |
| 日志 | 只记命令本身（run-id 在产物路径里，`log list` 也能看到）；执行期证据在 `.aat/runs/<run-id>/`，不逐动作写 `browser.action` |
| 失败退回 | exit 3 → 硬停（`env.site-unreachable` / `env.tests-missing` / `env.run-report-missing`）；exit 1 → 进阶段 7 |

`run` 的三条硬检查（`aatpy/cli/commands/run.py`）：

1. 配了 `baseUrl` 先探活：连不上直接 `env.site-unreachable`（exit 3），**一轮都不跑**
2. pytest 退出码不是 0/1（2 中断 / 3 内部错 / 4 用法 / 5 没收集到用例）→ `content.run-failed`（exit 1）；Node 执行器失败/超时 → `env.node-missing` / `env.node-timeout`
3. 退出码 0/1 但收集到 0 条用例 → 同样 `content.run-failed`，**空跑不算成功**

**v0.9.19 / #189**：`run`（Node/pytest 两条路径）在写 results 前算 `triage.safe_delete_hint`——仅 `status=="failed"` 且 error 文本含 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` 或匹配 `Tearing down .*exceeded` 的 case 命中 → results 顶层 additive `hints:[{code:"safe-delete-fix",cases,message}]`、`--json` data 同 key、render「下一步」后 `提示：<message>`（固定模板：config 设 tracing off + workers 1 → gen → run）；无命中输出逐字节同旧、旧 results 不迁移。超时优先级：`cases[].timeoutMs` > `run --timeout` > `runner.options.timeout` > Playwright 30s 默认；`steps[].timeout` 是动作级。

**v0.9.18 / #184**：`run --timeout <秒>`（Node-only，0<秒≤86400；pytest 栈 `usage.bad-value`）在 `playwright test` 追加 `--timeout=<ms>`，只覆盖 test 级、不改 config/生成物；优先级 CLI > `runner.options.timeout` > 默认。`run` 在启动前对 `browser.authState` 的 JWT 过期/临期打 stderr warning。`triage` 在 `runner.options.tracing="off"` 且有超时类规则命中时输出 additive `traceHint`（含 `run --trace retain-on-failure` 建议）；`error.detail`（含 Call log）参与分类。

跑完后，若存在 `.aat/login/state.json` 或被 plan 引用到锚点的 `.aat/facts/*.json`（带 `runId`），`results.json` 会写可选 `setup` 字段；它是**最近准备步骤引用**：`setup.login` 取项目最近一次成功 `login`（含 `--save-only`）的 `state.json`，不校验本轮 `browser.authState`，也不代表本轮实际使用了这些登录态/事实卡。`report` 据此在「结果」之后、「失败归因」之前输出「准备步骤（setup）」一节（列出 login/recon 的 runId 与 browserSessionId），有 setup 时附说明。

## 阶段 7 · 归因（第二次人可介入的机会）

| 项 | 内容 |
|---|---|
| 模型决策 | 对每条失败定性：`A` / `B` / `C`（词表与规则以 `aatpy/core/triage.py` 为准） |
| 命令 | `aatpy triage` → 逐条 `aatpy decide --kind triage --file <json>` → `aatpy triage --apply` |
| 产物 | `.aat/triage.json`（每条失败带 `class`/`rationale`/`action`）、`.aat/decisions/triage-<CASE>-<hash4>.json` |
| 日志 | 只记命令本身；规则命中明细在 `triage` 的 stdout 与 `.aat/triage.json` 里 |
| 失败退回 | 定不了 → 写 `未定性` 并**停下来问人**；`--apply` 后仍有 `未定性` → exit 1 |

定性词表（与 [`docs/09-USAGE.md`](09-USAGE.md) 同向）：

| class | 含义 | 典型触发（`RULES`） | 处理 |
|---|---|---|---|
| `A` | 用例/锚点问题 | `strict mode violation`、`locator ... not found`、`resolved to 0 elements` | 改用例或锚点 |
| `B` | 断言不通过 / 接口业务错误（可能是产品缺陷） | `expect(...)` 不通过、业务错误码、`data=null` | 手工复现；同样失败就保留红并提缺陷 |
| `C` | 网络/限流/超时（环境问题） | `net::ERR_*`、`429/502/503`、`Timeout ... exceeded` | 排查环境后重跑 |
| `未定性` | 人还没点头 | 没有决策或决策不合法 | 补 `decide`，闸门会拦 |

**v0.9.18 / #184**：规则新增 `test-timeout`（A .4）、`test-timeout-env`（C .3）、`locator-timeout`（A .8），`timeout-no-network` 的 why 去掉「证据里没有请求记录」；`cases[].error.detail`/`callLog`（仅 `Call log:` 出现时 additive）参与详情分类；`runner.options.tracing` 为 `off` 且命中超时类规则时 triage 顶层输出 `traceHint`。

**v0.9.19 / #189**：`assertion-failed` 正则增 `inputValueContains` 关键词；`teardown-timeout.why` 改为可执行修法（`runner.options.tracing="off"` + `workers=1` → `aatpy gen` → `aatpy run`，或 `aatpy run --trace off --workers 1`）；class/confidence/regex 不变，不新增 rule。

规则只给候选与置信度，最终定性由人 `decide`。`decide --kind triage` 必须带 `evidence[]`（项目内相对路径且文件真实存在），否则 `usage.evidence-required`。

## 阶段 8 · 交付

| 项 | 内容 |
|---|---|
| 模型决策 | 写"这一轮没测什么"、风险提示、下一步 |
| 命令 | `aatpy report` → `aatpy report --html --check` |
| 产物 | `test-report/summary.md`、`test-report/report.html`（加 `--html`）、`test-report/evidence/{shots,events,traces}/`；有 `setup` 时多一节「准备步骤」；截图时机：成功用例 `99` 断言前 → `101` 断言后（最后一张）；失败用例 `99` → `100`（动作就抛错时只有 `100`） |
| 日志 | 只记命令本身（闸门问题在 `--json` 的 `problems` 里） |
| 失败退回 | `--check` 有问题 → exit 1 并列出 `problems`；`--run` 指的 run-id 不存在 → `content.run-not-found`；改完 plan/证据再跑 `report` |

`report --check` 的九条闸门（`aatpy/core/report.py`）：

1. `total == 0`（一条用例都没跑）
2. `triage.runId` 与本轮不一致
3. 有失败未定性
4. 有失败没进归因表
5. `notCovered` 为空
6. 报告里没有 run-id
7. 报告缺"这一轮没测什么"一节
8. `custom` 断言未 `needsHumanReview`
9. 失败用例没有证据：截图或 trace 至少要有一样（**不看** `evidence.enabled`，关掉采集也不能把失败洗成通过；v0.9.9 起生成的用例在异常时先补一张 `CASE-xx-100-*.png`「失败」截图，`goto` 抛错也有证据）

截图与判定（v0.9.16 / #176 A）：通过用例在全部断言通过后多一张 `shot(..., 101, "断言后：全部断言通过")`（`try` 内、断言后）；报告把 `99` 标「断言前」、`101` 标「断言后」、`100` 仍是「第 100 步 · 失败」；旧 run（无 101）照常渲染、`report --check` **不要求**通过用例必须有 101（不新增闸门）；旧生成物重跑 `aatpy gen` 即得 101（不用改 plan / 不用重新 lock）。证据按 `shotIndex` 顺序（执行序）渲染，不按文件名字典序。

## 自由度地图

| 环节 | 模型自由度 | 理由 |
|---|---|---|
| 选范围 | 高 | 业务判断，脚本无从下手 |
| 探查深度 | 中 | 判据客观：只看事实卡能不能写出 locator |
| 用例设计 | 高 | 核心价值，但受 `plan lint` 结构约束 |
| locator | **零** | 只能引用 `anchors[].id` |
| 用例代码结构 | **零** | 生成器渲染 |
| 断言 matcher | 低 | 由 `assert.type` 词表决定 |
| 失败定性 | 中 | 规则给候选，人做修正，两者都留痕 |
| 报告措辞 | 中高 | 允许但受 `--check` 约束 |

## 四个硬停点

遇到这四种情况，模型必须停下并把原文转述给人，**不许自己想办法**：

1. `doctor` / `run` / `recon` / `do` / `login` 退出码 3：环境缺件（缺 Node/`@playwright/test`/pytest 栈/浏览器/CLI、站点连不上、会话没有打开的页、schemaVersion 过新）
2. `login` 退出码 4（`human.captcha-required` / `human.login-timeout`）：读验证码图片 / 在窗口里完成登录后按 `fix` 重跑（同 `--session`）
3. `plan fill` 补不上的锚点：`.aat/questions/questions.json` 里有 `anchor-missing` / `anchor-ambiguous` / `assert-anchor`，附标注图，回一个编号
4. `report --check` 不通过，或 `plan lint` 同类违规两次不过

> 说明：`plan` 的“人确认”是唯一必须人过的关（另算，不属 4 类硬停）；`triage` 未定性同样停下问人，最终由 `report --check` 拦截。

硬停的输出格式固定（便于人一眼看懂）：

```
停在：[阶段] / [命令]
原因：[stderr 的最后一行]
需要你做：[一句可执行的话]
我不想动的东西：[例如"不装依赖""不改 .aat/config.json 的账号"]
```

> 最后核对：v0.10.2 · 2026-12-26 · 对应 aatpy 22 命令 / 1132 测试
