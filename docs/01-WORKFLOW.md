# 01 · 工作流

八个阶段，每阶段固定四件事：**模型决策什么、跑哪条命令、产出什么文件、日志记什么**。
模型不执行任何副作用动作；它只产出决策，然后调命令。命令不判断对错，只判断"格式和完整性"。

```
ingest ─→ doctor ─→ recon ─→ plan ─→ gen ─→ run ─→ triage ─→ report
  │         │        │        │       │      │       │          │
Excel/Word 环境    事实卡   用例清单  用例    结果    归因       交付物
 → 结构化  (硬停)           (人确认)         (硬停)  (硬停)
```

第一段 `ingest` 只在 SVN 里已有用例表/操作手册时才有；新项目直接从 `doctor` 开始。

## 阶段 -1 · 导入已有资产（有 SVN 资产时）

| 项 | 内容 |
|---|---|
| 模型决策 | 无。这一步是纯抽取，模型只负责"看一眼 probe 结果确认列没认错" |
| 命令 | `aat ingest --source <目录> --probe --json` → 确认 → `aat ingest --source <目录> --json` |
| 产物 | `.aat/sources/cases.json`（用例池）、`manual.json`（手册结构）、`index.json`（输入清单 + sha256） |
| 日志 | 每个输入文件的 path/sha256/mtime、解析计数、全部警告 |
| 失败退回 | 出现 `header.unmatched` 且关键列（标题/步骤/预期）没认到 → 让人补同义词后重跑，**不许手工改 cases.json** |

先 `--probe` 后 `ingest`：列名认错会让后面所有用例错位。细节见 `07-INPUTS.md`。

## 阶段 0 · 环境与范围

| 项 | 内容 |
|---|---|
| 模型决策 | 目标范围：哪些页面/流程、什么算过、能否写数据。产出 `scope` 决策 |
| 命令 | `aat doctor --json` → `aat decide --kind scope --file scope.json` |
| 产物 | `.aat/decisions/scope-<id>.json`、`.aat/facts/env.json` |
| 日志 | `doctor` 的探测结果全文（node/浏览器/便携包/账号/网络各一条 probe） |
| 失败退回 | doctor 非 0 → **硬停**，把缺什么原样告诉人，不要自己装依赖 |

`doctor` 会逐项探测并给出可执行的处置建议（例如"检测到 msedge 可用、chrome 不可用，把 `E2E_CHANNEL` 改成 msedge"）。模型只负责转述和确认，不负责修环境。

## 阶段 1 · 探查，产出事实卡

| 项 | 内容 |
|---|---|
| 模型决策 | 选哪些页面探、探到什么程度算够（合格判据：只看事实卡能写 80% locator） |
| 命令 | `aat recon --url <url> --pages pages.json --json`（内部按 adapter 调 playwright-cli） |
| 产物 | `.aat/facts/<page>.json`：`url/title/anchors[]/unstable[]/async[]/texts[]/requests[]` |
| 日志 | 每条 CLI 动作一行：命令、耗时、快照文件名、生成的 locator 表达式 |
| 失败退回 | 需要登录/扫码 → 退出码 4，输出"请人工登录后运行 `aat recon --resume`" |

`anchors[]` 里每条都有 `id`、`locator`（由 `generate-locator` 产生）、`role`、`name`、`source`（截图/快照文件名）。**后续 plan 只能引用 `anchors[].id`，不能自己写 locator**——这是杜绝"猜选择器"的结构性手段。

## 阶段 2 · 设计清单（唯一必须人确认的一关）

| 项 | 内容 |
|---|---|
| 模型决策 | 测什么：场景、前置、步骤、期望、优先级、覆盖类别 |
| 命令 | `aat plan lint --json` → 模型修 → `aat plan lint` 直到 0 → `aat plan lock` |
| 产物 | `plan.json`（人可读，字段见 `03-DATA-MODEL.md`） |
| 日志 | 每次 lint 的违规清单；`lock` 时记 plan 的 sha256（后续变异即可发现） |
| 失败退回 | lint 连续 2 次同类违规 → 停下来问人，说明是清单本身没想清 |

`plan lint` 的硬规则（脚本判，不靠模型自觉）：

- 每条用例必须有**非空期望**，且期望类型属于固定词表（`text|url|count|value|visible|rowCount|api|poll`）
- 每条用例的 locator 必须引用 `facts` 里存在的 `anchor.id`
- 每个用例必须有 `priority`，且 `P0` 数量 ≤ 8（冒烟集上限）
- 覆盖类别（`render|search|paging|boundary|validation|permission|flow`）每类要么有用例、要么在 `notCovered` 里写明原因
- `assert.type=custom` 的用例标 `needsHumanReview: true`

## 阶段 3 · 生成用例

