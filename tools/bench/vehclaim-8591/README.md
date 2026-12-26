# VEHCLAIM-8591 常设 benchmark（骨架）

目的：把 VEHCLAIM-8591 OCR 切换两次真机实测变成**可比较的常设资产**——同一条 case-id、同一组指标，下一轮修完可以回答「这个类关没关、有没有复发」，而不是等下一份反馈 zip。

> 状态（阶段 0，2026-12-23）：**账本 + 基线 + runbook + 离线 replay fixtures/runner 已落地**；离线 replay 可一条命令本地跑（见 `replay/README.md`）；0.9.19 之后的真机基线也**尚未重跑**。离线 replay 不等于真机验收，真机 runbook 仍需执行。

## 文件

| 文件 | 内容 |
|---|---|
| `cases.json` | 13 条最终用例账本（CASE-01..13：标题 / 维度 / 6 次 run 的通过情况 / 观察到的失败 / 目标），以及两轮基线数字 |
| `ledger.json` | 两轮反馈 P0/P1 的**类别账本**（20 类：R1-P0-1…R2-P1-8；来源轮次、是否复发、对应 case-id、处置） |
| `README.md` | 本文件：基线、指标口径、真机 runbook、离线 replay 计划与状态 |
| `replay/` | 离线 replay fixtures + `run_replay.py`：本地静态服务 → 真 `recon` → `plan lint/lock` → `gen` → `verify` → `run`；详情见 `replay/README.md` |

**为什么没有完整 plan.json**：原 plan 含内网 URL、车牌/证件号等业务数据，不入库；本目录只保留 id/标题/维度/基线/目标。真机运行需从原始反馈包（`debug/plan.json`、`debug/scope.json`）取得并只放在本机工程（不要提交）。

## 基线（从 `results.json` / 日志重算，不照抄反馈叙述）

### 第二轮（v0.9.17，Windows Chrome，6 次 run）

| # | runId | passed | 时长(s) | 主要失败 |
|---|---|---:|---:|---:|
| 1 | `20261223-112036-e078` | 0/13 | 768.0 | 10× contains 失败、2× 接口断言、CASE-13 teardown 30s |
| 2 | `20261223-113537-7b0b` | 0/13 | 1599.3 | 4× safe-delete、3× Tearing down、CASE-10 test timeout、断言失败 |
| 3 | `20261223-120335-791d` | 9/13 | 562.6 | CASE-06 空弹窗、CASE-07/08/10 timeout |
| 4 | `20261223-121358-7757` | 10/13 | 209.2 | CASE-07/08/10 locator.click 15s |
| 5 | `20261223-121808-3d5e` | 11/13 | 142.2 | CASE-07/08 toBeGreaterThan（只回填账号） |
| 6 | `20261223-122117-ceb0` | **13/13** | **151.1** | —（report --check ok） |
| | **合计** | | **3432.4** | **前两次 run 2367.3s 全废**；最好 151.1s / 最坏 1599.3s |

- 第二轮最终 plan：**13 cases / 30 steps，13/13 断言都是 `custom`（8,389 字）**；`test.setTimeout` 13 次、`waitForTimeout` 17 次、`page.request` 3 次、`.nth(` 5 次。
- 第一轮（v0.9.15）：**230 条命令 / 1102.5s**，10 次 run 3 过 7 败。
- 两轮同一批次归因：第二轮 8 个 P0/P1 里 **5 个是上一轮的同类残差/变体**（独立架构师报告 §4 的映射），3 个是新类别；见 `ledger.json` 的 `recurrenceSummary`。

## 指标口径（基线 → 目标）

| 指标 | 口径 | 基线 | 0.10.0 出口目标 | 90 天目标 |
|---|---|---:|---:|---:|
| **首轮通过** | 每轮首次完整 run 的 `summary.passed / total` | 0/13 | 默认配置连续 3 次 13/13 | 同左 |
| **时长** | `results.json.durationMs / 1000`；看最好 / 最坏 / 中位 | 最好 151.1s / 最坏 1599.3s / 总 3432.4s | 中位 ≤300s、最坏 ≤600s | 同左 |
| **custom 占比** | plan 中 `custom` 断言数 / 全部断言数 | 13/13 = 100%（8,389 字） | ≤4/13（≤30%） | ≤15% |
| **同类复发率** | 本轮 P0/P1 类别里，与上一轮同类的比例 | 第二轮 5/8 = 62.5% | ≤1 类 | 两轮周期 0 |

