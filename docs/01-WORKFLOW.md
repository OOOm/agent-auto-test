# 01 · 工作流

八个阶段（外加阶段 0 建目录）。每阶段固定五件事：**模型决策什么、跑哪条命令、产出什么文件、日志记什么、失败从哪退回**。
模型不执行副作用动作，只产出决策再调命令；命令不判断对错，只判断"格式与完整性"。

```
阶段 0     1        2(可选)   3       4              5          6      7       8
session → doctor → ingest → recon → plan           → gen+verify → run → triage → report
  │         │        │        │      draft/fill/lint/lock  │        │      │        │
建会话目录  环境体检  Excel/Word 事实卡  人确认的清单          pytest用例 结果  定性   交付物+闸门
           (硬停)             (硬停)    (人确认)                     (硬停) (硬停)
```

`pipeline` 一条命令覆盖阶段 5→8：`gen → verify → run → [triage] → report --html`，任何一步非 0 就停在那一步。

## 阶段 0 · 建目录（准备）

| 项 | 内容 |
|---|---|
| 模型决策 | 无。决定的是"要不要开新会话"——多任务并行时各开一个 |
| 命令 | `aatpy session new --name <任务>`（或单任务 `aatpy init --dir <目录>`） |
| 产物 | 目标目录 + 模板文件（`pytest.ini`、`conftest.py`、`tests/test_example.py`、`support/evidence.py`、`.aat/config.json`、`plan.example.json`、`scope.example.json`、`.gitignore`）；`session` 额外写 `.aat/session.json` |
| 日志 | 一条 `command.start` + 一条 `command.end`（不记写入文件清单） |
| 失败退回 | 目录已存在 → `content.session-exists`；目标已有 `pytest.ini` → `content.already-initialized`（加 `--force` 覆盖） |

会话目录名是 `<YYYYMMDD-HHMMSS>-<任务名>`，详见 [`docs/10-PARALLEL.md`](10-PARALLEL.md)。

## 阶段 1 · 环境体检

| 项 | 内容 |
|---|---|
| 模型决策 | 无。环境不合格就停 |
| 命令 | `aatpy doctor` |
| 产物 | 无（只读） |
| 日志 | 只记命令本身；探针结果不进日志 |
| 失败退回 | 有阻塞项 → **exit 3 硬停**，把 `doctor` 原文转述给人 |

5 个探针（`aatpy/cli/commands/doctor.py`）：

| 探针 | 阻塞？ | 看什么 |
|---|---|---|
| `python` | 是 | ≥ 3.10 |
| `playwright` | 是 | 能 `import playwright` 且能 `from playwright.sync_api import sync_playwright` |
| `browser` | 是 | 系统 Chrome（macOS 路径 / Linux 命令）→ 退到 Edge |
| `pytest` | 否 | 装了没（`run` 需要它） |
| `target` | 否 | 配了 `baseUrl` 才探连通性；401/403/500 都算可达 |

> ⚠️ **坏 `.aat/config.json` 会让所有命令硬失败**（`content.config-bad`，exit 1，含 `version` / `log`）：配置在建日志之前读，读失败就没有日志可查。修好 JSON 或删掉它再用默认值。

## 阶段 2 · 导入已有资产（可选，有 Excel/Word 时）

| 项 | 内容 |
|---|---|
| 模型决策 | 只看 `--probe` 结果确认列没认错；认错了让人补同义词，**不许手改 cases.json** |
| 命令 | `aatpy ingest --source <目录> --probe` → 确认 → `aatpy ingest --source <目录>` |
| 产物 | `.aat/sources/cases.json`、`manual.json`、`index.json` |
| 日志 | 每个落盘文件一条 `file.write`（path/bytes/sha256）——这是目前唯一会写 `file.write` 的命令 |
| 失败退回 | 一条用例都没解析出来 → `content.no-cases`（exit 1，带三步 `fix`；此时三份 JSON 已写出，`cases.json` 里 0 条）；输入源读不出来 → `content.source-bad`；`.xls`/`.doc` 记入 `skipped` 但不报错 |

