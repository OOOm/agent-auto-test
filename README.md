# agent-auto-test · AI 辅助 Web 端到端测试（Python 版）

**模型只做决策，执行全部走命令，过程可审计。** 给 AI agent（以及用它的人）一套幂等的 E2E 测试命令：探查页面取锚点 → 写清单并冻结 → 生成 pytest 用例 → 执行 → 失败归因 → 出报告与交付闸门。

```
模型决定：测什么 · 用哪个锚点 · 期望什么 · 红了算谁的问题 · 这轮没测什么
命令负责：探查 · 渲染用例 · 执行 · 归因初判 · 出报告 · 记日志
```

- 当前版本 **v0.3.5**（`python3 -m aatpy version`），变更见 [`CHANGELOG.md`](CHANGELOG.md)
- 唯一实现是 **`aatpy/`**（Python 3.10+）；17 个命令全部已实现，251 项 unittest 全绿
- 第一次用看 [`docs/09-USAGE.md`](docs/09-USAGE.md)；要改工具看 [`docs/08-IMPLEMENTATION.md`](docs/08-IMPLEMENTATION.md)

## 是什么

把「人工点页面做验收」变成「跑一遍、留证据、出报告」：

- **清单先行**：`plan.json` 写清测什么、期望什么、这轮不测什么；`plan lint` 用规则判，不靠自觉；`plan lock` 冻结 hash，之后改一个字都要重新确认
- **锚点制**：用例只能引用 `recon` 产出的 `anchor-<page>-<n>`，生成器把锚点渲染成 Playwright 表达式——从结构上杜绝"猜选择器"
- **证据链**：每个步骤截图、页面 console/pageerror/XHR 事件流、失败 trace，都落在 `.aat/runs/<run-id>/` 下，并跟着报告归档
- **闸门**：`report --check` 会拒掉 0 条用例、没写"这一轮没测什么"、失败用例没截图、失败没定性的报告
- **决策留痕**：所有判断题（范围、定性、改计划）都落 `.aat/decisions/*.json`，带 `rationale` 与 `inputsHash`

## 给谁用

| 角色 | 用它做什么 |
|---|---|
| AI agent | 按 [`docs/09-USAGE.md`](docs/09-USAGE.md) 的顺序调命令；判断题通过 `decide` 落盘 |
| 写用例的人 | `plan.json` 是可读的清单，改它比改生成代码安全 |
| 接手的同事 | `.aat/logs/` + `.aat/decisions/` + `test-report/` 能还原"谁、凭什么、跑了什么" |

不适合：接口测试、App、性能压测（见「已知限制」）。

## 30 秒上手

```bash
# 1) 装依赖（playwright / pytest / pytest-playwright / pytest-json-report）
pip install -r requirements.txt
python3 -m aatpy doctor              # 5 项自检；exit 3 = 环境不满足，停下来问人
```

```bash
# 2) 建一个测试工程（当前目录下新建 my-e2e/）
python3 -m aatpy init --dir my-e2e
cd my-e2e
```

```bash
# 3) 探查目标页 → 生成 pytest 用例 → 执行 → 报告（一条命令串起来）
python3 -m aatpy recon --url https://uat.example.com/order/list   # 产出 .aat/facts/<page>.json
# 把 plan.example.json 改成 plan.json，写清 steps 与 assert
python3 -m aatpy plan lint && python3 -m aatpy plan lock
python3 -m aatpy pipeline --check    # gen → verify → run → [triage] → report --html
```

`pipeline` 里已包含 `gen / verify / run / triage（有失败时）/ report --html`；要单独跑某一步再用 `gen`、`run`、`report --html --check`。

自检：

```bash
python3 tools/check.py           # 语法编译 + 全部 unittest（209 项）
python3 tools/check_docs.py      # 文档编号/链接/过时说法
python3 -m aatpy version         # 17 个命令
```

## 命令一览（17 个）

