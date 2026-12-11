# 06 · 路线图

文档先行，实现分级。每一级都有**可执行的验收命令**，验收不过就不算完成——避免"看起来做完了"。

## 分级

| 级别 | 交付 | 验收命令 | 是否硬停可用 |
|---|---|---|---|
| **M0 骨架** | `aat doctor/init/log`、配置读取、日志写入、退出码 | `aat doctor --json` 在 Mac 与公司 Win 机上各跑一次 | 是 |
| **M0.5 输入源** | `aat ingest`（`--probe`）、cases/manual/index 三份产物、零依赖 zip+XML 解析 | `aat ingest --source <svn目录> --probe` 能列出每个 sheet 的表头行、认到的列、未识别列，以及手册章节与引号文案 | 否（纯离线，不依赖浏览器） |
| **M1 事实层** | `aat recon/decide`、facts schema、playwright-cli adapter | 对一个演示页 `aat recon` 产出 `completeness ≥ 0.8` | 是 |
| **M2 生成与执行** | `aat plan lint/lock`、`gen`、`verify`、`run` | 从 sample plan 生成 spec → `aat run --smoke` 7/7 绿 | 是 |
| **M3 归因与交付** | `aat triage`（规则初判）、`report`、`--check` | 人为制造 A/B/C 三类失败各一条，`aat triage` 初判全部命中 | 是 |
| **M4 运维** | `log prune/recurring`、契约测试、换栈演练（pytest） | 换 runner 后 M2 的验收命令仍通过 | —— |

## M0 · 骨架（约 400 行）

- `bin/aat.mjs`：子命令注册、`--json`、退出码映射、`--dry-run`
- `core/audit`：run-id 生成、JSONL 追加、`seq` 单调、截断；`--redact` 可选（DECISION-003）
- `adapters/runner/playwright-test` 只实现 `list()`（够 `doctor` 用）
- `.aat/config.json` 读写与默认值

验收：

```bash
aat doctor --json | jq '.probes | length'     # ≥ 8
aat log list --json | jq '.[0].exitCode'      # 0
echo $?                                       # 0
aat run --json; echo $?                       # 4 或 3（未实现时明确拒绝，不静默成功）
```

**关键**：未实现的子命令必须返回退出码 2 并说明，**不许返回 0**。宁可明显坏，不许假装好。

## M1 · 事实层（约 800 行）

- `adapters/browser/playwright-cli`：`snapshot/locator/eval/requests/saveState`
- `core/facts`：anchor 抽取（role+name 去重）、stability 判定（有没有 class/nth 依赖）、completeness 计算
- `schemas/facts.schema.json` + 校验（用内置手写校验，不引第三方，避免公司装不上）

验收：

```bash
aat init --dir /tmp/demo && cd /tmp/demo
aat recon --url http://127.0.0.1:4173/list.html --json | jq '.facts[0].anchors | length'
aat recon --url http://127.0.0.1:4173/list.html --json | jq '.completeness'   # ≥ 0.8
```

用 `scaffold/fixtures/app` 当靶子（本地静态页，零依赖），不碰内网。

## M2 · 生成与执行（约 900 行）

- `core/plan`：lint 规则（§01 阶段 2 的 5 条）+ lock（sha256）
- `core/gen`：从 plan 渲染（直接拼代码，不引模板引擎；`assert.type` 词表 → matcher 的映射集中一处）
- `core/gen`：幂等写入 + 手改检测（sha256 比对）
- `verify`：`forbidPatterns` 扫描、断言数、`@smoke` 约束、`.auth/` gitignore 检查

验收（黄金路径）：

```bash
aat plan lint --json            # 0 违规
aat gen --json && aat verify --json
aat run --smoke --json | jq '.summary'   # {total:7,passed:7}
```

验收（防退化）：

```bash
# 手改 gen 产物后再跑 verify，必须报"与 plan 不一致"
printf '\n// hack\n' >> tests/order.spec.ts && aat verify --json; echo $?   # 1
```

## M3 · 归因与交付（约 700 行）

- `core/triage` 规则表（先实现 6 条高置信规则）：

| 规则 | 命中条件 | 初判 |
|---|---|---|
| `net-error` | error 含 `net::ERR_` / `ECONNRESET` | C |
| `rate-limit` | 状态码 429 / 502 / 503 | C |
| `locator-missing` | `strict mode violation` 或 `locator(...) not found` 且同 case 手工可过 | A |
| `api-business-error` | 捕获响应 `code != 0/200` | B |
| `timeout-no-network` | 超时且该 case 无任何请求记录 | C |
| `assertion-value-mismatch` | 断言实际值有差异且接口返回与期望不一致 | B |

- `report`：`summary.md` 模板 + 环境指纹 + 未测清单 + 失败归因表
- `report --check`：六条交付校验

验收：

```bash
# 造三条失败（改断言值 / 断网 mock / 改坏接口响应），triage 初判 A/B/C 各对一条
aat run --json; aat triage --json | jq '.items[] | {caseId, class, ruleHits}'
```

## M4 · 运维

- `log prune --keep 30`、`log recurring --since 7d`
- `test/contract/` 三套契约测试（离线可跑）
- 换栈演练：写 `adapters/runner/pytest.mjs` + 一份按栈分叉的生成器（`core/gen` 的 pytest 版本），跑通 M2 验收
- eval：准备 5 条"应该被判 B 类"的历史 bug，跑一遍看 `triage` 命中率

## 现在的状态

| 已有 | 状态 |
|---|---|
| `docs/00–09` 设计 | 完成（本文档 + 08 实现架构 + 09 使用说明） |
| `scaffold/` 可跑测试工程 | **已验证**：7/7 绿，含登录态复用、搜索、分页、空态、校验、新建回显 |
| `agent-auto-test/references/` 知识层 | 完成（清单/规约/归因/抖动/公司环境/排障） |
| `references/vendor/playwright-cli/` | 完成（微软原文 + NOTICE，Apache-2.0） |
| `agent-auto-test/SKILL.md` | 已按"调命令 + 落决策"改写 |
| `docs/07-INPUTS.md` 输入源设计 | 完成 |
| `schemas/` | **已实现**：6 份 JSON Schema + 零依赖校验器 |
| `bin/` `src/` 其余命令 | **已实现**（M0–M3 全部落地，v0.1.0 / v0.2.0） |
| `ingest` | **已转正**（R1）：零依赖解析器 + 23 项单测，作为正式交付物维护 |
| 已发布 | v0.1.0（2026-12-11，12 命令）、v0.2.0（2026-12-11，证据与回放 + HTML 报告），见 `CHANGELOG.md` |

## 文档与实现不一致时的规矩

以 `docs/` 为准，改实现前先改文档；实现中发现文档不可行，**先改文档并说明原因**，再改代码。理由：这套东西的可信度建立在"契约稳定"上，代码悄悄漂移比慢一周严重得多。

`aat doctor --json` 输出的 `implemented` 字段列出当前真正可用的子命令——SKILL.md 依此决定走命令还是走手工兜底，避免"文档说有、实际没有"的尴尬。
