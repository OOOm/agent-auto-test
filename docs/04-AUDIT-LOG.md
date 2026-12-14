# 04 · 审计日志

日志要能回答四个问题，缺一个就不算可审计：

1. **它做了什么**（命令、参数、写了哪些文件）
2. **它看到了什么**（输入文件的版本与哈希）
3. **它凭什么这么判断**（决策记录 + 证据引用）
4. **能不能重放**（同样的输入重跑，结论是否一致）

第 3 问的载体是 `.aat/decisions/*.json`（见 [`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)），本文只管第 1、2、4 问的**事件流**。

## 存放

```
<项目根>/.aat/logs/<run-id>.jsonl      # 一条命令一个文件，只追加
<项目根>/.aat/decisions/*.json          # 决策（不是日志，别混）
```

- `run-id` = `YYYYMMDD-HHMMSS-<4hex>`，由 `aatpy/core/audit.py` 的 `create_run_id` 生成
- 日志在**参数校验与配置加载之后**才创建：未知命令、`usage.unknown-flag`、坏 `.aat/config.json`（`content.config-bad`）都不产生日志
- `--no-log` 完全不碰 `.aat/logs/`
- `.aat/` 全在 `.gitignore` 里；要长期留存只导出 `.aat/decisions/` 与 `.aat/logs/*.jsonl`

## 一次命令的日志长这样

```json
{"ts":"2026-12-14T11:19:27.005+08:00","runId":"20261214-111927-fa68","seq":1,"event":"command.start",
 "cmd":"log","argv":["log","list","--json"],"cwd":"/path/to/proj","actor":"agent","redacted":false,
 "fingerprint":{"python":"3.14.7","platform":"darwin-arm64","runner":"pytest"}}
{"ts":"2026-12-14T11:19:27.007+08:00","runId":"20261214-111927-fa68","seq":2,"event":"command.end",
 "cmd":"log","exitCode":0,"durationMs":3}
```

`ingest` 落盘时会多三类 `file.write`：

```json
{"ts":"…","runId":"…","seq":3,"event":"file.write","path":".aat/sources/cases.json","bytes":8123,"sha256":"13085c8e…"}
```

## 事件词表（当前只有 3 类）

| event | 何时写 | 载荷 |
|---|---|---|
| `command.start` | 每条命令开头（`--no-log` 时没有） | `cmd` `argv` `cwd` `actor` `redacted` `fingerprint{python,platform,runner}` |
| `command.end` | 命令收口（成功或 `AatError` / 未预期异常都写） | `cmd` `exitCode` `durationMs`，失败时再带 `error`（错误码） |
| `file.write` | **只有 `ingest`** 写产物时 | `path`（相对项目根）、`bytes`、`sha256` |

**其它动作不落事件**：`gen` 写了哪些文件记在 `.aat/gen.json`；`plan lock` 的 hash 记在 `.aat/plan.lock.json`；`run` 的产物在 `.aat/runs/<run-id>/`；`decide` 的决策是 `.aat/decisions/*.json`。想知道"写了什么"要去看对应产物，日志只给 `command.start` / `command.end` 两条。

> 历史上文档写过的 `probe` / `command.spawn` / `file.read` / `decision.record` / `rule.hit` / `guard.violation` / `artifact` / `blocked` / `notice` **都不存在**；`logs/decisions.jsonl`、`logs/index.json`、`quarantine.json`、`configHash`、`parentRunId`、`log --check`、`log prune`、`log recurring`、`log reindex`、`--redact` flag 也都不存在。别照着找。

## 必需字段

| 字段 | 说明 |
|---|---|
| `ts` | ISO 8601 带偏移，毫秒精度（`Asia/Shanghai` 本机时区） |
| `runId` | 一次命令调用一个；父命令读子命令产物时**没有**关联字段（`parentRunId` 未实现） |
| `seq` | 从 1 单调递增，同一文件内不重复；断号＝有事件没落盘，视为损坏 |
| `event` | 事件名，见上表 |

`actor` 取自环境变量 `AAT_ACTOR`，默认 `agent`——用来回答"是人跑的还是会话跑的"（值是调用方写的，不做校验）。

## 凭据：始终脱敏，不看开关

写盘前**一定**先过 `aatpy/core/redact.py` 的 `redact_record`（`Logger._write` 的第一步）：

- URL 的 **userinfo**（`user:pass@`）一律去掉：`https://u:p@h/x?token=1` → `https://h/x?token=***`
- query 参数名命中 `token|access_token|password|pwd|secret|key|sessionid|cookie|authorization` → 值换成 `***`；**其它参数原样**（`phone=` 会留下）
- 字段名命中 `password|passwd|pwd|secret|token|access_token|authorization|cookie|sessionid` → 整个值换成 `***`
- 文本里出现的绝对 URL 也按上面两条洗（console/pageerror 日志用）

这条**不可关闭**：它是"凭据不进日志"，不是脱敏策略。

## 其余内容：默认原样，`redactLogs` 可收紧

DECISION-003 的取舍：本工具的验收只在公司**测试环境**跑，日志的复现价值高于泄漏风险，所以其余内容默认原样写。
打开 `guards.redactLogs: true` 后再加严一层（`Logger._write` 里的 `redact()`）：

- URL 只留 `scheme://host[:port]` + path，query 只留 key；解析不了的 URL 整体记 `***`
- key 命中 `token|password|passwd|secret|authorization|cookie|session` 的值整体 `***`（注意 `session` 会把 `sessionId` 也打掉，这是已知瑕疵）

无论开关如何，单条字符串超过 **2KB** 都截断成前缀 + `…[+N chars]`，防止一次事件把日志撑爆。

> ⚠️ **风险（已知）**：默认模式下手机号、订单号、页面文案等**业务 PII 仍会原样落盘**（例如 `recon --url "...?phone=13800138000"` 的 `argv`）。`.aat/` 已 gitignore，但日志一旦外发、贴进工单或上传共享盘就会带出这些数据。外发前人工审查，或开 `guards.redactLogs`。

## 完整性

- **只追加**：已写入的行不改不删（内容裁剪在写入时完成；历史日志不可改）
- `command.end` 缺失 = 那次调用异常中断（崩溃/被杀）；`aatpy log list` 会把它标成 `未收口`
- 没有索引文件：`log list` 每次现场扫描 `.aat/logs/*.jsonl` 的头部与尾部事件（文件多时慢，但不会与真实日志不一致）

## 怎么查（`aatpy log`）

```bash
# 1) 有哪些运行（默认人读只显示最后 15 条）
aatpy log list
aatpy log list --json

# 2) 某次调用到底跑了什么
aatpy log show 20261214-111927-fa68
aatpy log show 20261214-111927-fa68 --json

# 3) 决策清单（按 kind 过滤）
aatpy log decisions
aatpy log decisions --kind triage
```

- `log show` 认位置参数 `<run-id>` 或 `--run <run-id>`；run-id 不存在 → `content.run-not-found`（exit 1）
- `--kind` 只对 `decisions` 生效
- `log decisions` 输出 `decisionId/kind/createdAt/payload/rationale`——`payload` 落盘前已过 `core/redact`（凭据字段与 URL 脱敏），**业务字段仍原样**，不要把密码写进决策

## 为什么值得这么多篇幅

AI 辅助测试最难的验收不是"跑通了"，而是"跑通了这件事可信吗"。日志 + 产物是唯一能事后证伪的载体：

- 说"已覆盖登录校验"→ 查 `plan.json` 与 `tests/` 里有没有对应 case
- 说"这条是环境问题"→ 查 `.aat/triage.json` 的 `ruleHits` 与 `rationale` 是否指向同一证据
- 说"用例没被改过"→ 查 `.aat/gen.json` 的 sha256 与当前文件是否一致（`aatpy verify`）

三种说法的可证伪程度，决定这套东西能不能进生产流程。

> 最后核对：v0.4.1 · 2026-12-14 · 对应 aatpy 17 命令 / 251 测试
