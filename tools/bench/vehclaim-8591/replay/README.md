# VEHCLAIM-8591 离线 replay（阶段 0，已实现）

不依赖内网 / 账号 / Windows，在本地用**合成 HTML** 复现 VEHCLAIM-8591 的 DOM 事实，并走
真正的声明式链路：`recon → plan lint → plan lock → gen → verify → run`（Node 执行器）。
benchmark 里 **0 个 custom 断言**。

## 怎么跑

在仓库根目录：

```bash
python3 tools/bench/vehclaim-8591/replay/run_replay.py
```

可选参数：

```bash
python3 tools/bench/vehclaim-8591/replay/run_replay.py --keep          # 保留临时工程，便于看 gen 出来的 spec
python3 tools/bench/vehclaim-8591/replay/run_replay.py --workdir /tmp/replay-work   # 指定空目录
python3 tools/bench/vehclaim-8591/replay/run_replay.py --skip-negative-control     # 不跑 contains 负基线
python3 tools/bench/vehclaim-8591/replay/run_replay.py --verbose
```

- **stdout 只有一份 metrics JSON**（`summary`、`cases`、`durationMs`、`runDurationMs`、
  `customAssertions`、`capabilitiesVerified`、`fixtureChecks`、`negativeControl`、`steps`…）；
  进度写 stderr。成功时可直接：

  ```bash
  python3 tools/bench/vehclaim-8591/replay/run_replay.py \
    | tee /tmp/vehclaim-replay.json | python3 -m json.tool > /dev/null
  ```

- **exit 0 仅当**：5 条声明式 case 全部 `passed`（`passed == total > 0`、无 failed/skipped）、
  0 个 custom 断言、fixture 静态检查点成立、且 `contains` 负基线**按预期失败**。
  任何一步失败都会如实返回 1，并在 metrics 的 `error` 里给出步骤/详情。
- 默认在系统临时目录建工程，成功后清理；失败或 `--keep` 时保留路径（stderr 会打印）。
  所有 `.aat/`、截图、生成的 `tests/` 都在临时工程里，**不会写进仓库**。
- 默认还会跑一个**负基线**：同一个 input-value 页，用 `contains: "京AA5599"` 断言 body 文本，
  期望**失败**（`summary.failed=1`）。它证明“值只在 `<input>.value`”这个页面事实仍在；
  若它意外通过（例如以后 contains 也开始读 input value），runner 会失败并提示 fixture 已不再证明 gap。

## 依赖

- Python ≥3.10（仓库既有要求），只用标准库；**不需要 Python playwright**。
- Node（当前 v24 已验证）+ 仓库已有 `node_modules/@playwright/test`、`node_modules/@playwright/cli`；
  不 `npm install`，不 `npx -y` 下载。
- 系统已装 **Chrome**（`browser.channel: chrome`）。macOS / Linux 兼容；本 runner 不依赖 Windows。
- 首次若跑 `recon`：runner 在临时工程的 `.aat/config.json` 里把 `browser.cli` 指到仓库本地
  `@playwright/cli` 的 JS；在 `.playwright/cli.config.json` 里设 `channel: chrome` + 无头，
  并把 CLI 的 daemon/registry 状态指到临时目录（避免受限环境写用户缓存）。
- 无内网、无账号、无登录态；fixture 全部是本地 `127.0.0.1` 随机端口。

## 覆盖到的能力（本次实测）

工具链：`aatpy session new`（默认安全档：`tracing: off`、`workers: 1`）→
`aatpy recon`（本地 `@playwright/cli` + 系统 Chrome，真的产出 anchors）→
`aatpy plan lint` → `plan lock` → `gen` → `verify` → `run`（`playwright-node`）。

