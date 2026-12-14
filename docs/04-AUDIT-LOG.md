# 04 · 审计日志

日志要能回答四个问题，缺一个就不算可审计：

1. **它做了什么**（命令、参数、写了哪些文件）
2. **它看到了什么**（输入文件的版本与哈希、探测结果）
3. **它凭什么这么判断**（决策记录 + 证据引用）
4. **能不能重放**（同样的输入重跑，结论是否一致）

## 存放

```
<项目根>/
├── plan.json                   ← 用例清单（人可读，进版本库）
├── tests/                      ← gen 产物
└── .aat/
    ├── config.json
    ├── facts/<page>.json
    ├── decisions/<kind>-<id>.json
    ├── runs/<run-id>/          results.json、requests.json、trace.zip…
    ├── logs/<run-id>.jsonl      ← 主审计流，只追加
    ├── logs/decisions.jsonl     ← 决策流（便于按 kind 过滤）
    ├── logs/index.json          ← run-id → {command, startedAt, exitCode, summary}
    ├── triage.json
    └── quarantine.json
```

`.aat/` 全部进 `.gitignore`（含会话凭据与页面快照）；需要长期留存的只导出 `decisions/` 与 `logs/*.jsonl`。`plan.json` 要进版本库——它是"测什么"的唯一真相来源，变了必须走评审。

## 事件结构（JSONL，一行一条）

```json
{"ts":"2026-12-11T09:40:00.123+08:00","runId":"20261211-094000-a3f1","seq":1,
 "event":"command.start","cmd":"run","argv":["run","--smoke","--json"],
 "cwd":"/Users/x/proj","configHash":"sha256:88c1…","actor":"agent"}
{"ts":"…","runId":"…","seq":2,"event":"probe","name":"browser","ok":true,
 "detail":"chrome/141","durationMs":180}
{"ts":"…","runId":"…","seq":3,"event":"file.write","path":"tests/order.spec.ts",
 "bytes":4210,"sha256":"sha256:0d3e…","templateVersion":"spec@1"}
{"ts":"…","runId":"…","seq":4,"event":"command.end","cmd":"run","exitCode":0,
 "durationMs":12700,"summary":{"total":7,"passed":7,"failed":0}}
```

必需字段：

| 字段 | 说明 |
|---|---|
| `ts` | ISO 8601 带偏移，毫秒精度 |
| `runId` | 一次命令调用一个；父子命令用 `parentRunId` 关联（如 `aat report` 读某个 `aat run` 的产物） |
| `seq` | 单调递增，同一文件内不重复；断号即"有事件没落盘"，视为损坏 |
| `event` | 事件名，见下 |
| `actor` | `agent` / `human` / `ci`，用来回答"是人跑的还是会话跑的" |

## 事件名（受控词表）

`command.start` · `command.end` · `probe` · `command.spawn`（内层调 playwright-cli / npx）· `file.read` · `file.write` · `decision.record` · `rule.hit` · `guard.violation` · `artifact` · `blocked`（硬停）· `notice`（可忽略告警）

新增事件名要同步本文件，否则 `aat log --check` 会报未知事件。

## 每个命令必须记什么

| 命令 | 必须落日志 |
|---|---|
| `doctor` | 每项 probe 的结果、命令原文、修复建议 |
| `init` | 目标目录、写入/跳过的文件清单、检测到的既有配置 |
| `recon` | 每条 CLI 动作、生成的 locator、快照文件名、`completeness` |
| `decide` | payload 全文、`rationale`、`evidence`、`inputsHash`、`decisionId` |
| `plan lint/lock` | 每条违规、plan 的 sha256 |
| `gen` | 每个文件的路径 + sha256 + 模板版本 |
| `verify` | 违规清单、被检查文件数、跳过的检查项及原因 |
| `run` | argv、环境指纹、退出码、summary、每份 artifact 的路径与 sha256 |
| `triage` | `rule.hit`（哪条规则命中哪条用例）、与模型定性的分歧 |
| `report` | 输入 run-id + triage 版本、输出文件、`--check` 结果 |

## 日志内容（凭据始终脱敏，其余默认原样，`--redact` 可选）

> DECISION-003：本工具的验收只在**公司测试环境**跑，日志的价值（复现、对账、审计）高于泄漏风险，所以默认写原样。
> 唯一例外是**凭据**：URL 的 userinfo 与 password/token 等字段不看开关，始终脱敏（见下）。

