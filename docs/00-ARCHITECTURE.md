# 00 · 架构

## 一句话

**模型只做决策，命令只做执行。** 决策落成带理由的记录（`.aat/decisions/*.json`），执行落成带输入与退出码的日志（`.aat/logs/*.jsonl`），两者都要能被人回头审计。

## 为什么这么分

AI 做自动化测试翻车，几乎不是"不会写 Playwright 代码"，而是三类判断失控：

1. **该测什么**被实现牵着走（测了按钮能点，没测金额对不对）
2. **红了是谁的问题**判错方向（把产品 bug 改成用例问题）
3. **过程不可复现**（说不清它到底跑过什么、改过什么、依据是哪张截图）

第 1、2 类是决策，第 3 类是审计。所以：

- 决策 → 收敛成**结构化文件 + 理由 + 证据引用**，由 `decide` 落盘，可回放
- 执行 → 收敛成**幂等命令**，输入输出都是 JSON，模型不负责"怎么执行"，只负责"执行哪个"
- 散文式步骤 → 尽量下沉到命令；文档只保留"什么情况下选哪个命令"

验收标准：**把 [`docs/09-USAGE.md`](09-USAGE.md) 交给一个只会填表单的模型，流程也能跑完，且日志能还原每一步。**

## 五层实际结构

图：[`assets/arch-layers.svg`](assets/arch-layers.svg)（分层）、[`assets/arch-flow.svg`](assets/arch-flow.svg)（一条命令的数据流）、[`assets/arch-stages.svg`](assets/arch-stages.svg)（流水线）。
三张图由 `python3 tools/render_arch.py` 生成，与 [`docs/archive/08-IMPLEMENTATION.md`](archive/08-IMPLEMENTATION.md) 同源。
> 架构图基线：2026-12-23（v0.9.19 / 22 命令 / 1126 测试 / 28 个测试文件）；当前仓库状态 v0.10.2 / 22 命令 / 1104 测试 / 30 个测试文件；由 `tools/render_arch.py` 生成，与 `docs/archive/08-IMPLEMENTATION.md` 同源（G5 关闭，见 [`docs/06-ROADMAP.md`](06-ROADMAP.md) 与 [`CHANGELOG.md`](../CHANGELOG.md)）；阶段顺序与 [`docs/01-WORKFLOW.md`](01-WORKFLOW.md) 一致（阶段 0 建目录 → 八阶段 + 可选 login 2.5 位于 ingest 与 recon 之间）。

```
┌──────────────────────────────────────────────────────────────┐
│ 1. cli      aatpy/__main__.py · aatpy/cli/                    │
│             main.py 解析/分发/收口退出码 · args.py 解析 argv     │
│             registry.py 22 个命令表 · commands/ 一命令一文件     │
├──────────────────────────────────────────────────────────────┤
│ 2. core     aatpy/core/                                       │
│             plan · vocab · gen · gen_node · verify · runner   │
│             node_runner · triage · report · setup_refs        │
│             anchors · fill · draft · match · decide · audit   │
│             browser_session · clidriver · config · paths      │
│             errors · net · annotate · redact                  │
│             （输入侧：aatpy/ingest/ 解析 xlsx/docx）            │
├──────────────────────────────────────────────────────────────┤
│ 3. templates aatpy/templates/evidence.py · evidence.ts        │
│             gen 原样拷进项目的证据层（PII/凭据脱敏在写盘前）      │
├──────────────────────────────────────────────────────────────┤
│ 4. scaffold  aatpy/cli/commands/init.py 内联模板               │
│             + 仓库根 scaffold/（可跑的 demo 工程，验收用）        │
├──────────────────────────────────────────────────────────────┤
│ 5. tests-py  tests-py/test_*.py                               │
│             1104 项 unittest，离线可跑，不需要浏览器/Node          │
└──────────────────────────────────────────────────────────────┘
```

依赖方向：

- `cli` → `core` → （`errors` / `paths` / `config` / `browser_session` / `audit`）
- `cli/commands` → `core`、`aatpy/ingest`、`aatpy/templates`
- `core` → `core`（同层），**不再反向 import `cli`**
- `tests-py` 只测 `aatpy/`，不碰网络与浏览器