| 命令 | 一句话 | 关键参数 | 退出码 |
|---|---|---|---|
| `version` | 版本与已实现命令 | — | 0 |
| `doctor` | 环境自检（5 项探针） | — | 3 = 有阻塞项（Python / playwright / 浏览器） |
| `ingest` | 解析 Excel 用例与 Word 手册 | `--source <目录>` `--probe` `--out <目录>` | 1 = 一条用例都没解析出来 |
| `plan` | `draft` / `fill` / `lint` / `lock` | 子命令，无 flag | 1 = 有违规 / 缺前置 |
| `gen` | 由 plan + facts 生成 pytest 用例 | `--dry-run` `--force` | 1 = 缺 plan/facts 或断言不支持 |
| `verify` | 生成物手改检测 + 禁用写法检查 | — | 1 = 有违规 |
| `run` | 调 pytest 执行并归一结果 | `--smoke` `--run <run-id>` | 1 = 有用例失败；3 = 环境不满足 |
| `triage` | 失败归因：规则初判 + 合并决策 | `--run <run-id>` `--apply` | 1 = `--apply` 后仍有未定性 |
| `decide` | 落一条决策（唯一写入口） | `--kind` `--file` `--run` | 2 = 决策字段不合法 |
| `report` | 渲染报告 + 交付闸门 | `--html` `--check` `--run <run-id>` | 1 = `--check` 不过 |
| `pipeline` | 一条命令跑完 gen → verify → run → [triage] → report | `--smoke` `--check` | 1 = 有失败或闸门不过 |
| `recon` | 探查页面，产出锚点事实卡 | `--url <url>` `--name <page>` `--headed` | 3 = 缺 playwright / 打不开浏览器 |
| `log` | 查审计日志 | `list` / `show <run-id>` / `decisions [--kind k]` | 1 = run-id 不存在 |
| `replay` | 回放某次运行的 trace | `[run-id]` `--case` `--list` `--print` | 1 = 没有 trace |
| `init` | 初始化测试工程 | `--dir <目录>` `--force` | 1 = 已有工程 |
| `session` | 新建会话目录（多会话并行） | `new --name <任务>` `--dir <sessions 根>` | 1 = 目录已存在 |
| `install` | 装到 skills 目录 | `--dsh` / `--codebuddy` / `--to <目录>` `--name` `--force` | 1 = 已存在且没 `--force` |

全局参数：`--json`（stdout 单行 JSON）、`--cwd <dir>`（项目根，默认当前目录）、`--no-log`（不写审计日志）、`--help`。
每个命令**只接受上表列出的参数**：写错或未实现的 flag 会报 `usage.unknown-flag`（exit 2）并列出可用参数，不会静默忽略。
退出码语义：`0` 成功 / `1` 内容不达标（含内部异常）/ `2` 用法错误 / `3` 环境不满足 / `4` 需人工介入（已定义，当前没有命令会返回）。
参数、错误码、每个命令的完整契约见 [`docs/02-CLI-CONTRACT.md`](docs/02-CLI-CONTRACT.md)。

## 一次完整流程

```
session new ─→ doctor ─→ ingest（有 Excel 时）─→ recon ─→ plan draft/fill
   ─→ plan lint/lock ─→ gen ─→ verify ─→ run ─→ triage ─→ decide ─→ report --check
                └────────────── pipeline：上面 gen 之后的部分一条命令跑完 ──────────────┘
```

- `plan` 是唯一必须人确认的关：`plan lock` 需要先落一条 `scope` 决策（开工 6 问）
- 三个会停下来的地方：`doctor`/`run`/`recon` 的退出码 3（环境）、`plan fill` 补不上的锚点（带标注图问人）、`report --check` 不通过
- 失败定性词表：`A` 用例/锚点 · `B` 断言/产品 · `C` 网络/环境 · `未定性`，以 `aatpy/core/triage.py` 为准

每阶段谁决策、跑什么、产物、从哪退回，见 [`docs/01-WORKFLOW.md`](docs/01-WORKFLOW.md)。

## 目录结构

```text
agent-auto-test/
├── aatpy/                    唯一实现
│   ├── __main__.py           入口：python -m aatpy
│   ├── cli/                  main（解析/分发/收口）· args · registry · commands/（17 个命令）
│   ├── core/                 领域逻辑：plan/gen/verify/runner/triage/report/audit/anchors…
│   ├── ingest/               xlsx/docx 零依赖解析（zip + XML）
│   └── templates/            evidence.py（拷进项目的证据层模板）
├── tests-py/                 251 项 unittest（离线可跑，不需要浏览器）
├── docs/                     00–10 文档（本文末有地图）
├── scaffold/                 可跑的测试工程样例（demo 站点）
├── tools/                    check.py · check_docs.py · check_labels.py · build_doc.py …
├── test/fixtures/svn-repo/   真实样例：Excel 用例表 + Word 手册
└── pyproject.toml            aatpy 包定义（console_scripts: aatpy）
```

离线（公司 Windows 机、无外网）用 `python3 tools/build-offline-bundle.py --python 3.12` 现场打一个包：解压 → `install.cmd`（建 venv + 离线装依赖 + 自检）→ 用 `aatpy.cmd <命令>` 代替 `python3 -m aatpy`。

## 已知限制