| 项 | 内容 |
|---|---|
| 模型决策 | 无（此阶段不创作）。只决定是否接受 `gen` 的产物 |
| 命令 | `aat gen --json` → `aat verify --json` |
| 产物 | `tests/<feature>.spec.ts`、`tests/auth.setup.ts`、`support/pages/*.ts` |
| 日志 | 写入的每个文件路径 + 内容 sha256 + 模板版本 |
| 失败退回 | `verify` 报违规 → 回到阶段 2 改 plan，**不许直接手改 spec**（手改会与 plan 脱钩，下次 `gen` 覆盖掉） |

`gen` 从模板渲染：locator 直接用 `facts` 里的表达式，断言按 `assert.type` 选 matcher。规格文本与代码结构由脚本保证一致，模型没有发挥空间——这正是要的。

需要"词表外的复杂断言"时走 `assert.type=custom` + `needsHumanReview`，由人写，写完在 plan 里登记，`gen` 使用 `custom` 里的代码片段。**自由度只在这一个口子上，且有标记。**

## 阶段 4 · 执行

| 项 | 内容 |
|---|---|
| 模型决策 | 跑全量还是冒烟；是否重跑（仅抖动排查时，≤ 3 次且必须记理由） |
| 命令 | `aat run --json`（全量）｜ `aat run --smoke --json`｜ `aat run --case <id> --repeat 3 --json` |
| 产物 | `.aat/runs/<run-id>/results.json`（归一化后的统一结构）、`test-report/`（runner 原生产物） |
| 日志 | 启动参数、退出码、耗时、用例数、trace 目录、环境指纹（node/分支/commit/基地址 hash） |
| 失败退回 | 退出码 3 → 硬停；退出码 1 → 进阶段 5 |

**日志里的环境指纹是归因的一半**：同一个 `run-id` 能回答"这次跑的是哪个 commit、哪个环境、哪台机器"。

## 阶段 5 · 归因（第二次人可介入的机会）

| 项 | 内容 |
|---|---|
| 模型决策 | 对每条失败定性：`A 用例/锚点问题` / `B 产品缺陷` / `C 环境问题` / `未定性`（词表以 `core/triage.py` 为准） |
| 命令 | `aat triage --json` → 模型逐条 `aat decide --kind triage` → `aat triage --apply --json` |
| 产物 | `.aat/triage.json`：每条失败带 `class`/`evidence[]`/`rationale`/`action` |
| 日志 | 规则初判（`core/triage` 的规则命中情况）+ 模型最终定性 + 两者是否一致 |
| 失败退回 | 无法定性 → 写 `未定性` + 三件证据，**并停下来问人**；不许猜 |

规则初判先跑（不看 trace 就能判的那部分：`net::ERR_` / 429 / 502 → C；`strict mode violation` / `locator not found` 且手工可过 → A；接口返回业务错误码 → B）。模型看 trace **只做修正**，不做从零判断——这是把弱模型的判断负担压到最小。

## 阶段 6 · 交付

| 项 | 内容 |
|---|---|
| 模型决策 | 写"这一轮没测什么"、风险提示、建议下一步 |
| 命令 | `aat report --json` → `aat report --check --json` |
| 产物 | `test-report/summary.md`、`test-report/index.html`（runner 原生）、`.aat/runs/<id>/report.json` |
| 日志 | 报告渲染输入（run-id + triage 版本 + 未测清单 hash） |
| 失败退回 | `report --check` 若 `notCovered` 为空、或失败项无定性 → 退出码 1，回去补 |

`report --check` 是最后一道闸：**没写"没测什么"的报告不许出**。这条最容易被执行层自动化，也最容易被模型偷懒，所以做成命令。

## 自由度地图

| 环节 | 模型自由度 | 理由 |
|---|---|---|
| 选范围 | 高 | 业务判断，脚本无从下手 |
| 探查深度 | 中 | 判据是客观的（80% locator 可写），由 `recon` 输出 completeness 分 |
| 用例设计 | 高 | 核心价值所在，但受 `plan lint` 结构约束 |
| locator | **零** | 只能引用 `anchors[].id` |
| 用例代码结构 | **零** | 模板渲染 |
| 断言 matcher | 低 | 由 `assert.type` 词表决定 |
| 失败定性 | 中 | 规则给候选，模型做修正，两者都留痕 |
| 报告措辞 | 中高 | 允许但受 `--check` 约束 |

## 三个硬停点

遇到这三种情况，模型必须停下并把原文转述给人，**不许自己想办法**：

1. `doctor` 退出码 3：环境缺件（装 Node、开内网源、该路径、找 IT）
2. `run` 需要人工介入（扫码、审批人、权限申请）：退出码 4
3. 归因两条以上 `未定性`，或 `plan lint` 同类违规两次不过

硬停的输出格式固定（便于人一眼看懂）：

```
停在：[阶段] / [命令]
原因：[命令原文的最后一行]
需要你做：[一句可执行的话]
我不想动的东西：[例如"不装依赖""不改 .env 的账号"]
```