## 当前真实边界（重要）

设计意图里 `core` 应该"不认识浏览器、不碰子进程"。**当前实现没做到**，如实记录如下（改它要动代码，不在文档范围内）：

| 越界点 | 位置 | 做了什么 |
|---|---|---|
| 浏览器 | `aatpy/core/annotate.py:58,67` | `from playwright.sync_api import sync_playwright` + `chromium.launch(...)`，把候选锚点画成标注图（`plan fill` 用） |
| 浏览器 | `aatpy/core/clidriver.py`、`aatpy/cli/commands/recon.py` | `subprocess.run([...@playwright/cli...])` 驱动命名浏览器会话；`recon` 的 pytest 驱动直接 import playwright，并用 `new_context(storage_state)` + `add_init_script` 注入 auth-state（sessionStorage parity） |
| 网络 | `aatpy/core/net.py:6-8` | `socket` + `urllib.request` 做站点连通性探测（`doctor` / `run` 的前置检查） |
| 子进程 | `aatpy/cli/commands/run.py`、`aatpy/core/node_runner.py`、`aatpy/cli/commands/doctor.py` | 分别启动 pytest / `@playwright/test` / 探针子进程——属于编排/探测职责 |
| 未用 import | `aatpy/core/runner.py:8` | `import subprocess` 但没调用（死代码） |
| 生成文本 | `aatpy/core/gen.py` / `gen_node.py` | 分别生成 pytest（`from playwright.sync_api import expect`）与 `@playwright/test` TS 代码——`core` 知道两种目标栈的**文本形态** |

结论：**当前有两条已实现的执行路径（pytest / Node）与两种浏览器驱动（CLI / pytest）**，但仍是按配置分支的实现，不是可插拔的 `adapters/`；仓库里没有 `adapters/`、没有 `schemas/`、没有 JSON Schema 文件。换栈要改的文件清单见 [`docs/archive/05-ADAPTERS.md`](archive/05-ADAPTERS.md)。

## 核心原则

| # | 原则 | 落到哪 |
|---|---|---|
| 1 | 决策可回放 | `.aat/decisions/<kind>-<case>-<hash4>.json`，带 `rationale`（≥20 字）与 `inputsHash` |
| 2 | 清单先冻结 | `plan lock` 写 `.aat/plan.lock.json`（`sha256:` + plan 的 JS 等价序列化），`gen` 不一致就拒 |
| 3 | 锚点制 | 用例只能引用 `facts` 里的 `anchor-<page>-<n>`；`gen` 把锚点渲染成 Playwright 表达式 |
| 4 | 命令幂等 | 同输入重跑产物相同、日志多一条；`gen` 有 `--force` 才覆盖被手改的文件 |
| 5 | 机器契约优先 | 每个命令 `--json` 输出稳定结构；人读文本只是渲染 |
| 6 | 没有暗箱 | 写文件的命令只有 `init` / `session` / `gen` / `ingest` / `decide` / `plan lock` / `plan fill` / `triage --apply` / `report` / `login` / `do` / `recon` / `run` |
| 7 | 失败即退出码 | 不靠解析文案判成败；`code` 前缀决定退出码（见下） |

## 失败模型

退出码即语义，脚本与模型都不许靠读文案：

| 码 | 含义 | 典型场景 | 模型该做什么 |
|---|---|---|---|
| 0 | 成功 | —— | 继续下一步 |
| 1 | 内容不达标 | 用例失败、lint 违规、`report --check` 不过、配置/事实卡/清单读不出来、未预期异常（`internal.*`） | 进归因/修补流程 |
| 2 | 用法错误 | 缺参数、未知命令/子命令、决策字段不合法 | 修正命令，不要重试同一句 |
| 3 | 环境不满足 | 没有浏览器驱动/依赖、没有 Chrome、站点连不上、`schemaVersion` 过新、会话没有打开页 | **停下来问人**，不要自己装东西 |
| 4 | 需人工介入 | `login` 待验证码（`human.captcha-required`）或登录超时（`human.login-timeout`） | 读验证码 / 在窗口里完成登录后按 `fix` 重跑 |

