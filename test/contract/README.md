# 契约测试（空壳）

换栈的前置条件：每个 adapter 必须通过同一组测试。v0.1 只放用例名与判定标准，
v0.2 随第二个 adapter（pytest / MCP）一起填实现——**先有契约再有第二个实现**，
否则"能换栈"就是一句话。

| 用例 | 断言什么 | 需要浏览器 |
|---|---|---|
| `browser.contract` | 对本地 `scaffold/fixtures/app` 起页面：`open/goto/snapshot/locator/eval` 结构正确；`saveState` 后 `loadState` 能免登录 | 是 |
| `runner.contract` | 跑一个必过 spec 得 `exitCode 0` 且 `summary.passed=1`；跑一个必挂 spec 得 `exitCode 1` 且 `cases[0].error.signature` 非空 | 是 |
| `report.contract` | 给定固定 run + triage 样本，输出文件与 `tests/fixtures/expected/` 快照一致 | 否 |

规则：

- 不在 `npm test` 里跑（会拉浏览器）；用 `AAT_E2E=1` 显式开启。
- 契约测试**只测接口，不测实现细节**：实现换了只需要它继续通过。