解析规则与限制见 [`docs/07-INPUTS.md`](07-INPUTS.md)。

## 阶段 3 · 探查页面，产出事实卡

| 项 | 内容 |
|---|---|
| 模型决策 | 探哪些页面、页面名（`--name`）怎么取；探完觉得锚点不够就再探 |
| 命令 | `aatpy recon --url <url> [--name <page>] [--headed]` |
| 产物 | `.aat/facts/<page>.json`（锚点 + 截图路径）、`.aat/facts/<page>.png` |
| 日志 | 只记命令本身（锚点明细不在日志里） |
| 失败退回 | 没装 playwright → `env.playwright-missing`（exit 3）；打不开浏览器 → `env.browser-launch`（exit 3）；**需要登录的页面探不了**（不带登录态） |

事实卡的锚点 id 是 `anchor-<page>-<n>`，`locator` 形如 `getByRole('button', { name: '查询' })`。
**后续 `plan` 只能引用 `anchor.id`，不能自己写 locator**——这是杜绝"猜选择器"的结构性手段。

## 阶段 4 · 设计清单（唯一必须人确认的关）

| 项 | 内容 |
|---|---|
| 模型决策 | 测什么：场景、步骤、期望、优先级、覆盖类别；哪些不测并写进 `notCovered` |
| 命令 | 有 Excel：`aatpy plan draft` → 补 → `aatpy plan fill`；然后 `aatpy plan lint` → 改 → `aatpy plan lock` |
| 产物 | `plan.draft.json`（草稿）、`plan.json`（清单，进版本库）、`.aat/plan.lock.json`（冻结 hash）、`.aat/questions/questions.json` + `<CASE>-NN.png`（问人清单） |
| 日志 | 只记命令本身；`lock` 的 hash 落在 `.aat/plan.lock.json`，不在日志里 |
| 失败退回 | lint 违规 → 改 plan；同类违规两次不过 → 停下来问人；`plan lock` 报 `content.scope-missing` → 先补一条 `scope` 决策 |

`plan lint` 的硬规则（`aatpy/core/plan.py`，脚本判、不靠自觉）：

- 用例 id 必须 `^CASE-\d+$`；`priority` ∈ `P0–P3`；`steps[].action` ∈ `goto|fill|click|select|check|press|upload|waitForResponse|hover`
- 断言必须有 `type`，且 `type` ∈ `text|visible|count|rowCount|url|value|custom`
- `text/count/rowCount/value/visible/custom` 必须有 `anchorId`；`text/count/rowCount/value` 必须有 `expected`；`url` 必须有 `pattern`（或 `expected`）
- `custom` 必须有非空 `snippet`，且 `needsHumanReview: true`
- `api`/`poll` **显式拒绝**（`assert.unsupported`）：词表外，lint 放行只会让 gen 生成必红的占位代码
- 覆盖类别（`render|search|paging|boundary|validation|permission|flow`）每类要么有用例，要么写进 `notCovered`
- `P0` 数量 ≤ `guards.maxP0`（默认 8）
- 带 `draft: true` 的用例一律拦（草稿不能冻结）

`plan lock` 之前必须已落一条 `scope` 决策——记的就是开工 6 问（见 [`docs/09-USAGE.md`](09-USAGE.md)）。

## 阶段 5 · 生成用例

| 项 | 内容 |
|---|---|
| 模型决策 | 无（不创作）。只决定是否接受 `gen` 的产物 |
| 命令 | `aatpy gen` → `aatpy verify`（`gen --dry-run` 只看清单不写盘） |
| 产物 | `tests/test_<slug>.py`、`support/evidence.py`、`support/pages/<slug>.py`、`.aat/gen.json`（path + sha256 清单） |
| 日志 | 只记命令本身（写入清单在 `.aat/gen.json`） |
| 失败退回 | `content.plan-missing` / `content.facts-missing` / `content.plan-changed`（改过 plan 没重新 lock）/ `content.assert-unsupported` / `content.not-generated`（verify 没有清单）→ 回阶段 3/4/5，**不许直接手改生成物** |

