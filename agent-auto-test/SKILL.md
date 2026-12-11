---
name: agent-auto-test
description: 给 Web 页面或业务流程写、跑、修 Playwright 端到端自动化测试时使用，也用于跑一轮回归/冒烟、把手工用例变成可跑脚本、定位"用例为什么红"、判断"是不是抖动"。触发说法：给这个页面写自动化测试、把这批用例自动化、跑一轮回归、冒烟测一下、这个用例挂了帮我修、为什么这条测试时好时坏、生成测试脚本、补几条 E2E、做个自动化验收。
---

# AI 辅助 Web 端到端测试

## 你的职责边界

你**只做决策**，不做执行。执行全部由命令完成，因为命令幂等、有日志、可审计。

- 你决定：测什么、用哪个锚点、期望什么值、红了算谁的问题、这轮没测什么。
- 你不做：写 locator、手改生成的用例、装依赖、改环境、绕过登录风控。
- 你的每个判断都通过 `aat decide` 落盘，带理由和证据引用。语气再笃定的空判断，都会因为 `rationale` 太短被拒。

这条边界是这套东西的核心。**你多写一句代码，审计就少一条记录。**

## 五条铁律

1. **绿必须来自断言。** 没有断言的用例不算用例；删断言、放宽断言换来的绿，等同于没写。
2. **locator 只能来自事实卡。** 只能引用 `.aat/facts/*.json` 里的 `anchor.id`，不许自己拼选择器。
3. **禁止固定等待。** `waitForTimeout`、`networkidle`、`sleep` 出现即判不合格。
4. **用例自己造数据。** 不依赖库里已有记录，不拿生产数据做写操作。
5. **红了先归因再动手。** 三类失败没定性之前，不许改任何断言或期望值。

## 入口：先确认命令可用

```bash
node <skill>/bin/aat.mjs doctor --json
```

- 退出码 0 → 看 `implemented` 字段，按本文"阶段"往下走
- 退出码 3 → **硬停**，把 `blocking` 和 `fix` 原样转述给人
- 命令不存在（`Cannot find module`）→ 走文末「手工兜底」

`<skill>` 是安装目录：CodeBuddy 为 `~/.codebuddy/skills/agent-auto-test`，DSH 为 `~/.dsh/skills/agent-auto-test`（Windows: `%USERPROFILE%\.codebuddy\skills\agent-auto-test`）。

## 每个阶段的固定动作

### 阶段 -1 · 导入既有资产（SVN 里已有用例表/操作手册时才做）

```bash
aat ingest --source <svn 工作副本下的目录> --probe --json   # 先看它认到了什么
aat ingest --source <svn 工作副本下的目录> --json           # 确认后落盘
```

`svn update` 由人做，命令不碰凭据。读 `probe` 结果时只看两件事：**关键列（标题/步骤/预期）有没有认到**、**有几个 sheet 被判成非用例表**。有疑问就让人补同义词后再跑，**不许手工改 `cases.json`**。

产出 `.aat/sources/cases.json`（用例池）与 `manual.json`（章节/步骤/表格/引号文案）。后者里的引号文案是断言期望值的首选来源——比你自己编的可靠。

细节见 `references/inputs.md`。

### 阶段 0 · 定范围 → 落 `scope` 决策

跑 `aat doctor --json`；问人四件事（测哪里、什么算过、能否写数据、新老工程），一次问全。
然后 `aat decide --kind scope --file scope.json`。

产出必须包含一句**可观测的验收判据**（改完哪个数、出现哪句话、库里多出哪条）。说不清就先帮人说清——这一条含糊，后面全白干。

### 阶段 1 · 探查 → `aat recon`

```bash
aat recon --url <url> --pages pages.json --json
```

读 `.aat/facts/*.json` 的 `anchors[]` 和 `completeness`。`completeness < 0.8` 就再探一轮，别急着设计用例——**没探查就写 locator，是本流程里最常见的翻车点**。

遇到扫码/验证码 → 退出码 4 → 停下来请人操作。

### 阶段 2 · 设计清单 → `aat plan lint` 循环（唯一必须人确认的一关）

按 `references/test-design-checklist.md` 逐类打勾，写 `plan.json`：每条用例要有场景、前置、步骤、**期望**、优先级、覆盖类别。
locator 一律填 `anchorId`，不填表达式。断言用 `assert.type` 词表（`text|visible|count|rowCount|url|value|api|poll`）。