默认写入：

- 完整 URL（含 query）、方法、状态码、耗时
- 请求/响应体：截断到 2KB
- 页面快照、截图、trace：**只记路径**，不内联

无论是否开 `--redact`，以下**永远不进日志**（与脱敏无关，是体积与凭据卫生）：

- URL 的 userinfo：`https://u:p@h/x` 落盘为 `https://h/x`
- query 参数名命中 `token|access_token|password|pwd|secret|key|sessionid|cookie|authorization` 的值 → `***`（参数名与 path 保留，便于定位）
- 字段名命中 `password|passwd|pwd|secret|token|access_token|authorization|cookie|sessionid` 的值 → `***`
- 页面正文全文
- 截图 / 视频二进制
- `storageState` 文件内容（只记路径）
- `.env` 里读到的值

`--redact` 打开时（或配置 `guards.redactLogs: true`），在凭据规则之外再加严：

- URL 只留 `scheme://host[:port]` + path，query 只留 key；解析不了的 URL（如 `http://[::1/x`）整体记 `***`
- 请求/响应体只留 sha256 + 长度
- key 命中 `token|password|passwd|secret|authorization` 的值整体替换为 `***`

> **风险（已知，未修）**：默认模式下手机号、身份证号、订单号等**业务 PII 仍会原样进 `.aat/logs/`**（DECISION-003 明确测试环境接受这一取舍）。`.aat/` 已进 `.gitignore`，但日志一旦被外发、贴进工单或上传共享盘，就会带出这些数据；分发前必须人工审查，或开 `guards.redactLogs: true`。

`aat log show` 默认按原样读（`--raw`）；`--redact` 只在**写入时**生效——历史日志不可改。

`verify` 对日志的黑名单扫描降为**提示项**（`notice` 事件），不参与 `--check` 退出码。

## 凭据卫生（与脱敏无关）

三类东西**永远不进日志**，无论 `--redact` 开不开：

| 东西 | 为什么 | 做法 |
|---|---|---|
| 命令行里的密码（如 `svn --password`） | 会进 shell history 与 argv 日志 | 命令不碰凭据，更新由人做（见 `07-INPUTS.md`） |
| `.env` 里读到的值 | 与测试数据无关，且会随仓库/工单扩散 | 只记 key 名，不记 value |
| `storageState` 内容 | 含会话票据 | 只记路径 |

这条是**习惯**，不是开关：没有「我现在很急，先贴一下」的例外。

## 留存与体积

- 单次运行日志上限 5 MB；超出时 `artifact` 事件改为只记摘要（防日志拖死仓库）。
- 默认保留最近 30 个 `run-id` 的完整目录，更早的只留 `logs/*.jsonl` 与 `decisions/`；`aat log prune --keep 30`。
- 日志不压缩成归档包（要能 `grep`），而是按 run-id 分文件。

## 审计查询（`aat log` 背后的三个真实需求）

```bash
# 1) 这条用例哪来的？（谁决定加的、当时的清单长什么样）
aat log decisions --kind case --grep CASE-07 --json

# 2) 这次为什么绿？（重试洗过吗、跳过几条、跑了哪些）
aat log show 20261211-094000-a3f1 --json | jq '.events[] | select(.event=="command.end")'

# 3) 同一处反复挂的规律（按 signature 聚类）
aat log recurring --since 7d --json
```

`recurring` 用于抖动判定：连续 3 次同 `signature` 未定性 → 自动建议进隔离清单。

## 完整性

- 只追加：已存在的行不改不删（`aat log prune` 是删文件，不是改文件）。
- `run-id` + `seq` 保证顺序；`command.end` 缺失 = 那次调用异常中断（崩溃/被杀），审计时应标记为 `incomplete`。
- `index.json` 是 `logs/` 的投影，允许重建：`aat log reindex`。

## 为什么值得这么多篇幅

AI 辅助测试最难的验收不是"跑通了"，而是"跑通了这件事可信吗"。日志是唯一能事后证伪的载体：

- 说"已覆盖登录校验"→ 查 `triage/runs` 里有没有对应 case
- 说"这条是环境问题"→ 查 `rule.hit` 与 `rationale` 是否指向同一证据
- 说"用例没被改过"→ 查 `file.write` 的 sha256 与 `gen` 记录是否一致

三种说法的可证伪程度，决定这套东西能不能进生产流程。