| 能力 | 本次怎么验证 |
|---|---|
| `steps[].nth`（1-based，Target 修饰） | `duplicate-buttons.html` 有 5 个「带入」+ 3 个「一键带入」；CASE-01 点第 2 个「带入」→ 断言结果文本 `带入#2`；CASE-02 点第 3 个「一键带入」→ 断言 `一键带入#3` |
| `asserts[].nth` | CASE-03：`visible` 第 5 个「带入」、第 3 个「一键带入」；`text` 第 3 个同名 `data-testid=slot` → `第三格` |
| `inputValueContains` | `input-value.html` 的 `<input>.value` 由 JS 设为 `京AA5599`，body 文本不含它；CASE-04 该断言通过（同时 `visible` 锚点通过） |
| `contains` 的已知边界（负基线） | 同页 `contains: "京AA5599"` 期望失败；实测 `expect(locator).toContainText(expected) failed`（1 failed） |
| `cases[].timeoutMs` | CASE-01 声明 `timeoutMs: 120000`；lint/gen 接受并生成 `test.setTimeout(120000)`（只证明声明式入口，未验证真实慢接口） |
| `cases[].storage`（#191 深链上下文） | `fixtures/deep-link-storage.html` 的弹窗只读 `localStorage.getItem('aatTransferData')`；CASE-05 声明 `storage.localStorage.aatTransferData = {"env":"AAT_REPLAY_TRANSFER_JSON"}` + **单步 `goto`**（无两步 warm-up），生成 `page.addInitScript` 在页面脚本前注入环境变量值 → 断言 `案件号：CLAIM-FIXTURE-01`；生成物只含 env 名、不含注入值 |
| 默认安全配置 | 生成的工程 `runner.options == {"tracing":"off","workers":1}` 并由 runner 断言 |
| 真 recon → 真生成 → 真跑 | recon 产出 10 + 4 个 anchors，plan 直接引用它们；`plan lint` / `verify` 0 违规；4 条 case 4/4 passed；7 条断言全部内置，**0 custom** |

本次（2026-12-23）连续 3 次实跑均 `4/4 passed`、`exit 0`：

| 次 | 总墙钟 | `results.durationMs` | 断言 | custom | 负基线 |
|---|---:|---:|---:|---:|---|
| 1 | 24.8s | 8.2s | 7 | 0 | 1 failed（符合预期） |
| 2 | 24.6s | 7.9s | 7 | 0 | 1 failed（符合预期） |
| 3 | 24.3s | 7.7s | 7 | 0 | 1 failed（符合预期） |

> 总墙钟包含重建临时工程、两次 recon、gen/verify、run 与负基线；单次 `aatpy run` 约 8s。
> 详细输出/命令记录在仓库分析层（不入库）：`.analysis/architecture-review-20261223/PHASE0-REPLAY-EVIDENCE.md`。

## fixture 与覆盖状态

| fixture | 用途 | 状态 |
|---|---|---|
| `fixtures/duplicate-buttons.html` | 5 个「带入」+ 3 个「一键带入」同名按钮，点击后更新显示结果（`data-testid=result` / `click-count`、`body.dataset.clicked`）；3 个同名 `data-testid=slot` 槽位 | 已实现，已被 3 条 case 覆盖 |
| `fixtures/input-value.html` | `<input>` 的 value 由 JS 设成 `京AA5599`（HTML/可见正文没有该字面量）；body 文本不含值 | 已实现，已被 `inputValueContains` 覆盖；`contains` 负基线按预期失败 |
| `fixtures/deep-link-storage.html` | 深链弹窗只读 `localStorage.getItem('aatTransferData')`（离线等价 `getTransferData`），无上下文时显示「弹窗为空」 | 已实现，已被 CASE-05 单步 goto 覆盖 |
| `fixtures/whitespace-close.html` | DOM 文本「关 闭」带空白（R2-P1-7）；do click 空白兜底 #193 已修 | 只落 fixture，**未跑、不要求过**（本 replay 不跑 do click；contains/plan 文字匹配仍不做空白归一） |

### 未覆盖（明确不在本轮）

- **safe-delete / Windows teardown**：真机专属（Windows 文件/清理钩子），离线不能可靠仿真；仍是真机 runbook 的事。
- **Element UI 动画 / 点击稳定（element is not stable）**：未做 fixture，未覆盖。
- **真站深链依赖 localStorage / 前置路由写入（CASE-06/07/08）**：已用离线合成 fixture 等价覆盖（CASE-05）；真站未复测。
- **接口层（page.request）/ 慢接口 / 真实 `timeoutMs` 行为 / 登录态 / 报告**：未覆盖。
- **`whitespace-close.html` 的空白归一**：do click 的空白宽松兜底已 #193 修（`do` 不在本 replay 里）；contains/plan 文字匹配仍不做空白归一，本 fixture 不要求通过。
- 本轮只是离线 benchmark，**不等于** 0.9.19 之后 13 条真机基线已重跑。