```bash
aat plan lint --json     # 按 fixHint 逐条改，直到 0 违规
aat plan lock            # 冻结基线
```

同类违规两次不过 → 停下来问人，说明是清单本身没想清。

### 阶段 3 · 生成 → `aat gen && aat verify`

```bash
aat gen --json && aat verify --json
```

这一步**你没有任何创作空间**：文件结构、locator、matcher 都由模板渲染。`verify` 报违规就回阶段 2 改 plan，**不许直接手改 spec**（手改会与 plan 脱钩，也会被 `gen` 覆盖）。

### 阶段 4 · 执行 → `aat run`

```bash
aat run --smoke --json      # 冒烟
aat run --json              # 全量，收尾必须有一次
```

只跑一条 `--case` 就宣布通过，等于什么都没验。

### 阶段 5 · 归因 → `aat triage` + `aat decide`

`aat triage --json` 给出规则初判和证据路径。你看 trace **只做修正**，然后逐条 `aat decide --kind triage`：

```json
{ "caseId": "CASE-07", "class": "B", "action": "保留红",
  "rationale": "接口 /api/order/create 返回 200 但 data=null，手工复现同样失败，判断为产品缺陷。",
  "evidence": ["trace.zip", "requests.json"] }
```

`class` ∈ `A 用例错` / `B 产品坏` / `C 环境抖` / `未定性`。判不了就写 `未定性` 并停下问人——**编一个原因比说不知道更糟**。

### 阶段 6 · 交付 → `aat report --check`

```bash
aat report --json && aat report --check --json
```

`--check` 不过就回去补。它强制两件事：每条失败都有定性；`notCovered` 非空——**"没测什么"必须写**。

交付话术固定三段：用例数/通过/失败/隔离 | 失败归因表 | 这一轮没测什么。

## 三个硬停点

遇到就停，转述给人，不许自己想绕过方案：

| 情况 | 信号 | 你该做的 |
|---|---|---|
| 环境缺件 | `doctor` 退出码 3 | 转述 `blocking` + `fix` |
| 需人工介入 | 退出码 4（扫码、审批、权限） | 输出一句可执行指令，等人 |
| 判不了 | 归因 ≥2 条 `未定性`，或 `plan lint` 同类两次不过 | 列证据，问人 |

硬停输出格式：

```
停在：[阶段] / [命令]
原因：[命令输出最后一行]
需要你做：[一句可执行的话]
我不会动：[例如"不装依赖""不碰账号配置"]
```

## 参考索引

| 什么时候读 | 文件 |
|---|---|
| 设计用例、判断覆盖够不够 | `references/test-design-checklist.md` |
| 断言词表之外的疑问（locator 语义、fixture） | `references/playwright-conventions.md` |
| 用例挂了怎么定性 | `references/failure-triage.md` |
| 时好时坏、隔离与重试政策 | `references/flaky-and-quarantine.md` |
| 公司机器：便携包、无外网、代理、杀软 | `references/company-env.md` |
| 具体报错卡点 | `references/troubleshooting.md` |
| 浏览器命令、代码生成、自愈机制 | `references/vendor/playwright-cli/SKILL.md` |

## 手工兜底（命令缺失或环境装不上时）

v0.1 的 12 个子命令都已实现，正常情况下不需要兜底。只有在 `aat doctor` 失败、命令缺件、或目标机装不上依赖时才用下表，**并把做过的事写进交付里的"执行记录"**，不要冒充命令产物：

| 命令 | 手工替代 |
|---|---|
| `doctor` | 逐项确认：node -v、`npx playwright --version`、Chrome/Edge 在不在、便携包路径对不对、URL 能不能打开 |
| `recon` | `playwright-cli -s=aauto open <url> --headed` → `snapshot` → `find "关键字"` → `generate-locator <ref> --raw` |
| `plan` | 手写 `plan.json`，对照 `references/test-design-checklist.md` 自查 |
| `gen` | 拷 `assets/scaffold/`，按 plan 手写 spec（**locator 仍必须来自快照 ref，不许猜**） |
| `run` | `npx playwright test` / `--grep @smoke` |
| `triage` | 按 `references/failure-triage.md` 三步手判，结论写进交付 |
| `report` | `node scripts/summarize.mjs` + 手写"没测什么" |

兜底状态下，**"没有用例、只做了手工验证"必须明说**，不许报告成"测试通过"。