`gen` 已生成的用例打 `@pytest.mark.smoke` 的条件是 plan 的 `tags` 里含 `@smoke`。`run --smoke` 传的是 `-m smoke`：**没打标签的用例在冒烟里一条都不会跑**（那时 `run` 会以 `content.run-failed` 退出，不会假装成功）。

`verify` 查五类问题：生成物不见了（`gen.missing`）、被手改（`gen.hand-edited`）、出现禁用写法（`spec.forbidden`：`wait_for_timeout` / `networkidle` / `.catch(`，以及 `.aat/config.json` 的 `guards.forbidPatterns`）、`tests/` 下没有 `expect(`（`spec.no-assert`）、`custom` 断言没写 `snippet`（`spec.custom-snippet`）。

`verify` **不会在空工程上放行**：没有 / 空的 / 坏掉的 `.aat/gen.json` → `content.not-generated`（exit 1）。

## 阶段 6 · 执行

| 项 | 内容 |
|---|---|
| 模型决策 | 跑全量还是冒烟（`--smoke`）；红了以后要不要重跑（重跑必须记理由） |
| 命令 | `aatpy run` / `aatpy run --smoke`（或整条 `aatpy pipeline`）；`--run` 只接受字符串 run-id |
| 产物 | `.aat/runs/<run-id>/results.json`、`raw/report.json`（pytest 原生报告）、`shots/`、`events/`、`test-results/`（trace） |
| 日志 | 只记命令本身（run-id 在产物路径里，`log list` 也能看到） |
| 失败退回 | exit 3 → 硬停（`env.site-unreachable` / `env.tests-missing` / `env.run-report-missing`）；exit 1 → 进阶段 7 |

`run` 的三条硬检查（`aatpy/cli/commands/run.py`）：

1. 配了 `baseUrl` 先探活：连不上直接 `env.site-unreachable`（exit 3），**一轮都不跑**
2. pytest 退出码不是 0/1（2 中断 / 3 内部错 / 4 用法 / 5 没收集到用例）→ `content.run-failed`（exit 1）
3. 退出码 0/1 但收集到 0 条用例 → 同样 `content.run-failed`，**空跑不算成功**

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

规则只给候选与置信度，最终定性由人 `decide`。`decide --kind triage` 必须带 `evidence[]`（项目内相对路径且文件真实存在），否则 `usage.evidence-required`。

## 阶段 8 · 交付

| 项 | 内容 |
|---|---|
| 模型决策 | 写"这一轮没测什么"、风险提示、下一步 |
| 命令 | `aatpy report` → `aatpy report --html --check` |
| 产物 | `test-report/summary.md`、`test-report/report.html`（加 `--html`）、`test-report/evidence/{shots,events,traces}/` |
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
9. 失败用例没有截图（**不看** `evidence.enabled`，关掉采集也不能把失败洗成通过）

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

## 三个硬停点

遇到这三种情况，模型必须停下并把原文转述给人，**不许自己想办法**：

1. `doctor` / `run` / `recon` 退出码 3：环境缺件（没 playwright、没 pytest、没浏览器、站点连不上、schemaVersion 过新）
2. `plan fill` 补不上的锚点：`.aat/questions/questions.json` 里有 `anchor-missing` / `anchor-ambiguous` / `assert-anchor`，附标注图，回一个编号
3. `report --check` 不通过，或 `plan lint` 同类违规两次不过

硬停的输出格式固定（便于人一眼看懂）：

```
停在：[阶段] / [命令]
原因：[stderr 的最后一行]
需要你做：[一句可执行的话]
我不想动的东西：[例如"不装依赖""不改 .aat/config.json 的账号"]
```

> 最后核对：v0.3.6 · 2026-12-14 · 对应 aatpy 17 命令 / 251 测试
