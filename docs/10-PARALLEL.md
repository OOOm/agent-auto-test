# 10 · 并行与多会话（需求）

> 状态：**需求草案**，未实现。跟踪：[#55](https://github.com/OOOm/agent-auto-test/issues/55)
> 目标读者：决定"要不要做、做到什么程度"的人；以及将来实现它的人。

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

### 3.3 清理

一个会话反复跑，`.aat/runs/` 会堆证据（约 100 KB/条 + trace）。

```
aatpy clean --older 7d      # 只清 runs/ 里的旧轮次
aatpy clean --all           # 清本会话所有轮次（保留 decisions 与报告）
```

只删 `.aat/runs/`，**不动** `decisions/`、`plan.json`、`test-report/`。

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
| R4 | `clean --older <N>d` / `--all` 只清 `.aat/runs/` | decisions、plan、报告不受影响 |
| R5 | 并发两会话各自 `run`：run-id 不同、报告不串轮 | 两份报告互不含对方用例 |
| R6 | 文档：`docs/09` 加"多会话并行"一节；skill 里提示先建会话目录 | 能照着做 |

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
| A2 | 两会话同时 `pipeline` → 都成功，各自 `test-report/` 与 `.aat/runs/` 互不可见 |
| A3 | 在无 `session.json` 的目录跑 `doctor` → 有一行提示但 exit 0 |
| A4 | `clean --older 1d` 删掉旧轮次，`decisions/` 与 `plan.json` 仍在 |
| A5 | `python tools/check.py` 全绿，新增测试 ≥ 4 条 |

## 8. Phase 2（可选，不急）

如果将来出现"**多个会话共用同一个目录**"的真实需求（比如两个人同时维护一套用例），
再补工程级互斥锁：`content.project-busy` + 锁过期自愈 + 审计事件。
本期不做。

## 9. 待定

| # | 问题 | 倾向 |
|---|---|---|
| Q1 | 会话目录放在哪：工作区 `sessions/` 还是用户指定路径 | 默认 `./sessions/`，可用 `--dir` 改 |
| Q2 | 任务名重复（同名不同秒）怎么处理 | 允许；目录名含时间戳已唯一 |
| Q3 | 要不要支持"从已有工程复制一份作为会话" | 先不做，`cp -R` 即可 |
| Q4 | `clean` 默认保留几天 | 7 天 |

## 10. 工作量

| 部分 | 改动 |
|---|---|
| 新增 | `aatpy/cli/commands/session.py`（new）、`aatpy/cli/commands/clean.py`（约 120 行） |
| 接线 | `doctor` / `pipeline` 各加一行提示（约 10 行） |
| 文档 | 本篇 + `docs/09` 一节 + skill 提示 |
| 测试 | ≥ 4 条（建目录、隔离、提示、清理） |
| 估时 | 1–2 小时 |
