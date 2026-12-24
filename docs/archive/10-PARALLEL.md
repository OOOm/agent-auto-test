# 10 · 并行与多会话（需求）

> 状态：**已实现**（v0.8.0 起可用；v0.9.2 起与「浏览器会话」明确区分），跟踪：[#55](https://github.com/OOOm/agent-auto-test/issues/55)
> 目标读者：决定"要不要开新会话"的人；以及将来维护它的人。
>
> ⚠️ 先分清两种「会话」（v0.9.2）：
> - **工作目录会话**（本篇）：`aatpy session new/adopt`，一次任务一个目录，解决"文件互相覆盖"。
> - **浏览器会话**：`--session <名>` / `browser.cliSession`（默认 `default`），解决"跨命令续用同一个浏览器"（`do`/`login`/`recon` 共用；成功失败都不隐式 close，收尾 `aatpy do close`）。
> 两者互不影响：一个工作目录会话里可以有多个命名浏览器会话（例如 `login` 与 `smoke` 各一个）。

## 1. 背景

一个工程目录里，会打架的东西全在根下：

```
plan.json  tests/  support/  .aat/{facts,decisions,runs,logs}  test-report/
```

所以两个会话同时开工时：

| 场景 | 现状 |
|---|---|
| 不同工程目录 | ✅ 互不影响 |
| 同工程并发 `run` | ⚠️ 能跑，但用例可能正被另一个会话重写 |
| 同工程并发改结构（`gen` / `plan lock` / `report`） | ❌ 互相覆盖 |

根因不是"缺锁"，是**多个会话共用同一个目录**。

## 2. 方案：一个会话，一个目录

不复用工程根，**每个会话在自己的目录里工作**。

### 目录结构

```
工作区/
└── sessions/
    ├── 20261214-101530-订单冒烟/
    │   ├── plan.json
    │   ├── tests/  support/
    │   ├── .aat/{session.json,facts,decisions,runs,logs}
    │   └── test-report/
    └── 20261214-102000-订单全量/
```

### 命名

```
<YYYYMMDD-HHMMSS>-<任务名>
```

时间戳到秒即可；任务名用人能看懂的字（中文可以）。同一秒同名属于人为操作冲突，不额外处理。

### 为什么这就够了

上面"会打架"的每一样都落在会话目录里：`.aat/` 独立、`tests/` 独立、报告独立。
两个会话并发跑，物理上碰不到同一个文件 —— **不需要锁**。

## 3. 三个配套（缺一个方案就漏）

### 3.1 创建会话目录

```
aatpy session new --name 订单冒烟
→ 已创建 sessions/20261214-101530-订单冒烟
  接下来：cd sessions/20261214-101530-订单冒烟
```

同时写入 `.aat/session.json`（标记"这是会话目录"）：

```json
{ "schemaVersion": 1, "sessionId": "20261214-101530-订单冒烟", "createdAt": "2026-12-14T10:15:30+08:00" }
```

### 3.2 防"忘了 cd 回去"

靠自觉不成立。所以在命令入口做检查：

- 当前目录有 `.aat/session.json` → 正常
- 没有 → 仍可运行（老工程兼容），但 `doctor` 与 `pipeline` 打一行提示：

  > 当前目录不是会话目录；多会话并行时可能互相覆盖。`aatpy session new --name <任务>`

不阻断，只提醒 —— 单会话用户不该被规则烦到。

### 3.3 不自动清理

会话目录就留在工作区，**不提供 `clean` 命令**。

- 一个会话跑完，要归档就把整个目录打包（`test-report/` + `.aat/`），要删就整个删
- 反复跑会让 `.aat/runs/` 变大（约 100 KB/条 + trace），这是使用者的取舍，工具不替人删

理由：自动删证据是危险动作，删错就查不了当时为什么红。

## 4. 用户场景

**S1 并发跑不同批次**

> 会话 A：`session new --name 订单冒烟` → 冒烟
> 会话 B：`session new --name 订单全量` → 全量

期望：两个目录、两套证据、两份报告，互不可见。

**S2 一边改一边跑**

> A 的会话目录里 `gen`；B 在自己的目录里 `run`

期望：天然互不影响（不同目录），不需要任何协调。

**S3 现有工程**

> 用户已经有一个带 `plan.json` 的工程目录

期望：照常跑（无 `session.json` 只是少一条提示），不强制迁移。

## 5. 功能需求

| # | 需求 | 验收 |
|---|---|---|
| R1 | `session new --name <任务>` 按 `<时间戳>-<任务名>` 建目录并写 `session.json` | 目录名形如 `20261214-101530-订单冒烟` |
| R2 | 会话目录内所有命令天然隔离（`.aat/`、`tests/`、报告各自独立） | 两会话并发 `pipeline` 互不干扰 |
| R3 | 非会话目录：命令照常，但 `doctor`/`pipeline` 给一行提示 | 提示文案含 `session new` |
| R4 | 并发两会话各自 `run`：run-id 不同、报告不串轮 | 两份报告互不含对方用例 |
| R5 | 文档：[`docs/09-USAGE.md`](../09-USAGE.md) 有"多会话并行"一节；技能说明里提示先建会话目录 | 能照着做 |

## 6. 非功能

| 维度 | 要求 |
|---|---|
| 兼容 | 老工程零改动可用（无 `session.json` 不阻断） |
| 性能 | 检查开销可忽略（读一个 json） |
| 平台 | Windows 目录名合法（时间戳与中文都可） |
| 可归档 | 整个会话目录可直接打包/删除 |

## 7. 验收标准

| # | 断言 |
|---|---|
| A1 | `session new` 两次（不同任务名）→ 两个目录，各含 `session.json` |
| A2 | 两会话同时 `pipeline` → 都成功，各自 `test-report/` 与 `.aat/runs/` 互不可见（**未自动化验证**：`tests-py` 里只有隔离的单会话用例，没有真实并发集成测试） |
| A3 | 在无 `session.json` 的目录跑 `doctor` → 有一行提示；提示不改变退出码 |
| A4 | `python tools/check.py` 全绿（1126 项）；浏览器会话与工作目录会话互不混淆（`--session` 只影响浏览器，`session new/adopt` 语义不变；pytest 驱动 `recon` 不使用 `--session`） |

## 8. Phase 2（不做）

如果将来出现"**多个会话共用同一个目录**"的真实需求（比如两个人同时维护一套用例），
再补工程级互斥锁：工程被占用时拒绝并发写 + 锁过期自愈 + 审计事件。
**当前不做**：没有这个需求，而且"一个会话一个目录"已经覆盖了并发场景。

## 9. 浏览器会话（v0.9.2 起，与工作目录会话分开）

| 项 | 工作目录会话 | 浏览器会话 |
|---|---|---|
| 命令 | `session new` / `session adopt` | `--session <名>` / `browser.cliSession`；`do attach` / `do close` / `do dialog` |
| 目标 | 隔离 `.aat/`、`tests/`、`test-report/` | 跨命令复用同一个浏览器（保留 `sessionStorage`） |
| 默认 | 无（按当前目录） | `default` |
| 生命周期 | 目录留着，不自动清理 | 默认 keep-open，不自动清理；显式 `do close` |
| 关联字段 | `.aat/session.json` 的 `sessionId` | 日志 `browserSessionId` / `browserSession` |
| 测试 | `test_session.py` | `test_browser_session.py`、`test_browser_commands.py` |

## 10. 待定（已定）

| # | 问题 | 结论 |
|---|---|---|
| Q1 | 会话目录放在哪：工作区 `sessions/` 还是用户指定路径 | 默认 `./sessions/`，`--dir` 可改（相对项目根解析） |
| Q2 | 任务名重复（同名不同秒）怎么处理 | 允许；目录名含时间戳已唯一 |
| Q3 | 要不要支持"从已有工程复制一份作为会话" | 先不做，`cp -R` 即可 |
| Q4 | 会话目录攒多了怎么办 | 不做自动清理；使用者自行归档/删除 |

## 11. 实现落点

| 部分 | 位置 |
|---|---|
| 命令 | `aatpy/cli/commands/session.py`（126 行：`sanitize` / `is_session_dir` / `session_hint` / `run`） |
| 模板复用 | `session new` 直接调 `init.py` 的 `write_scaffold()`，与 `init` 同一份模板，避免两处漂移 |
| 接线 | `doctor` 的 `session.hint`、`pipeline` 的 `sessionHint`（各一行提示，不改变退出码） |
| 文档 | 本篇 + [`docs/09-USAGE.md`](../09-USAGE.md) 的「多会话并行」一节 |
| 测试 | `tests-py/test_session.py`（建目录、命名归一、已存在、`--dir` 非目录、提示、schema、adopt） |
| 浏览器会话 | 见 [`docs/02-CLI-CONTRACT.md`](../02-CLI-CONTRACT.md) 的 `do` / `login` / `recon`；`browserSessionId = bs- + sha256(会话名)[:12]` 写入 `.aat/logs/<runId>.jsonl` |

> 最后核对：v0.9.19 · 2026-12-23 · 对应 aatpy 22 命令 / 1126 测试