退出码 3 是环境硬停（停下来问人），退出码 4 需人工介入（`login` 验证码/超时）；完整 4 类硬停见 [`docs/01-WORKFLOW.md`](01-WORKFLOW.md)。**弱模型最危险的行为就是在环境缺件时自己发明绕过方案**，所以 [`docs/09-USAGE.md`](09-USAGE.md) 明写"停下来问人"。

`code` 前缀 → 退出码的唯一映射在 `aatpy/core/errors.py`：

```json
{ "error": { "code": "env.browser-not-open", "message": "会话 login 没有打开的页面，无法续跑或保存登录态",
             "fix": "先 aatpy login --url <登录页> --session login 重新开始，或 aatpy do attach --url <url> --session login" } }
```

`fix` 必须是**一句可执行的话**（"把 `.aat/config.json` 的 `browser.channel` 改成 `msedge`"），不许写"请检查环境"。

## 三条缝（保持"能换"的部分）

现在是单栈，但下面三处是刻意收窄的，换栈时只动它们：

| 缝 | 落点 | 换栈时要改 |
|---|---|---|
| 执行器 | `aatpy/core/runner.py`（pytest）与 `aatpy/core/node_runner.py`（Node） | 拼命令、解析报告、环境指纹；`run.py` 按 `runner.kind` 分派 |
| 生成器 | `aatpy/core/gen.py`（pytest）与 `aatpy/core/gen_node.py`（TS） | 目标栈的代码文本；词表在 `aatpy/core/vocab.py` |
| 浏览器驱动 | `aatpy/core/clidriver.py`（`@playwright/cli`）与 `aatpy/cli/commands/recon.py` 的 pytest 分支 | 会话/弹窗/登录态注入（两驱动共享 auth-state 校验；pytest 恢复 cookies/localStorage/sessionStorage） |
| 证据 | `aatpy/templates/evidence.py` / `evidence.ts` + `aatpy/cli/commands/run.py` 的 `_evidence` | 采集与归一 |

详细清单（含真实文件路径与函数名）见 [`docs/archive/05-ADAPTERS.md`](archive/05-ADAPTERS.md)。

## 与 agent 的关系

- [`docs/09-USAGE.md`](09-USAGE.md) 是**提示层**：何时调哪个命令、读哪个字段、什么条件必须停
- `aatpy/` 是**能力层**：所有确定性动作
- `aatpy/templates/` 是**工件层**：拷进项目后归项目所有，不再受工具升级影响（升级要重跑 `gen`）
- `scaffold/` 是**验收层**：可跑的样例工程，用来证明工具本身没坏

## 非目标

- 不做用例管理系统（不建库、不做 Web 界面、不做权限）
- 不做 CI 平台，只输出 CI 能吃的产物（markdown / html / 退出码）
- 不做"全自动从需求生成全部用例"——模型必须停在"设计清单"这一关交人确认
- 不追求跨浏览器矩阵（公司场景只要本机 Chrome/Edge；要矩阵时改 `browser.channel` 与 `runner.py`）

## 关键取舍

**为什么决策要落盘而不是只在对话里。** 对话是最不可审计的存储：换一轮上下文就没了。落成 `.aat/decisions/*.json` 后，三个问题才有答案——这条用例是谁决定加的、为什么跳过的、当时看的哪份证据。

**为什么命令必须幂等。** 弱模型的典型补救动作是"再跑一遍"。幂等是不让它把环境搞脏的最后一道防线。

**为什么 `--json` 是主契约、表格是渲染。** 模型的输出要能被下一个命令直接吃；人看表格。两者同源才不会出现"报告说成功、日志说不成功"。

**为什么规则只做候选。** 规则会变（今天要求断言金额，明天要求断言审批流），写在 `aatpy/core/triage.py` 的 `RULES` 里改一次就生效；但最终定性仍由 `decide` 记录人的判断——命令提供证据，人给结论，日志留痕。

> 最后核对：v0.10.2 · 2026-12-26 · 对应 aatpy 22 命令 / 1104 测试
