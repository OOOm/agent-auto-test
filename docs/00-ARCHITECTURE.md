# 00 · 架构

## 一句话

**模型只做决策，命令只做执行。** 决策落成带理由的记录，执行落成带输入的日志，两者都要能被人回头审计。

## 为什么这么分

AI 做自动化测试翻车，几乎从不是"不会写 Playwright 代码"，而是三类判断失控：

1. **该测什么**被实现牵着走（测了按钮能点，没测金额对不对）
2. **红了是谁的问题**判错方向（把产品 bug 改成用例问题）
3. **过程不可复现**（说不清它到底跑过什么、改过什么、依据是哪张截图）

第 1、2 类是决策，第 3 类是审计。所以：

- 决策 → 收敛成**结构化文件 + 理由 + 证据引用**，由 `aat decide` 落盘，可回放。
- 执行 → 收敛成**幂等命令**，输入输出都是 JSON，模型不负责"怎么执行"，只负责"执行哪个"。
- 一切散文式步骤 → 尽量下沉到脚本；文档里只保留"什么情况下选哪个命令"。

一句话验收标准：**把 `docs/09-USAGE.md` 交给一个只会填表单的模型，流程也能跑完，且日志能还原每一步。**

## 核心原则

| # | 原则 | 具体做法 |
|---|---|---|
| 1 | 单向依赖 | `cli` → `core` → `schemas`；`adapters` 被 `core` 通过接口调用，永不反向依赖 |
| 2 | 决策可回放 | 每条决策写 `.aat/decisions.jsonl`，含 `inputs` 的 hash，重跑能对上是同一份输入 |
| 3 | 命令幂等 | 同一命令同样输入跑两次，产物相同、日志多一条、不产生脏数据 |
| 4 | 机器契约优先 | 每个命令 `--json` 输出稳定结构，`schemaVersion` 显式；人读的表格是渲染层 |
| 5 | 没有暗箱 | 命令不许"顺手改测试代码"，除非命令语义就是写文件（`init` / `gen`），且写入的文件清单进日志 |
| 6 | 换栈只换 adapter | 测试执行器、浏览器驱动、报告格式各是一个可替换 adapter，`core` 不认识 Playwright |
| 7 | 失败即退出码 | 不靠解析文案判断成败，用退出码（见下） |

## 分层

> 图：`docs/assets/arch-layers.svg`（分层）、`arch-flow.svg`（一条命令的数据流）、`arch-stages.svg`（八个阶段）。
> 三者由 `python tools/render_arch.py` 生成，与 `docs/08-IMPLEMENTATION.md` 同源。

```
┌─────────────────────────────────────────────┐
│  cli/        参数解析 · 子命令注册 · 渲染输出   │  只做 I/O 适配，不含判断
├─────────────────────────────────────────────┤
│  core/       领域模型 · 判定规则 · 编排        │  纯函数为主，可单测
│   ├─ sources    导入的用例池与手册（ingest）   │
│   ├─ facts      页面事实（recon 产物）        │
│   ├─ plan       用例清单（模型决策产物）        │
│   ├─ run        执行结果（归一化）             │
│   ├─ triage     归因候选 + 规则初判            │
│   ├─ decide     决策记录 · 理由 · 证据引用     │
│   └─ audit      日志 · run-id · 截断           │
├─────────────────────────────────────────────┤
│  adapters/   ← 唯一与外部技术栈接触的地方        │
│   ├─ browser    @playwright/cli │ mcp │ cdp   │
│   ├─ runner     playwright-test │ pytest │ cypress │
│   └─ report     markdown │ html │ junit       │
├─────────────────────────────────────────────┤
│  schemas/   JSON Schema（跨语言契约，真相来源）  │
└─────────────────────────────────────────────┘
```

依赖方向只有向下。`core` 里出现 `import { chromium } from 'playwright'` 就是违规——那说明有东西该进 adapter。

## 目录树（实现目标）

```
agent-auto-test/                       ← skill 本体（装到 ~/.codebuddy/skills/）
├── docs/09-USAGE.md                 ← 薄壳：只写"什么情况下调哪个命令"
├── references/                      ← 运行时知识（清单/规约/归因/公司环境）
│   ├── test-design-checklist.md
│   ├── playwright-conventions.md
│   ├── failure-triage.md
│   ├── （归因规则见 docs/03 与代码）
│   ├── company-env.md
│   ├── troubleshooting.md
│   └── vendor/playwright-cli/        ← 微软官方原文（Apache-2.0）
├── bin/aat.mjs                      ← 入口（node bin/aat.mjs <cmd>）
├── src/
│   ├── cli/            commands/{doctor,init,recon,ingest,decide,plan,gen,run,triage,report,verify,log}.mjs
│   ├── core/           sources/ facts/ plan/ run/ triage/ decide/ audit/
│   ├── ingest/         zip · xml · columns · xlsx · docx · index（已实现，零依赖）
│   ├── adapters/       browser/ runner/ report/
│   └── gen.mjs         由 plan + facts 直接拼出 spec（不引模板引擎）
├── schemas/            *.schema.json（facts/plan/triage/decision/log）
├── assets/scaffold/    ← 测试工程模板（已跑通 7/7）
└── tests/              ← 对命令自身的测试（不需要浏览器的那部分必须离线可跑）
```