补充判据（来自架构师报告）：0.10.0 出口还要「默认配置无 safe-delete / 超时清理假红」；13 条中剩余 custom 只能用于 API / 文件类，不能用于定位。

## 真机 runbook（Windows + Chrome，约 30 分钟可以开跑）

### 0. 准备（10 分钟）

1. Windows 10/11 + Chrome；能访问 VEHCLAIM-8591 测试环境，有一个测试账号、能看图填验证码。**密码只走 `--password-env` / `--password-stdin`，不要写进 plan、命令历史或仓库。**
2. 仓库检出 `phase0/architecture-convergence`（基线 `main` `273cd1c` = v0.9.19）；Python ≥3.10、Node ≥18 + `@playwright/test`。
3. 自检：`python -m aatpy doctor`（exit 3 就按提示补齐环境，不要继续）。
4. 从原始反馈包取 `debug/plan.json` 与 `debug/scope.json`（含内网 URL 与业务数据，**不入库**）；确认里面是 CASE-01..13 的 13 条最终 plan。没有反馈包时，先按 `cases.json` 的标题重写单条 CASE-01 打通链路，再补其余。

### 1. 建工程并接入（约 10 分钟）

```bash
python -m aatpy init --dir vehclaim-bench
cd vehclaim-bench
# 把 feedback 的 plan.json / scope.json 放到本工程（plan.json 是 13 cases / 30 steps）
python -m aatpy login --url <测试环境登录页> --session login \
  --user-selector <...> --user <测试账号> --password-selector <...> --password-env AAT_LOGIN_PASSWORD \
  --captcha-selector <...> --captcha-input <...> --submit <...> --save auth-state.json
# exit 4 + .aat/login/captcha.png → 读图后同会话续跑：
python -m aatpy login --session login --captcha <验证码> --save auth-state.json
python -m aatpy plan lint
python -m aatpy plan lock
python -m aatpy gen && python -m aatpy verify
```

- 先跑单条冒烟（`run --smoke` 或把范围缩到 CASE-01）确认 `baseUrl` / 登录态 / Chrome 都对，再跑全量。
- 新工程默认是 `runner.options: {"tracing":"off","workers":1}`（0.9.19 安全档），基准请用**默认配置**，不要传 `--profile batch-smoke`。

### 2. 跑并留证据（约 10 分钟）

```bash
python -m aatpy run --json           # 记录输出的 runId
python -m aatpy report --html --check
```

- `runId` 对应 `.aat/runs/<runId>/results.json`；把本次结果复制到本机证据目录，**不要**把内网 URL/业务数据提交进仓库。
- 在 `cases.json` 覆盖之前，先手工记一行 run 日志（字段见下）。

```markdown
| date | commit | version | OS | Chrome | runId | passed/total | duration(s) | custom/total | 首轮？ | notes |
|---|---|---|---|---|---|---|---|---|---|---|
```

### 3. 从结果算指标（可直接复制）

在工程根目录（与 `plan.json` 同级）执行，替换 `<runId>`：

```python
import json, pathlib
plan = json.loads(pathlib.Path("plan.json").read_text(encoding="utf-8-sig"))
run = json.loads(pathlib.Path(".aat/runs/<runId>/results.json").read_text(encoding="utf-8-sig"))
def asserts(c):
    a = c.get("assert") or c.get("asserts") or []
    return a if isinstance(a, list) else [a]
total = sum(len(asserts(c)) for c in plan["cases"])
custom = sum(1 for c in plan["cases"] for a in asserts(c)
             if isinstance(a, dict) and a.get("type") == "custom")
print({"runId": run["runId"], "passed": run["summary"]["passed"],
       "total": run["summary"]["total"], "durationSeconds": round(run["durationMs"] / 1000, 1),
       "custom": custom, "assertions": total})
```

### 4. 一条 case 的定位（看账本）