- **需要登录后才能看的页面暂时探不了**：`recon` 每次开一个干净上下文，不带登录态（`storageState` 未实现）。要测这类页面，先在 `plan` 里手工写锚点，或等后续版本。
- **配置写坏会让所有命令停下**：`.aat/config.json` 不是合法 JSON 时，任何命令（含 `version` / `log`）都报 `content.config-bad`（exit 1）——配置在建日志之前读，所以连日志都没有。修好 JSON 或删掉它用默认值（`--no-log` 能绕过，但不建议）。
- **退出码 4 已定义但没有命令产出**：登录态靠人工准备，命令遇到打不开的页面报 `env.browser-launch`（exit 3）。
- **只覆盖 Web UI**：接口测试、App、性能压测不在范围内；不支持 `.xls`/`.doc`（97-2003 二进制），请另存为 `.xlsx`/`.docx`。
- **没用 `storageState`，也不开 video**：证据是逐步截图 + 事件流 + trace（trace 需要 `runner.options.tracing`）。
- **`browser.driver` / `runner.kind` / `report.kind` 配了不生效**：只有一个实现（pytest + Playwright），这几个键只是占位；换栈要改代码，见 [`docs/05-ADAPTERS.md`](docs/05-ADAPTERS.md)。
- **Windows 上未做完整实测**：离线包按 Windows 打的，第一次跑遇到环境问题请把 `doctor` 原文和窗口截图发回来。

## 许可与安全

- 许可：[`LICENSE`](LICENSE)（MIT）
- **凭据不进日志、不进证据、不进决策**：URL 的 userinfo（`user:pass@`）一律去掉；query 参数名命中 `token/password/pwd/secret/key/sessionid/cookie/authorization` 时值换成 `***`；字段名命中同一词表整体打码。日志、`support/evidence.py`、`decide` 落盘、`report` 复制证据各洗一遍。
- **仍然不要给密码**：`decide` 会对 `password/token/secret` 这类键脱敏，但**账号、手机号、业务字段原样保存**（`.aat/decisions/*.json` + `--json` 回显）。开工 6 问里的"怎么登录"只收账号，登录由人在浏览器里做一次。
- **业务数据仍可能落盘**：截图是页面原文，事件流里的 URL path 保留（定位需要），失败信息原样保存。`.aat/` 与 `test-report/` 已进 `.gitignore`，但外发（发群、提工单、共享盘）前必须自己审一遍，或开 `guards.redactLogs: true` 收紧日志。
- `.aat/` 里有登录态线索与页面快照：**不要提交、不要打包外发**。

## 文档地图

| 文档 | 讲什么 |
|---|---|
| [`docs/00-ARCHITECTURE.md`](docs/00-ARCHITECTURE.md) | 五层实际结构、真实边界（哪里会碰浏览器/网络/子进程）、失败模型 |
| [`docs/01-WORKFLOW.md`](docs/01-WORKFLOW.md) | 从 `session new` 到 `report` 的流水线，每阶段谁决策/产物/退回 |
| [`docs/02-CLI-CONTRACT.md`](docs/02-CLI-CONTRACT.md) | 17 个命令的参数、`--json`、退出码、错误码全表（以 `aatpy/cli/` 为准） |
| [`docs/03-DATA-MODEL.md`](docs/03-DATA-MODEL.md) | `.aat/` 各产物的真实结构、断言词表、证据格式 |
| [`docs/04-AUDIT-LOG.md`](docs/04-AUDIT-LOG.md) | 审计事件词表（实际只有 3 类）、脱敏规则、`log` 怎么查 |
| [`docs/05-ADAPTERS.md`](docs/05-ADAPTERS.md) | 现在只有 pytest + playwright-python；换栈要改哪些文件 |
| [`docs/06-ROADMAP.md`](docs/06-ROADMAP.md) | M0–M4 的真实状态：已做 / 在做 / 不做 |
| [`docs/07-INPUTS.md`](docs/07-INPUTS.md) | SVN 接入、Excel/Word 解析规则与已知限制 |
| [`docs/08-IMPLEMENTATION.md`](docs/08-IMPLEMENTATION.md) | 真实目录树、模块职责、一次命令的数据流、测试策略 |
| [`docs/09-USAGE.md`](docs/09-USAGE.md) | 使用说明：怎么说、会拿到什么、哪些判断必须人做 |
| [`docs/10-PARALLEL.md`](docs/10-PARALLEL.md) | 多会话并行：一个会话一个目录 |
| [`CHANGELOG.md`](CHANGELOG.md) | 版本变更（历史与新栈相关的记录都在这里） |
| [`DELIVERY-PROFILE.md`](DELIVERY-PROFILE.md) | 交付/CI 事实与规则 |

> 最后核对：v0.3.5 · 2026-12-14 · 对应 aatpy 17 命令 / 251 测试
