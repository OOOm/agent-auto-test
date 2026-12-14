# 02 · CLI 契约

`aatpy` 是一组幂等命令。**命令名、参数、退出码、`--json` 结构一旦发布就视为契约**，改要同步本文件与 [`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)，并在 [`CHANGELOG.md`](../CHANGELOG.md) 记一条。

本文件的事实来源是 `aatpy/cli/`（`args.py` / `main.py` / `registry.py` / `commands/*.py`）；文档与代码不一致时**以代码为准，并回来改这里**。

## 调用方式

```bash
# 装了包（pyproject.toml 里的 console_scripts）
aatpy <command> [sub] [flags]

# 没装包：把仓库根放进 PYTHONPATH 永远可用
PYTHONPATH=<仓库根> python3 -m aatpy <command> [sub] [flags]
```

Windows 离线包用 `aatpy.cmd <命令>`，等价于 `python -m aatpy`。

## 参数解析规则（实际行为）

`aatpy/cli/args.py` 是一个极简解析器，规则如下：

| 形态 | 结果 |
|---|---|
| `--flag value` | `flags["flag"] = "value"`（value 不以 `--` 开头时） |
| `--flag=value` | `flags["flag"] = "value"` |
| `--bool` | 布尔集合里的 flag 置 `True` |
| `--x` 后面没有值 | `flags["x"] = True` |
| 位置参数 | 第 1 个是命令，第 2 个是子命令，其余进 `positional` |

布尔 flag 集合（这些不需要值）：`json` `check` `smoke` `apply` `force` `dry-run` `help` `html` `list` `print` `no-log` `probe`。

**参数白名单**（`aatpy/cli/args.py` 的 `COMMAND_FLAGS`）：每个命令只接受下表中列出的参数；其余一律 `usage.unknown-flag`（exit 2）并打印可用参数。**不认识的参数不再静默忽略**——`aatpy run --case CASE-02` 会直接报错，而不是跑全量。

| 命令 | 白名单参数（此外都接受 `--json` `--cwd` `--no-log` `--help`） |
|---|---|
| `version` `doctor` `plan` `verify` | （无） |
| `ingest` | `--source` `--out` `--probe` |
| `gen` | `--force` `--dry-run` |
| `run` | `--smoke` `--run` |
| `triage` | `--run` `--apply` |
| `decide` | `--kind` `--file` `--run` |
| `report` | `--run` `--check` `--html` |
| `smoke` | `--pages <json>` / `--from-facts <page>` / `--session <名>` / `--report` |
| `do` | `<动作> [参数]`；`--session <名>` / `--headed` |
| `login` | `--url <登录页>` / `--save <文件>` / `--session <名>` / `--timeout <秒>` |
| `pipeline` | `--smoke` `--check` |
| `recon` | `--url` `--name` `--headed` |
| `log` | `--run` `--kind` |
| `replay` | `--run` `--case` `--list` `--print` |
| `init` | `--dir` `--force` |
| `session` | `new` / `adopt`；`--name` `--dir` |
| `install` | `--to` `--name` `--force` `--dsh` `--codebuddy` |

```bash
$ python3 -m aatpy run --case CASE-02
usage.unknown-flag: 未知参数：--case
修复：aatpy run 只接受：--cwd --json --no-log --run --smoke（不认识的参数不再静默忽略）
$ echo $?
2
```

短参数（`-x`）也按未知参数报错；`-h` 与 `-V` 例外，只置 `help`。

## 全局约定

| 项 | 约定 |
|---|---|
| 输出 | 默认人读文本；`--json` 时 **stdout 只有一行 JSON**。诊断信息一律 stderr，不污染 JSON |
| 错误输出 | stderr：`<code>: <message>` + `修复：<fix>`；同时若带 `--json`，stdout 再输出一行 `{"error":{"code","message","fix"}}` |
| 退出码 | `0` 成功 / `1` 内容不达标（含 `internal.*`）/ `2` 用法错误 / `3` 环境不满足 / `4` 需人工介入（已定义，当前无命令产出） |
| 工作目录 | 默认当前目录；`--cwd <dir>` 指定项目根。**不向上搜索**，子目录里跑就是子目录 |
| 参数 | 全局只有 `--json` `--cwd` `--no-log` `--help`；其余按上表白名单，未知即 exit 2 |
| 无参数 | 打印帮助到 stdout，退出码 `2`（带 `--help` 时 `0`）。注意：这种情况下即使写了 `--json` 也是文本 |
| `--help` / `-h` / `-V` | 只在"没有命令"时生效（打印帮助）；带命令时**不改变行为**（子命令帮助未实现） |
| 幂等 | 同输入重复执行 = 产物相同 + 日志多一条；`gen`/`init` 用 `--force` 才覆盖已存在文件 |
| 干跑 | 只有 `gen --dry-run`：只算清单与 sha256，不写生成物、不写 `.aat/gen.json` |
| 日志 | 每条命令自动写 `.aat/logs/<run-id>.jsonl`，字段见 [`docs/04-AUDIT-LOG.md`](04-AUDIT-LOG.md)；`--no-log` 完全不创建日志。**参数校验在建日志之前**，所以 `usage.unknown-flag` 不留日志 |

## `.aat/config.json`

缺省值在 `aatpy/core/config.py` 的 `DEFAULTS`，项目里同名键覆盖（深合并一层）。**未写进文件的键用默认值**；文件不是合法 JSON / 顶层不是对象 → `content.config-bad`（exit 1，带文件名与行列号，**不会**静默回退默认值）。

```json
{
  "schemaVersion": 1,
  "baseUrl": "https://uat.example.com",
  "browser": { "driver": "pytest", "channel": "chrome", "cli": "npx -y @playwright/cli" },
  "runner": { "kind": "pytest", "testDir": "tests", "options": { "tracing": "retain-on-failure" } },
  "report": { "kind": "markdown", "outDir": "test-report" },
  "guards": { "maxP0": 8, "redactLogs": false, "forbidPatterns": ["waitForTimeout", "networkidle"] },
  "sources": { "columns": { "expected": ["实际结果"], "steps": ["复现步骤"] } }
}
```

| 键 | 谁读 | 作用 |
|---|---|---|
| `baseUrl` | `run` / `doctor`（target 探针） | 探活（连不上 exit 3）+ 透传 `--base-url` 给 pytest |
| `browser.driver` | `recon` 用哪个驱动：`pytest`（默认，Playwright Python）或 `cli`（`@playwright/cli`） | 公司机被应用控制拦 `greenlet` 时设 `cli`——它走 Node，不需要原生扩展 |
| `runner.kind` | 执行器：`pytest`（默认）或 `playwright-node` | `playwright-node` 生成 TS 用例并用 `npx playwright test` 跑；**同样不需要 greenlet** |
| `browser.cli` | `driver=cli` 时用的命令 | 默认 `npx -y @playwright/cli`；离线环境写本机已装的路径 |
| `browser.timeout` | CLI 单步超时（秒） | 默认 120 |
| `browser.channel` | `recon` / `run` / `plan fill`（标注图） | 默认 `chrome`；没有 Chrome 时改 `msedge` |
| `runner.testDir` | `run` | 用例目录，默认 `tests` |
| `runner.options.tracing` | `run` | 非空时加 `--tracing=<值>`（`on` / `retain-on-failure` / `off`） |
| `runner.options.trace` | `run` | 旧键，仍生效（stderr 一行 warning 提醒改成 `tracing`） |
| `report.outDir` | `report` | 报告目录，默认 `test-report`（返回的 `path` 跟着变） |
| `guards.maxP0` | `plan lint` | 冒烟上限，默认 8 |
| `guards.redactLogs` | `main`（建 logger 前） | `true` = 日志整体裁剪（见 [`docs/04-AUDIT-LOG.md`](04-AUDIT-LOG.md)） |
| `guards.forbidPatterns` | `verify` | 项目自定义禁用写法，出现在生成物里 → `spec.forbidden` |
| `sources.columns` | `ingest` | 列名同义词覆盖 |

**当前 `browser.driver` 已生效**：`pytest` 走 Playwright Python；`cli` 走 `@playwright/cli`（recon 已支持，run 尚在迁移）。
`runner.kind=playwright-node` 已生效（Node 执行器）。其余键（`schemaVersion` / `report.kind`）仍只是声明，换栈要改代码，见 [`docs/05-ADAPTERS.md`](05-ADAPTERS.md)。

## 命令清单（17 个）

| 命令 | 一句话 | 退出码语义 |
|---|---|---|
| `version` | 版本与已实现命令 | 0 |
| `doctor` | 环境自检（5 探针） | 3 = 有阻塞项 |
| `ingest` | 解析 Excel/Word → `.aat/sources/` | 1 = 一条用例都没解析出来 |
| `plan` | `draft` / `fill` / `lint` / `lock` | 1 = 违规或缺前置 |
| `gen` | plan + facts → pytest 用例 | 1 = 缺 plan/facts/未 lock/断言不支持 |
| `verify` | 生成物手改 + 禁用写法检查 | 1 = 有违规 |
| `run` | 执行 pytest 并归一结果 | 1 = 有用例失败或没跑成；3 = 环境 |
| `triage` | 失败归因：规则初判 + 合并决策 | 1 = `--apply` 后仍有未定性 |
| `decide` | 落一条决策（唯一写入口） | 2 = 决策不合法 |
| `report` | 渲染报告 + 交付闸门 | 1 = `--check` 有 `problems` |
| `smoke` | 页面清单 → 生成用例 → 跑 → 报告 | 1 = 有页面失败；2 = 用法 |
| `do` | 探索动作（goto/click/fill/press/shot/snapshot） | 2 = 用法；3 = 动作失败 |
| `login` | 开可见窗口人工登录一次，存 `auth-state.json` | 4 = 等登录超时；3 = CLI 失败 |
| `pipeline` | gen → verify → run → [triage] → report | 1 = 停下或有失败/闸门问题 |
| `recon` | 探查页面 → 锚点事实卡 | 3 = 没 playwright / 打不开浏览器 |
| `log` | `list` / `show` / `decisions` | 1 = run-id 不存在 |
| `replay` | 回放 trace | 1 = 没有 run / 没有 trace |
| `init` | 初始化测试工程 | 1 = 目标已有工程；2 = 传了位置参数 |
| `session` | `new` 建会话目录 / `adopt` 规整已有目录 | 1 = 目录已存在 |
| `install` | 装到 skills 目录 | 1 = 已存在且没 `--force` |

---

## version

```bash
aatpy version [--json]
```

```json
{"version": "0.3.2", "implemented": ["decide", "doctor", "gen", "ingest", "init", "install", "log",
  "pipeline", "plan", "recon", "replay", "report", "run", "session", "triage", "verify", "version"]}
```

人读：

```
aatpy 0.7.0
已实现：decide, doctor, gen, ingest, init, install, log, pipeline, plan, recon, replay, report, run, session, triage, verify, version
```

## doctor

```bash
aatpy doctor [--json]
```

5 个探针，`blocking` 为 `true` 的探针失败 → exit 3：

```json
{"ok": false, "blocking": ["playwright"], "probes": [
  {"name": "python", "ok": true, "blocking": true, "detail": "3.14.7", "fix": ""},
  {"name": "playwright", "ok": false, "blocking": true, "detail": "导入失败：ModuleNotFoundError",
   "fix": "离线安装：pip install --no-index --find-links wheels -r requirements.txt"},
  {"name": "browser", "ok": true, "blocking": true, "detail": "chrome: /Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "fix": ""},
  {"name": "pytest", "ok": false, "blocking": false, "detail": "未安装", "fix": "离线安装 pytest（run 需要它执行用例）"},
  {"name": "target", "ok": true, "blocking": false, "detail": "没配 baseUrl（跳过连通性检查）", "fix": ""}],
 "session": {"ok": false, "hint": "提示：当前目录不是会话目录；…"}}
```

`fix` 必须是一句可执行的话。`session.hint` 只在目录里没有 `.aat/session.json` 时给出，**不改变退出码**。

## ingest

```bash
aatpy ingest --source <目录|单个文件> [--probe] [--out .aat/sources] [--json]
```

- `--source`：SVN 工作副本下的用例/手册目录（**由人 `svn update`，命令不碰凭据**）。递归扫 `.xlsx`/`.docx`，跳过 `.svn`/`.git`/`node_modules`/`.aat`/`__pycache__`/`.idea` 与 Office 锁文件 `~$*`
- `--probe`：只探测不落盘，输出每个 sheet 的表头行/认到的列/未识别列，以及手册的章节大纲与"引号文案候选"。**这是流程要求的一步**，列认错则后面全错
- `--out`：相对项目根的输出目录，默认 `.aat/sources`（当前不限制越出项目根，别写成 `../xxx`）
- 部分 sheet 失败只记 `warnings`，仍 exit 0；`.xls`/`.doc`（97-2003 二进制）不解析，记入 `skipped`，exit 0
- **一条用例都没解析出来 → `content.no-cases`（exit 1）并给三步 `fix`**。注意：这时三份 JSON 已经写出来了（`cases.json` 里 0 条），别把空清单当成"导进来了"

```json
{"probe": false, "outDir": ".aat/sources",
 "totals": {"files": 1, "sheets": 4, "caseSheets": 3, "cases": 10, "manuals": 1, "manualSections": 8},
 "warnings": [{"file": "…xlsx", "code": "sheet.no-header", "sheet": "说明", "message": "…"}],
 "skipped": [],
 "inputs": [{"path": "…xlsx", "bytes": 9116, "sha256": "13085c8e…", "mtime": "2026-12-11T02:10:53.073Z", "kind": "cases"}]}
```

错误码：`usage.missing-arg`（缺 `--source`）、`usage.bad-path`（路径不存在）、`content.source-bad`（目录在扫描途中被移走/读不出来）、`content.no-cases`（0 条用例）。

## plan

```bash
aatpy plan draft [--json]     # .aat/sources/cases.json → plan.draft.json
aatpy plan fill  [--json]     # plan.draft.json + facts → plan.json + .aat/questions/
aatpy plan lint  [--json]     # 规则校验（默认子命令）
aatpy plan lock  [--json]     # 校验 + 冻结 sha256 → .aat/plan.lock.json
```

- `draft`：只做机械映射（标题/优先级/分类/来源），**不猜锚点与期望**；每条带 `draft: true`
- `fill`：用 `aatpy/core/match.py` 把步骤绑到锚点，补不上的写进 `.aat/questions/questions.json`，能画图的再画 `.aat/questions/<CASE>-NN.png`；产物是 `plan.json`（带 `draft` 标记的条目不能 lock）。画不出标注图**不阻断**，但 stderr 会有一行 `warning: N 个问题没画出标注图（原因）`
- `lint`：输出 `{"violations": [{"rule","caseId","message","fixHint"}], "cases": n}`，有违规 exit 1
- `lock`：**先要求一条 `scope` 决策**（否则 `content.scope-missing`）；通过后写 `.aat/plan.lock.json`

```json
{"locked": true, "hash": "sha256:3fa8da4d…", "cases": 1, "path": ".aat/plan.lock.json",
 "schemaVersion": 1, "lockedAt": "2026-12-14T11:19:12+08:00"}
```

`lint` 规则见 [`docs/01-WORKFLOW.md`](01-WORKFLOW.md) 阶段 4，实现见 `aatpy/core/plan.py`。

错误码：`content.plan-missing`、`content.plan-bad-json`、`env.schema-too-new`（plan 的 `schemaVersion` 比工具新）、`content.draft-missing`、`content.sources-missing`、`content.scope-missing`、`usage.unknown-subcommand`（exit 2）。

## gen

```bash
aatpy gen [--dry-run] [--force] [--json]
```

只读已 lock 的 `plan.json` + `.aat/facts/*.json`，写：

- `tests/test_<feature-slug>.py`（一个 plan 一个文件）
- `support/evidence.py`（模板原样拷贝）
- `support/pages/<feature-slug>.py`（只挑 `stability: high` 且被引用到的锚点，最多 8 个）
- `.aat/gen.json`（`{"schemaVersion":1,"files":[{"path","sha256"}]}`，`verify` 靠它发现手改）

```json
{"written": [{"path": "tests/test_首页.py", "sha256": "sha256:…", "bytes": 1234}],
 "skipped": [{"path": "support/evidence.py", "reason": "已存在且内容一致"}],
 "files": ["tests/test_首页.py", "support/evidence.py"],
 "dryRun": true}
```

跳过规则：内容一致 → 跳过；内容不同且不是上次 `gen` 写的（`sha256` 对不上）→ 跳过并提示加 `--force`。

错误码：`content.plan-missing`、`content.plan-bad-json`、`env.schema-too-new`、`content.facts-missing`、`content.plan-changed`（plan 改了没重新 lock）、`content.assert-unsupported`（`api`/`poll`/缺锚点/`custom` 缺 `snippet`）。

## verify

```bash
aatpy verify [--json]
```

只读 `.aat/gen.json` 里的清单，逐条查：

| rule | 含义 | 修复 |
|---|---|---|
| `gen.missing` | 生成物不见了 | 重跑 `aatpy gen` |
| `gen.hand-edited` | sha256 与 `gen` 记录不一致 | 改 plan 后重跑 `gen` |
| `spec.forbidden` | 出现 `wait_for_timeout` / `networkidle` / `.catch(`，或命中 `guards.forbidPatterns` | 用 `expect` 自动等待；确要保留就先删掉那条配置并写明理由 |
| `spec.no-assert` | `tests/` 下的文件没有 `expect(` | 没有断言的用例不算用例 |
| `spec.custom-snippet` | `custom` 断言的 `snippet` 为空 | 把人工断言写进 `assert.snippet` |

```json
{"violations": [], "checked": 3}
```

**没有生成物清单时不放行**：`.aat/gen.json` 不存在 / 坏掉 / 空 → `content.not-generated`（exit 1），不会再返回 `checked: 0` 的假绿。

## run

```bash
aatpy run [--smoke] [--run <run-id>] [--json]
```

- `--smoke`：加 `-m smoke`，只跑 plan `tags` 含 `@smoke` 的用例
- `--run`：指定 run-id（默认 `<YYYYMMDD-HHMMSS>-<4hex>`）；只写 `--run` 不给值 → `usage.bad-value`（exit 2），不会被当成布尔
- 拼出的命令：`python -m pytest <testDir> -q --json-report --json-report-file=<raw/report.json> -p no:cacheprovider [--output=<run>/test-results] [--tracing=…] [--browser-channel=chrome] [--base-url=…] [-m smoke]`
- 追踪参数优先读 `runner.options.tracing`；只写了旧键 `runner.options.trace` 仍生效，但 stderr 会提示迁移
- 证据环境变量：`AAT_SHOTS_DIR`、`AAT_EVIDENCE_DIR`（由 `support/evidence.py` 读取）

```json
{"runId": "20261214-111912-030f",
 "summary": {"total": 7, "passed": 7, "failed": 0, "skipped": 0, "flaky": 0},
 "results": ".aat/runs/20261214-111912-030f/results.json",
 "exitCode": 0}
```

错误码：`env.site-unreachable`（配了 `baseUrl` 但连不上）、`env.tests-missing`（没有测试目录）、`env.run-report-missing`（pytest 没产出 JSON 报告，通常没装 `pytest-json-report`）、`content.run-failed`（pytest 退出码不是 0/1，或收集到 0 条用例）——**都是"这一轮没跑成"，不会假装成功**。

## triage

```bash
aatpy triage [--run <run-id>] [--json]      # 规则初判，只读
aatpy triage --apply [--json]               # 合并本轮 decide，写 .aat/triage.json
```

```json
{"schemaVersion": 1, "runId": "…",
 "items": [{"caseId": "CASE-02", "title": "…", "errorSignature": "…",
            "ruleHits": ["locator-missing"],
            "candidates": [{"class": "A", "rule": "locator-missing", "confidence": 0.7, "why": "定位器失效…"}],
            "evidence": []}],
 "stillUndetermined": ["CASE-02"]}
```

`--apply` 后：`items[].class` 来自本轮 `decide --kind triage`（只认同一 `runId`，其它轮次的决策计入 `ignoredDecisions`）；仍有 `未定性` → exit 1。

错误码：`content.no-run`（还没有任何 `results.json`）、`content.run-not-found`。

## decide

```bash
aatpy decide --kind <scope|case|triage|patch|stop> --file <json> [--run <run-id>] [--json]
```

**模型唯一的写入口。** 校验：

- `kind` 必须在词表内；`rationale` ≥ 20 字符
- `kind=triage` 必须带 `evidence[]`：项目内相对路径且文件真实存在
- 落盘前 `payload` 与 `rationale` 走一遍 `aatpy/core/redact.py`：URL 去 userinfo、`password/token/secret` 等字段值换 `***`；**业务字段（`caseId`、账号、手机号）原样保留**
- 通过后写 `.aat/decisions/<kind>-<caseId|run>-<hash4>.json`，返回 `decisionId` 与 `inputsHash`

```json
{"schemaVersion": 1, "decisionId": "scope-run-8a94", "kind": "scope",
 "createdAt": "2026-12-14T11:19:08+08:00", "inputsHash": "sha256:fb51b7e4…",
 "payload": { "url": "…", "scope": ["…"], "notInScope": ["…"], "password": "***" },
 "rationale": "这一轮只验证首页渲染，写入类操作留到下一轮…",
 "evidence": [], "supersedes": null, "path": ".aat/decisions/scope-run-8a94.json"}
```

错误码（都是 exit 2）：`usage.missing-arg`、`usage.bad-file`（`--file` 不存在/读不出来）、`usage.bad-json`（不是合法 JSON 或顶层不是对象）、`usage.bad-decision`、`usage.evidence-required`、`usage.evidence-bad`、`usage.evidence-missing`。

## report

```bash
aatpy report [--run <run-id>] [--html] [--check] [--json]
```

- 写 `<report.outDir>/summary.md`（默认 `test-report/summary.md`）；`--html` 额外写 `report.html`（自包含、零外链）
- 证据跟着报告走：`.aat/runs/<id>/shots/`、`events/`（复制前再脱敏一次）、`test-results/**/trace.zip` → `<outDir>/evidence/{shots,events,traces}/`
- 不写 `--html` 时会删掉上一轮遗留的 `report.html`，并在 `htmlNotice` 里说明
- `--check`：有 `problems` → exit 1；不加 `--check` 时只渲染，不拦

```json
{"runId": "…", "path": "test-report/summary.md", "problems": ["有 1 条失败未定性：CASE-02"], "ok": false}
```

`problems` 的九条来源见 [`docs/01-WORKFLOW.md`](01-WORKFLOW.md) 阶段 8。`path` 跟着 `report.outDir` 走（配了根外绝对路径时返回绝对路径）。

错误码：`content.no-run`（一次运行都没有）、`content.run-not-found`（`--run` 指的 run-id 不存在）。

## pipeline

```bash
aatpy pipeline [--smoke] [--check] [--json]
```

依次调用 `gen.run` → `verify.run` → `run.run` →（有失败时）`triage.run` → `report.run`（`--html` 恒开，`--check` 透传）。

```json
{"ok": false, "stoppedAt": "run", "steps": [{"step": "gen", "exitCode": 0, "data": {}}, …],
 "runId": null, "report": null, "htmlPath": null, "sessionHint": null}
```

- 某一步 `exitCode != 0` → `stoppedAt` 标该步、整体 exit 1
- `run` 的 `exitCode` 是 1（有用例失败）时继续跑到 `triage` 与 `report`，最终 `ok = 没有失败 且 没有 problems`
- **某一步抛 `AatError`（例如没有 facts）时不再输出步骤小结**：错误原样透传，退出码就是该错误的退出码（如 `content.facts-missing` → 1）

## recon

```bash
aatpy recon --url <url> [--name <page>] [--headed] [--json]
```

用系统 Chrome（`browser.channel`）打开页面，`page.evaluate` 收集节点 → 归一成锚点：

```json
{"schemaVersion": 1, "page": "order-list", "url": "https://uat.example.com/order/list",
 "title": "采购订单", "screenshot": ".aat/facts/order-list.png",
 "anchors": [{"id": "anchor-order-list-1", "locator": "getByRole('button', { name: '新建订单' })",
              "source": "recon", "stability": "high", "role": "button", "name": "新建订单",
              "tag": "button", "rect": {"x": 10, "y": 20, "w": 96, "h": 32}}],
 "stats": {"nodes": 42, "anchors": 18},
 "path": ".aat/facts/order-list.json"}
```

锚点 id 规则 `anchor-<page-slug>-<n>`（`page` 由 `--name` 或 URL 最后一段归一，非字母数字换成 `-`）。

错误码：`usage.missing-arg`（缺 `--url`）、`env.playwright-missing`、`env.browser-launch`。

## log

```bash
aatpy log list [--json]
aatpy log show <run-id> [--json]
aatpy log decisions [--kind <kind>] [--json]
```

- `list`：`{"runs": [{"runId","command","startedAt","exitCode","events","incomplete"}]}`（人读只显示最后 15 条）
- `show`：`{"runId","events": [...]}`，事件按 `seq` 顺序
- `decisions`：读 `.aat/decisions/*.json`，输出 `decisionId/kind/createdAt/payload/rationale`

错误码：`usage.missing-arg`（缺 run-id）、`content.run-not-found`、`usage.unknown-subcommand`（exit 2）。

## replay

```bash
aatpy replay [run-id] [--case <CASE-01>] [--list] [--print] [--json]
```

- run-id 缺省取最近一次（有 `results.json` 的目录里字典序最大）
- `--list`：列出这一轮所有带 trace 的用例
- `--print`：只打印回放命令，不启动
- 默认：`python -m playwright show-trace <trace.zip>` 起一个子进程
- `--json` 且没给 `--print` 时，走 `--list` 分支（不启动）

错误码：`content.no-run`、`content.run-not-found`、`content.no-trace`、`usage.case-no-trace`（exit 2）。

## init

```bash
aatpy init [--dir <目录>] [--force] [--json]
```

- 目标目录默认当前目录（`--dir` 相对当前目录）；写入模板：`scope.example.json`、`pytest.ini`、`conftest.py`、`tests/test_example.py`、`support/__init__.py`、`support/evidence.py`、`.aat/config.json`、`plan.example.json`、`.gitignore`
- **拒绝位置参数**：`aatpy init my-e2e` 会报 `usage.unexpected-arg`（exit 2），要用 `aatpy init --dir my-e2e`
- 目标已有 `pytest.ini` 且没 `--force` → `content.already-initialized`（exit 1）

```json
{"path": "/path/to/my-e2e", "written": ["scope.example.json", "pytest.ini", "conftest.py", "tests/test_example.py",
 "support/__init__.py", "support/evidence.py", ".aat/config.json", "plan.example.json", ".gitignore"]}
```

## session

```bash
aatpy session new --name <任务> [--dir <sessions 根>] [--json]
```

- 目录名 `<YYYYMMDD-HHMMSS>-<任务名>`；任务名里 `<>:"/\|?*` 与控制符换成 `_`，合并重复 `_`，截 40 字符
- `--dir` 相对项目根解析，默认 `./sessions`
- 先 `mkdir(exist_ok=False)`，再把模板写进去，最后原子写 `.aat/session.json`（写成功才算会话目录）

```json
{"sessionId": "20261214-111918-订单冒烟", "path": "/…/sessions/20261214-111918-订单冒烟",
 "relativePath": "sessions/20261214-111918-订单冒烟", "name": "订单冒烟", "renamedFrom": null,
 "sessionsRoot": "/…/sessions", "written": ["…", ".aat/session.json"]}
```

错误码：`usage.session-subcommand`（缺/错子命令）、`usage.name-required`、`usage.name-invalid`（名字归一后为空）、`usage.dir-not-directory`、`content.session-exists`（exit 1，不覆盖）。

## install

```bash
aatpy install (--dsh | --codebuddy | --to <skills 目录>) [--name <目录名>] [--force] [--json]
```

- `--dsh` → `~/.dsh/skills`；`--codebuddy` → `~/.codebuddy/skills`；`--to` 用指定目录
- 目标目录名默认 `aatpy`（`--name` 可改）
- 实际写入：`<dest>/aatpy/**`（含 `__pycache__`/`*.pyc` 除外）+ 一份给 agent 读的技能说明（markdown，自包含命令表与 6 问）
- 已存在且没 `--force` → `content.already-installed`（exit 1）；`--force` 只替换 `aatpy/`，保留 `.venv` 这类环境产物

```json
{"dest": "/Users/x/.dsh/skills/aatpy", "files": 51}
```

---

## 错误码总表

`code` 前缀决定退出码（`aatpy/core/errors.py`）：`usage.*` → 2、`content.*` → 1、`env.*` → 3、`human.*` → 4、`internal.*` → 1。

| code | exit | 出现在 |
|---|---|---|
| `usage.unknown-command` | 2 | `main`（未知命令） |
| `usage.unknown-flag` | 2 | `main`（不在白名单的参数，`fix` 列出可用参数） |
| `usage.missing-arg` | 2 | `ingest` / `decide` / `recon` / `log show` |
| `usage.bad-value` | 2 | `run --run` 没给字符串值 |
| `usage.bad-path` | 2 | `ingest --source` 不存在 |
| `usage.bad-file` / `usage.bad-json` | 2 | `decide --file` 不存在/不是合法 JSON/顶层不是对象 |
| `usage.unexpected-arg` | 2 | `init` 传位置参数 |
| `usage.unknown-subcommand` | 2 | `plan` / `log` |
| `usage.session-subcommand` | 2 | `session` |
| `usage.name-required` / `usage.name-invalid` | 2 | `session new` |
| `usage.dir-not-directory` | 2 | `session new --dir` 指向文件 |
| `usage.target-required` | 2 | `install` 没给安装位置 |
| `usage.bad-decision` / `evidence-required` / `evidence-bad` / `evidence-missing` | 2 | `decide` |
| `usage.case-no-trace` | 2 | `replay --case` 没有该用例的 trace |
| `usage.no-python` | 2 | `replay` 找不到 python |
| `usage.generic` | 2 | `usage()` 的默认码 |
| `content.config-bad` | 1 | 任何读配置的命令（`.aat/config.json` 不是合法 JSON / 顶层不是对象 / 读不出来） |
| `content.facts-bad` | 1 | 读 `.aat/facts/*.json` 的命令（有坏文件） |
| `content.plan-missing` / `plan-bad-json` / `plan-changed` / `scope-missing` | 1 | `plan` / `gen` |
| `content.sources-missing` / `draft-missing` | 1 | `plan draft` / `plan fill` |
| `content.facts-missing` / `assert-unsupported` | 1 | `gen` |
| `content.not-generated` | 1 | `verify`（没有/空的/坏掉的 `.aat/gen.json`） |
| `content.run-failed` | 1 | `run`（没跑成） |
| `content.no-run` / `run-not-found` / `no-trace` | 1 | `triage` / `report` / `replay` / `log show` |
| `content.no-cases` / `source-bad` | 1 | `ingest`（0 条用例 / 输入源读不出来） |
| `content.session-exists` | 1 | `session new` |
| `content.already-initialized` / `already-installed` / `source-missing` | 1 | `init` / `install` |
| `content.generic` | 1 | `content()` 的默认码 |
| `env.python-too-old` | 3 | `aatpy/__main__.py`（< 3.10） |
| `env.playwright-missing` / `browser-launch` | 3 | `recon` |
| `env.site-unreachable` / `tests-missing` / `run-report-missing` | 3 | `run` |
| `env.schema-too-new` | 3 | `plan` / `gen`（plan 的 `schemaVersion` 太新） |
| `env.generic` | 3 | `env()` 的默认码 |
| `internal.unexpected` | 1 | `main`（未预期异常，`fix` = "这是 bug，请附 `.aat/logs/` 里的日志提 issue"） |

## 已知契约缺口（如实记录）

这些是当前实现与理想契约的差距，**不要按理想行为写脚本**：

1. **没命令时 `--json` 不输出 JSON**（打印帮助文本，exit 2）
2. **`ingest --out` 可以写到项目根之外**
3. **`runner.kind` / `browser.driver` / `report.kind` 配了不生效**（只有一个实现）
4. **退出码 4 没有产出**：`human.*` 只有映射，没有命令会抛
5. **`install` 只复制 `aatpy/` 与技能说明**：不含 `requirements.txt` 与 `docs/`，目标机要自己备依赖
6. **`<command> --help` 不打印子命令帮助**：只在没有命令时打印

> 最后核对：v0.7.0 · 2026-12-14 · 对应 aatpy 20 命令 / 251 测试