`docs/` 与 `scaffold/` 属于本仓库，不进 skill 安装包：`docs/` 是工程文档，`scaffold/` 是 `assets/scaffold/` 的源。

## 四条缝隙（换技术栈的落点）

| 缝隙 | 接口 | 现在 | 以后可能换成 |
|---|---|---|---|
| 浏览器驱动 | `Browser`：`open/goto/snapshot/locator/eval/state` | `@playwright/cli`（提供 `playwright-cli` 二进制，含 Windows 便携包） | Playwright MCP、CDP 直连、Selenium |
| 测试执行 | `Runner`：`list/run/readResults` | `@playwright/test` v1.6x | pytest-playwright、Cypress、Jest+jsdom |
| 报告渲染 | `Reporter`：`render(run, triage) → 文件路径` | markdown + playwright html | junit（给 Jenkins）、allure、企业指标平台 |
| 输入解析 | `Parser`：`parse(buf) → 结构化` | 内置 zip+XML（零依赖） | 由 pandoc / 企业文档中台 / LLM 抽取替代（须产出同一 schema） |

换栈的完整步骤写在 `05-ADAPTERS.md`，核心是：**`core` 一行不改，只新增 adapter + 改 `.aat/config.json` 的一项**。

## 失败模型

退出码即语义，脚本与模型都不许靠读文案：

| 码 | 含义 | 典型场景 | 模型该做什么 |
|---|---|---|---|
| 0 | 成功 | —— | 继续下一步 |
| 1 | 内容不达标 | 用例失败、plan 校验不过、lint 违规 | 进归因流程 |
| 2 | 用法错误 | 参数缺失、未知子命令 | 修正命令，不要重试同一句 |
| 3 | 环境不满足 | 没有 node、没有 Chrome、便携包路径错、账号登不上 | 停下来问人，不要自己装东西 |
| 4 | 需人工介入 | 扫码/验证码、权限不足、需要审批人 | 停下来，输出明确指令给人 |

退出码 3 和 4 是"硬停"。**弱模型最危险的行为就是在 3/4 的情况下开始自己发明绕过方案**，所以这两个码必须在 docs/09-USAGE.md 里明写"停下来问人"。

## 与 skill 的关系

- `docs/09-USAGE.md` 是**提示层**：何时调哪个命令、读哪个 JSON 字段、什么条件必须停。
- `src/` 是**能力层**：所有确定性动作。凡是"两步之间不该有自由度"的地方，都做成命令。
- `references/` 是**知识层**：判断依据（清单、规约、归因规则），给模型在决策点查阅，不参与执行。
- `scaffold` 是**工件层**：被 `aat init` 拷进项目，之后归项目所有，不再受 skill 升级影响。

三层可以独立演进：换知识不改代码，换代码不改提示，换工件不动前两者。

## 非目标

- 不做用例管理系统（不建库、不做 Web 界面、不做权限）
- 不做 CI 平台，只输出 CI 能吃的产物（junit/json/html + 退出码）
- 不做"全自动从需求生成全部用例"——模型必须停在"设计清单"这一关交人确认
- 不追求跨浏览器矩阵（公司场景只需要本机 Chrome/Edge；要矩阵时加 project，不改架构）

## 关键取舍

**为什么决策要落盘而不是只在对话里。** 对话是最不可审计的存储：换一轮上下文就没了。落成 `decisions.jsonl` 后，三个问题才有答案——这条用例是谁决定加的、为什么跳过的、当时看的哪份证据。

**为什么命令必须幂等。** 弱模型的典型补救动作是"再跑一遍"。幂等是不让它把环境搞脏的最后一道防线。

**为什么 `--json` 是主契约、表格是渲染。** 模型的输出要能被下一个命令直接吃；人看表格。两者同源才不会出现"报告说成功、日志说不成功"。

**为什么不把判断规则写进命令。** 规则会变（今天要求断言金额，明天要求断言审批流），代码改一次要发版；写在 `core/triage` 的规则表 + `references/` 里，改一次是改配置。所以规则只做**候选与初判**，最终定性仍由 `aat decide` 记录模型判断——命令提供证据，模型给结论，日志留痕。
