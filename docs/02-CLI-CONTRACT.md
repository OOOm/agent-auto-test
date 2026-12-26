# 02 · CLI 契约

`aatpy` 是一组幂等命令。**命令名、参数、退出码、`--json` 结构一旦发布就视为契约**，改要同步本文件与 [`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)，并在 [`CHANGELOG.md`](../CHANGELOG.md) 记一条。

本文件的事实来源是 `aatpy/cli/`（`args.py` / `main.py` / `registry.py` / `commands/*.py`）；文档与代码不一致时**以代码为准，并回来改这里**。`tools/check_docs.py`（经 `tools/check_drift.py`）会核对命令清单、参数白名单、布尔集、断言/动作/事件词表、关键章节词与版本页脚。

**执行器支持矩阵**：只有 Node 栈（`runner.kind=playwright-node` + `browser.driver=cli`）。pytest 执行器栈已彻底移除，不再支持；`runner.kind=pytest` / `browser.driver=pytest` 会被拒绝。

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

布尔 flag 集合（与 `args.BOOL` 活跃集对账；这些不需要值）：`json` `check` `smoke` `apply` `force` `dry-run` `help` `html` `list` `print` `no-log` `probe` `with-venv` `headed` `no-ask` `password-stdin` `save-only` `all`。

**参数白名单**（`aatpy/cli/args.py` 的 `COMMAND_FLAGS`）：每个命令只接受下表中列出的参数（**此外都接受全局参数 `--json` `--cwd` `--no-log` `--help`**）；其余一律 `usage.unknown-flag`（exit 2）并打印可用参数。**不认识的参数不再静默忽略**——`aatpy run --case CASE-02` 会直接报错，而不是跑全量。

| 命令 | 白名单参数（此外都接受 `--json` `--cwd` `--no-log` `--help`） |
|---|---|
| `version` `doctor` `plan` `verify` `status` | （无） |
| `ingest` | `--source` `--out` `--probe` `--sheet` |
| `gen` | `--force` `--dry-run` |
| `run` | `--smoke` `--run` `--headed` `--no-ask` `--workers` `--trace` `--timeout` |
| `triage` | `--run` `--apply` |
| `decide` | `--kind` `--file` `--run` |
| `report` | `--run` `--compare` `--check` `--html` `--xlsx` `--standalone` |
| `pipeline` | `--smoke` `--check` |
| `smoke` | `--pages` `--from-facts` `--name` `--smoke` `--headed` |
| `do` | `<动作> [参数]`；`--session` `--headed` `--url` `--timeout` `--all` `--selector` `--nth` |
| `login` | `--url` `--save` `--session` `--timeout` `--captcha-selector` `--captcha-input` `--submit` `--captcha` `--user-selector` `--password-selector` `--user` `--password` `--password-env` `--password-stdin` `--save-only` |
| `recon` | `--url` `--name` `--from-pages` `--only-text` `--workers` `--headed` `--auth-state` `--session` |
| `log` | `--run` `--kind` `--session` |
| `replay` | `--run` `--case` `--list` `--print` |
| `init` | `--dir` `--force` `--base-url` `--profile` |
| `session` | `new` / `adopt`；`--name` `--dir` `--base-url` `--from-assets` `--profile` |
| `install` | `--to` `--name` `--force` `--dsh` `--codebuddy` `--with-venv` |
| `assets` | `export` / `import` / `verify`；`--to` `--from` `--into` |

```bash
$ python3 -m aatpy run --case CASE-02
usage.unknown-flag: 未知参数：--case
修复：aatpy run 只接受：--cwd --headed --json --no-ask --no-log --run --smoke（不认识的参数不再静默忽略）
$ echo $?
2
```

短参数（`-x`）也按未知参数报错；`-h` 与 `-V` 例外，只置 `help`。

## 全局约定

| 项 | 约定 |
|---|---|
| 输出 | 默认人读文本；`--json` 时 **stdout 只有一行 JSON**。诊断信息一律 stderr，不污染 JSON |
| 错误输出 | stderr：`<code>: <message>` + `修复：<fix>`；同时若带 `--json`，stdout 再输出一行 `{"error":{"code","message","fix"},"exitCode":N}`（`exitCode` 是 v0.9.7 加的：PowerShell 等外壳可能把进程退出码吞成 0，读 JSON 更可靠） |
| 退出码 | `0` 成功 / `1` 内容不达标（含 `internal.*`）/ `2` 用法错误 / `3` 环境不满足 / `4` 需人工介入（`login` 的 `human.captcha-required` / `human.login-timeout` 会产出） |
| 退出码被外壳吞了？ | 0.9.6 实测：PowerShell 的 `& aatpy.cmd ...` 有时让调用方拿到 `exitCode 0`（`human.captcha-required` / `env.cli-missing` 都是）。可靠判断：stderr 的 `code:`，或 `--json` 的 `error.code` / `exitCode`（v0.9.7 起）。`aatpy.cmd` 自己用 `goto` + 块外 `exit /b %errorlevel%`（0.9.3 已修），问题在更外层的 PowerShell 包装 |
| 工作目录 | 默认当前目录；`--cwd <dir>` 指定项目根。**不向上搜索**，子目录里跑就是子目录 |
| 参数 | 全局只有 `--json` `--cwd` `--no-log` `--help`；其余按上表白名单，未知即 exit 2 |
| 无参数 | 打印帮助到 stdout，退出码 `2`（带 `--help` 时 `0`）。注意：这种情况下即使写了 `--json` 也是文本 |
| `--help` / `-h` / `-V` | 不带命令：打印帮助；带命令：打印该命令的 name / summary / usage，并自动追加一行 `参数：`（该命令 `allowed_flags` 全量、排序、空格分隔）后 exit 0，**不执行命令**（参数说明见本文件） |
| 幂等 | 同输入重复执行 = 产物相同 + 日志多一条；`gen`/`init` 用 `--force` 才覆盖已存在文件 |
| 干跑 | 只有 `gen --dry-run`：只算清单与 sha256，不写生成物、不写 `.aat/gen.json` |
| 日志 | 每条命令自动写 `.aat/logs/<run-id>.jsonl`，字段见 [`docs/archive/04-AUDIT-LOG.md`](archive/04-AUDIT-LOG.md)；`--no-log` 完全不创建日志。**参数校验在建日志之前**，所以 `usage.unknown-flag` 不留日志 |
| 浏览器会话 | `do` / `login` / `recon` 的 CLI 驱动共用命名会话 `--session <名>`（默认 `browser.cliSession` 或 `default`）；**成功与失败都不隐式关闭**，收尾用 `do close` |

## `.aat/config.json`

缺省值在 `aatpy/core/config.py` 的 `DEFAULTS`，项目里同名键覆盖（深合并一层）。**未写进文件的键用默认值**；文件不是合法 JSON / 顶层不是对象 → `content.config-bad`（exit 1，带文件名与行列号，**不会**静默回退默认值）。

```json
{
  "schemaVersion": 1,
  "baseUrl": "https://uat.example.com",
  "browser": { "driver": "cli", "channel": "chrome", "cli": "npx -y @playwright/cli", "cliSession": "default" },
  "runner": { "kind": "playwright-node", "testDir": "tests", "options": { "tracing": "retain-on-failure" } },
  "report": { "kind": "markdown", "outDir": "test-report" },
  "guards": { "maxP0": 8, "redactLogs": false, "forbidPatterns": ["waitForTimeout", "networkidle"] },
  "evidence": { "shotWaitMs": 3000, "shotStabilize": "load+frames", "shotFullPage": true },
  "sources": { "columns": { "expected": ["实际结果"], "steps": ["复现步骤"] } }
}
```

> **v0.9.19 / #189 新工程默认安全档**：`init` / `session new` 写出的 `.aat/config.json` 显式含 `runner.options: {"tracing":"off","workers":1}`（不传 `--profile` 也一样，全平台统一）；`DEFAULTS` 的缺省仍是 `tracing=retain-on-failure`、不写 `workers`（旧 config/旧生成物逐字节兼容）。`--profile batch-smoke` 兼容保留且与默认等价。`doctor` 不探测 safe-delete（外部删除钩子没有可靠只读探测）。

| 键 | 谁读 | 默认 | 作用 |
|---|---|---|---|
| `baseUrl` | `run` / `doctor`（target 探针） | 无 | 探活（连不上 exit 3）+ 透传 `--base-url` 给 pytest / 生成 `playwright.config.ts` |
| `browser.driver` | `recon` / `doctor` / `do` / `login` 用哪个驱动 | `cli` | `cli` = `@playwright/cli`（不依赖 greenlet）；`pytest` = Playwright Python；其它值 doctor 阻塞 |
| `runner.kind` | `gen` / `run` / `doctor` 用哪个执行器 | `playwright-node` | `playwright-node` 生成 TS 用例并用 `@playwright/test` 跑；`pytest` 生成 pytest 用例；其它值 doctor 阻塞 |
| `browser.cli` | `driver=cli` 时用的命令 | `npx -y @playwright/cli` | 默认 `npx -y @playwright/cli`；`AATPY_NODE` 指向随包 `node_modules` 时 `vendored_cli` 优先用 `<AATPY_NODE>/@playwright/cli/playwright-cli.js`，否则按本项/本机路径；离线包/启动器写 `AATPY_NODE`，**不会自动改 `browser.cli`**；会话名以 `-s=<名>` 插在子命令前 |
| `browser.cliSession` | `do` / `login` / `recon` / `doctor` | `default` | 浏览器会话默认名；必须是非空字符串，否则 `content.config-bad` |
| `browser.timeout` | CLI 单步超时（秒） | 120 | 传给 `CliDriver` |
| `browser.channel` | `recon` / `run` / `plan fill`（标注图） | `chrome` | 没有 Chrome 时改 `msedge` |
| `browser.authState` | `login` 默认保存路径 / `gen`（Node 执行器）/ `recon`（两驱动） | 无 | 未给 `--save` 时用作保存路径；`gen` 用它生成 auth 辅助文件；`recon` 无 `--auth-state` 时用它注入登录态（相对路径按项目根；显式 flag 优先；缺省/`null`/空串/纯空白=未配置；非字符串 → `content.config-bad`；不自动探测默认文件） |
| `browser.aria` | `recon` / `gen`（默认关；`run` / `verify` / `doctor` 不读） | 无（未配置 = 关） | v0.9.17（#180 R1）opt-in 语义适配层（两个键 `browser.aria.enabled` / `browser.aria.presets`）。精确形状：`{"enabled": true, "presets": ["gwt"]}`；`browser.aria` 是对象或 `null`（缺省/`null`/`enabled:false` = 关）；`browser.aria.enabled` 只接受 JSON bool；`browser.aria.presets` 是字符串数组，当前唯一支持 `"gwt"`，重复按首次出现去重、顺序即声明顺序；`enabled:true` + `presets:[]` = 只上核心通用规则。**只要 `browser.aria` 是对象就做结构校验**（`enabled:false` 也校验）；非对象/类型错/未知 preset/未知键 → 既有 `content.config-bad`（exit 1，消息带字段路径，不回显整个 config/凭据）。不写进 `DEFAULTS`、**无新 CLI flag**；只在 `recon`（单页与 `--from-pages`，`load_config` 之后、`resolve_session`/`browser.session`/任何浏览器动作之前）与 `gen`（`load_config` 之后、构建/写任何生成物之前；`--dry-run` 同样拒绝）校验。改配置后要重跑 `gen` 才改变生成物 |
| `runner.testDir` | `run` | `tests` | 用例目录 |
| `runner.options.tracing` | `run`（pytest）/ `gen`（Node 执行器写 `playwright.config.ts` 的 `use.trace`） | 无（Node 缺省 `retain-on-failure`） | pytest：非空时加 `--tracing=<值>`；Node：`off` / `on` / `retain-on-failure` / `on-first-retry` / `on-all-retries` / `retain-on-first-failure`（非法值回退 `retain-on-failure`）。**本机 safe-delete 钩子与 trace 清理打架时设 `"off"`**——写在 config 里，gen/pipeline 不会像手改 `playwright.config.ts` 那样覆盖掉；本轮覆盖用 `run --trace`；新工程（`init` / `session new`）默认写 `tracing:"off"` + `workers:1`；`--profile batch-smoke` 兼容保留（等价别名，见 `## init` / `## session`）；旧 config（`options:{}` / 缺键）仍按缺省 `retain-on-failure` 输出（兼容） |
| `runner.options.workers` | `gen`（Node 执行器写 `playwright.config.ts` 的 `workers`） | 无（Playwright 默认） | 正整数；`1` = 串行（13 条并行关上下文撞 safe-delete 阈值，0.9.6 实测）；非法/缺省不写（旧 config 兼容）。**新工程默认写 `workers:1`**（v0.9.19 / #189）；本轮覆盖用 `run --workers` |
| `runner.options.timeout` | `gen`（Node 执行器写 `playwright.config.ts` 顶层 `timeout`） | 无（Playwright 默认 30s） | v0.9.18 / #184：**秒**（number、非 bool，0 < 值 ≤ 86400）；gen 转毫秒写顶层 `timeout`（如 120 → `timeout: 120000,`）；缺省不写（旧 config 输出逐字节不变）；非法 → `content.config-bad`（exit 1，字段路径点名，不写文件）；**Node-only**（pytest 只校验不消费）；本轮覆盖用 `run --timeout`（CLI > config > 默认） |
| `runner.options.actionTimeout` | 同上 | 无（Playwright 0 → 继承 test timeout） | **秒**（不是毫秒）：`15` → `use.actionTimeout: 15000`（15 秒）；`15000` 是 15000 秒（≈4.2h），**别写 15000**。缺省不写、旧 config/旧生成物逐字节不变（未配时动作等待并入 test timeout，禁用按钮会等到 Test timeout）；非法 → `content.config-bad`；Node-only。建议新工程配 `"actionTimeout": 15` 后重跑 `aatpy gen`（禁用按钮约 15s 报 `element is not enabled`）；校验/Node-only 同 `runner.options.timeout` |
| `runner.options.navigationTimeout` | 同上 | 无 | 秒 → 毫秒写 `use.navigationTimeout`；校验/缺省/Node-only 同 `runner.options.timeout` |
| `runner.options.trace` | `run`（pytest） | 无 | 旧键，仍生效（stderr 一行 warning 提醒改成 `tracing`） |
| `report.outDir` | `report` | `test-report` | 报告目录（返回的 `path` 跟着变） |
| `guards.maxP0` | `plan lint` | 8 | 冒烟上限。**批量冒烟（Excel 整表 13 条全 P0）把它调到 ≥ 条数**；`smoke.too-many` 的 fix 会提示（v0.9.10） |
| `guards.redactLogs` | `main`（建 logger 前） | `false` | `true` = 日志整体裁剪（见 [`docs/archive/04-AUDIT-LOG.md`](archive/04-AUDIT-LOG.md)） |
| `guards.forbidPatterns` | `verify` | 无 | 项目自定义禁用写法，出现在生成物里 → `spec.forbidden` |
| `evidence.shotWaitMs` | `run` → 生成的证据层 | `3000` | 截图前等待预算（ms）；0/非法=不等待。透传 `AAT_SHOT_WAIT_MS`；兼容 0.8.1 的别名 `shotReadyTimeoutMs` |
| `evidence.shotStabilize` | 同上 | `load+frames` | `off` 不等 / `load` 只等 load / `load+frames` 再等 iframe 与 DOM 稳定。透传 `AAT_SHOT_STABILIZE` |
| `evidence.shotFullPage` | 同上 | `true` | 是否整页截图；iframe 页面整页效果不好可设 `false`。透传 `AAT_SHOT_FULL_PAGE` |
| `sources.columns` | `ingest` / `assets` | 无 | 列名同义词覆盖（`assets` 整棵子树放行；值仍做凭据扫描；列名键 `token`/`password` 等按凭据拒） |

`browser.driver` 与 `runner.kind` 都已真实生效（`driver=cli` 走 `@playwright/cli`，`runner.kind=playwright-node` 走 Node 执行器，新建工程默认就是这套组合）。`schemaVersion` / `report.kind` 仍只是声明，换栈要改代码，见 [`docs/archive/05-ADAPTERS.md`](archive/05-ADAPTERS.md)。

## 命令清单（22 个）

| 命令 | 一句话 | 退出码语义 |
|---|---|---|
| `version` | 版本与已实现命令 | 0 |
| `doctor` | 环境自检（按 `runner.kind` × `browser.driver` 的探针矩阵） | 3 = 有阻塞项 |
| `ingest` | 解析 Excel/Word → `.aat/sources/` | 1 = 一条用例都没解析出来 |
| `plan` | `draft` / `fill` / `lint` / `lock` | 1 = 违规或缺前置 |
| `gen` | plan + facts → 用例（pytest 或 Node） | 1 = 缺 plan/facts/未 lock/断言不支持 |
| `verify` | 生成物手改 + 禁用写法检查 | 1 = 有违规 |
| `run` | 执行用例并归一结果 | 1 = 有用例失败或没跑成；3 = 环境 |
| `triage` | 失败归因：规则初判 + 合并决策 | 1 = `--apply` 后仍有未定性 |
| `decide` | 落一条决策（唯一写入口） | 2 = 决策不合法 |
| `report` | 渲染报告 + 交付闸门 + `--compare` 独立 compare.md | 1 = `--check` 有 `problems` / compare 的 base/current 缺或坏（content 1）；2 = `--compare` 用法 |
| `pipeline` | gen → verify → run → [triage] → report | 1 = 停下或有失败/闸门问题 |
| `recon` | 探查页面 → 锚点事实卡（单 URL 或 `--from-pages` 批量） | 3 = 缺驱动 / 打不开页面 / 登录态缺失 / 批量有失败页；2 = 用法/页清单/URL/重名/`--only-text` |
| `log` | `list` / `show` / `decisions` | 1 = run-id 不存在 |
| `replay` | 回放 trace | 1 = 没有 run / 没有 trace |
| `init` | 初始化测试工程 | 1 = 目标已有工程；2 = 传了位置参数 / `--profile` 非法 |
| `session` | `new` 建工作目录会话（`--from-assets` 从资产包建）/ `adopt` 规整已有目录 | 1 = 目录已存在 / 资产错误；2 = 用法/`--base-url` 冲突 / `--profile` 非法 |
| `assets` | 用例资产目录：export / import / verify（第 22 命令；白名单，不含登录态/运行产物） | 1 = 资产/摘要/锚点/lock/目标/凭据错误；2 = 用法/子命令 |
| `install` | 装到 skills 目录 | 1 = 已存在且没 `--force` |
| `do` | 探索动作（9 个动作，跨命令续用会话） | 2 = 用法；3 = 动作/会话失败 |
| `login` | 登录（验证码续跑 / 密码来源 / --save-only） | 4 = 待验证码 / 登录超时；3 = 会话/CLI 失败 |
| `smoke` | 页面清单 → 生成用例 → 跑 → 报告 | 1 = 有页面失败；2 = 用法 |
| `status` | 当前进度 + 下一步 + 跑偏警告 | 0 |

---

## version

```bash
aatpy version [--json]
```

```json
{"version": "0.9.0", "implemented": ["decide", "doctor", "do", "gen", "ingest", "init", "install",
  "log", "login", "pipeline", "plan", "recon", "replay", "report", "run", "session", "smoke",
  "status", "triage", "verify", "version"]}
```

人读：

```
aatpy 0.9.2
已实现：decide, doctor, do, gen, ingest, init, install, log, login, pipeline, plan, recon, replay, report, run, session, smoke, status, triage, verify, version
```

## doctor

```bash
aatpy doctor [--json]
```

探针按 `runner.kind` × `browser.driver` 组装（`aatpy/cli/commands/doctor.py`，顺序固定）：

| 探针 | 何时出现 | 阻塞？ | 看什么 / fix 要点 |
|---|---|---|---|
| `python` | 总是 | 是 | Python ≥ 3.10 |
| `browser` | 总是 | 是 | 系统 Chrome（→ Edge 兜底） |
| `browser-driver` | 总是 | 是 | `driver=cli` → `@playwright/cli --version`；`driver=pytest` → Playwright Python；未知 driver 阻塞 |
| `node` | `runner.kind=playwright-node` | 是 | `node --version`（子进程显式 UTF-8） |
| `playwright-test` | `runner.kind=playwright-node` | 是 | 项目 `node_modules/@playwright/test/cli.js` 或随包 `AATPY_NODE` |
| `pytest` | `runner.kind=pytest` | 是 | `importlib.metadata.version("pytest")` |
| `pytest-json-report` | `runner.kind=pytest` | 是 | `run` 归一结果需要它（#92 一-2 的直接修复） |
| `pytest-playwright` | `runner.kind=pytest` | 是 | page fixture 来自它 |
| `playwright-python` | `runner.kind=pytest` 且 `browser.driver=cli` | 是 | Python 执行器仍需要 Playwright Python（`driver=pytest` 时由 `browser-driver` 覆盖、不重复） |
| `runner` | 未知 `runner.kind` | 是 | 只支持 `playwright-node` / `pytest` |
| `target` | 总是 | 否 | 配了 `baseUrl` 才探连通性；401/403/500 都算可达 |

默认配置（`runner.kind=playwright-node`、`browser.driver=cli`）是 6 个探针：`python`、`browser`、`browser-driver`、`node`、`playwright-test`、`target`。任一阻塞探针失败 → exit 3，`fix` 必须可执行。`requirements-pytest.txt` 随技能目录/离线包提供；离线包默认 Node 栈，另随带 13 个 win_amd64 wheels + 可选 `install-python.cmd`（需离线 Python 栈时显式运行；联网环境也可 `pip install -r requirements-pytest.txt`）；`fix` 指向 Node 栈（`runner.kind=playwright-node` / `browser.driver=cli`）时无需任何额外依赖：

```json
{"ok": false, "blocking": ["browser-driver"], "probes": [
  {"name": "python", "ok": true, "blocking": true, "detail": "3.12.4", "fix": ""},
  {"name": "browser", "ok": true, "blocking": true, "detail": "chrome: /Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "fix": ""},
  {"name": "browser-driver", "ok": false, "blocking": true,
   "detail": "CLI 不可用：dyld: Library not loaded", "fix": "手动跑一次 npx -y @playwright/cli --version 看报错（确认 Node 与 @playwright/cli 已装好）"},
  {"name": "node", "ok": true, "blocking": true, "detail": "v20.11.0", "fix": ""},
  {"name": "playwright-test", "ok": true, "blocking": true, "detail": "/proj/node_modules/@playwright/test/cli.js", "fix": ""},
  {"name": "target", "ok": true, "blocking": false, "detail": "没配 baseUrl（跳过连通性检查）", "fix": ""}],
 "session": {"ok": false, "hint": "提示：当前目录不是会话目录；…"}}
```

`session.hint` 只在目录里没有 `.aat/session.json` 时给出，**不改变退出码**。`target` 永远非阻塞。

## ingest

```bash
aatpy ingest --source <目录|单个文件> [--probe] [--sheet <名>] [--out .aat/sources] [--json]
```

- `--source`：SVN 工作副本下的用例/手册目录，**或单个文件**（`.xlsx` / `.docx`）。目录模式递归扫描，跳过 `.svn`/`.git`/`node_modules`/`.aat`/`__pycache__`/`.idea` 与 Office 锁文件 `~$*`；**单个文件模式只处理该文件**，不扫兄弟文件（只导/只探一份表用 `--source path/to/one.xlsx`，不提供 `--file`，传了会报 `usage.unknown-flag`）
- `--probe`：只探测不落盘，输出每个 sheet 的表头行/认到的列/未识别列 + `unmappedSamples`（每个未识别列最多 3 个非空值样本），以及手册的章节大纲与"引号文案候选"。**这是流程要求的一步**，列认错则后面全错
- `--out`：相对项目根的输出目录，默认 `.aat/sources`（当前不限制越出项目根，别写成 `../xxx`）
- `--sheet <名>`（v0.9.11）：只处理指定的 sheet（名字精确匹配；可逗号分隔多个，如 `--sheet 用例,说明`）；不存在的名字 → warning `sheet.not-found`（`--probe` 也能看到）。`--probe --sheet` 同样只看指定的 sheet
- **用例表判定（v0.9.11 收紧）**：表头要命中 ≥2 列**且含 `id` 或 `title` 类列**；表头单元格必须是短词（原样 >40 字或归一后 >30 字不算表头）——0.9.10 曾把「说明与复用」的「通过标准 | 点击菜单…」行当表头 → 15 条噪声
- 未识别列（如「通过标准」「二级菜单（功能名）」）的值会保真进 `cases[].unmappedValues`（每行只收非空单元格）；`sheets[].unmapped` 仍是列名列表
- 部分 sheet 失败只记 `warnings`，仍 exit 0；`.xls`/`.doc`（97-2003 二进制）不解析，记入 `skipped`，exit 0
- **一条用例都没解析出来 → `content.no-cases`（exit 1）并给三步 `fix`**。注意：这时三份 JSON 已经写出来了（`cases.json` 里 0 条），别把空清单当成"导进来了"
- **Excel 已变更提示（v0.9.15 / #168，C1，非阻断）**：非 `--probe` 的 `ingest` 在覆盖旧 `.aat/sources/index.json` **之前**，把旧 `inputs[].sha256` 与按 `inputs[].path` 解析出的当前磁盘文件比对（相对路径按项目根解析，允许 `..`；缺文件/是目录/读不了 → 静默跳过；不按 mtime 判、不修改 index）。不一致 → 先打 stderr `warning: Excel 已变更，请重新 ingest：<path1>、<path2>（.aat/sources/index.json 记录的 sha256 与当前文件不一致；本次 ingest 会按最新文件刷新 .aat/sources）`；本次成功后 `data` additive `staleInputs: [path,…]`（**仅非空时出现**；解析 `warnings` 与 `index.json` 形状不变）；render 追加 `过期提示：Excel 已变更（…）；本次 ingest 已按最新文件刷新 .aat/sources`。exit code / 错误码不变（**永不阻断**）；`--probe` 不检测、不提示、不落盘；成功后新 index 即当前 sha → 再跑不再提示。`staleInputs` 只在成功 data 里（`content.no-cases` 等错误 JSON 不含）

```json
{"probe": false, "outDir": ".aat/sources",
 "totals": {"files": 1, "sheets": 4, "caseSheets": 3, "cases": 10, "manuals": 1, "manualSections": 8},
 "warnings": [{"file": "…xlsx", "code": "sheet.no-header", "sheet": "说明", "message": "…"}],
 "skipped": [],
 "inputs": [{"path": "…xlsx", "bytes": 9116, "sha256": "13085c8e…", "mtime": "2026-12-11T02:10:53.073Z", "kind": "cases"}]}
```

错误码：`usage.missing-arg`（缺 `--source`）、`usage.bad-path`（路径不存在）、`content.source-bad`（目录在扫描途中被移走/读不出来）、`content.no-cases`（0 条用例）、`usage.unknown-flag`（含 `--file`）。

## plan

```bash
aatpy plan draft [--json]     # .aat/sources/cases.json → plan.draft.json
aatpy plan fill  [--json]     # plan.draft.json + facts → plan.json + .aat/questions/
aatpy plan lint  [--json]     # 规则校验（默认子命令）
aatpy plan lock  [--json]     # 校验 + 冻结 sha256 → .aat/plan.lock.json
```

- `draft`：机械映射（标题/优先级/分类/来源）+ **从 expected / 未识别列抽断言草案**（v0.9.11 R2：`url`←预期URL(hash)、`minRows`←「至少 N 条数据行」、`contains`←功能名/引号文案、`notContains`←错误文案/「不出现「X」」；等待型 `minRows` 排最前）；**v0.9.16 / #176 C**：抽到 `minRows` 且 `expected` 原文**没提**「暂无数据」→ 紧跟 `minRows` 自动补一条 `{"type":"notContains","expected":"暂无数据"}`（仍 `draft:true`，空态文案不同就改/删；原文提到「暂无数据」不自动补、不重复、不自相矛盾；`至少 0 条` 不抽也不补）；**不猜锚点**；每条带 `draft: true`（仍要人确认/补锚点/补 steps）。`plan lint` 不加新规则/warnings，`plan fill` 不改（仍按旧 `expected_to_assert` 重写 `assert`，要保留 draft 断言数组就别用 fill 覆盖）
- `fill`：用 `aatpy/core/match.py` 把步骤绑到锚点，补不上的写进 `.aat/questions/questions.json`，能画图的再画 `.aat/questions/<CASE>-NN.png`；产物是 `plan.json`（带 `draft` 标记的条目不能 lock）。画不出标注图**不阻断**，但 stderr 会有一行 `warning: N 个问题没画出标注图（原因）`
- `lint`：输出 `{"violations": [{"rule","caseId","message","fixHint"}], "cases": n}`，有违规 exit 1；规则见 [`docs/01-WORKFLOW.md`](01-WORKFLOW.md) 阶段 4 与 [`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)
- **`anchor.stale`（v0.9.15 / #168，A）**：`plan lint` 额外宽容读 `.aat/plan.lock.json`（缺/坏 → 当没有）：lock 之后**被引用锚点**（`steps[].anchorId` + `preSteps[].anchorId` + `assert(s).anchorId`，去重）的 `{id: locator}` 摘要变了且每个被引用锚点都仍解析得到 → 追加 plan 级违规 `anchor.stale`（`caseId:null`，消息带「锁定/当前」摘要短前缀与数量、**不回显 locator 值**；fixHint 提 `plan lock`）。优先级/跳过：`anchor.unknown` 优先（有缺失锚点不报 stale）；`lock.hash != plan_hash(plan)` 不判 stale（plan 改过由 `gen` 的 `content.plan-changed` 负责）；旧 lock 无 `anchorDigest`/`anchorCount` 或字段畸形（digest 非 `sha256:<64hex>` / count 非 int）→ 跳过；未引用锚点 locator 变化不报；旧 facts 无 `collectedAt`/`anchorDigest` 照常按 `anchors` 现算；不读 `facts.anchorDigest` 存储值；`lock` 不传 lock → 永不被这条卡死
- **`steps[].force`（#192，opt-in 仅 click）**：boolean，默认 false；true → Node `<loc>.click({ force: true })` / `{ timeout: N, force: true }`，pytest `.click(force=True)` / `timeout=N, force=True`。跳过全部 actionability，可能误点——先看 #187 遮挡诊断，必要时才用。lint 规则 `step.force`（非 bool / 非 click 违规）；`steps[].waitStable` **不受支持**（Playwright 无只跳 stable 的 API）→ `step.waitStable` 违规并指引 `force: true`。无字段旧输出逐字节不变，force 进 plan_hash。
- **v0.9.19 / #189 新 lint 规则（只在字段出现时生效；旧 plan 输出不变）**：`step.nth`（`steps[].nth` 必须是 ≥1 整数；仅 `fill/click/select/check/upload/hover` 且带 `anchorId`）/ `assert.nth`（仅 `visible/hidden/text/value`，`count`/`rowCount`/`contains`/`custom` 等不接受 nth；1-based）/ `case.timeoutMs`（`cases[].timeoutMs` 必须是 1–3600000 的整数毫秒；Node-only，pytest 的 gen 直接报 `content.assert-unsupported`）/ `assert.inputValueContains`（只支持整页，不接受 `anchorId`）。`nth` 只给该 `anchorId` 的 locator 追加 `.nth(n-1)`，不改 `anchor.id`/`anchorDigest`/lock 语义（字段进 `plan_hash`，需重新 `plan lock`）
- **#191 新 lint 规则（Node-only，只在字段出现时生效；旧 plan 输出不变）**：`case.preSteps` / `case.storage` —— `cases[].preSteps`（可选数组，复用 `steps` 的 step 形状与 `step.action`/`step.waitUntil`/`step.timeout`/`step.nth` 规则，无新动作；`preSteps[].anchorId` 纳入被引用锚点快照）/ `cases[].storage`（`{"localStorage"|"sessionStorage": {"<键>":{"env":"VAR"}}}` 加可选 `origin`；值禁止字面量，环境变量名须匹配 `^[A-Za-z_][A-Za-z0-9_]*$`，至少含 `localStorage`/`sessionStorage` 之一；`origin` 经 `urlsplit` 校验/归一，拒 userinfo、校验端口、去默认端口、保 IPv6 方括号）。Node 生成 `page.addInitScript` + preSteps 于正常 steps 之前；含 `storage` 的 plan 在 gen 强制 `trace: "off"`、`run` 强制 `--trace=off`（避免 env 值写入 `trace.zip`）；pytest 栈 gen 报 `content.assert-unsupported`。字段进 `plan_hash`，`schemaVersion` 不变
- `lock`：**写 `anchorDigest` + `anchorCount`（v0.9.15 / #168，A）**——被引用锚点去重后按当前 facts 解析 `locator`，`{id: locator}` 规范 JSON（`sort_keys=True,separators=(",",":"),ensure_ascii=False`）sha256 即 `anchorDigest`（与 `_meta.pages[].anchorDigest` / `facts.anchorDigest` 同一 `anchor_digest` 函数），`anchorCount`=去重后的被引用锚点数。仅当 plan 引用了 ≥1 个锚点**且**每个被引用锚点在当前 facts 都能解析到非空 `locator` 才写两字段；否则两字段都不写（无锚点 plan / facts 为空 → 与旧 lock 同形）。`hash` 仍只算 plan（**语义不变**，同一 plan 新旧版同值）；`cases`/`lockedAt`/`schemaVersion` 不变。有快照时 `--json` data 追加 `anchorDigest`/`anchorCount`、文本追加 `  锚点摘要：{anchorDigest}（{anchorCount} 个被引用锚点）`；无快照时输出与旧版逐字相同。**`plan lock` 不传 lock → `anchor.stale` 永不阻断重新 lock**（刷新摘要；其它 lint 违规照旧阻断）
- `lock`：**先要求一条 `scope` 决策**（否则 `content.scope-missing`）；通过后写 `.aat/plan.lock.json`

```json
{"locked": true, "hash": "sha256:3fa8da4d…", "cases": 1, "path": ".aat/plan.lock.json",
 "schemaVersion": 1, "lockedAt": "2026-12-14T11:19:12+08:00",
 "anchorDigest": "sha256:…", "anchorCount": 2}
```

> `anchorDigest` / `anchorCount` 仅当有可解析的被引用锚点时出现（additive）；`hash` 仍只算 plan，plan 未变时与旧版同值。旧 lock 无两字段 → lint/gen 跳过 stale 检查（旧行为）。

错误码：`content.plan-missing`、`content.plan-bad-json`、`env.schema-too-new`（plan 的 `schemaVersion` 比工具新）、`content.draft-missing`、`content.sources-missing`、`content.scope-missing`、`usage.unknown-subcommand`（exit 2）。

## gen

```bash
aatpy gen [--dry-run] [--force] [--json]
```

只读已 lock 的 `plan.json` + `.aat/facts/*.json`，按 `runner.kind` 写：

- `runner.kind=playwright-node`（默认）：`tests/<feature-slug>.spec.ts`、`support/evidence.ts`（+ 配了 `browser.authState` 时的 `support/auth.ts`）、`playwright.config.ts`
- `runner.kind=pytest`：`tests/test_<feature-slug>.py`、`support/evidence.py`（模板原样拷贝）、`support/pages/<feature-slug>.py`（只挑 `stability: high` 且被引用到的锚点，最多 8 个）
- **0.10.1 · auth-state 恢复与登录页事实卡**：`apply_storage_state` 在 addInitScript 之后、同 URL 的 `goto` 后显式 `page.reload()`（仍走弹窗重试），保证 hash-route SPA 的 init script 真正执行。带 auth-state 的 recon 若事实卡疑似登录页（password / 登录文案 + 锚点少 / URL login 段）→ 不写/不覆盖该页 facts，按既有 `env.cli-failed` 失败（批量为该页 failed，其余页继续）；不带 auth-state 命中仅 additive `warnings:["looks-like-login-page"]` + stderr 提示。不新增错误码/flag；正常 facts 字段不变。
- **ARIA 语义适配层（v0.9.17 / #180 R1，`browser.aria` opt-in）**：启用时 Node 多生成 `support/aria.ts`（`generated:true`；`const ARIA_SCRIPT = <可逆的 aria_init_script(config) 原文>`、auto fixture `ariaPatch` 在用例体/首个 goto 前 `page.addInitScript({ content: ARIA_SCRIPT })`；spec 改为 `import { test, expect, shot } from '../support/aria'`，aria.ts 以 `./auth`（配了 `browser.authState`、仍生成 `support/auth.ts`）或 `./evidence` 为 base 继承 test；`support/auth.ts` 与 `playwright.config.ts` 内容不因 aria 改变）。启用时 pytest 多生成 `support/aria.py`（`generated:true`；`ARIA_SCRIPT = <同一原文>` + `@pytest.fixture(autouse=True)` 的 `aat_aria_patch(page)` 调用 `page.add_init_script(script=ARIA_SCRIPT)`），测试模块在既有 import 后、`FEATURE` 前多一行 `from support.aria import aat_aria_patch  # noqa: F401`（**不删** `support.evidence` import；`support/pages`/`support/evidence.py` 不变）。两栈内嵌同一字符串（由同一 helper 读出）；默认关时不生成 `support/aria.*`、不改 import、旧生成物逐字节不变。`browser.aria` 非法 → `content.config-bad`，在构建/写生成物前拒绝（`--dry-run` 也不写盘、不写 `.aat/gen.json`）。无新 flag/依赖；改配置后必须重跑 `gen`（`run`/`verify` 不读该配置）；旧 plan/lock 无需改、无需重新 lock |
- **步骤超时 / 等待与 Node 超时配置（v0.9.18 / #184）**：`steps[].waitUntil`（仅 goto：`domcontentloaded|load|networkidle`）与 `steps[].timeout`（毫秒，1–600000，仅 goto/fill/click/select/check/upload/hover/waitForResponse）两栈同语义渲染（Node `page.goto("/x", { waitUntil: "domcontentloaded", timeout: 15000 })` / `.click({ timeout: 15000 })`；pytest `page.goto("/x", wait_until="domcontentloaded", timeout=15000)` / `.click(timeout=15000)`）；无字段时旧输出逐字节不变。lint 已拒的非法值绕过到 gen → `content.assert-unsupported`（不写任何生成物）。Node 另由 `runner_timeout_ms(config)` 把 `runner.options.{timeout,actionTimeout,navigationTimeout}`（秒）校验并转毫秒写进 `playwright.config.ts`（顶层 `timeout` / `use.actionTimeout` / `use.navigationTimeout`）；缺省不写，非法 → `content.config-bad` 不写文件；pytest 只校验不消费（Node-only）。**S3 / D 切**：超时的唯一校验/解析在 `aatpy/core/wait.py`（step = `steps[].timeout` 毫秒；case = `cases[].timeoutMs` 毫秒；global = `runner.options.timeout` / `run --timeout` / Playwright 默认 30s；`env.node-timeout` 只是子进程硬限，不是测试超时）；`resolve_test_timeout_ms` 是唯一优先级实现；旧 `gen.case_timeout_ms` / `gen.step_options` / `config.runner_timeout_ms` 为同名兼容 wrapper。
- **v0.9.19 / #189 `nth` / `inputValueContains` / `cases[].timeoutMs`**：`steps[].nth` / `asserts[].nth` 两栈渲染 `.nth(n-1)`（Node `page.getByRole('button', { name: '带入', exact: true }).nth(1).click()` / pytest `page.get_by_role(...).nth(1).click()`；在动作 options 之前；无 nth 输出逐字节不变）。`inputValueContains`：Node `expect.poll(..., { timeout: 5000 })`、pytest `page.wait_for_function(..., arg=expected, timeout=5000)`（固定 5000ms，整页 `input, textarea, select` 的 DOM `.value` 任一 includes；失败文案 `inputValueContains 失败：5s 内页面没有任何 input/textarea/select 的 value 包含 "<expected>"`，不回显页面值）。`cases[].timeoutMs`（1–3600000 整数毫秒）：Node 在 test 函数体 `try {` 之前生成 `test.setTimeout(ms);`；pytest 的 gen 直接报 `content.assert-unsupported`（`runner.kind != playwright-node` 且任一 case 有 `timeoutMs`；错误文案说明只在 Node 执行器生效，fix 引导改 `steps[].timeout` 或 `runner.kind`；不再 warning 后忽略）。绕过 lint 的非法值（nth/timeoutMs）→ `content.assert-unsupported`，不写任何生成物。
- `.aat/gen.json`（`{"schemaVersion":1,"planHash":"sha256:…","files":[{"path","sha256"}]}`，可选 `stale:[{path,sha256}]`；`verify` 靠它发现手改）
- **gen 清理旧生成物（0.10.1 / #215 2a）**：成功写盘后，对上一版 `.aat/gen.json` 的 `files` 或 `stale` 里**不在本次 `files`**、且 path 属于 `tests/` 或 `support/` 的文件：磁盘存在且 sha256 与上版记录一致 → 删除（`data.removed` 按路径升序列出；文本加 `清理 N 个旧生成物`；删除后 `tests/`/`support/` 下变空的子目录一并删，顶层不删）；磁盘不存在 → 静默跳过；磁盘被手改（sha 不符）→ **不删**，stderr `warning:` + `data.warnings` 的 `{code:"stale-hand-edited",paths}`，并 additive 写进新版 manifest 的 `stale`（`verify` 对仍在磁盘上的 `stale` 报 `gen.hand-edited`；后续 gen 会继续保留/携带它，不会静默消失）。`tests/`、`support/` 之外的生成物（如 `playwright.config.ts`）永不删除。`--dry-run` 不删文件、不写 manifest（`data.removed=[]`，additive `data.wouldRemove` 预测，文本 `将清理 N 个旧生成物`）。旧清单无 `planHash` 时照旧兼容。

```json
{"written": [{"path": "tests/test_首页.py", "sha256": "sha256:…", "bytes": 1234}],
 "skipped": [{"path": "support/evidence.py", "reason": "已存在且内容一致"}],
 "files": ["tests/test_首页.py", "support/evidence.py"],
 "dryRun": true}
```

- `assert` 支持单对象或非空对象数组，按顺序渲染：`shot(..., 99, "断言前：type+type")` 只发一次（全部断言之前）；**全部断言通过后**再补 `shot(..., 101, "断言后：全部断言通过")`（v0.9.16 / #176 A，`try` 内、断言后、失败分支前；通过用例的最后一张截图）；失败仍走异常分支 `shot(..., 100, "失败")` 再 re-raise（无 101）。`minRows` 只数**数据行**（排除 AntD 占位/测量行等 + 单格 `td[colspan]` 启发式，`rowCount` 不变；口径与边界见 [`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)）；**旧 plan 不用改/不用重新 lock**，重跑 `aatpy gen` 即得带 101 的新生成物（未手改自动覆盖；旧 run 不补 101）
- `contains` / `notContains` 无锚点（正文包含/不包含）；`custom` 按 `language` 分流：`python`（默认）只由 Python 渲染器生成，`js` 只由 Node 渲染器生成
- 跳过规则：内容一致 → 跳过；内容不同且不是上次 `gen` 写的（`sha256` 对不上）→ 跳过并提示加 `--force`

- **`content.anchor-stale`（v0.9.15 / #168，A）**：`gen` 在 `assert_lock_matches` 通过后按 `anchor_stale(plan, facts, lock)` 现算被引用锚点摘要；与 `plan.lock.anchorDigest` 不一致 → `content.anchor-stale`（exit 1；message 带「锁定/当前」短前缀与 `N 个被引用锚点`；fix 提 `plan lint` / `plan lock` / 「不写生成物」）。检查顺序固定：`check_gen_asset_meta`（`content.asset-anchor-mismatch`/`content.asset-invalid`）→ `facts-missing` → `assert_lock_matches`（`content.plan-changed`）→ **`anchor-stale`** → 构建/写生成物。该 raise 发生在 `plan_files` / `write_files` / `.aat/gen.json` 之前 → **不写任何生成物、不写 gen.json、不留半成品**；`--dry-run` 同样 raise（校验先于差异计算）；不自动重绑/不自动重 lock、无 `--force` 绕过；旧 lock 无锚点字段 → 跳过（旧行为）；`anchor.unknown` 只在 `plan lint`（gen 不跑 lint）。
- **`sources-stale` 警告（v0.9.15 / #168，C2，非阻断）**：在全部阻塞检查（`check_gen_asset_meta` → `facts-missing` → `plan-changed` → `anchor-stale`）之后、返回前，若 `.aat/assets-meta.json` 存在，比较当前 `.aat/sources/index.json inputs[]` 与 `meta.sources` 的 `{path: sha256}`：不一致（改 sha / 增删 path）→ stderr `warning: 资产/plan 可能过期：源 Excel 已变更（.aat/sources/index.json 与 .aat/assets-meta.json 的 sources 不一致）：<paths>；请重新导出资产 aatpy assets export --to <新目录>.assets`；`data` additive `warnings: [{code:"sources-stale", paths:[升序], message:…}]`（**仅非空时出现**，干净会话无 `warnings` 键）；render 末尾追加 `警告：{message}（{paths}）`。**非阻断**：exit 0、照常生成；`--dry-run` 同样提示；无 `.aat/assets-meta.json`（fresh 会话）不比较；meta 坏/无 sources、index 缺/坏/`inputs` 非 list → 静默 `[]`（不新增错误）；**不读磁盘上的 Excel 文件**（换机器/资产导入 → 不误报）；既有资产/plan 错误先抛（抛错时不走到 warning）。
 错误码：`content.plan-missing`、`content.plan-bad-json`、`env.schema-too-new`、`content.facts-missing`、`content.plan-changed`（plan 改了没重新 lock）、`content.anchor-stale`（facts 被引用锚点摘要与 `plan.lock.anchorDigest` 不一致；写生成物前拦、不自动重绑/不自动重 lock）、`content.assert-unsupported`（`api`/`poll`、缺锚点、`custom` 缺 `snippet`、`custom` 语言与执行器不匹配）、`content.config-bad`（`browser.aria` 形状/类型/未知 preset/未知键非法；在写生成物前拦）。

## verify

```bash
aatpy verify [--json]
```

只读 `.aat/gen.json` 里的清单，逐条查：

| rule | 含义 | 修复 |
|---|---|---|
| `gen.missing` | 生成物不见了 | 重跑 `aatpy gen` |
| `gen.hand-edited` | sha256 与 `gen` 记录不一致；或 manifest.stale 里的旧生成物仍在磁盘（gen 没删的手改旧文件） | 改 plan 后重跑 `gen`；旧文件确认无用后手动删除或改回旧生成内容再 `gen` |
| `spec.forbidden` | 出现 `wait_for_timeout` / `networkidle` / `.catch(`，或命中 `guards.forbidPatterns` | 用 `expect` 自动等待；确要保留就先删掉那条配置并写明理由 |
| `spec.no-assert` | `tests/` 下的文件没有 `expect(` / `expect.poll(` / `wait_for_function(`（v0.9.19 `EXPECT_RE` 认可后两者） | 没有断言的用例不算用例 |
| `spec.custom-snippet` | `custom` 断言的 `snippet` 为空（`assert` 数组逐条检查） | 把人工断言写进 `assert.snippet` |

```json
{"violations": [], "checked": 3}
```

**没有生成物清单时不放行**：`.aat/gen.json` 不存在 / 坏掉 / 空 → `content.not-generated`（exit 1），不会再返回 `checked: 0` 的假绿。

**v0.9.19 / #189 `EXPECT_RE`**：`\bexpect\(` / `\bexpect\.poll\(` / `\bwait_for_function\(` 都算断言；`FORBIDDEN` 不变（新生成物不含 `.catch(`/`wait_for_timeout`）；既无 `expect(` 也无后两者的文件仍报 `spec.no-assert`。

**v0.9.18 / #184：`networkidle` 只放行 goto 的合法写法**——扫 `spec.forbidden` 前剥掉 `waitUntil: "networkidle"` 与 `wait_until="networkidle"` 两种（单/双引号都认）；其它位置（如 `wait_for_load_state("networkidle")`）仍报 `spec.forbidden`。`verify` 读 `plan.json` 用 `utf-8-sig`（带 BOM 的手写 plan 也能读）。

## run

```bash
aatpy run [--smoke] [--run <run-id>] [--headed] [--no-ask] [--workers <n>] [--trace <mode>] [--json]
```

- `--smoke`：pytest 路径加 `-m smoke`；Node 路径只跑打了 `@smoke` 的用例
- `--run`：指定 run-id（默认 `<YYYYMMDD-HHMMSS>-<4hex>`）；只写 `--run` 不给值 → `usage.bad-value`（exit 2），不会被当成布尔
- `--headed` / `--no-ask`（0.10.1 / #215 P1）：优先级 `--headed` > `.aat/decisions/` 最新 `kind=scope` 决策的 `payload.headed`（bool）> `--no-ask` > `runner.options.headed` > 交互询问（仅 stdin TTY 且非 `--json`）；非 TTY / `--json` 永不打印询问。scope 的 `headed` 就是开工第 7 问的答案，压过 `--no-ask`/config；`--no-ask` 仍压过 `runner.options.headed`（旧合同不变），只是不问。坏 JSON / 非 scope / `headed` 非 bool 忽略（回退旧行为）；`--headed` 显示浏览器窗口（Node 与 pytest 两执行器均生效：pytest 命令末尾追加 `--headed`）
- `--workers <n>`（v0.9.10，Node 执行器）：本轮加 `--workers=<n>`；`--workers 1` 串行（13 条并行关上下文会撞 safe-delete 的批量阈值）。pytest 执行器不支持（没装 pytest-xdist）→ `usage.bad-value`；非法值同样 `usage.bad-value`
- `--trace <mode>`（v0.9.10）：本轮覆盖 trace——Node 加 `--trace=<mode>`，pytest 用 `--tracing=<mode>`；值：`off` / `on` / `retain-on-failure` / `on-first-retry` / `on-all-retries` / `retain-on-first-failure`；非法值 → `usage.bad-value`。只影响本轮，不改 config / 生成物
- `--timeout <秒>`（v0.9.18 / #184，**Node-only**）：正数（int/小数）秒，0 < 值 ≤ 86400，否则 `usage.bad-value`；只覆盖 **test 级**超时，Node 在 `playwright test` 命令行追加 `--timeout=<round(秒*1000)>`。不改 config / 生成物；pytest 栈给 `--timeout` → `usage.bad-value`（用 `steps[].timeout` 或改 Node），在启动进程/写结果前拦。优先级单一实现：`aatpy.core.wait.resolve_test_timeout_ms`（`cases[].timeoutMs` > CLI `--timeout` > `runner.options.timeout` > Playwright 默认 30s；`test.setTimeout` 覆盖 test 级；`steps[].timeout` 是动作级、只覆盖该 action、可能先触发）。`--timeout` 的校验/解析在 `aatpy.core.wait.parse_run_timeout_flag`（非法仍抛 `usage.bad-value`）。**不改** `node_runner` 子进程硬上限 `env.node-timeout`（默认 1800s）——是两个旋钮，多用例 × 长 timeout 可能先撞子进程上限。`steps[].waitUntil` / `steps[].timeout` 是 step 级、两栈都生效；`runner.options.timeout`（秒）/actionTimeout/navigationTimeout 是 Node-only（pytest 用 step 级）。
- **动作超时 `runner.options.actionTimeout`（0.10.1 / #215 P1，仅文档口径）**：单位**秒**，Node-only，gen 写 `use.actionTimeout`（`15` → `15000` ms；`15000` 会被当 15000 秒，不要写）。**不改默认**：未配置仍不写 `use.actionTimeout`（Playwright 0 → 继承 test timeout；旧工程输出/行为不变）。建议新工程在 `.aat/config.json` 配 `{"runner":{"options":{"actionTimeout":15}}}` 后 `aatpy gen`；禁用按钮约 15 秒报 `element is not enabled`，而不是等 test timeout。无新 flag。
- **safe-delete 命中提示（v0.9.19 / #189，additive）**：`run`（Node 与 pytest 两条路径）写 results 前调用 `triage.safe_delete_hint`；只有 `status=="failed"` 的 case 的 error 文本（`detail` 非空用 detail，否则 `message + " " + stackFirstLine`）含 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` 或匹配 `Tearing down .*exceeded` 时才命中（不把其它失败算进去）→ `results.json` 顶层 additive `hints:[{code:"safe-delete-fix",cases:[…],message:"疑似 safe-delete 清理假红（命中 CASE-05、CASE-09）。修法：把 .aat/config.json 的 runner.options 设为 \"tracing\": \"off\" 与 \"workers\": 1 → aatpy gen → aatpy run；…"}]`、`--json` data 增同一 `hints`、render 在「下一步」后追加 `提示：<message>`。无命中 data/render/results 逐字节同旧；旧 results 不迁移/不改写；不改 exitCode/错误码；message 是固定模板（括号里填实际命中的 case id（与 cases 同一列表），无页面值/secrets）；`_scrub_run_doc` 不改。
- **run 前置新鲜度校验（0.10.1 / #215 2b，`--smoke` 与 pytest/Node 两条路径同样生效）**：在写 `.aat/runs/<id>` 之前、启动任何执行器之前调用 `core.gen.check_run_freshness(root, plan)`：① `.aat/plan.lock.json` 存在且 `lock.hash != plan_hash(plan)` → `content.plan-changed`（exit 1；fix `重新 aatpy plan lock → aatpy gen`）；② `.aat/gen.json` 存在 → 逐条校验 `files[].path` 存在且 sha256 与记录一致，或 manifest 的 `stale` 里仍有旧生成物在磁盘上（gen 未删的手改文件），或 additive `planHash` 与当前 `plan_hash(plan)` 不一致（旧 gen.json 没有 `planHash` 字段 → 不比、不拒跑）→ `content.not-generated`（exit 1；fix `重跑 aatpy gen`）；③ lock 或 gen.json **缺失** → 不报（保持旧 fixture 直接 run 的兼容行为）；但 lock/gen.json 存在而 `plan.json` 缺失/读不出来 → 无法证明新鲜，同样失败（有 lock → `content.plan-changed`，仅有 gen.json 的 `planHash` → `content.not-generated`）。校验失败不建 run 目录、不写 results、不执行用例；不改 plan_hash/lock/anchorDigest 算法与已 lock 的 plan 格式。
- **auth-state 过期预警（v0.9.18 / #184，仅 stderr）**：`load_config` 之后、任何可达性检查/子进程之前，读 `browser.authState` 指向文件的 cookies/localStorage/sessionStorage 里的 JWT `exp`：已过期 → `warning: 登录态已过期（expiresAt=…）…`；24h 内 → `warning: 登录态将在 24 小时内过期（expiresAt=…）…`（code 名 `auth-state-expired` / `auth-state-expiring` 只在 message 文档里，无新事件/字段）。无 authState/坏 JSON/无 JWT/无 exp → 静默；不改 exit code、不进 results、`--json` stdout 不变。
- **准备步骤引用**（最近准备步骤引用）：当存在 `.aat/login/state.json` 或 plan 引用到锚点的 `.aat/facts/*.json`（且带 `runId`）时，`results.json` 额外写 `setup`（`login` / `recon`），没有则**不写该键**（旧形状不变）；`setup.login` 取最近一次成功 login 的 `state.json`（含 `--save-only`），不校验本轮 `browser.authState`；它是最近准备步骤引用，不是本轮实际使用证明（见 [docs/archive/04-AUDIT-LOG.md](archive/04-AUDIT-LOG.md)）
- pytest 拼出的命令：`python -m pytest <testDir> -q --json-report --json-report-file=<raw/report.json> -p no:cacheprovider [--output=<run>/test-results] [--tracing=…] [--browser-channel=chrome] [--base-url=…] [-m smoke] [--headed]`（`--headed` 在末尾；两执行器均生效）
- Node 拼出的命令：`node node_modules/@playwright/test/cli.js test [--headed] --output=<run>/test-results --reporter=json`（项目/随包没有 `cli.js` 时回退 `npx playwright test`）
- 追踪参数优先读 `runner.options.tracing`；只写了旧键 `runner.options.trace` 仍生效，但 stderr 会提示迁移
- 证据环境变量：`AAT_SHOTS_DIR`、`AAT_EVIDENCE_DIR`（由 `support/evidence.py` 读取）

```json
{"runId": "20261214-111912-030f",
 "summary": {"total": 7, "passed": 7, "failed": 0, "skipped": 0, "flaky": 0},
 "results": ".aat/runs/20261214-111912-030f/results.json",
 "exitCode": 0}
```

错误码：`env.site-unreachable`（配了 `baseUrl` 但连不上）、`env.tests-missing`（没有测试目录）、`env.run-report-missing`（pytest 没产出 JSON 报告）、`env.node-missing` / `env.node-timeout`（Node 执行器）、`content.run-failed`（pytest 退出码不是 0/1，或收集到 0 条用例）——**都是"这一轮没跑成"，不会假装成功**。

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

`--apply` 后：`items[].class` 来自本轮 `decide --kind triage`（只认同一 `runId`，其它轮次的决策计入 `ignoredDecisions`）；仍有 `未定性` → exit 1。`triage` 不读 `results.json.setup`。

**v0.9.18 / #184 规则与 traceHint**：新增 `test-timeout`（A 0.4）、`test-timeout-env`（C 0.3）、`locator-timeout`（A 0.8）三条规则（顺序在 rate-limit 之后、locator-missing 之前）；`timeout-no-network` 的 why 去掉「没有请求记录」的假话；`cases[].error.detail` 存在时用它分类（否则仍 `message + " " + stackFirstLine`）。`triage` 读 config 的 `runner.options.tracing`（旧键 `trace` 也算，只认显式 `"off"`）；`tracing="off"` 且有超时类规则命中 → additive 顶层 `traceHint{code:"trace-off",cases:[…],message:…}`，render 在 items 后打印 `提示：<message>`；其它情况无该键。

错误码：`content.no-run`（还没有任何 `results.json`）、`content.run-not-found`。

## decide

```bash
aatpy decide --kind <scope|case|triage|patch|stop> --file <json> [--run <run-id>] [--json]
```

**模型唯一的写入口。** 校验：

- `kind` 必须在词表内；`rationale` ≥ 20 字符
- `kind=triage` 必须带 `evidence[]`：项目内相对路径且文件真实存在；`payload.caseId` 必填、`class` 必须是 `A`/`B`/`C`/`未定性`（缺/非法 → `usage.bad-decision`，不再静默写一条没有 caseId 的废决策）
- `--file` 读入按 **`utf-8-sig`**（容忍 Windows PowerShell `Set-Content -Encoding UTF8` 写出的 BOM）；输入文件就是 **payload 本体**（`caseId`/`class`/`action`/`rationale`/`evidence` 写在顶层）；照 decision 记录形状写的 `{schemaVersion, payload:{...}, rationale, evidence}` 也接受（自动解包，`rationale`/`evidence` 从外层带上）
- `triage --apply` 兼容历史记录里把业务字段包在 `payload.payload` 的嵌套 payload（旧版本模型照 decision 记录形状写输入留下的）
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
aatpy report [--run <run-id>] [--compare <baseRunId>] [--html] [--xlsx] [--standalone] [--check] [--json]
```

- 写 `<report.outDir>/summary.md`（默认 `test-report/summary.md`）；`--html` 额外写 `report.html`（自包含、零外链）
- **灯箱预览（v0.9.12 R1）**：`report.html` 的截图缩略图可点开浮层放大——上一张 / 下一张、`←` `→`、`ESC` / 点遮罩关闭、caption；纯内联 JS/CSS、无外链；原链接（`evidence/shots/…`）保留，无 JS 时仍能直接开图
- **截图时机 caption（v0.9.16 / #176 A）**：`summary.md` / `report.html` / `report-share.html` 共用 `shot_step_label()`——`step=99`→「断言前」、`step=101`→「断言后」、其它（含 `100`）→「第 N 步」+ label（`100` 仍是 `第 100 步 · 失败`，`101` 是 `断言后 · 断言后：全部断言通过`）。证据按 `shotIndex` 顺序渲染（= 执行序 99 → 101 / 99 → 100），**不按文件名字典序**。xlsx 证据索引不改列：仍是 step 数字 + label（`101 | 断言后：全部断言通过`）。`--check` **不加规则**：通过用例「只有 99」（旧 run）或「99+101」都 `problems == []`；旧 run 兼容
- `--xlsx`（v0.9.12 R2）：额外写 `<report.outDir>/report.xlsx`——5 个 sheet：**汇总 / 用例明细 / 失败归因 / 覆盖 / 证据索引**；纯标准库 `zipfile` + OOXML（不加依赖）；数字与 `summary.md` 一致、不另造字段；不嵌截图（只给相对路径）；JSON 回 `xlsxPath`
- `--standalone`（v0.9.12 R3）：额外写 `<report.outDir>/report-share.html`——**单文件分享版**（CSS/JS 内联 + 截图 base64 内嵌；不依赖 `evidence/`）；trace / 事件流 / 原始 results 不在本文件（见原 `test-report/`）；也会写普通 `report.html`；JSON 回 `standalonePath` / `standaloneBytes`；CLI 行给文件大小。**截图属页面内容：外发前仍要人工审（docs/06 N7）**
- **准备步骤**：`results.json` 带 `setup` 时，报告在「结果」之后、「失败归因」之前渲染 `## 准备步骤（setup）`（HTML 为 `<h2>准备步骤</h2>`），列出 login / recon 的 run-id 与 browserSessionId，并在列表后附说明：准备步骤是最近准备步骤引用，`setup.login` 取最近一次成功 login 的 `.aat/login/state.json`，不校验本轮 `browser.authState`；页面事实卡只列被 plan 引用到锚点且有 `runId` 的项；不代表本轮实际使用；无 `setup` 时输出与旧版一致（无说明/无空节）
- 证据跟着报告走：`.aat/runs/<id>/shots/`（PNG 原样；`index.jsonl` 归档副本逐行清洗 `label`，旧 run 再洗；**坏行（JSON 语法坏行、非对象行、`label` 非字符串/缺失行）跳过**，合法 object+字符串 label 行保留其余字段；当前 run 无源 `shots/index.jsonl` 时上一轮归档 index 不会被清理（既有不批量删除行为；外发前重新生成报告或清理旧 `test-report/`））、`events/`（复制前再脱敏一次：**old-main 绝对 URL 凭据**（userinfo / 凭据 query / fragment）；**相对/嵌套 URL 为 N8 ①/③ accepted residual**（不自动结构遮罩/不递归）；非 URL 页面/console 文本保留）、`test-results/**/trace.zip`（原样）→ `<outDir>/evidence/{shots,events,traces}/`；源 `.aat/runs/<id>/shots/` 不改
- 不写 `--html` 时会删掉上一轮遗留的 `report.html`，并在 `htmlNotice` 里说明
- **`--compare <baseRunId>`（v0.9.13 / #146）**：current=`--run` 或最近一次运行；读 base/current 的 `.aat/runs/<id>/results.json`，写独立 `<outDir>/compare.md`（默认 `test-report/compare.md`）；`--json` 增 `comparePath` 与 `compare`；文本 render 增 `对比：<comparePath>`；**默认 `summary.md`/`report.html`/`report.xlsx`/`report-share.html` 与不传 `--compare` 时逐字节相同**；差异不失败（exit 0；有 `--check` 仍只看当前 report `problems`）；不传 `--compare` 不写/不删旧 compare.md；`--compare` 每次覆盖 compare.md。`compare` schema：`{schemaVersion:1, baseRunId, currentRunId, sameRun, summary:{base,current,delta}, cases:{baseTotal,currentTotal,fixed,regressed,new,removed,unchanged,changed}, provenance:{base,current,sameAssetDigest,changed}, collectError:{base,current}, warnings}`；`summary` 取各 run `summary` 的 total/passed/failed/skipped（缺省 0，不按 cases 重算）；case 按 `id` 聚合（重复 id 取首次 + `warnings:["duplicate-case-id"]`）；仅 base→`removed`、仅 current→`new`、failed→passed→`fixed`、passed→failed→`regressed`、相同→`unchanged`、其余状态迁移→`changed`（各列表按 id 升序，项 `{id,base,current}`）；provenance 缺失/旧 run → `{mode:"unknown",assetDigest:null,freshReconPages:[]}`；`sameAssetDigest` 仅两侧 digest 均非 null 时比较；`changed` 任一侧 unknown → null，否则比较 `(mode,assetDigest,freshReconPages)`；`collectError` 仅布尔；compare.md 只含 run-id/状态/汇总/来源/collectError 布尔/声明“差异仅描述两次运行，不构成质量结论；独立文件不改变默认报告”，**不含原始 error/stderr/title/凭据**，文本经 `scrub_text` + base secrets 清洗。
- `--check`：有 `problems` → exit 1；不加 `--check` 时只渲染，不拦

```json
{"runId": "…", "path": "test-report/summary.md", "problems": ["有 1 条失败未定性：CASE-02"], "ok": false,
 "htmlPath": "test-report/report.html", "xlsxPath": "test-report/report.xlsx",
 "standalonePath": "test-report/report-share.html", "standaloneBytes": 123456}
```

`htmlPath` / `xlsxPath` / `standalonePath` 只在对应 flag 传入时出现；`standaloneBytes` 仅 `--standalone` 时出现。

`problems` 的九条来源见 [`docs/01-WORKFLOW.md`](01-WORKFLOW.md) 阶段 8；`setup` 不增减 `problems`；**旧 run 缺 101 截图也不构成 problem**（v0.9.16 / #176 明确不把它变成闸门）。`path` 跟着 `report.outDir` 走（配了根外绝对路径时返回绝对路径）。

错误码：`content.no-run`（一次运行都没有）、`content.run-not-found`（`--run`/`--compare` 指的 run-id 不存在）、`content.run-bad-json`（`--compare` 的 base/current results 坏 JSON/根非对象/`cases` 非 list；exit 1）、`usage.bad-value`（`--compare` 无值/空/非字符串；exit 2）。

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
aatpy recon (--url <url> [--name <page>] | --from-pages <file>) [--only-text <文案,...>] [--workers <n>] [--session <名>] [--auth-state <文件>] [--headed] [--json]
```

用系统浏览器打开页面、收集节点 → 归一成锚点，成功时写 `.aat/facts/<page>.json` + `<page>.png`（失败边界见下）：

- **`browser.driver=cli`（默认）**：命名会话 `--session <名>`（默认 `browser.cliSession` 或 `default`）。会话已开 → 用 `goto` 复用当前页（保留 `sessionStorage`）；未开 → `open`；**成功与失败都不调用 `close`**（收尾用 `aatpy do close`）。`--auth-state <文件>` 把登录态注入会话（已开则注入当前页再 `goto`）；注入失败/超时：`addCookies`/`addInitScript` 步骤只返回**步骤摘要**（不回显 CLI 原文或 `run-code` JS），`open`/`goto` 只留清洗后的 URL 与错误码，超时只报子命令名；日志/`--json`/stderr 不含已知 auth-state 值与注入步骤的 state/JS（非注入步骤错误的静态 JS/裸片段边界见本节安全口径与 [`docs/06-ROADMAP.md`](06-ROADMAP.md) N9）。`--url` 的 userinfo、凭据 query 与 **fragment/hash 路由 query** 值在输出、facts、audit、错误文本里一律打码为 `***`（`phone=` 等非凭据参数保留）；默认 `page` 名只取 hash 路由 / path 末段（userinfo/query 不参与，见下）
- **弹窗自动 dismiss + 有限重试（v0.9.14 / #163；0.10.1 起每次最多 3 次，仅 CLI 驱动）**：`open()` 后、`apply_storage_state` 的 goto 后（未开时先 `open()`，自带 open 后 dismiss）、`navigate` 的 goto 后自动 `dialog-dismiss` 一次；`current_url`/`is_open` 探测、state-apply 的 addCookies/addInitScript/goto 等 run-code 步骤、`collect`（含 0 节点重试）/`title` 遇到 `run-code is blocked by an open … dialog` 时自动 `dialog-dismiss` 并重试（0.10.1 起每次最多 3 次、间隔 0.3s）。`run_code` 默认**不**自动 dismiss（`do click`/`do fill` 不会悄悄吞掉 confirm，显式 `do dialog accept/dismiss` 语义不变）；不新增动作/事件/字段；仍被挡（最多 3 次后）→ 按既有 `env.cli-failed` / `state-apply` 步骤摘要失败、不写/不覆盖该页 facts。pytest 驱动不做弹窗处理。
- **`browser.driver=pytest`**：自己启动/关闭浏览器（**自开自闭，不复用 CLI 会话**；`--session` 被接受但不参与）；`--auth-state` / `browser.authState` **同样生效**：`browser.new_context(storage_state=<归一化 cookies+localStorage>)` + `context.add_init_script(<按 origin 恢复 sessionStorage>)` + `context.new_page()` → `goto`；无 `sessionStorage` 时不调用 `add_init_script`；无 auth-state 时仍走 `new_page` 既有路径。`new_context` 拒绝该状态 → `env.auth-state-bad`（固定安全摘要）；`add_init_script` 失败 → `env.browser-launch`（固定安全摘要）
- **ARIA 语义适配层（v0.9.17 / #180 R1，`browser.aria` opt-in）**：启用时注入**同一份组合脚本**（`aria_init_script(config)`：preset(s) 文本在前、core 在后，拼成一个字符串；不依赖多次 addInitScript 的执行顺序）。CLI：在既有 open / `apply_storage_state`（含 auth 的 addCookies → auth addInitScript → goto）成功**之后**，`cli.add_init_script(aria_script)`（一次 `run-code` → `page.context().addInitScript({ content: ... })`，Context 级、全帧）再 `goto` 目标一次，之后照旧 collect；已有 page / 无 auth 也会先 `navigate`（有 auth 走既有路径）再注入+重 goto；审计沿用既有 action（有 auth 的整段归 `state-apply`；无 auth 成功按 `open`/`goto`、失败按 `open`；不新增 action/事件）；注入/goto 失败走既有 `env.cli-failed`/既有 AatError，不写/不覆盖 facts。pytest：无 auth 在 `new_page()` 之后、`goto` 之前 `page.add_init_script(script=aria_script)` 恰一次；有 auth 在 `new_context(storage_state)` 与（有 sessionStorage 时）既有 `context.add_init_script(sessionStorage)` 之后、`new_page()`/`goto` 之前 `context.add_init_script(script=aria_script)` 恰一次（与 auth 脚本无执行顺序依赖；两者都只是注册）；注入失败沿用 `env.browser-launch` 固定安全摘要/既有 `state-apply` 语义，不写 facts。全帧覆盖（context/page init script 在每个 frame/新 frame 文档脚本前执行），但 `COLLECT_JS` 仍只读主文档（不产 frame anchor/`frameLocator`）。启用时目标页多一次导航（第一次文档可能未 patch、不用于采集）；CLI context 的 init script 对该命名会话后续页面持续生效，要回未 patch 用 `do close`/新会话（`do`/`login` 不主动注入）。非法 `browser.aria` → `content.config-bad`，在 `resolve_session`/`browser.session`/任何浏览器动作之前失败（单页与 `--from-pages` 都在 `load_config` 后）、不写 facts、不启 CLI/浏览器
- **`semanticSource`（仅 recon 启用 aria 时）**：`COLLECT_JS` 每个节点多布尔 `ariaPatched`（`el.hasAttribute('data-aat-aria-patched')`，只在内存节点、不写 facts；选择器集合不扩）；anchor 在 `stability` 后写 `semanticSource: "patched" | "native"`（元素有 marker → patched，否则 native；按元素判定）。关闭 aria 时 anchor/facts 完全不含该键（旧 facts 字节不变）；`anchor.id` / `anchorDigest` 仍只由 `{id: locator}` 决定、`semanticSource` 不进摘要，locator 变了 `anchor.stale`/`content.anchor-stale` 照常；不写进 plan/lock/assets 摘要
- **auth-state 输入解析与共享校验（两驱动）**：`--auth-state` 永远优先（flag 存在即不读/不校验 `browser.authState`，失败不回退）；无 flag 时读 `browser.authState`。`--auth-state` 无值/空串/纯空白 → `usage.bad-value`（exit 2，在 `browser.session` 之前）；`browser.authState` 非字符串 → `content.config-bad`（exit 1，在 `browser.session` 之前）；`browser.authState` 缺省/`null`/空串/纯空白视为未配置；目标路径原样用于审计 `target`，相对路径按项目根解析、绝对路径原样（不展开 `~`/env、允许根外路径）；不自动探测默认文件。文件不存在（含断链 symlink）→ `env.auth-state-missing`；存在但非普通文件/不可读/空或非 UTF-8/非法 JSON/顶层非对象/schema 非法/没有可注入的 cookies 或 origins 条目 → `env.auth-state-bad`（exit 3）；校验错误只给 `target` + 固定安全 reason，不含文件内容/JSON 原文/字段值。两驱动共用同一套校验，失败写 `state-apply` `ok:false`，不写任何 facts（JSON/PNG）、不启动浏览器/CLI
- **审计**：开头写 `browser.session`（`driver` / `browserSessionId` / `browserSession` / `source`），随后按实际动作写 `browser.action`（`open` / `goto` / `state-apply` / `collect` / `shot` / `close`；失败 `ok:false`）；Python 驱动 `browserSessionId` 为 `null`、`source="driver"`。有 auth-state：CLI 既有 `state-apply`→`collect`→`shot`（不 close、keep-open）；pytest 为 `state-apply`(ok)→`collect`→`shot`→`close`（**不写 `open`**，`state-apply` 覆盖 launch/context/storage/init/goto），导入/launch/`new_context`/`add_init_script`/`new_page`/`goto` 失败写 `state-apply` `ok:false`，`collect`/`shot`/`close` 失败写对应动作 `ok:false`。无 auth-state 时 pytest 保持 `open`→`collect`→`shot`→`close`。`state-apply` 不记 auth-state 内容：成功只记原样 `target`；CLI 失败保持既有 R4 摘要（`addCookies`/`addInitScript` 步骤摘要、`open`/`goto` 清洗、超时只报子命令名）；pytest 的 `storage_state`/`sessionStorage` 步骤只给固定安全摘要（原文已隐去），`launch`/`goto`/`collect`/`shot` 用 auth-state 值 + URL 凭据清洗；不新增事件/动作/字段
- **BOM 与 auth 过期预警（v0.9.18 / #184）**：`--from-pages` 页面清单按 `utf-8-sig` 读（带 U+FEFF 与无 BOM 行为一致）；`--auth-state`/`browser.authState` 文件里的 JWT exp 过期/24h 内临期在解析出 auth 目标后、任何浏览器/CLI 动作前 stderr 打 `warning: 登录态已过期…` / `登录态将在 24 小时内过期…`（单页与 `--from-pages` 各一次；无 JWT/无 exp/坏文件静默；不改 exit code / facts）。
- facts 新增字段（additive）：`driver`（`cli`|`pytest`）、`runId`（`--no-log` 时 `null`）、`browserSessionId`、`browserSession`；`url` 经 `redact_url`（userinfo 去掉；凭据 query 与 fragment/hash query → `***`，`phone=` 等保留）

```json
{"schemaVersion": 1, "page": "order-list", "url": "https://uat.example.com/order/list",
 "title": "采购订单", "screenshot": ".aat/facts/order-list.png",
 "driver": "cli", "runId": "20261214-203500-ef01",
 "browserSessionId": "bs-0123456789ab", "browserSession": "login",
 "anchors": [{"id": "anchor-order-list-1", "locator": "getByRole('button', { name: '新建订单' })",
              "source": "recon", "stability": "high", "role": "button", "name": "新建订单",
              "tag": "button", "rect": {"x": 10, "y": 20, "w": 96, "h": 32}}],
 "stats": {"nodes": 42, "anchors": 18},
 "path": ".aat/facts/order-list.json"}
```

锚点 id 规则 `anchor-<page-slug>-<n>`（`page` 由 `--name` 或 URL 的 **hash 路由 / path 末段** 归一：userinfo、query、fragment 内 query 不参与；两者都没有时取 host[:port]；显式 `--name` 若写成 URL 也按同规则；非字母数字换成 `-`）。

### 批量探查 `--from-pages`（O1，v0.9.13 / #140 起）

- **输入**：`--from-pages <file>`（相对项目根）；文件为页面数组，或 `{"pages":[...]}`（兼容 `smoke --pages` 与只读字段 `title`/`targets`/`needsRecon`；未知字段忽略；工具维护的 `lastRecon` 只在项目清单作为输入时参与复用/校验；普通/稀疏文件运行时保留既有项目清单行里未改动的 `lastRecon`，输入行自带的 `lastRecon` 不被信任/不参与复用）。每项必须是对象，`url` 或 `href` 至少一个非空字符串（同时存在时 `url` 优先）；任一非法条目 → `content.no-pages`（不静默跳过）。根为空/无页面 → `content.no-pages`；文件缺失/不可读/非 UTF-8/坏 JSON/形状错 → `content.pages-missing`（消息不打印 JSON 原文）。
- **互斥/用法**：`--url` 与 `--from-pages` 互斥；`--name` 仅单页 `--url`；`--from-pages` 无值/空/纯空白、`--only-text` 无值/空/全分隔符 → `usage.bad-value`；两者都缺 → `usage.missing-arg`（`缺 --url（或用 --from-pages <文件>）`）；**`--targets` 不是 CLI 参数**（`usage.unknown-flag`）。
- **项目级清单 `.aat/pages.json`（#238 A + ATO-2026-029 加固）**：任何 `recon --from-pages <file>` 通过预检后，把本次解析出的页面行按 `name` upsert 进 `.aat/pages.json`（`{"schemaVersion":1,"pages":[...]}`；行保留 `name`/`url`/`targets`/`needsRecon` + 用户额外字段，`url` 统一为输入里生效的 `url`/`href` 原文、相对 URL 保持相对；`lastRecon` 由工具维护）。全跳过路径在短路前写回；其余在 auth 文件加载成功后、浏览器逐页前先写回页面行，成功页再刷新 `lastRecon`（auth 文件缺失/坏等运行期失败不写回新行）。已有行原位更新、新行追加、未列出的行保留——**稀疏/普通 pages 文件只更新并运行列出的行**（`aatpy recon --from-pages update.json` 只跑 update.json 的页）；更新行按整行替换（未写出的字段不保留；若 base 行有与 URL 推导不同的显式 `name`，更新文件请带 `name`）；下一次可直接 `aatpy recon --from-pages .aat/pages.json` 复用。项目清单根允许数组或 `{"pages":[...]}`；不存在时普通文件运行会新建；坏 JSON/不可读/不是普通文件/根形状错 → `content.pages-missing`（不覆盖坏文件），空 → `content.no-pages`，与既有 pages 错误一致。CLI `--only-text` 原文**不写入**项目清单（页行自带 `targets` 才沉淀）；`auth-state` 不进清单。
  - **文件/并发加固（ATO-2026-029 R3）**：`.aat/pages.json` 原子写（同目录 `.pages-*.tmp` → fsync → `os.replace`，残留 `.pages-*.tmp` 下次写回清理），新文件 **0600**（POSIX 权限位；Windows 不映射 ACL）；既有更严且 owner 可读的权限（如 `0400`）写回时保留；更宽（如 `0644`）或 owner 不可读（`0000`/`0200`/`0100`）收紧到 `0600`；`.aat/pages.key`（HMAC 密钥，0600）与 `.aat/pages.lock`（跨进程锁，0600）同样原子/私有/保留更严 mode；`.aat` 目录本身、`.aat/pages.json`、`pages.key`、`pages.lock` 任一为符号链接 → `content.pages-missing`（不跟随/不覆盖/不写到项目根外；**该拒绝仅覆盖 `--from-pages` 批量流程的 pages 状态文件**——默认 `.aat/logs/` 与单 `--url` recon / `do` / `login` 仍沿用既有 `.aat` 行为，不在本加固范围）；`.aat/pages.lock` 不是普通文件（如目录）→ `content.pages-missing`；`--from-pages` 清单事务（**读取**→合并→写回）持有 `.aat/pages.lock`（POSIX `flock` / Windows `msvcrt`）：普通/稀疏 pages 文件在取锁前完成文件预检，**项目清单输入在锁内读取/校验**（避免锁外旧快照覆盖并发追加行），同一项目的并发 recon 命令串行化（不丢行/不坏 JSON；命令内 `--workers` 并行不受影响）；锁覆盖整个批量运行（含浏览器执行），并发命令会等待；普通 pages 文件运行的既有 stdout/`pages[]`/facts/审计顺序不变（`.aat` 写回是新增副作用）。
  - **疑似凭据行（ATO-2026-029 R4）**：解析后 URL 经 `redact_url` 会被改写，或页面原始 `targets` 任一项经 `redact_text` 会被改写 → 视为含疑似凭据：仍可正常运行，但**不写入 `.aat/pages.json`**（写回时移除同名旧行；若无可写行则删掉旧项目清单，不留下含凭据文件），stderr 输出固定 warning（只含页名，不回显值）；按**最终生效行**判定（本次输入的同名行覆盖旧 base 行时只看当前行：旧凭据行被新的干净同名行替换时，新干净行正常落盘且不误警告）；项目清单输入中的疑似凭据行不参与 unchanged 复用（**强制运行**——即使行内 `needsRecon:false`——且写回时移除）。普通行保持可读复用；不要把凭据写进页面清单。
- **增量 recon（#238 B + ATO-2026-029 R1/R2，仅输入就是 `.aat/pages.json` 时默认启用）**：`needsRecon:false` → 跳过（既有形状）；`needsRecon:true` → 强制重探；否则若行指纹与 `lastRecon.fingerprint` 一致，且 `.aat/facts/<page>.json` 存在/合法/schemaVersion=1/page 与脱敏 URL 匹配、有 `collectedAt`、存储的 `anchorDigest` 与行元数据及现算 `anchor_digest(anchors)` 都一致 → `status:"skipped", reason:"unchanged"`，条目 additive 带 `reusedFrom`/`anchors`/`anchorDigest`/`collectedAt`，**不建 `browser.session`/不校验或注入 auth/不启浏览器/不访问该页**（既有 auth 过期预警仍可能读取现有 auth 文件打 stderr warning）；任一项不符（url/targets/CLI `--only-text`/aria 变化、facts 缺失/旧字段/摘要不符、`needsRecon:true`）→ 重探。成功后刷新该行 `lastRecon`（`at`/`facts`/`anchors`/`anchorDigest`/`fingerprint`/`runId`）；失败/跳过不写不覆盖 facts。
  - **指纹（R2）**：`lastRecon.fingerprint` = `hmac-sha256:<hex>`，项目密钥 `.aat/pages.key`（32 字节随机、64 hex、0600，不写进清单、不被 `assets export` 携带；无效/缺失视为新密钥并重写，旧 `sha256:` 指纹与旧 key 元数据不匹配 → 一次重探后刷新）；覆盖 page、解析后 URL、有效 targets/source、aria 脚本、采集器摘要、**auth-state 内容摘要 + 过期状态 + base session 名**。清单本身不含 targets 的无盐字典哈希。
  - **auth/session/过期（R1）**：auth token = `none`（无 auth）/ `unreadable`（指了 auth 文件读不到）/ `sha256:<文件内容>:<ok|expiring|expired>`；base session 名来自 `resolve_session`（`--session`/`browser.cliSession`/default）。auth 文件内容变化、增删 auth、session 名变化 → 指纹不同 → 重探；`expired`/`unreadable` 的 auth token **永不复用**（即使元数据指纹碰巧一致）；`expiring`（24h 内临期但未过期）在指纹一致时可复用；全跳过短路不建 `browser.session`/不注入 auth，但若 auth 配置/文件状态变化导致指纹不匹配会先重探（auth 文件缺失会报 `env.auth-state-missing`；不再静默 all-skip）。预登录会话（无 auth 文件）的登录/登出/换账号在浏览器外不可观测 → 只把 session 名纳入指纹，其余靠 `needsRecon:true` 或 auth-state 文件（文档化边界）。
  - **口径边界**：`unchanged` 是「项目清单行 + facts 摘要自洽」的本地复用，**不是**线上 DOM/JS 改版检测；页面可能已改而清单未改——要强制重探把该行 `needsRecon` 设为 `true`（可长期保留为 true；改回 `false`/删掉键恢复增量/跳过）。不新增 `filtered` 跳过原因（本切片没有页面选择过滤器）。
- **并行 workers（#238 C + ATO-2026-029 R5/R6，additive）**：`--workers <n>` 仅用于 `--from-pages`（默认 1；`--url` 配 `--workers`、无值/非十进制正整数/0 → `usage.bad-value`，在浏览器动作前失败；派生 worker 会话名超过 base 64 字符上限 → `usage.bad-value`，在写清单/浏览器前失败；错误 fix 按来源提示 `--session` 或 `browser.cliSession`）。`workers=1`（或只有 1 个可执行页）走既有串行路径，输出/facts/审计顺序不变；`workers>1` 时有效 worker 数 = min(n, 可执行页数)，按输入顺序轮询分配 slot，**每个 slot 是顺序单元**（同一 slot 的页面严格串行驱动同一会话，不同 slot 并行且各有独立会话），worker 0 复用 base 会话、worker k 用 `base-aat-w{k+1}`（如 `default-aat-w2`；降低与用户自建会话误撞；已有用户会话恰名 `<base>-aat-wN` 仍可能被复用，文档明示），每 worker 独立 CLI 会话/page 状态、独立 `browser.session` 与 `browserSession` 审计；单页 `AatError` 隔离，`pages[]`/`errors[]` 仍按输入顺序汇总，exit 3 规则不变；`Logger` 写序加锁保证 seq 连续。并行鉴权：`--auth-state`/`browser.authState` 整批只加载一次、每 worker 各自注入；已有登录会话仅 base worker 复用（推荐并行时带 auth-state）。
- **真实 CLI 调用（ATO-2026-029 R6/R12）**：`browser.cli` 为命令字符串或参数数组都支持；两种形式都按会话注入 `-s=<session>`（识别 `node`/`python` 脚本、`npx -y <pkg>`、通用命令），不会因数组配置共享默认会话。**若配置命令自身已显式含 `-s=`/`-s <name>`/`--session[=]<name>`，以配置为准、不再重复注入**（避免重复 `-s`；硬编码会令并行 worker 共用该会话，隔离请用 `--session`/`browser.cliSession`）。`CliDriver` 子进程以**项目 root 为 cwd**（`recon`/`do`/`login` 均传 `cwd=root`）：真实 `@playwright/cli` 的 `.playwright/cli.config.json`、workspace hash/daemon 会话身份与 `--cwd`/项目根对齐；`cwd=None` 保持旧默认（测试/内部调用兼容）。
- **URL**：绝对 `http/https` 原样；以 `#` 或 `/` 开头的相对 URL 用 `.aat/config.json` 的 `baseUrl` `urljoin` 解析；`baseUrl` 缺失/非字符串/非 http(s) → `usage.bad-value`；其它 scheme/无 scheme/控制字符 → `usage.bad-value`。单 `--url` 保持原样、不支持相对 URL。
- **页名**：显式 `name`（若为 URL 按路由末段）> `page_name_from_url(resolved)` > `page-{NN}`（1 基）；`title` **不参与命名**（facts 的 `title` 仍取页面实际标题）；全部页名计算后检测重名（含跳过页）→ `usage.bad-value`，不静默加后缀/不覆盖；同一 URL 不同显式 `name` 允许。
- **跳过**：普通 pages 文件中仅显式布尔 `needsRecon:false` 跳过（`true`/字符串/缺失均按需要执行）；项目清单输入额外支持 `unchanged`（见上）与 `needsRecon:true` 强制重探。不读取 `plan`/`prepared`、不计算 `needsRecon`、不写 prepared。
- **目标过滤**：页面 `targets` 为只读字符串数组（非 list/含非字符串 → `usage.bad-value`；空/全空白=该页不过滤）；`--only-text <文案,...>` 显式给出时覆盖所有页面 `targets`（不并集，`source="cli"`）；未给时页面 `targets` 生效（`source="page"`）。
- **执行/失败隔离/输出**：预检顺序：flags/用法（含 `--workers`）→ config → **普通/稀疏 pages 文件**：页文件/URL/名/冲突/targets → session 解析 → auth 目标语法 → 获取 `.aat/pages.lock`；**项目清单输入**：取锁后读取/校验项目清单 → session 解析 → auth 目标语法 → 合并/决策（读取本身在锁内，REV-29 M1）→ 全跳过短路（写回清单）→ `browser.session`（串行 1 次；并行每 worker 1 次）→ auth 文件加载一次（成功后写回页面行）→ 逐页（串行或 `--workers>1` 按 slot 顺序单元并行）→ 最终写回 `lastRecon` → 释放锁；`--from-pages` **恒批量形状**（即使 1 页）：

```json
{"pages": [
  {"page": "order-list", "url": "https://site/#/order/list", "status": "ok",
   "path": ".aat/facts/order-list.json", "anchors": 5, "stats": {"nodes": 42, "anchors": 5},
   "filter": {"targets": ["查询"], "before": 18, "kept": 5, "dropped": 13, "source": "cli"}},
  {"page": "bad", "url": "https://site/#/bad", "status": "failed",
   "error": {"code": "env.cli-failed", "message": "…", "fix": "…"}},
  {"page": "skip", "url": "https://site/#/skip", "status": "skipped", "reason": "needsRecon=false"},
  {"page": "same", "url": "https://site/#/same", "status": "skipped", "reason": "unchanged",
   "reusedFrom": ".aat/facts/same.json", "anchors": 5, "anchorDigest": "sha256:…",
   "collectedAt": "2026-12-26T19:00:00+08:00"}],
 "summary": {"total": 4, "ok": 1, "failed": 1, "skipped": 2, "anchors": 10, "warnings": 0},
 "errors": [{"page": "bad", "url": "https://site/#/bad", "error": {"code": "env.cli-failed", "message": "…", "fix": "…"}}]}
```

  - `pages[]` 保持输入顺序并包含全部输入页；逐页捕获 `AatError` 继续后续页（不捕获意外异常）；成功页写 facts/审计，失败/跳过页**不写/不覆盖旧 facts**；`summary.warnings` 为各成功页 `warnings` 条数之和；`summary.anchors` = 成功页 + `unchanged` 复用页的锚点数之和（`needsRecon=false` 跳过不计）。`unchanged` 条目是项目清单模式新增；普通 pages 文件运行的 `pages[]` 条目形状不变。
  - **退出码**：全部成功/全跳过 → **0**；任一失败（含全失败）→ **3**；`--json` 有失败时仍输出上述 aggregate `data`（不是 `{error}` 形状）；共享输入/配置/页清单/auth 目标错误沿既有 `2/1/3` 的 `{error}`，不启浏览器。
  - **全跳过**：exit 0（全部 `needsRecon=false` 或全部 `unchanged`/混合）；不建 `browser.session`/不校验或注入 auth 文件/不启浏览器/无页面动作（既有 auth 过期预警仍可能读取现有 auth 文件；若 auth 配置/文件状态与元数据不一致则不会 all-skip，会重探并在 auth 缺失/坏时按既有 `env.auth-state-*` 失败）；`warnings:["all-pages-skipped"]`，stderr 与 render 明确提示；`summary.anchors` 仍计入 unchanged 复用锚点数。`render` 对 unchanged 行显示 `[SKIP] <page> unchanged（复用 .aat/facts/<page>.json，锚点 N）`。
  - **session/auth**：有执行页时串行整批恰一次 `browser.session`，auth 校验/文件加载一次；`--workers>1` 时每个实际使用的 worker 一条 `browser.session`（worker 0 复用 base 会话，worker k 用 `base-aat-w{k+1}`），独立 CLI 会话/page 状态，auth 仍整批只加载一次、每 worker 各自注入；CLI 每页 `state-apply`/`open`/`goto` 且 **keep-open**（不 close；并行结束后多个 worker 会话保持打开，按需 `do close --session <名>`）；跳过页无动作；**不新增事件/动作**（命令 22 / 断言 12 / 动作 10 / 事件 6 不变）。
  - **`--session` 示例（v0.9.14 / #163）**：推荐带上已登录会话，如 `aatpy recon --from-pages pages.json --session login --only-text "查询,重置"`——`default` ≠ `login`（默认会话不是登录会话）；不带 `--session` 时走 default 并按 `browser.authState` / `--auth-state` 注入。open/state-apply 后的自动 `dialog-dismiss` 与 `is_open`/collect 被挡时的「dismiss + 有限重试（0.10.1 起最多 3 次）」是兜底，复用已登录会话仍是最稳路径。
  - **脱敏**：页 URL 在输出/facts/audit/错误中经 `redact_url`；错误文本按页 URL/`baseUrl`/auth 值清洗；`--no-log` 不建日志、facts `runId=null`；`.aat/pages.json` 不写 CLI `--only-text` 原文/auth-state 值/密钥；疑似凭据 URL/targets 行不落清单且 warning 不回显值（见 R4）；普通页行里的 URL/targets 原文来自用户 pages 文件/清单。单 `--url` 的旧输出/JSON/render/facts/退出码/audit 顺序/默认页名/0 节点重试/auth 语义**不变**。

### 锚点按文案过滤 `--only-text` / 页面 `targets`（O2，v0.9.13 / #140 起）

- **`--only-text <文案,...>`**：按 ASCII/全角逗号（`,`/`，`）分割；每项 trim、内部空白归一、拉丁 `casefold`、CJK 原样；OR 语义；空/全分隔符 → `usage.bad-value`；**不新增 `--targets` CLI**。
- **时机/匹配**：在 `dedupe` 之后按 anchor `name`（截 40 字）归一化子串匹配；**不改 ID、不重排、不补空号**（保留原 `anchor-<page>-<n>`）；不硬截断（>10 保留全部，仅 warning）。
- **字段（additive）**：仅过滤生效时 facts 顶层增加 `filter:{targets,before,kept,dropped,source}`，`source` 为 `cli`|`page`；`stats.nodes` 不变、`stats.anchors`=保留数；`warnings` 仅在非空时出现：`filter-no-match`（保留 0）/`filter-over-target`（保留 >10）。无过滤时 facts 逐字节不变（无 `filter`/`warnings` 键）。
- **0 锚点**：写 0 锚点 facts + `warnings:["filter-no-match"]` + stderr/render 提示 + exit **0**；**不触发 0 节点重试**；旧 facts 被新 0 锚点 facts 覆盖。
- **安全**：`filter.targets` 以 `redact_text` 脱敏后入库；targets 不写 audit/log（`--only-text` 值在 `command.start.argv` 打码为 `***`）；`--no-log` 同样成立；`002` 矩阵覆盖（无新泄漏面；相对 URL/嵌套 URL 仍按 N8 ①/③ residual）。
- **消费者**：`plan`/`gen` 只看到保留锚点；旧 plan 引用被过滤掉的锚点 → `anchor.unknown`（重新 recon 或不加过滤）。

错误码：`usage.missing-arg`（缺 `--url`/`--from-pages`）、`usage.bad-value`（`--session` 非法、`--auth-state` 无值/空、`--from-pages`/`--only-text` 无值/空、`--workers` 无值/非十进制正整数/0/与单 `--url` 同用、派生 worker 会话名过长、`--url` 与 `--from-pages` 互斥、`--name` 配 `--from-pages`、批量相对 URL 无/坏 `baseUrl`、页名重复、页 `name`/`targets` 非法）、`content.config-bad`（`browser.cliSession` 非法，或 `browser.authState` 非字符串，或 `browser.aria` 形状/类型/未知 preset/未知键非法）、`content.pages-missing`（`--from-pages` 文件或 `.aat/pages.json` 缺失/不可读/非 UTF-8/坏 JSON/根形状错/不是普通文件；**项目清单输入**（输入路径解析为 `.aat/pages.json`）为符号链接；`.aat` 目录为符号链接；`.aat/pages.key`/`.aat/pages.lock` 为符号链接/非普通文件；普通 pages 文件的符号链接不拒绝（既有行为，跟随读取））、`content.no-pages`（清单为空/含非法条目）、`env.playwright-missing`（含 pytest auth-state 导入失败）、`env.browser-launch`、`env.auth-state-missing`、`env.auth-state-bad`（含 unchanged 配置变化/认证不可读触发重探后 auth 文件缺失/坏）、`env.cli-failed`（错误文本已清洗 URL/凭据与无 scheme 片段；`state-apply` 中 `addCookies`/`addInitScript` 只保留步骤摘要、`open`/`goto` 为清洗后的 URL/错误）、`env.cli-missing` / `env.cli-timeout`（超时只报子命令名）。#238/ATO-2026-029 无新增错误码/warning code。

auth-state 文件失败时的安全口径（CLI + pytest）：`env.auth-state-missing` 保持既有消息/fix（`找不到登录态文件：{target}`，无固定 reason）；`env.auth-state-bad` 的消息为 `auth-state 文件无效：{target}（{reason}）`（原样 target + 固定安全 reason）；`state-apply` 失败记录同一安全文本；`new_context`/`add_init_script` 即使异常回显整份 state/JS 也只输出固定安全摘要（`...(原文已隐去)`）；`launch`/`new_page`/`goto`/`collect`/`shot`/`close` 的异常文本先用 auth-state 值 + 完整 URL 凭据清洗（值替换不剥离脚本结构：可能保留静态 JS 关键字如 `const stores`/`location.origin` 或 URL 形态值的裸路径片段；无已知值/完整 URL 凭据，见 [`docs/06-ROADMAP.md`](06-ROADMAP.md) N9）；**facts JSON 与 PNG**：成功才写 `.aat/facts/<page>.json` + `<page>.png`；校验失败（missing/bad/flag/config）、注入失败、launch/goto/collect/shot 失败**不写/不覆盖 `.aat/facts/<page>.json`**（校验/启动/注入/goto/collect 失败不产生 PNG）；`shot` 已成功而随后 `close` 失败时 `<page>.png` 可能已写入/覆盖（无 `.json`）；`shot` 自身失败也可能留下部分 PNG（未实测）；`--no-log` 不建 `.aat/logs/`。CLI 驱动下上述坏输入是显式行为变化：坏文件此前未定义——可能 `internal.unexpected`、裸崩、目录被误判为 `env.auth-state-missing`，或走到 CLI 注入失败；现统一为 `env.auth-state-bad`（exit 3）+ `state-apply` 审计（缺失仍保持 `env.auth-state-missing`）；`--auth-state` 无值/空 → `usage.bad-value`；`browser.authState` 非字符串 → `content.config-bad`；有效/缺失/注入失败摘要/keep-open/动作顺序不变。

## log

```bash
aatpy log list [--session <名|browserSessionId>] [--json]
aatpy log show <run-id> [--json]
aatpy log decisions [--kind <kind>] [--json]
```

- `list`：`{"runs": [{"runId","command","startedAt","exitCode","events","incomplete","browserSessionId","browserSession","browserActions","humanInterventions"}]}`（人读只显示最后 15 条；有浏览器事件的运行在行尾附 `session=<id> actions=N human=M`）
- `--session <名字|browserSessionId>`：只对 `list` 生效，按 `browserSessionId == 值 or browserSession == 值` 过滤；不给值 → `usage.bad-value`；无匹配 → 空列表（exit 0）；其它子命令忽略 `--session` 不报错
- `show`：`log show <run-id>` 或 `log show --run <run-id>`；`{"runId","events": [...]}`，事件按 `seq` 顺序；人读渲染补充 `action` / `target` / `kind` / `phase` / `mode` / `browserSessionId` 摘要
- `run` 的 `results.json` runId 与本次命令的审计 runId **一致**（v0.9.7）：直接 `log show <runId>` 就能看到事件 + results；`--run <显式 id>` 时以显式 id 为准（日志仍按命令 runId 记）
- `show` 对 `run` 的 run-id 还会附带 `"results"`：`{"summary", "cases":[{id,title,status,durationMs,error?}], "collectError"?, "setup"?}`（v0.9.5；读 `.aat/runs/<run-id>/results.json`）。人读渲染在事件后面列「运行结果」+每条用例的 `error` 首行（截 300 字）——失败诊断不必再手工解析 results.json；要看原始报告/事件流/trace 仍去 `raw/`、`test-results/` 与 `aatpy replay --list`
- `decisions`：读 `.aat/decisions/*.json`，输出 `decisionId/kind/createdAt/payload/rationale`
- 旧日志（无浏览器字段）仍可读：`browserSessionId` / `browserSession` 为 `null`，计数为 0

错误码：`usage.missing-arg`（缺 run-id）、`usage.bad-value`（`--session` 无值）、`content.run-not-found`、`usage.unknown-subcommand`（exit 2）。

## replay

```bash
aatpy replay [run-id] [--case <CASE-01>] [--list] [--print] [--json]
```

- run-id 可作位置参数，也可用 `--run <run-id>`；缺省取最近一次（有 `results.json` 的目录里字典序最大）
- `--list`：列出这一轮所有带 trace 的用例
- `--print`：只打印回放命令，不启动
- 默认：`python -m playwright show-trace <trace.zip>` 起一个子进程
- `--json` 且没给 `--print` 时，走 `--list` 分支（不启动）

错误码：`content.no-run`、`content.run-not-found`、`content.no-trace`、`usage.case-no-trace`（exit 2）。

## init

```bash
aatpy init [--dir <目录>] [--force] [--base-url <url>] [--profile batch-smoke] [--json]
```

- `--base-url <url>`（v0.9.5）：写进 `.aat/config.json` 的 `baseUrl`（收 `http(s)` 地址、去掉末尾 `/`）；不给则仍是模板默认 `http://127.0.0.1:4173`
- `--profile batch-smoke`（v0.9.14 / #163）：只认 `batch-smoke`（外层 trim、大小写敏感），把 `.aat/config.json` 的 `runner.options` merge 成 `{"tracing":"off","workers":1}`（保留模板其它全部键与值；可与 `--base-url` 同用）；避开本机 safe-delete 钩子 trace 清理假红；**新工程默认（不传 `--profile`）也写 `runner.options: {"tracing":"off","workers":1}`（安全档，全平台统一）**，`--profile batch-smoke` 兼容保留、与默认等价。非法/缺值/空/非字符串 → `usage.bad-value`（exit 2，在 `mkdir`/写任何文件之前；已有工程无 `--force` 时也先报 usage）。不给 `--profile` 时 config 就是新模板（无 `profile` 键）；给了时 JSON additive `"profile":"batch-smoke"`、render 多一行 profile 说明
- 目标目录默认当前目录（`--dir` 相对当前目录）；写入模板：`scope.example.json`、`pytest.ini`、`conftest.py`、`tests/test_example.py`、`support/__init__.py`、`support/evidence.py`、`.aat/config.json`、`plan.example.json`、`.gitignore`
- 默认 `.aat/config.json` 写的是 `browser.driver=cli` + `runner.kind=playwright-node`（Node 栈，不依赖 greenlet）；Python 栈可自己改成 `runner.kind=pytest` + `browser.driver=pytest`
- **拒绝位置参数**：`aatpy init my-e2e` 会报 `usage.unexpected-arg`（exit 2），要用 `aatpy init --dir my-e2e`
- 目标已有 `pytest.ini` 且没 `--force` → `content.already-initialized`（exit 1）

```json
{"path": "/path/to/my-e2e", "written": ["scope.example.json", "pytest.ini", "conftest.py", "tests/test_example.py",
 "support/__init__.py", "support/evidence.py", ".aat/config.json", "plan.example.json", ".gitignore"]}
```

## assets

```bash
aatpy assets export --to <dir> [--json]
aatpy assets import --from <dir> [--into <dir>] [--json]
aatpy assets verify --from <dir> [--json]
```

第 22 命令（v0.9.13 / #146）；三个子命令，无位置参数、无 `--force`、无 `plan export/import/verify` 双入口。`--to/--from/--into` **均非 bool**；缺值/空/纯空白/非字符串 → `usage.bad-value`（`assets export` 缺 `--to`、`import`/`verify` 缺 `--from` → `usage.missing-arg`）；缺子命令 → `usage.missing-arg`；未知子命令 → `usage.unknown-subcommand`；不适用 flag（如 `export --from`、`import --to`）→ `usage.bad-value`；未知 flag → `usage.unknown-flag`。

**资产布局（唯一允许形状）**：

```text
<assetDir>/
├── README.md                       # 生成；不参与 digest
├── _meta.json                      # 生成；不参与 digest
├── plan.json                       # 已 lock 的 plan；原样字节
└── .aat/
    ├── config.json                 # 导出时按白名单规范化；不含 browser.authState
    ├── plan.lock.json              # 原样带入（保留 lockedAt）
    ├── decisions/<scope>.json      # 最新 kind=scope；原样字节
    ├── sources/<cases|manual|index>.json  # 可选；仅这三类
    └── facts/<page>.json           # 0+；仅 JSON，不含 PNG
```

- **正向白名单**：导出只读取上述文件；源项目里 `auth-state.json`、`.aat/login/`、`.aat/runs/`、`.aat/logs/`、`.aat/explore/`、`.aat/questions/`、`.aat/evidence/`、`test-report/`、`evidence/`、`node_modules/`、`tests/`、`support/`、`conftest.py`、`pytest.ini`、`.aat/gen.json`、`.aat/triage.json`、`plan.draft.json`、PNG/截图、旧结果/未知文件等**只跳过**（存在登录/运行产物时成功 + warning `login-or-run-artifacts-skipped`；白名单目录内非白名单普通文件先做凭据/文件名扫描，非凭据 → 跳过 + `unknown-source-entry-skipped`；facts 内非 JSON → 跳过 + `facts-non-json-skipped`）；源项目白名单**根路径**（`.aat`、`plan.json`、`.aat/config.json`、`.aat/plan.lock.json`）为符号链接也一律拒（`content.asset-invalid`，不跟随）；资产/白名单目录内符号链接：凭据文件名 → `content.asset-credential`，其余 → `content.asset-invalid`。**源项目 `.aat/decisions/` 只导出文件名字典序最后的 `kind=scope` 一个**（其它决策不导出 + `unknown-source-entry-skipped`）；**资产侧 `.aat/decisions/` 只允许 `_meta.scopeDecision` 指定一个文件**，多出文件即便重算 digest 也 `content.asset-invalid`。
- **凭据硬门禁（导出/verify/import/session --from-assets/gen 校验均执行）**：允许内容/白名单目录/资产目录含凭据 → `content.asset-credential`（消息只给相对路径 + 字段/参数/文件名，不回显值）；覆盖 JSON 递归凭据键（`token`/`password`/`passwd`/`pwd`/`secret`/`authorization`/`cookie`/`cookies`/`authState`/`storageState`/`sessionStorage`/`localStorage`/`credential(s)`/`apiKey`/`accessKey`/`privateKey`；`passwordPolicy`/`tokenCount` 等自然词放行）、`cookies+origins` 结构、绝对 URL userinfo/敏感 query/fragment（`token`/`password`/`passwd`/`pwd`/`secret`/`authorization`/`cookie`/`access_token`/`refresh_token`/`id_token`/`api_key`/`apikey`/`credential`；允许 `***@`/`***:***@`/`token=***`/`phone=`/`account=` 等）、凭据文件名（`auth-state`/`cookie`/`credential`/`secret`/`token`/`password` 等，小写子串匹配**相对路径**：`facts/token.json`、`facts/auth-state.json`、`decisions/cookie-x.json` 均拒；page/scope 名含这些词时请改名）。**误报边界**：凭据键/文件名按设计命中——`sources.columns` 的**键**（如列名 `password`/`token`）或 `cases.json` 的键 `Token`/`Password` 会拒；列名/业务文本等**值**（`Token`/`Password`/`密码错误`/`phone=`/`account`）不拒；`passwordPolicy`/`tokenCount`/`cookiePolicy` 等自然词不拒。`browser.authState` 是导出特例：**剔除 + warning `browser-authState-stripped`**（不算失败）；资产内 config 若仍含 `browser.authState` 或任何凭据键 → `content.asset-credential`。
- **config 白名单/规范 JSON**：导出取有效配置（`DEFAULTS` 合并）按白名单：`schemaVersion`、`baseUrl`、`browser.{driver,channel,cli,cliSession,timeout}`、`browser.aria.{enabled,presets}`（v0.9.17 / #180 R1：白名单放行这两个子键、不 warning 剔除、不当凭据；未知 aria 子键仍剔除/资产内仍拒；assets 侧不做 aria 行为校验）、`runner.{kind,testDir,options.{tracing,workers,trace,headed,timeout,actionTimeout,navigationTimeout}}`、`report.{kind,outDir}`、`guards.{maxP0,redactLogs,forbidPatterns}`、`evidence.{shotWaitMs,shotStabilize,shotFullPage,shotReadyTimeoutMs}`、`sources.columns`（**整棵子树**合法：`expected`/`steps` 及任意列名键均放行，不再误报 `config-unknown-key-stripped`；值仍做凭据键/URL 扫描）；写 `sort_keys=True, indent=2, ensure_ascii=False` + 末尾换行；白名单外非凭据键剔除 + warning `config-unknown-key-stripped`；`browser.cli` 原样保留（若含凭据 → 拒）；资产内 config 必须为对象、仅白名单键（**`sources.columns.*` 子树允许**；其他未知 → `content.asset-invalid`）、不含凭据/authState（→ `content.asset-credential`）。误报负例（`密码错误`/`phone=`/`account`/`custom`/`passwordPolicy`/`tokenCount`/`token=***`/scope `account`/`url`/`acceptance`/sources `path`）允许通过。
- **sha256-manifest-v1**：内容文件 = 白名单内容文件（排除 `README.md`/`_meta.json`/`.aat/assets-meta.json`），按 POSIX 路径升序；`files=[{path,bytes,sha256:"sha256:<hex>"}]`；`manifest=json.dumps(files, ensure_ascii=False, sort_keys=True, separators=(",",":"))`；`assetDigest="sha256:"+sha256(manifest)`；`_meta.digestAlgorithm=sha256-manifest-v1`、`_meta.files`、`_meta.assetDigest`、`_meta.createdAt`（不计入）。同内容同 hash；只改 README/`createdAt` 不变；改内容/增删文件变；重 lock（含 `lockedAt`）变。
- **source sha256**：若 `.aat/sources/index.json` 存在，`_meta.sources` 绑定 `inputs[]` 的 `{path,sha256,bytes,kind}`（`path` 必须**相对**：允许 `..`，如 `../../x.xlsx`、`a/../b.xlsx`、`..\..\x.xlsx`；拒绝对路径 `/…`、`C:…`、UNC `\\…`；路径只是来源元数据、绑定靠 sha256，不归一/不改写 index；v0.9.14 / #163 起）；源 Excel/Word 二进制不入包；无 index → `sources=[]`；verify/import 校验 meta.sources 与 index 一致；README 列出来源路径/sha256/大小。
- **anchor digest**：每页 facts 校验对象/`schemaVersion==1`/`page` 非空且等于文件名 stem/`anchors` 列表/每个 anchor `id`+`locator` 非空且 id 唯一；`{id: locator}` 规范 JSON（`sort_keys=True, separators=(",",":"), ensure_ascii=False`）sha256 → `_meta.pages` 按 page 升序 `{page,file,anchors,anchorDigest}`；导出时计算（不改 recon/008；过滤 facts 按保留锚点、原字节不变）。verify/import/from-assets：`_meta.pages` 与当前 facts 缺页/多页/摘要不符 → `content.asset-anchor-mismatch`（消息含 page + 摘要短前缀 + fix；不自动重绑）；`gen` 对 `.aat/assets-meta.json` 中**已有页**缺失/摘要不符 → `content.asset-anchor-mismatch`（写生成物前阻断），不在 meta 的新页允许 fresh，旧会话无 meta 行为不变。
- **lock**：导出要求 `.aat/plan.lock.json` 存在且 `schemaVersion==1`/`hash`/`cases`/`lockedAt` 合法、`lock.hash==plan_hash(plan)`、`lock.cases==len(plan.cases)`，且存在 `kind=scope` 决策（无 lock/不符 → `content.asset-lock-mismatch`；无 scope → `content.scope-missing`）；lock **原样带入**、保留 `lockedAt`、不重算/不自动 lock；`_meta.lock={hash,lockedAt,cases}`、`_meta.planHash=lock.hash`；资产侧缺/不符/scope 缺失 → `content.asset-lock-mismatch`（缺 scope 也映射本条）；导入后 `gen.assert_lock_matches` 通过；三次 `session new --from-assets` 的 plan/lock 字节、lockedAt、assetDigest 相同。
- **目标/原子性**：`--to`/`--from`/`--into`/`--from-assets` 相对项目根解析（绝对允许）；`export --to` 必须不存在或空目录；非空 → `content.asset-target-not-empty`；文件/符号链接/root/root 内 `.aat` 或 `test-report`/包含 root → `content.asset-target-invalid`；先完整校验/构建再在目标同父临时目录落盘后 rename，失败清理临时/不产生半成品，不覆盖/不删除；`import` 目标默认 root；`--into` 必须不存在/空目录；root 特例：仅允许已有 `.aat/logs`（保留 logs、不删/不改其他文件），其他内容 → `content.asset-target-not-empty`；非目录/符号链接/与资产重叠 → `content.asset-target-invalid`；不写 session.json/scaffold/tests（**`assets import` 只落资产；完整可跑会话请用 `session new --from-assets`**；`--no-from-assets` 的 pytest 栈项目若缺 `pytest.ini`/`conftest.py`/`support`，跑 pytest 证据安装可能不完整，见 O4 边界）；失败不留资产文件；重复导入拒绝。`verify` 只读（除命令日志）。**路径口径（B3 明确）**：`assets` 的 `assetDir`/`into`/`files`/`pages`/`sources`/`lock`/README/`_meta`/`.aat/assets-meta.json`/资产错误，以及 `session --from-assets` 的 `assetInfo`/`session.assetSource`/错误文本只用相对 POSIX 路径或基名（root 外输入用基名）；**例外（既有 `session new` 兼容字段）**：`session new --from-assets` 成功 JSON 的 `path`/`sessionsRoot` 仍为绝对路径（`relativePath` 为既有 `_rel` 结果，跨盘符/符号链接根可能退化为绝对）；`command.start.argv` 的 `--cwd` 值与 `cwd` 字段是既有全局审计行为。`assets --to/--from/--into` 与 `session --from-assets`/`--dir` 在 `command.start.argv` 打码为 `***`。
- **`export --json`**：`{assetDir, assetDigest, digestAlgorithm, files, pages, sources, lock, warnings}`；文本 `资产已导出：<assetDir>` + digest/文件/页/来源/锁/警告摘要；退出 0/1/2。
- **`verify --json`**：`{ok:true, assetDir, assetDigest, digestAlgorithm, files, pages, sources, lock, warnings, freshness:"not-checked"}`；文本第 1 行 `资产校验通过：<assetDir>（digest …；N 文件 / P 页 / S 来源）` 逐字保留，其后加 `说明：仅自洽校验——校验资产包内 digest / 锚点摘要 / lock / sources 记录彼此一致；不对比线上页面、不读取源 Excel、不检测过期（freshness: not-checked）。`；失败 `content.asset-*`；退出 0/1/2。**`freshness` 只在 verify；export/import 的 data 不加**（v0.9.15 / #168，E）。
- **verify 的边界（v0.9.15 / #168，E）**：`assets verify` **只做自洽校验**——只读资产目录本身；不访问线上页面、不读取源 Excel、不比较调用方项目 `.aat/sources/index.json`、不检测过期/系统是否更新；调用方项目 index 改了/删了、源 Excel 改/删了，verify 仍 `ok:true`（不误报）。README「边界与安全」同步写明自洽校验与 `freshness` 口径；`aatpy verify`（顶层）仍只查 `.aat/gen.json` 清单/禁用写法，不查 lock/锚点/新鲜度。
- **`import --json`**：`{into, assetDigest, files, pages, sources, importedAt, lock, warnings}`；写资产内容 + `README.md` + `.aat/assets-meta.json`（`_meta` 副本 + `importedAt` + `assetDir` 相对/基名）；文本 `资产已导入：<into>（digest …；建议 aatpy gen / aatpy run）`；退出 0/1/2。
- **`gen` 资产绑定**：有 `.aat/assets-meta.json` 时已有页失配/缺失拦；新页 fresh 允许；meta 坏 → `content.asset-invalid`；旧会话无 meta 不变。
- **来源（`run` → results → report）**：见 [`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)；`results.provenance{mode,assetDigest,importedAt,freshReconPages}` additive；旧 results 无 provenance 不改写，旧报告输出逐字节不变。

## session

```bash
aatpy session new [--name <任务>] [--dir <sessions 根>] [--base-url <url>] [--profile batch-smoke] [--json]
aatpy session new --from-assets <dir> [--name <任务>] [--dir <sessions 根>] [--json]
aatpy session adopt --name <任务> [--json]
```

- `--base-url <url>`（v0.9.5）：建会话时直接写好 `.aat/config.json` 的 `baseUrl`（不用再手改模板默认的 `127.0.0.1:4173`）；非法值在 `mkdir` 之前就报 `usage.bad-value`（不留空目录）
- `--profile batch-smoke`（v0.9.14 / #163）：与 `init --profile` 同一语义——把 `.aat/config.json` 的 `runner.options` 写成 `{"tracing":"off","workers":1}`（保留模板其它键；可与 `--base-url` 同用）；**新工程默认（不传 `--profile`）也写 `runner.options: {"tracing":"off","workers":1}`**，`--profile batch-smoke` 兼容保留（等价别名）；非法/缺值/空/非字符串 → `usage.bad-value`（mkdir/读资产前）；**`--from-assets` 与 `--profile` 互斥 → `usage.bad-value`**（资产自带 `.aat/config.json`；先校验 profile 再判冲突、不读资产）、**`session adopt --profile` → `usage.bad-value`**（adopt 只规整目录、不改配置）；不给 `--profile` 时 config 就是新模板（已含 runner.options 两键）、data 无 `profile` 键；给了时 data 增 `"profile":"batch-smoke"`、render 多一行说明
- **`--from-assets <dir>`（v0.9.13 / #146）**：先完整校验资产（同 `assets verify`：白名单/凭据/digest/anchor/lock/scope/sources/README）→ 解析 `--name` → 校验 `--dir`/目标 → 建目录 → scaffold（`with_example=False`）→ 资产覆盖（plan/config/lock/decisions/sources/facts/README）→ `.aat/assets-meta.json` → **最后**原子写 `.aat/session.json`；任一步失败清理整个新会话目录（不触碰既有会话）。`--name` 可省：默认资产目录名去 `.assets` 后 sanitize，空则 `from-assets`；`--dir` 可配；**`--base-url` 与 `--from-assets` 互斥 → `usage.bad-value`**（baseUrl 从资产 config 来，要改导入后改 config）；`--dir`/目标与资产目录**重叠**（`sessions_root` 等于或在资产目录内、或目标在资产目录内）→ 在 `mkdir`/任何写入**之前** `content.asset-target-invalid`（不在资产目录内建会话/不污染资产）；目标已存在 → `content.session-exists`；`--from-assets` 的 `content.session-exists`/`--dir 不是目录` 错误用**相对路径**（不打印绝对 home）。`session.json` 增 additive `assetSource{assetDir(相对/基名),assetDigest,importedAt,pages}`；data 增 `assetInfo{assetDigest,pages,files}`；render 增资产摘要与“仍需 `aatpy login`”提示；**资产不含登录态/凭据，登录仍走既有 `login`**。`--from-assets` 无值/空/非字符串 → `usage.bad-value`；**`session adopt` 不支持 `--from-assets`**（传了 → `usage.bad-value`；adopt 只规整已有目录）；无 `--from-assets` 的既有 `session new` 行为/输出/错误（含绝对 `path`/`sessionsRoot`/错误）不变。
- **只做工作目录会话**（`session new` / `session adopt`，见 [`docs/archive/10-PARALLEL.md`](archive/10-PARALLEL.md)）；浏览器会话用 `--session` / `browser.cliSession` + `do attach` / `do close`，不新增 `session attach`
- 目录名 `<YYYYMMDD-HHMMSS>-<任务名>`；任务名里 `<>:"/\|?*` 与控制符换成 `_`，合并重复 `_`，截 40 字符
- `--dir` 相对项目根解析，默认 `./sessions`
- 先 `mkdir(exist_ok=False)`，再把模板写进去，最后原子写 `.aat/session.json`（写成功才算会话目录）

```json
{"sessionId": "20261214-111918-订单冒烟", "path": "/…/sessions/20261214-111918-订单冒烟",
 "relativePath": "sessions/20261214-111918-订单冒烟", "name": "订单冒烟", "renamedFrom": null,
 "sessionsRoot": "/…/sessions", "written": ["…", ".aat/session.json"]}
```

错误码：`usage.session-subcommand`（缺/错子命令）、`usage.name-required`、`usage.name-invalid`（名字归一后为空）、`usage.dir-not-directory`、`content.session-exists`（exit 1，不覆盖）；`--from-assets` 还复用 `content.asset-*`/`content.digest-*` 等（见 `## assets` 与错误表），`--base-url` 冲突 → `usage.bad-value`；`--profile` 非法/缺值、`--profile`+`--from-assets`、`session adopt --profile` → `usage.bad-value`。

## install

```bash
aatpy install (--dsh | --codebuddy | --to <skills 目录>) [--name <目录名>] [--with-venv] [--force] [--json]
```

- `--dsh` → `~/.dsh/skills`；`--codebuddy` → `~/.codebuddy/skills`；`--to` 用指定目录
- 目标目录名默认 `aatpy`（`--name` 可改）
- 实际写入：`<dest>/aatpy/**`（含 `__pycache__`/`*.pyc` 除外）+ 复制 `requirements.txt` / `requirements-pytest.txt` / 使用说明（USAGE）/ 数据模型（DATA-MODEL）/ 命令行契约（CLI-CONTRACT） + 启动器 `aatpy.sh` / `aatpy.cmd`、`aatpy-mode.cmd` + 内嵌技能说明（`install.py` 的 `SKILL_MD`，作为技能说明文件随包）
- `requirements-pytest.txt` 随技能目录/离线包复制，供 Python 执行器使用：联网环境 `pip install -r requirements-pytest.txt`；离线包随带 13 个 win_amd64 wheels（`wheels/`）与可选 `install-python.cmd`（仅包根，**不进 install/skill**）；默认 Node 栈不变；推荐先 `install.cmd` 再 `install-python.cmd`，反向也支持；`install-python.cmd` 离线装 13 包 → 临时 pytest 项目 `doctor --json` → 整文件重写 `aatpy-mode.cmd` → 客户端存在时刷新注册；pip 失败 exit 1 / doctor 失败 exit 3 均不改 mode/注册。`check_install` 只适用于含 Node 完整包（`--no-node` 仅过 `check_dist`）；Windows 真机两序/Chrome/greenlet/Device Guard/IT/包体积为 T14 手工项（未在本机验证）。
- `--with-venv`：把当前仓库的 `.venv` 一起复制（自包含运行环境）；存在 `node/node_modules` 或 `.deps` 时也一并复制
- 已存在且没 `--force` → `content.already-installed`（exit 1）；`--force` 只替换 `aatpy/`，保留 `.venv` 这类环境产物

```json
{"dest": "/Users/x/.dsh/skills/aatpy", "files": 51, "assets": ["requirements.txt", "requirements-pytest.txt", "USAGE.md", "DATA-MODEL.md", "CLI-CONTRACT.md", "aatpy.sh", "aatpy.cmd", "aatpy-mode.cmd"], "venv": false, "node": false, "deps": false}
```

## do

```bash
aatpy do <goto|attach|click|fill|press|shot|snapshot|dialog|close> [参数...] [--session <名>] [--headed] [--url <url>] [--timeout <秒>] [--json]
```

探索原语：不写 plan，直接对命名浏览器会话做一次动作，证据落 `.aat/explore/<ts>/actions.jsonl` 与截图；**同时写 `browser.action` 审计**（`--no-log` 时只写 explore、`runId` 为 `null`）。成功与失败都不关闭会话。

| 动作 | 行为 | 关键 JSON 字段 | 审计 `browser.action` |
|---|---|---|---|
| `goto <url>` / `--url <url>` | 已开 → 复用当前页 `goto`；未开 → `open`；截图 `goto.png` | `action:"goto"` `url` `shot` `dir` `opened` `runId` `browserSessionId` `session` | 新建页 `open`、复用页 `goto`（`target=url` `evidence=shot`） |
| `attach [--url <url>]` | 已开 → 不导航，返回当前 URL（`--url` 被忽略）；未开 + `--url` → `open`；未开无 `--url` → `env.browser-not-open` | `action:"attach"` `url` `opened` `session` `browserSessionId` `runId` | `attach`（`target` = 当前/目标 URL，`opened` 布尔；失败 `ok:false`） |
| `click <text>` | 未开会话时先隐式 `open about:blank` 再重试。**定位（v0.9.10，v0.10.x #193 空白宽松兜底）**：精确文本+可见 → 精确文本 → 包含文本+可见 → 包含文本 → 空白宽松（去空白逐字 `\s*` 连接、`^\s*…\s*$` 锚定的 regex，先 visible 再全体；仅前 4 级全不中才试）；找不到 → 立即报错并列出候选（`{text, visible}`）；不再 `getByText(...).first()` 盲点隐藏节点 | 保持 + `session` `browserSessionId` `runId` | `click`（`target` ≤200 字，`evidence`）；隐式 open 另记 `open`（`reason:"ensure-open"`） |
| `fill <label> <value>` | 值不进 argv 日志/audit/explore/错误文本（都打码为星号，标签保留）；**成功时 stdout data / `--json` 返回回读 `actual`（≤200）与 `valueMatched`（见下方 v0.9.18 bullet；audit/explore 仍打码、不落 actual）**；CLI 失败回显 `run-code` JS 时先清洗。**定位（v0.9.10）**：按 placeholder 找，可见命中必须恰好 1 个（多个 → 报错 + 候选清单）；`readonly` 控件 → 明确提示改用 click 选 | 保持 + 会话字段 | `fill`（`target=label`；**不记 value**） |
| `press [key]` | 默认 `Enter` | 保持 + 会话字段 | `press`（`target=key`） |
| `shot [name]` | 截图 | 保持 + 会话字段 | `shot`（`target=evidence=相对路径`） |
| `snapshot` | 当前 URL/title/可交互节点数，写 `snapshot.json` | `nodes` `path` 等 + 会话字段 | `snapshot`（`target=url` `count`；**不记节点文本**） |
| `dialog <dismiss\|accept>` | 显式处理弹窗：`dialog-dismiss` / `dialog-accept`；失败不吞 | `action:"dialog"` `mode` `session` `browserSessionId` `runId` | `dialog-dismiss` / `dialog-accept`（`mode`；失败 `ok:false` 并抛 `env.do-failed`） |
| `close` | 幂等收尾（没开也成功） | `action:"close"` `closed:true` `session` `browserSessionId` `runId` | `close` |

- **定位与可观测（v0.9.18 / #184）**：`--selector <css>` 与 `--nth <n>` 仅 click/fill；`--selector` 与文字/标签互斥，`--nth` 1-based（去空白后 isdigit 且 ≥1）；其它动作给了 → `usage.bad-value`。click `--selector` → `page.locator(css)`（无 nth `.first()`，有 nth `.nth(n-1)`；不做 getByText 启发式/可见优先）；click 文字 + `--nth` → `getByText(text,{exact:true}).nth(n-1)`（不回退 substring）；fill `--selector` 的 positional 只剩 `<值>`（locator(css).first()/nth(n-1)）；fill 标签 + `--nth` → `getByPlaceholder(label).nth(n-1)`（仍校验可见/readonly）。data additive `selector`/`nth`，audit `target` 用 selector（截 200），explore 用 `selector`（不放 `text`）。
- **可操作预检（#187）**：click/fill 选中目标后先 `scrollIntoViewIfNeeded` → rect 中心 `elementFromPoint`（用 `el.getRootNode().elementFromPoint` 支持 open shadow root；直接点 shadow host 也按同一归属链判定）→ 不满足则宽限约 1.5s（`--timeout` 更小时跟随）后抛 Error「do click|fill 目标不可操作：{json}」：`{blockedBy:{tag,id,className},visible,enabled,stable,inView,matchCount}`（不新增错误码）。click 要求 visible/enabled/stable/无遮挡；fill 只要求 visible/enabled（Playwright fill 不要求 pointer events / stable，遮罩/动画下仍可填）。`--selector`/`--nth` 共用同一预检；无命中仍走旧候选/边界错误；`--timeout` 仍原样传给动作。
- **dialog 幂等 / `--all`（v0.9.18 / #184）**：无弹窗（`requires an open dialog` / `no dialog is open`）→ `ok:true, handled:0, dismissed:false, accepted:false`，exit 0（不再 `env.do-failed`；render「当前没有待处理的弹窗（无操作）」）；`do dialog dismiss|accept --all` 循环排空，单次上限 20，到上限仍成功 → `truncated:true` + stderr warning（exit 0）；`--all` 只对 dialog。data 固定含 `action/mode/all/handled/dismissed/accepted/truncated` + 会话字段；audit `dialog-dismiss`/`dialog-accept` 增 `handled`（`--all` 一条 aggregate）；被挡错误的 `"alert" dialog with message "…"` 解析出 `dialogType`/`dialogMessage`（各 ≤300）写进该次失败 `browser.action` 与 explore `error` 行；explore 增 `record("dialog", mode, handled, all, truncated)`。
- **snapshot / fill 回读（v0.9.18 / #184）**：snapshot 每节点 additive `value/placeholder/id/name/href/role/disabled`（截断；`href` 写盘前过 `redact_url`）；`fill` 的 run-code 返回 `{filled, actual}`，data additive `actual`（≤200）与 `valueMatched`（不一致加 `warnings:["fill-mismatch"]` + stderr warning 不回显值）；**actual 只进 stdout data（`--json`），不落 explore/audit**（explore 的 value 照旧打码、不落 actual）。
- **过期预警（v0.9.18 / #184）**：`load_config` 后、任何 CLI 调用前读 `.aat/login/state.json` 的 `expiresAt`，过期/24h 内临期 → stderr `warning:`（同 `auth-state-expired`/`auth-state-expiring` 文案）；无该字段/坏数据静默；不阻断。
- 每条 `do` 命令开头写一条 `browser.session`；未知动作的 `fix` 列出 9 个动作
- `dialog` 缺模式 → `usage.missing-arg`；模式非法 → `usage.bad-value`
- `do attach` 的 `current_url()` 探测失败：`CliError` 且非「未开」→ `env.session-unavailable`；CLI 缺失/超时（`AatError`）→ 原样透传 `env.cli-missing` / `env.cli-timeout`；会话确实未开且无 `--url` → `env.browser-not-open`
- `--timeout <秒>`（v0.9.10）：click / fill 的 Playwright 动作超时（默认 30 s）+ 子进程超时（秒+15）；必须 > 0 的数字，否则 `usage.bad-value`。其它动作忽略
- `--no-log` 下 explore 证据照写，`runId` 为 `null`；explore 里的 URL 同样经 `redact_url`
- `do fill` 的值在 `command.start.argv`、`browser.action.error`、explore `error`、stderr 里一律打码；成功时 `--json`（stdout data）返回回读 `actual`（≤200）与 `valueMatched`，**不落 audit/explore**（explore 的 value 照旧打码、不落 actual；见 [`docs/archive/04-AUDIT-LOG.md`](archive/04-AUDIT-LOG.md)）
- `goto`/`attach`/`snapshot` 的 URL 字段（`--json`、explore、audit target）与失败文本里的 URL 凭据（userinfo / 凭据 query / **fragment/hash query**）统一打码为 `***`；非凭据参数（如 `phone=`）保留；外部 CLI 只回显无 scheme 片段（如 `secret@host`、`token=...`）时按 URL 提取的凭据值清洗；**N8 ①/③ 为 accepted residual（final fallback，old-main 行为）**：自由文本/相对 URL（`/path?token=...`、`?token=...`、`#/route?...`、`//u:p@host/...`、裸 `path?token=...`）与嵌套 `next=`/`redirect=` 不递归/不做结构遮罩（仅绝对 URL 走 old-main 规则）；`do` click/fill/press 仅在 `"://"` 时提取 `url_secrets`；**R1/R2/R10 old-main**：fill/结构 known 值（`#secret`、`//secret`、`?secret`、`https://`、`x?secret`、`/p?token=SECRET99`、`?`、`/`、`#` 等）在独立/fill 上下文整段 `***`；完整/绝对 URL known 值整段 `***`（含句末/中文标点/`:`/`/more`/`.&phone`）；R7 host/`phone=` 保持；不宣称“①/③ 已修/任意 URL 形态”
- explore 的 `actions.jsonl` 所有字符串字段写盘前过 `redact_record`：`click.text`/`fill.label`/`press.key` 里的绝对 URL 凭据同样打码（old-main 规则：相对 URL/嵌套 `next=` 为 ①/③ residual），普通业务文本/路径/`phone=`/JS 保留；`do` click/fill/press 取 `url_secrets` 仅在 `"://"` 时（old-main）；fill 值一律 `***`；`do shot` 名若写成 URL 只取路由末段

错误码：`usage.missing-arg`、`usage.bad-value`、`env.browser-not-open`、`env.session-unavailable`、`env.do-failed`、`env.cli-missing` / `env.cli-timeout`。

## login

```bash
aatpy login --url <登录页> [--session <名>] [--save <文件>] [--timeout <秒>]
            [--user-selector <css>] [--user <账号>]
            [--password-selector <css>] (--password-env <VAR> | --password-stdin | --password <密码>)
            [--captcha-selector <css>] [--captcha-input <css>] [--submit <css>] [--captcha <答案>]
            [--save-only] [--json]
```

三种模式（会话沿用 `--session` / `browser.cliSession`，默认 `default`；**不隐式 close**）：

- **首次登录**（无 `--captcha`、非 `--save-only`）：`open` → 可选填账号/密码 → 有验证码则截图并以 exit 4 抛 `human.captcha-required`（写 `.aat/login/question.json`）→ 否则轮询登录成功 → 存登录态 + `.aat/login/state.json`
- **验证码续跑**（带 `--captcha <答案>`）：从 `question.json` 取默认 url/selectors/save/session，**不重新 `open`**（否则验证码会换）；按需补填账号/密码；刷新验证码截图；填验证码 + 点提交；轮询成功 → 存登录态、写 `state.json`、删除 `question.json`。验证码流程要求 `--captcha-selector` + `--captcha-input` + `--submit` 三件套齐全（flag / question 默认 / 自动识别凑齐即可），缺任一 → `usage.missing-arg`
- **仅保存**（`--save-only`）：不接受登录/验证码类参数；探测会话已开 → `save_state` → 写 `state.json`（`mode:"save-only"`）；不导航、不填表、不轮询、不产生 `human.intervention`；`--url`/`--timeout` 允许但忽略

- **登录成功后的 config 写回（v0.9.5）**：`_remember_config` 把 `browser.authState` 写成这次 `--save` 的路径（相对项目根）；若 `baseUrl` 为空或是模板默认 `http://127.0.0.1:4173`，同时写成登录 URL 的 origin（去 userinfo）。这样 `gen` 会生成 `support/auth.ts` / `storageState`、`run`/`recon` 直接带上登录态，不用再手改 `.aat/config.json`；已配的 `baseUrl` 不覆盖。`--json` 的 `data.config` 列出实际写入的键值。
密码来源三选一（校验在启动浏览器之前）：`--password-env <VAR>`（`os.environ[VAR]` 缺失/空 → `usage.password-env-missing`）、`--password-stdin`（读一行，空/EOF → `usage.password-stdin-empty`）、`--password <值>`（保留但弃用：stderr 告警，argv 日志打码）。多来源 → `usage.bad-value`。`--save` 默认 `browser.authState` 或 `auth-state.json`。

**登录表单自动识别（selector 可省略）**：`--user-selector` / `--password-selector` / `--captcha-selector` / `--captcha-input` / `--submit` 都可省略——`login` 打开登录页（或续跑时在已开会话的当前页）后会探一遍 `input` / `button` / `img` 的属性与位置，按 placeholder / name / id / aria-label / alt / src 的文案认出用户名、密码、验证码输入框、验证码图片、提交按钮，并把识别出的 CSS 选择器写进 `question.json`。优先级：**显式 flag > `question.json` > 自动识别**。给了 `--user` 或密码来源但没给 selector、页面上又没识别出来 → `usage.missing-arg`；`--captcha*` 相关 flag 或页面上识别到验证码时，三件套凑不齐 → `usage.missing-arg`。`--user-selector` 配 `--user`、`--password-selector` 配密码来源的成对规则仍在（缺值的矛盾在启动浏览器前就拦；仅缺 selector 的等自动识别后再判）。

`question.json`（**不含** user / password / 验证码答案 / 密码来源；`save` 为相对项目根路径或绝对路径）：

```json
{"kind": "captcha", "image": ".aat/login/captcha.png", "url": "http://site/#/login",
 "session": "login", "browserSessionId": "bs-0123456789ab", "runId": "20261214-203000-abcd",
 "captchaSelector": "#captchaImg", "captchaInput": "#captcha", "submit": "#loginBtn",
 "userSelector": "#user", "passwordSelector": "#pwd", "save": "auth-state.json",
 "ask": "读出图片里的验证码，用 --captcha <答案> 续跑（同一个 --session）",
 "then": "aatpy login --session login --captcha <答案> --save auth-state.json"}
```

`.aat/login/state.json`（成功与 `--save-only` 都写；`--no-log` 时 `runId` 为 `null`；`url` 经脱敏）：

```json
{"schemaVersion": 1, "savedAt": "2026-12-14T20:30:00+08:00", "expiresAt": "2026-12-14T22:30:00Z",
 "runId": "20261214-203000-abcd", "browserSessionId": "bs-0123456789ab",
 "browserSession": "login", "save": "auth-state.json", "mode": "login", "url": "http://site/#/home"}
```

**`expiresAt`（v0.9.18 / #184，additive）**：登录/保存成功后从 `save` 文件（cookies/localStorage/sessionStorage 里的 JWT `exp`，多个取最早）算出 → 顶层 `expiresAt`（ISO UTC，如 `2026-12-14T22:30:00Z`，紧跟 `savedAt`）；只写这个时间，**不写 token/摘要**；无 exp（如现有 fake 的 `fake-token`）时 state.json 逐字节同旧（不含该键）。`login` 本身不预检、不因刚过期报错。
审计事件：`browser.session` → `browser.action`（`open` / `login-fill`（`field ∈ user|password|captcha`，不记值）/ `captcha-shot` / `login-submit` / `state-save`）→ `human.intervention`（`captcha requested|resolved|timeout`、`manual-login completed|timeout`）。密码、验证码答案**不落盘、不进日志**（`.aat/logs`、`.aat/login/*`、explore、state 全文可扫）；`--json` 也不回显。

CLI 错误文本可能回显 `run-code` 的 JS（里面带填充值）：写 `browser.action.error`、explore `error`、stderr、`--json` 之前会按本次运行的**密码、验证码答案、账号**（含 JSON/JS 转义形式）先清洗为 `***`，URL 里的凭据参数也一并脱敏。账号按 DECISION-003 仍保留在 `command.start.argv`（业务数据），但不会出现在错误载荷/`--json`/stderr/`question.json`/`state.json`；`question.json`/`state.json` 的 `url` 也会脱敏（userinfo 去掉；凭据 query 与 fragment/hash query 参数值 → `***`）。错误文本里的无 scheme 片段（如 `secret@host`、`token=...`）按登录页 URL 的凭据值一并清洗。

会话探测（`login` 续跑 / `--save-only`）失败时，`is not open` 判定用 **CLI 原始错误文本**，清洗只用于展示/落盘——所以账号/密码恰为 `open` / `not open` 等子串时不会误分类（仍得 `env.browser-not-open`，不会变成 `env.session-unavailable`）。

错误码：`usage.missing-arg`（缺 `--url` / 验证码三件套不齐 / 选择器与值不成对）、`usage.bad-value`（`--session`/`--save`/`--captcha` 无值或非法 / 多密码来源 / `--save-only` 混用）、`usage.password-env-missing`、`usage.password-stdin-empty`、`env.browser-not-open`、`env.session-unavailable`、`env.login-failed`、`env.cli-missing` / `env.cli-timeout`（CLI 驱动缺失/超时，原样透传）、`content.captcha-not-found`、`human.captcha-required`（exit 4）、`human.login-timeout`（exit 4）。

## smoke

```bash
aatpy smoke (--pages <json> | --from-facts <page>) [--name <feature>] [--smoke] [--headed] [--json]
```

页面清单 → 生成 plan（每条只用 `url` 断言 + `@smoke` 标签）→ 自动 scope 决策 + lock → gen → verify → run → report --html。**不接受 `--session` / `--report`**（声明未实现的旧 flag 已移除，传了报 `usage.unknown-flag`）；执行器与浏览器栈按 `.aat/config.json` 的 `runner.kind` / `browser.driver`。

错误码：`usage.missing-arg`（`--pages` / `--from-facts` 都没给）、`content.pages-missing`、`content.no-pages`、`content.facts-missing`。

## status

```bash
aatpy status [--json]
```

只回答三件事：**状态、下一步、跑偏警告**。「下一步」是第一个未完成步骤对应的命令（会话目录 → plan → 冻结 → 事实卡 → 生成物 → 跑过一轮 → 报告）；跑偏警告包括：不是会话目录、plan 未冻结、根目录有临时脚本、安装后的工具文件被改过。

```json
{"root": "/path/to/proj",
 "steps": [{"name": "会话目录", "done": true, "command": "aatpy session new --name <任务> 或 session adopt"},
           {"name": "清单 plan.json", "done": false, "command": "写 plan.json（或用 aatpy smoke --pages 生成）"}],
 "next": "写 plan.json（或用 aatpy smoke --pages 生成）", "warnings": []}
```

## 错误码总表

`code` 前缀决定退出码（`aatpy/core/errors.py`）：`usage.*` → 2、`content.*` → 1、`env.*` → 3、`human.*` → 4、`internal.*` → 1。

| code | exit | 出现在 |
|---|---|---|
| `usage.unknown-command` | 2 | `main`（未知命令） |
| `usage.unknown-flag` | 2 | `main`（不在白名单的参数，`fix` 列出可用参数；含 `ingest --file`、`smoke --session`/`--report`） |
| `usage.missing-arg` | 2 | `ingest` / `decide` / `recon` / `login` / `do` / `log show` / `smoke`；`assets` 缺子命令/缺 `--to`/`--from`；`report --compare` 缺值 |
| `usage.bad-value` | 2 | `--session` / `--save` / `--captcha` 无值或非法；多密码来源；`do dialog` 非法模式；`--save-only` 混用（含 `--password-selector`）；`log list --session` 无值；`run --run` 无值或非法；`recon --auth-state` 无值/空/纯空白；`assets` 的 `--to`/`--from`/`--into` 空/纯空白/非字符串、不适用 flag；`session --from-assets` 空/纯空白/非字符串、`--base-url`+`--from-assets`；`report --compare` 空/非字符串；`init`/`session` 的 `--profile` 非法或非 `batch-smoke`、`--profile`+`--from-assets`、`session adopt --profile` |
| `usage.password-env-missing` | 2 | `login --password-env` 对应环境变量未设置/为空 |
| `usage.password-stdin-empty` | 2 | `login --password-stdin` 读到空/EOF |
| `usage.bad-path` | 2 | `ingest --source` 不存在 |
| `usage.bad-file` / `usage.bad-json` | 2 | `decide --file` 不存在/不是合法 JSON/顶层不是对象 |
| `usage.unexpected-arg` | 2 | `init` 传位置参数 |
| `usage.unknown-subcommand` | 2 | `plan` / `log` / `assets` |
| `usage.session-subcommand` | 2 | `session` |
| `usage.name-required` / `usage.name-invalid` | 2 | `session new/adopt` |
| `usage.dir-not-directory` | 2 | `session new --dir` 指向文件（无 `--from-assets` 沿用既有绝对路径；`--from-assets` 用相对路径） |
| `usage.target-required` | 2 | `install` 没给安装位置 |
| `usage.bad-decision` / `evidence-required` / `evidence-bad` / `evidence-missing` | 2 | `decide` |
| `usage.case-no-trace` | 2 | `replay --case` 没有该用例的 trace |
| `usage.no-python` | 2 | `replay` 找不到 python |
| `usage.generic` | 2 | `usage()` 的默认码 |
| `content.config-bad` | 1 | 任何读配置的命令（`.aat/config.json` 坏 / 顶层不是对象 / `browser.cliSession` 非法）；`recon` 的 `browser.authState` 非字符串；`recon` / `gen` 的 `browser.aria` 形状/类型/未知 preset/未知键非法（字段路径，不回显整个 config；recon 在任何浏览器动作前、gen 在写生成物前） |
| `content.asset-missing` | 1 | `assets verify/import` / `session --from-assets` 的 `--from` 目录不存在/非目录；资产缺 `_meta.json` |
| `content.asset-invalid` | 1 | 资产结构/未知/禁物/symlink/越界/坏 JSON/坏 plan/facts/sources/`_meta`/未知 config 键/README 不一致；`gen` 的 `.aat/assets-meta.json` 坏 |
| `content.asset-credential` | 1 | 允许内容/白名单目录/资产目录出现凭据键、auth-state 结构、URL 凭据、凭据文件名、资产 config 含 `browser.authState`（只报相对路径/字段名，不回显值） |
| `content.asset-digest-mismatch` | 1 | `_meta.files`/sha256/assetDigest/增删文件不符；`run` 的 `session.assetSource` 与 `.aat/assets-meta.json` digest 不一致 |
| `content.asset-anchor-mismatch` | 1 | 资产 `_meta.pages` 与 facts 缺页/多页/摘要不符；`gen` 的 meta 已有页缺失/摘要不符（page+fix；不自动重绑） |
| `content.asset-lock-mismatch` | 1 | 导出/资产侧 lock 缺失/坏/plan hash/cases/lockedAt/scope 不符（不自动重算/不自动 lock） |
| `content.asset-target-invalid` | 1 | 资产目标非目录/symlink/root/root 内 `.aat`/`test-report`/包含 root/与资产重叠；`session new --from-assets` 的 `--dir`/目标位于资产目录内（mkdir 前拒） |
| `content.asset-target-not-empty` | 1 | 导出/导入目标已存在非空；导入 root 含 `.aat/logs` 之外内容 |
| `content.run-bad-json` | 1 | `report --compare` 的 base/current results 坏 JSON/根非对象/cases 非 list |
| `content.facts-bad` | 1 | 读 `.aat/facts/*.json` 的命令（有坏文件） |
| `content.plan-missing` / `plan-bad-json` / `plan-changed` / `scope-missing` | 1 | `plan` / `gen`；`run` 的 `lock.hash != plan_hash(plan)` → `plan-changed`（exit 1，不执行） |
| `content.sources-missing` / `draft-missing` | 1 | `plan draft` / `plan fill` |
| `content.facts-missing` / `assert-unsupported` | 1 | `gen`（`assert-unsupported` 含 custom 语言不匹配、缺 snippet、缺锚点） |
| `content.anchor-stale` | 1 | `gen`：facts 的被引用锚点 `{id: locator}` 摘要与 `plan.lock.anchorDigest` 不一致（lock 后重采/页面可能已变）；写生成物前拦、`--dry-run` 同样、不写 `tests/`/`.aat/gen.json`、不自动重绑/不自动重 lock |
| `content.captcha-not-found` | 1 | `login` 找不到验证码元素 |
| `content.not-generated` | 1 | `verify`（没有/空的/坏掉的 `.aat/gen.json`）；`run` 生成物缺失/sha256 不符/`stale` 旧文件仍在 / gen.planHash 过期（gen.json 缺失不报） |
| `content.run-failed` | 1 | `run`（没跑成） |
| `content.no-run` / `run-not-found` / `no-trace` | 1 | `triage` / `report` / `replay` / `log show`；`report --compare` 缺 base → `run-not-found`、无 current → `no-run` |
| `content.no-cases` / `source-bad` | 1 | `ingest`（0 条用例 / 输入源读不出来） |
| `content.session-exists` | 1 | `session new` |
| `content.already-initialized` / `already-installed` / `source-missing` | 1 | `init` / `install` |
| `content.generic` | 1 | `content()` 的默认码 |
| `env.python-too-old` | 3 | `aatpy/__main__.py`（< 3.10） |
| `env.playwright-missing` / `browser-launch` | 3 | `recon`（pytest 驱动；导入失败 / launch / `add_init_script` / `new_page` / `goto` / `collect` / `shot` / `close`；有 auth-state 时失败写 `state-apply` 或对应动作 `ok:false`；不写 `.aat/facts/<page>.json`（`shot` 已成功后 `close` 失败可能留下 `<page>.png`；`shot` 自身失败也可能留部分 PNG，未实测）；`new_context` 拒绝走 `env.auth-state-bad`） |
| `env.cli-missing` / `env.cli-timeout` / `env.cli-failed` / `env.cli-too-long` | 3 | `CliDriver`（`do` / `login` / `recon` 的 CLI 路径）；`env.cli-too-long` = 调用参数超 Windows 命令行上限（WinError 206；v0.9.7 起不再误报 `env.cli-missing`，且超长 `run-code` JS 自动改走 `--filename` 临时文件）；超时只报子命令名（参数已省略）；`state-apply` 中 `addCookies`/`addInitScript` 只保留步骤摘要（`open`/`goto` 为清洗后的 URL/错误）；错误文本清洗 URL/凭据（含 fragment 与无 scheme 片段） |
| `env.auth-state-missing` | 3 | `recon --auth-state` / `browser.authState` 文件不存在（含断链 symlink；cli/pytest）；消息/fix 保持既有；写 `state-apply` `ok:false`、不写任何 facts（JSON/PNG） |
| `env.auth-state-bad` | 3 | `recon --auth-state` / `browser.authState` 存在但非普通文件/不可读/空或非 UTF-8/非法 JSON/顶层非对象/schema 非法/无可注入条目（cli/pytest）；只报 `target` + 固定安全 reason；写 `state-apply` `ok:false`、不写任何 facts（JSON/PNG）；CLI 坏文件此前未定义（可能 `internal.unexpected`/裸崩/目录误判 missing/CLI 注入失败），现显式统一为本码（缺失仍为 `env.auth-state-missing`） |
| `env.browser-not-open` | 3 | `do attach`（无 `--url`）、`login` 续跑 / `--save-only` |
| `env.session-unavailable` | 3 | 会话探测因非「未开」`CliError` 失败（`do attach` / `login`；CLI 超时/缺失走 `env.cli-*`） |
| `env.do-failed` | 3 | `do`（动作失败：click/fill/press/shot/snapshot/dialog/attach 等；消息与 explore 文本已清洗 URL（含 fragment/无 scheme 片段）/fill 值/JS 回显） |
| `env.login-failed` | 3 | `login`（CLI 驱动执行失败；消息已清洗敏感值与 URL 凭据片段） |
| `env.site-unreachable` / `env.tests-missing` / `env.run-report-missing` | 3 | `run`；`site-unreachable` 清洗 `baseUrl` 凭据与 `why` 的无 scheme 片段（如 `InvalidURL`），`results.json` 的 `collectError.stderr`/`cases[].error` 写盘前清洗 |
| `env.node-missing` / `env.node-timeout` | 3 | `run`（Node 执行器） |
| `env.schema-too-new` | 3 | `plan` / `gen`（plan 的 `schemaVersion` 太新） |
| `env.generic` | 3 | `env()` 的默认码 |
| `human.captcha-required` | 4 | `login` 首次带验证码无答案（写 `question.json`） |
| `human.login-timeout` | 4 | `login` 等待登录超时 |
| `internal.unexpected` | 1 | `main`（未预期异常，`fix` = "这是 bug，请附 `.aat/logs/` 里的日志提 issue"） |

## 已知契约缺口（如实记录）

这些是当前实现与理想契约的差距，**不要按理想行为写脚本**：

1. **没命令时 `--json` 不输出 JSON**（打印帮助文本，exit 2）
2. **`ingest --out` 可以写到项目根之外**
3. **`--help` 的 `参数：` 行只列参数名（该命令 `allowed_flags` 全量），不含每个参数的说明**；参数说明仍以本文件为准
4. **密码填表时仍会出现在 CLI 子进程参数里**：`--password-env`/`--password-stdin` 不进 shell 历史与审计 argv，但填表 JS 仍经 `code` 参数传给 CLI 子进程；本机进程列表可见。`--password` 已弃用并打码
5. **`run` / `smoke` 执行期不接实时浏览器会话**：登录态经 `auth-state.json` 交接；执行期证据在 `.aat/runs/<run-id>/`，不逐动作写 `browser.action`（准备步骤靠 `results.json.setup` 与报告关联）
6. **默认会话保持打开、不自动清理浏览器进程**：用完显式 `aatpy do close --session <名>`
7. **`runner.options.trace` 仍生效但已弃用**：请改用 `runner.options.tracing`
8. **`schemaVersion` / `report.kind` 仍只是声明**：换栈要改代码，见 [`docs/archive/05-ADAPTERS.md`](archive/05-ADAPTERS.md)
9. **页面文本与执行期原始证据边界（N7 已收窄：N7-A 已修 + N7-B 保留；Owner-Agent 已接受，不豁免 R10）**：**N7-A 已洗**新 run `results.json` 的 `cases[].shotIndex[].label`（`run` 写盘前）、`report` 的 `summary.md`/`report.html` 标签（旧 dirty results 也覆盖）、复制后的 `test-report/evidence/shots/index.jsonl` 标签（旧 run 再洗；**JSON 语法坏行/非对象行/`label` 非字符串或缺失行跳过（B2）**；合法行保留其余字段；当前 run 无源 index 时旧归档 index 不自动清理（O3））；N7-A 的 URL/已知凭据清洗遵循 old-main（完整/绝对 URL 与 fill/已知值整段；相对/嵌套 URL 片段按 N8 ①/③ residual）。**N7-B 仍保留原文**：页面正文、path 段、`raw/`、`test-results/`、`trace.zip`、PNG、源 `shots/index.jsonl`、旧 `results.json`/旧 `.aat`、Node 原始 events、plan/smoke 输入及生成 `tests/` 标签；`report` 只再洗复制 events（old-main URL 规则）、summary/HTML、labels/evidence index；不迁移旧 `.aat`；`.aat/` 与 `test-report/` 外发前自审
10. **安全扫尾（N8；final fallback：①/③ 降级 accepted residual；②/④/⑤ 保留 accepted residual）**：**① residual（old-main）**：自由文本/相对 URL（`/path?token=...`、`?token=...`、`#/route?...`、`//u:p@host/...`、裸 `path?token=...`）不自动结构遮罩（`redact_text` 仅 `https?://`；`do` click/fill/press 仅 `"://"` 提取 `url_secrets`）；**③ residual（old-main）**：嵌套 `next=`/`redirect=` 内层 userinfo/token 不递归；嵌套 scheme-less/裸 userinfo、混合编码内层 path、顶层 percent-encoded userinfo、`goto alice:secret@host/...` username 部分保留（O7）。**R1–R10 old-main 恢复**：fill/结构 known 值整段 `***`、完整/绝对 URL known 整段、R7 host/phone、R1–R9 保持；**不宣称 ①/③ 已修/“任意 URL 形态”/“应洗面 0”**。② `<3` 短值不全局替换（完整 URL 敏感参数仍结构遮罩）；④ 旧 `.aat/logs`/旧 run 不迁移（读取/复制再脱敏）；⑤ `baseUrl` 运行期透传（输出/audit/report/doctor 脱敏保持）；详见 [`docs/06-ROADMAP.md`](06-ROADMAP.md) N8；N9 不重开

> 最后核对：v0.10.2 · 2026-12-26 · 对应 aatpy 22 命令 / 1132 测试