- 账本 id 就是 plan 的 `caseId`（CASE-01..13）；每条 case 的 `baseline.round2Outcomes` 是按 run 顺序的 6 个 `failed/passed`。
- `ledger.json` 的每类有 `caseIds`；发现新一轮失败时先把失败归到已有类别，**不要新开 surface**；没有对应类别的才记「新类」并补账本。

## 离线 replay（**已实现**）

一条命令（仓库根，依赖仓库现有 `node_modules/@playwright/test` + `@playwright/cli` + 系统 Chrome；不需要 Python playwright / 内网 / 账号）：

```bash
python3 tools/bench/vehclaim-8591/replay/run_replay.py
```

- 本地 `http.server` 起 `replay/fixtures/` → 临时工程 `aatpy session new` → 真 `aatpy recon`（本地 CLI + Chrome）→ 用 recon anchor 写**声明式** plan → `plan lint` → `plan lock` → `gen` → `verify` → `run`（playwright-node）→ 默认再跑一个 `contains` 负基线（期望失败）。
- stdout 是机器可读的 metrics JSON（`summary`、`cases`、`durationMs`、`customAssertions`、`capabilitiesVerified`、`fixtureChecks`、`negativeControl`、`steps`）；exit 0 仅当 5/5 case passed 且负基线按预期失败。进度写 stderr。临时工程默认成功即清，失败/`--keep` 时保留。
- 本轮已覆盖：`steps[].nth`（5 个带入 + 3 个一键带入中的第 2/第 3 个）、`asserts[].nth`、`inputValueContains`（body 文本 baseline 用 `contains` 实测失败）、`cases[].timeoutMs` 的声明入口、默认安全档（`tracing off`, `workers 1`）；0 个 custom 断言（7 条断言全部内置）。实跑证据见 `.analysis/architecture-review-20261223/PHASE0-REPLAY-EVIDENCE.md`。
- **未覆盖**：safe-delete / Windows teardown、Element UI 动画、接口层/慢接口、登录态/报告；`fixtures/whitespace-close.html` 的「关 闭」文本：do click 空白兜底已 #193 修（本 replay 不跑 do click，不要求通过）。完整清单与 bench 细节见 [`replay/README.md`](replay/README.md)。

原计划的 fixture 清单（保留为后续 backlog；状态以 `replay/README.md` 为准）：

| fixture（合成 HTML） | 复现什么 | 对应 case / 类别 |
|---|---|---|
| 同名按钮页 | 5 个【带入】+ 3 个【一键带入】同名 | CASE-02..05，R2-P0-2 / R1-P1-1（**已实现并跑**） |
| input value 页 | OCR 值只在 `<input>.value`，body 文本没有 | CASE-01/06/09/10，R2-P0-3（**已实现并跑**） |
| Element UI 动画页 / 「关 闭」空白 | 动画中点击、DOM 文本「关 闭」带空白 | CASE-07/08/10，R2-P1-6 / P1-7（do click 空白兜底 #193 已修，本 replay 不跑；动画未做） |
| 深链 storage 页 | 直接 goto 深链依赖上一路由写的 localStorage | CASE-06/07/08，#191（离线等价 fixture 已覆盖；真站未复测） |
| 慢接口页 | 串行多次接口超过 30s，需要 per-case timeout | CASE-13，R2-P1-4（**未覆盖**） |
| safe-delete / teardown | Windows 清理钩子（离线难仿真，保留真机专属） | CASE-05/09/11/13，R2-P0-1（**未覆盖/真机专属**） |

## 下一步（按顺序）

1. 离线 replay 已实现（`replay/`，同名按钮 + input-value + 深链 storage，0 custom；whitespace-close 的 do click 空白兜底已 #193 修，本 replay 不跑 do）。剩余 DOM 类（动画 / 慢接口）待补；safe-delete 留真机。
2. 在目标 Windows 机用默认配置重跑 13 条，把 0.9.19 之后的 runId/结果写回本目录的基线（目前仍是 0.9.17 基线）。
3. 给 CI 加可选真浏览器 lane，并让每轮发布前固定跑这个 benchmark。
4. 每类 P0/P1 关闭时引用 ledger id + case id；复发率按 `ledger.json.recurrenceSummary` 更新。
